//! Virtual fabric — external tables as graph types, with no copy (experiment).
//!
//! The question this module answers is whether a Cypher-native graph can also be
//! the data-fabric layer, so that a client never has to notice which labels are
//! stored here and which live in another system.
//!
//! It leans on the same observation as spec 005: a compiled Cypher query reads
//! ordinary relations. A foreign table is an ordinary relation to the planner,
//! so a virtual type is just spec 005's mapping view laid over a foreign table.
//! Filters, sorts, limits — and joins between two tables on the same server —
//! are then pushed to the source by the FDW, which already knows how, and the
//! cross-source joins nobody can push run in PostgreSQL's own executor.
//!
//! Two objects, laid over tables this module does not manage:
//!
//! | MindsDB                                   | here                       |
//! |-------------------------------------------|----------------------------|
//! | a table of a connected database           | `og_map_relation` → a label |
//! | `CREATE VIEW … JOIN …` across databases   | `og_create_virtual_rel`, `og_create_virtual_join` |
//!
//! Connecting the database itself — `CREATE DATASOURCE`, its foreign tables, their protection —
//! is the `og_fabric` extension's (`source.rs`, ADR-030).
//!
//! The last row is where the two differ. MindsDB federates by letting the user
//! write the join; here the join is declared once, as a relationship type, and
//! every Cypher hop over it becomes that join.

use crate::catalog::types;
use crate::spiu::{ident, lit, one};
use pgrx::pg_sys::panic::CaughtError;
use pgrx::prelude::*;
use std::panic::AssertUnwindSafe;

pub mod source;
pub mod sqlish;
use pgrx::JsonB;
use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};

/// 36 bits: the local part of a node identifier (see `id.rs`).
const LOCAL_MASK: i64 = (1_i64 << 36) - 1;

/// The ontology type a remote column type maps to, and the cast to apply.
fn og_type_of(pg_type: &str) -> &'static str {
    match pg_type {
        "smallint" | "integer" => "int",
        "bigint" => "long",
        "numeric" => "numeric",
        "real" | "double precision" => "float",
        "boolean" => "bool",
        "date" => "date",
        t if t.starts_with("timestamp") => "datetime",
        "json" | "jsonb" => "jsonb",
        // arrays come from foreign_columns as "ARRAY:<udt>": a Cypher list is jsonb here, so an
        // array column is read as one (to_jsonb in map_relation) — UNWIND, IN and size() then work
        t if t.starts_with("ARRAY:") => "jsonb",
        _ => "string",
    }
}

fn foreign_columns(schema: &str, table: &str) -> Vec<(String, String)> {
    Spi::connect(|client| {
        client
            .select(
                "SELECT column_name::text,
                        CASE WHEN data_type = 'ARRAY' THEN 'ARRAY:' || udt_name ELSE data_type END::text
                   FROM information_schema.columns
                  WHERE table_schema = $1 AND table_name = $2 ORDER BY ordinal_position",
                None,
                &[schema.into(), table.into()],
            )
            .expect("column lookup failed")
            .filter_map(|r| Some((r.get::<String>(1).ok()??, r.get::<String>(2).ok()??)))
            .collect()
    })
}

/// Expose a remote table as a node type.
///
/// `remote` is `schema.table` (for MySQL the schema is the database). The type
/// is created if it does not exist, and every remote column becomes a property
/// unless `property_map` (`{"property": "column"}`) picks a subset or renames.
///
/// Node identity is derived from `key_column`. An integer key is used as is; any
/// other key is hashed into the 36-bit local part, so two keys *can* collide —
/// at a million rows the chance is about one in 140,000. A virtual node's id is
/// a handle for this query, not a durable reference; the key property is.
#[pg_extern]
fn og_map_virtual(
    graph: &str,
    type_name: &str,
    datasource: &str,
    remote: &str,
    key_column: &str,
    property_map: default!(Option<JsonB>, "NULL"),
) -> JsonB {
    let (lschema, rtable) = source::import(datasource, remote);
    let mut out = map_relation(graph, type_name, &lschema, &rtable, key_column, property_map);
    if let Value::Object(m) = &mut out.0 {
        m.insert("datasource".into(), Value::String(datasource.into()));
    }
    out
}

/// Expose any local relation — a foreign table created by hand, or a view that
/// joins several of them (MindsDB's "virtual view") — as a node type.
#[pg_extern]
fn og_map_relation(
    graph: &str,
    type_name: &str,
    relation: &str,
    key_column: &str,
    property_map: default!(Option<JsonB>, "NULL"),
) -> JsonB {
    let (schema, rel) = relation
        .split_once('.')
        .unwrap_or_else(|| error!("relation must be 'schema.name', got '{relation}'"));
    map_relation(graph, type_name, schema, rel, key_column, property_map)
}

pub(crate) fn map_relation(
    graph: &str,
    type_name: &str,
    lschema: &str,
    rtable: &str,
    key_column: &str,
    property_map: Option<JsonB>,
) -> JsonB {
    let remote = format!("{lschema}.{rtable}");
    let cols = foreign_columns(lschema, rtable);
    if cols.is_empty() {
        error!("'{remote}' has no columns, or does not exist");
    }
    let key_type = cols
        .iter()
        .find(|(c, _)| c == key_column)
        .map(|(_, t)| t.clone())
        .unwrap_or_else(|| error!("key column '{key_column}' is not a column of '{remote}'"));

    // 2. Which properties, from which columns.
    let picks: Vec<(String, String, String)> = match property_map.map(|j| j.0) {
        Some(Value::Object(m)) => m
            .iter()
            .map(|(prop, col)| {
                let col = col.as_str().unwrap_or_else(|| error!("property_map values are column names"));
                let t = cols
                    .iter()
                    .find(|(c, _)| c == col)
                    .map(|(_, t)| t.clone())
                    .unwrap_or_else(|| error!("'{col}' is not a column of '{remote}'"));
                (prop.clone(), col.to_string(), t)
            })
            .collect(),
        _ => cols.iter().map(|(c, t)| (c.clone(), c.clone(), t.clone())).collect(),
    };

    // 3. The type and its properties, declared while its table is still a table.
    let gid = types::graph_id(graph);
    crate::catalog::labeling::lock_graph_catalog(gid);
    let tid = match types::try_type_id(gid, type_name) {
        Some(t) => t,
        None => types::create_type_inner(graph, type_name, "entity", &[], false),
    };
    for (prop, _, rtype) in &picks {
        let declared = one::<String>(
            "SELECT data_type FROM og_catalog.property WHERE type_id = $1 AND name = $2",
            &[tid.into(), prop.as_str().into()],
        )
        .ok()
        .flatten();
        if declared.is_none() {
            Spi::run_with_args(
                "SELECT og_add_property($1, $2, $3, $4)",
                &[graph.into(), type_name.into(), prop.as_str().into(), og_type_of(rtype).into()],
            )
            .unwrap_or_else(|e| error!("failed to declare {type_name}.{prop}: {e}"));
        }
    }

    // 4. Replace the type's table with a view over the foreign table.
    let ftable = format!("{}.{}", ident(lschema), ident(rtable));
    let key = ident(key_column);
    let id_expr = id_sql(tid, matches!(key_type.as_str(), "smallint" | "integer" | "bigint"), &key);
    let mut select = vec![format!("{id_expr} AS id")];
    // a datetime property is timestamptz: a zone-less source column is placed in the datasource's zone
    let tz = source::timezone(&ftable);
    for (prop, col, rtype) in &picks {
        let dtype = one::<String>(
            "SELECT data_type FROM og_catalog.property WHERE type_id = $1 AND name = $2",
            &[tid.into(), prop.as_str().into()],
        )
        .ok()
        .flatten()
        .unwrap_or_else(|| "text".into());
        let value = match &tz {
            Some(tz) if rtype == "timestamp without time zone" && dtype == "timestamptz" => {
                format!("{} AT TIME ZONE {}", ident(col), lit(tz))
            }
            // an array has no cast to jsonb, only a conversion
            _ if rtype.starts_with("ARRAY:") && dtype == "jsonb" => format!("to_jsonb({})", ident(col)),
            _ => ident(col),
        };
        select.push(format!("({value})::{dtype} AS {}", types::column_name(prop)));
    }
    select.push("NULL::jsonb AS __ext".into());

    let table = types::storage_table(tid)
        .unwrap_or_else(|| error!("'{type_name}' is abstract and cannot be virtual"));
    // The type's storage may already be a view from an earlier mapping.
    let is_view = one::<bool>("SELECT relkind = 'v' FROM pg_class WHERE oid = $1::regclass", &[table.as_str().into()])
        .ok()
        .flatten()
        .unwrap_or(false);
    let kind = if is_view { "VIEW" } else { "TABLE" };
    // The union views of the type and its ancestors read the storage being
    // replaced: lock them with it, take them off it before the drop so the
    // `CASCADE` takes none of them, and rebuild them over the new view in place
    // afterwards (D37). Before, the bump below dropped every view of the graph.
    let views = crate::cypher::views::begin_change(gid, &[tid], &[tid], crate::cypher::views::rls_registry_needs(&[tid]));
    crate::cypher::views::refresh_views_without(&views, &[tid]);
    Spi::run(&format!("DROP {kind} IF EXISTS {table} CASCADE"))
        .unwrap_or_else(|e| error!("failed to drop storage of '{type_name}': {e}"));
    Spi::run(&format!(
        "CREATE VIEW {table}{} AS SELECT {} FROM {ftable}",
        crate::spiu::VIEW_SECURITY,
        select.join(", ")
    ))
    .unwrap_or_else(|e| error!("failed to create virtual view for '{type_name}': {e}"));
    // (tid, view) — the grants replayed onto a new view are the ones that
    // reach this type's graph, not every grant on record (see `reaching`).
    crate::catalog::privileges::apply_to_view(tid, &table);

    let pmap: Map<String, Value> =
        picks.iter().map(|(p, c, _)| (p.clone(), Value::String(c.clone()))).collect();
    Spi::run_with_args(
        "INSERT INTO og_catalog.mapping (type_id, source_table, id_column, property_map, writable)
         VALUES ($1, $2, $3, $4, false)
         ON CONFLICT (type_id) DO UPDATE
            SET source_table = EXCLUDED.source_table, id_column = EXCLUDED.id_column,
                property_map = EXCLUDED.property_map",
        &[tid.into(), ftable.as_str().into(), key_column.into(), JsonB(Value::Object(pmap.clone())).into()],
    )
    .expect("mapping registration failed");
    label_views(tid);
    crate::catalog::labeling::record_schema_version(gid, &format!("virtual type {type_name} → {remote}"));
    crate::cypher::views::refresh_views(&views);

    JsonB(json!({
        "type": type_name, "type_id": tid,
        "foreign_table": ftable, "key": key_column, "properties": pmap,
    }))
}

/// Declare `(a:src_type)-[:rel_name]->(b:dst_type)` to hold exactly when
/// `a.src_prop = b.dst_prop`. Either side may be virtual or native, which is the
/// point: a node stored here can reach rows that are not.
///
/// Refused when PostgreSQL has no `=` between the two properties' types. A
/// relationship that joins no rows, or whose sources cannot be reached to find
/// out, is still created, with a NOTICE or a WARNING respectively.
#[pg_extern]
fn og_create_virtual_rel(
    graph: &str,
    rel_name: &str,
    src_type: &str,
    src_prop: &str,
    dst_type: &str,
    dst_prop: &str,
) -> i32 {
    let on = vec![(src_prop.to_string(), dst_prop.to_string())];
    create_virtual_rel(graph, rel_name, src_type, dst_type, &[Join { on, ..Default::default() }])
}

/// The same for what one pair of properties does not say: `joins` is a list of
/// `{"on": [[src_prop, dst_prop], …], "from": [conditions], "to": [conditions]}`,
/// each of which holds when all of its pairs are equal and the rows of each end
/// meet its conditions (`{"prop": …, "op": …, "values": […]}`). The relationship
/// holds when any of them does. What `CREATE VIRTUAL RELATIONSHIP … FROM T(a, b)
/// WHERE … TO U(c, d) WHERE … OR FROM …` runs.
#[pg_extern]
fn og_create_virtual_join(graph: &str, rel_name: &str, src_type: &str, dst_type: &str, joins: JsonB) -> i32 {
    let joins: Vec<Join> = serde_json::from_value(joins.0).unwrap_or_else(|e| error!("the joins of '{rel_name}': {e}"));
    create_virtual_rel(graph, rel_name, src_type, dst_type, &joins)
}

fn create_virtual_rel(graph: &str, rel_name: &str, src_type: &str, dst_type: &str, joins: &[Join]) -> i32 {
    if joins.is_empty() || joins.iter().any(|j| j.on.is_empty()) {
        error!("'{rel_name}' needs a pair of properties to join on");
    }
    let gid = types::graph_id(graph);
    crate::catalog::labeling::lock_graph_catalog(gid);
    let s = types::type_id(gid, src_type);
    let d = types::type_id(gid, dst_type);
    let declared = |t: i32, tn: &str, p: &str, what: &str| {
        one::<String>("SELECT data_type FROM og_catalog.property WHERE type_id = $1 AND name = $2", &[t.into(), p.into()])
            .ok()
            .flatten()
            .unwrap_or_else(|| error!("'{tn}' has no declared property '{p}' to {what}"))
    };
    for (src_prop, dst_prop) in joins.iter().flat_map(|j| &j.on) {
        let (st, dt) = (declared(s, src_type, src_prop, "join on"), declared(d, dst_type, dst_prop, "join on"));
        // The compiler joins the two ends with a bare `lhs = rhs`, no cast
        // (`join_virtual_rel`). Where PostgreSQL has no `=` between the two types —
        // text against int4, '00031' against 31 — every query that crosses the
        // relationship fails with "operator does not exist", and the cause is far
        // from the query that shows it. So it is refused here. Asking PostgreSQL
        // rather than keeping a table of "families" keeps every pair it can compare
        // (int4 = int8, int4 = numeric, date = timestamptz) accepted, as before.
        if let Err(why) = comparable(&st, &dt) {
            error!(
                "{src_type}.{src_prop} ({st}) and {dst_type}.{dst_prop} ({dt}) cannot be compared ({why}), so a \
                 relationship joining them on equal values cannot run. Give one side a converted column with \
                 a view node — CREATE VIRTUAL NODE … KEY … AS SELECT <converted> AS <column>, … FROM … — \
                 and join on that"
            );
        }
    }
    for (t, tn, term) in joins
        .iter()
        .flat_map(|j| j.from.iter().map(|c| (s, src_type, c)).chain(j.to.iter().map(|c| (d, dst_type, c))))
    {
        if let Err(why) = term.check(&declared(t, tn, &term.prop, "put a condition on")) {
            error!("the condition on {tn}.{} cannot be read: {why}", term.prop);
        }
    }
    let rid = match types::try_type_id(gid, rel_name) {
        Some(r) => r,
        None => types::create_type_inner(graph, rel_name, "relation", &[], false),
    };
    // `joins` is null where the two columns say it all, and a database from
    // before it was there has no such column to name.
    let plain = joins.len() == 1 && joins[0].plain();
    Spi::run_with_args("DELETE FROM og_catalog.virtual_rel WHERE type_id = $1", &[rid.into()])
        .expect("virtual relationship registration failed");
    // With `joins` the two columns are what people read, and no property's name:
    // an engine from before it then finds no rows, not those of a part of a join.
    let shown = (shown_end(joins, false), shown_end(joins, true));
    Spi::run_with_args(
        &format!(
            "INSERT INTO og_catalog.virtual_rel (type_id, src_type, src_prop, dst_type, dst_prop{}) VALUES ($1, $2, $3, $4, $5{})",
            if plain { "" } else { ", joins" },
            if plain { "" } else { ", $6" }
        ),
        &[
            rid.into(),
            s.into(),
            shown.0.as_str().into(),
            d.into(),
            shown.1.as_str().into(),
            JsonB(json!(joins)).into(),
        ][..if plain { 5 } else { 6 }],
    )
    .expect("virtual relationship registration failed");
    let shown = (format!("{src_type}.{}", shown.0), format!("{dst_type}.{}", shown.1));
    // Catalog rows only; no union view reads `virtual_rel` (D37).
    crate::catalog::labeling::record_schema_version(
        gid,
        &format!("virtual relationship {} -[{rel_name}]-> {}", shown.0, shown.1),
    );
    probe_virtual_rel(graph, rel_name, src_type, dst_type, &shown);
    rid
}

/// `Ok` when PostgreSQL can resolve `a = b` for values of these two types.
///
/// The question is put to the parser itself, on typed NULLs, so the answer is
/// whatever operator resolution would give the compiled join — implicit casts
/// included. Nothing is read. A type name the catalog cannot resolve (an
/// extension type that has since gone) is not judged here.
fn comparable(a: &str, b: &str) -> Result<(), String> {
    // `regtype` output is a properly quoted type name, so it can be spliced.
    let resolve = |t: &str| {
        one::<String>("SELECT to_regtype($1)::text", &[t.into()]).ok().flatten()
    };
    let (Some(ra), Some(rb)) = (resolve(a), resolve(b)) else { return Ok(()) };
    if ra == rb {
        return Ok(());
    }
    // A parse error aborts what it runs in, hence the subtransaction.
    in_subtransaction(|| Spi::run(&format!("SELECT NULL::{ra} = NULL::{rb}")).map_err(|e| e.to_string()))
        .and_then(|r| r)
}

/// Say whether a new virtual relationship joins any rows at all.
///
/// A relationship that joins nothing is legal — a native end may simply be
/// empty yet — but it is also what a wrong key pair looks like, and the user
/// would otherwise find out from a query that silently returns no rows. So
/// it is a NOTICE, not a refusal.
///
/// The check runs the same SQL a Cypher hop over the relationship compiles to,
/// cut to its first row. It reaches the sources, which is exactly why a failure
/// here must not cost the definition: a source that is down for a minute is
/// no reason to refuse a relationship that is correct. So the probe runs in a
/// subtransaction of its own and a failure becomes a WARNING. What it cannot
/// bound is how long an unreachable host takes to refuse a connection; that is
/// the server's `connect_timeout`, when it has one.
fn probe_virtual_rel(graph: &str, rel: &str, src: &str, dst: &str, (from, to): &(String, String)) {
    let what = format!("{from} -[{rel}]-> {to}");
    // The lexer reads a back-quoted name up to the next back quote, with no
    // escape for one inside it. Such a name cannot be written as Cypher, so it
    // cannot be probed this way either.
    if [rel, src, dst].iter().any(|n| n.contains('`')) {
        notice!("virtual relationship {what}: not checked for rows (a name contains a back quote)");
        return;
    }
    let query = format!("MATCH (a:`{src}`)-[:`{rel}`]->(b:`{dst}`) RETURN 1 AS hit LIMIT 1");
    let found = in_subtransaction(|| {
        // A subtransaction has no transaction id of its own yet, so what is read
        // in it is read as of the start of the caller's statement: the relationship
        // it has just registered was not there, and was looked for among those
        // stored here, over every row of both sources.
        unsafe {
            pg_sys::CommandCounterIncrement();
            pg_sys::PushActiveSnapshot(pg_sys::GetTransactionSnapshot());
        }
        // Compiling inside the subtransaction too: it may build the type views
        // it reads, and a failure there belongs to the probe, not the caller.
        let joins = crate::cypher::compile_cached(graph, &query).and_then(|(sql, _)| {
            // Not `EXISTS (…)`: PostgreSQL drops the LIMIT inside one, and a source
            // sent the join without it returns every row of the relationship.
            one::<bool>(&format!("SELECT count(*) > 0 FROM ({sql}) q"), &[JsonB(json!({})).into()])
                .map(|v| v.unwrap_or(false))
                .map_err(|e| e.to_string())
        });
        unsafe { pg_sys::PopActiveSnapshot() };
        joins
    })
    .and_then(|r| r);
    match found {
        Ok(true) => {}
        Ok(false) => notice!(
            "virtual relationship {what} joins no rows: no {from} equals any {to} \
             right now. If the keys are right and the data is just not there yet, ignore this"
        ),
        Err(why) => warning!(
            "virtual relationship {what} was created, but whether it joins any rows could not be \
             checked: {why}"
        ),
    }
}

/// Run `f` in a subtransaction of its own, and hand back a failure as its
/// message instead of an aborted statement.
///
/// `PgTryBuilder` alone is not enough for this. It stops the unwind, but what
/// the failed statement held — portals, snapshots, locks, and postgres_fdw's
/// remote transaction, which it only cleans up from its (sub)transaction-abort
/// callback — is released only by aborting a (sub)transaction. Catching without
/// one leaves all of that behind for the rest of the transaction. This is the
/// pattern PL/pgSQL's EXCEPTION block and PL/Python's subtransactions use:
/// begin, and on error flush the error state, roll back, and put the caller's
/// memory context and resource owner back, since ending a subtransaction does
/// not.
fn in_subtransaction<R>(f: impl FnOnce() -> R) -> Result<R, String> {
    // Kept as integers so the catch handler, which must be unwind-safe, can
    // carry them without an argument about raw pointers.
    let (cxt, owner) =
        unsafe { (pg_sys::CurrentMemoryContext as usize, pg_sys::CurrentResourceOwner as usize) };
    let restore = move || unsafe {
        pg_sys::CurrentMemoryContext = cxt as pg_sys::MemoryContext;
        pg_sys::CurrentResourceOwner = owner as pg_sys::ResourceOwner;
    };
    unsafe { pg_sys::BeginInternalSubTransaction(std::ptr::null()) };
    PgTryBuilder::new(AssertUnwindSafe(|| {
        let out = f();
        unsafe { pg_sys::ReleaseCurrentSubTransaction() };
        restore();
        Ok(out)
    }))
    .catch_others(move |e| {
        unsafe {
            pg_sys::FlushErrorState();
            pg_sys::RollbackAndReleaseCurrentSubTransaction();
        }
        restore();
        Err(match e {
            CaughtError::PostgresError(r)
            | CaughtError::ErrorReport(r)
            | CaughtError::RustPanic { ereport: r, .. } => r.message().to_string(),
        })
    })
    .execute()
}

/// A virtual relationship's definition.
#[derive(Clone)]
pub struct VirtualRel {
    pub rel_type: i32,
    pub name: String,
    pub src_type: i32,
    pub dst_type: i32,
    /// Any of them; one at least.
    pub joins: Vec<Join>,
}

/// When a virtual relationship runs from one row to another: each pair of
/// properties is equal, and the row at each end meets its conditions.
#[derive(Clone, Default, Serialize, Deserialize)]
pub struct Join {
    pub on: Vec<(String, String)>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub from: Vec<Term>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub to: Vec<Term>,
}

impl Join {
    fn plain(&self) -> bool {
        self.on.len() == 1 && self.from.is_empty() && self.to.is_empty()
    }
}

/// `prop op values`, a condition on the rows of one end. The values are as
/// written, and read at the property's type.
#[derive(Clone, Serialize, Deserialize)]
pub struct Term {
    pub prop: String,
    pub op: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub values: Vec<String>,
}

impl Term {
    /// Over `column`, SQL of type `ty`.
    pub fn sql(&self, column: &str, ty: &str) -> String {
        let vs: Vec<String> = self.values.iter().map(|v| format!("{}::{ty}", lit(v))).collect();
        match self.op.as_str() {
            "IN" | "NOT IN" => format!("{column} {} ({})", self.op, vs.join(", ")),
            op => format!("{column} {op}{}", vs.first().map(|v| format!(" {v}")).unwrap_or_default()),
        }
    }

    /// That this is not true of a row — nor is it where it is null. Written with
    /// what every source reads.
    pub fn fails_sql(&self, column: &str, ty: &str) -> String {
        match self.op.as_str() {
            "IS NULL" => format!("{column} IS NOT NULL"),
            "IS NOT NULL" => format!("{column} IS NULL"),
            _ => format!("({column} IS NULL OR NOT ({}))", self.sql(column, ty)),
        }
    }

    /// Whether it is a condition at all, and its values are of `ty`.
    fn check(&self, ty: &str) -> Result<(), String> {
        let wants = match self.op.as_str() {
            "=" | "<>" | "<" | "<=" | ">" | ">=" => 1..=1,
            "IN" | "NOT IN" => 1..=usize::MAX,
            "IS NULL" | "IS NOT NULL" => 0..=0,
            op => return Err(format!("'{op}' is not one of =, <>, <, <=, >, >=, IN, NOT IN, IS NULL, IS NOT NULL")),
        };
        if !wants.contains(&self.values.len()) {
            return Err(format!("{} takes {} values, not {}", self.op, if *wants.end() == 0 { "no" } else { "other" }, self.values.len()));
        }
        let ty = one::<String>("SELECT to_regtype($1)::text", &[ty.into()]).ok().flatten().ok_or(format!("no type {ty}"))?;
        in_subtransaction(|| Spi::run(&format!("SELECT {}", self.sql(&format!("NULL::{ty}"), &ty))).map_err(|e| e.to_string()))
            .and_then(|r| r)
    }
}

/// One end of a virtual relationship as it is told to people, after its type's
/// name: `equip_id`, `(equip_id, slot) WHERE kind = 'P'`, `up_a OR up_b`. It is
/// what `src_prop` and `dst_prop` of `og_catalog.virtual_rel` hold.
pub fn shown_end(joins: &[Join], far: bool) -> String {
    let one = |j: &Join| {
        let props: Vec<&str> = j.on.iter().map(|(a, b)| if far { b.as_str() } else { a.as_str() }).collect();
        let terms: Vec<String> = if far { &j.to } else { &j.from }
            .iter()
            .map(|t| {
                let vs: Vec<String> = t.values.iter().map(|v| lit(v).trim_start().to_string()).collect();
                match t.op.as_str() {
                    "IN" | "NOT IN" => format!("{} {} ({})", t.prop, t.op, vs.join(", ")),
                    _ => format!("{} {}{}", t.prop, t.op, vs.first().map(|v| format!(" {v}")).unwrap_or_default()),
                }
            })
            .collect();
        let props = if props.len() == 1 { props[0].to_string() } else { format!("({})", props.join(", ")) };
        format!("{props}{}{}", if terms.is_empty() { "" } else { " WHERE " }, terms.join(" AND "))
    };
    joins.iter().map(one).collect::<Vec<_>>().join(" OR ")
}

/// What of a graph is virtual.
#[derive(Default)]
pub struct Virtuals {
    pub rels: Vec<VirtualRel>,
    /// The node types that are, and for each the property that shows its key
    /// column when a node's id is made of that key itself (an integer) — `id(n)`
    /// then says which row it is.
    pub nodes: std::collections::HashMap<i32, Option<String>>,
    /// Those of them whose table is at a source that takes a list of keys found
    /// while the query runs. Anywhere else such a list would be compared here,
    /// row by row.
    pub asked_by_key: std::collections::HashSet<i32>,
    /// For each, the property that shows its key column: null where the key is,
    /// and what an id is made of.
    pub keys: std::collections::HashMap<i32, ShownKey>,
    /// Those whose key column is never null.
    pub always_keyed: std::collections::HashSet<i32>,
    /// Those whose source groups text as it is done here, byte for byte. Grouped
    /// by MySQL's or SQL Server's usual collations 'a' and 'A' are one value;
    /// `og_connectors` asks for the bytes, mysql_fdw does not.
    pub texts_apart: std::collections::HashSet<i32>,
}

/// See [`Virtuals::keys`].
pub struct ShownKey {
    pub prop: String,
    /// The key column is an integer: the id is made of it itself.
    pub integer: bool,
    /// Its values tell nodes apart at the source as their ids do here.
    pub apart: bool,
}

/// The id of the node of virtual type `tid` whose key is `key` (SQL).
pub fn id_sql(tid: i32, integer: bool, key: &str) -> String {
    if integer {
        format!("og_make_id(0, {tid}, ({key})::int8)")
    } else {
        format!("og_make_id(0, {tid}, hashtextextended(({key})::text, 0) & {LOCAL_MASK})")
    }
}

pub fn virtuals(gid: i32) -> Virtuals {
    let rows = |sql: &str, f: &mut dyn FnMut(&pgrx::spi::SpiHeapTupleData) -> Option<()>| {
        Spi::connect(|client| {
            // An empty list would be an empty answer that looks like one.
            let rows = client.select(sql, None, &[gid.into()]).unwrap_or_else(|e| error!("could not list what is virtual in this graph: {e}"));
            for r in rows {
                f(&r);
            }
        })
    };
    let mut out = Virtuals::default();
    rows(
        "SELECT v.type_id, t.name, v.src_type, v.src_prop, v.dst_type, v.dst_prop, nullif(to_jsonb(v) -> 'joins', 'null')
           FROM og_catalog.virtual_rel v JOIN og_catalog.type t USING (type_id)
          WHERE t.graph_id = $1 ORDER BY v.type_id",
        &mut |r| {
            let name = r.get::<String>(2).ok()??;
            let joins = match r.get::<JsonB>(7).ok()? {
                Some(j) => serde_json::from_value(j.0).unwrap_or_else(|e| error!("the joins of virtual relationship '{name}': {e}")),
                None => vec![Join { on: vec![(r.get::<String>(4).ok()??, r.get::<String>(6).ok()??)], ..Default::default() }],
            };
            out.rels.push(VirtualRel {
                rel_type: r.get::<i32>(1).ok()??,
                name,
                src_type: r.get::<i32>(3).ok()??,
                dst_type: r.get::<i32>(5).ok()??,
                joins,
            });
            Some(())
        },
    );
    rows(
        "SELECT m.type_id, (SELECT p.name FROM jsonb_each_text(m.property_map) p(name, col)
                             WHERE p.col = m.id_column AND a.atttypid IN ('int2'::regtype, 'int4'::regtype, 'int8'::regtype)
                             ORDER BY p.name <> p.col, p.name LIMIT 1),
                EXISTS (SELECT 1 FROM pg_foreign_table ft JOIN pg_foreign_server s ON s.oid = ft.ftserver
                          JOIN pg_foreign_data_wrapper w ON w.oid = s.srvfdw JOIN pg_proc h ON h.oid = w.fdwhandler
                         WHERE ft.ftrelid = to_regclass(m.source_table)
                           AND h.proname IN ('postgres_fdw_handler', 'databricks_fdw_handler'))
           FROM og_catalog.mapping m JOIN og_catalog.type t USING (type_id)
           JOIN pg_class c ON c.oid = to_regclass(t.storage_table)
           LEFT JOIN pg_attribute a ON a.attrelid = to_regclass(m.source_table) AND a.attname = m.id_column
          WHERE t.graph_id = $1 AND c.relkind = 'v'",
        &mut |r| {
            let t = r.get::<i32>(1).ok()??;
            out.nodes.insert(t, r.get::<String>(2).ok().flatten());
            if r.get::<bool>(3).ok().flatten() == Some(true) {
                out.asked_by_key.insert(t);
            }
            Some(())
        },
    );
    // A property that is null where the key is and nowhere else, and that can be
    // read wherever the key can: its type, declared by hand perhaps, is the key's.
    rows(
        "SELECT DISTINCT ON (m.type_id) m.type_id, d.name,
                a.atttypid IN ('int2'::regtype, 'int4'::regtype, 'int8'::regtype),
                a.atttypid IN ('text'::regtype, 'varchar'::regtype), a.attnotnull
           FROM og_catalog.mapping m JOIN og_catalog.type t USING (type_id)
           JOIN pg_class c ON c.oid = to_regclass(t.storage_table)
           JOIN pg_attribute a ON a.attrelid = to_regclass(m.source_table) AND a.attname = m.id_column
           JOIN jsonb_each_text(m.property_map) p(name, col) ON p.col = m.id_column
           JOIN og_catalog.property d ON d.type_id = m.type_id AND d.name = p.name
          WHERE t.graph_id = $1 AND c.relkind = 'v'
            AND (to_regtype(d.data_type) = a.atttypid OR d.data_type = 'text'
                 OR (a.atttypid IN ('int2'::regtype, 'int4'::regtype) AND d.data_type IN ('int4', 'int8')))
          ORDER BY m.type_id, p.name <> p.col, p.name",
        &mut |r| {
            let t = r.get::<i32>(1).ok()??;
            let (integer, text) = (r.get::<bool>(3).ok()??, r.get::<bool>(4).ok()??);
            // Ids are made of the bytes of a text key. A source that takes 'a' and
            // 'A' for one value would count them once.
            let apart = integer || (text && out.asked_by_key.contains(&t));
            out.keys.insert(t, ShownKey { prop: r.get::<String>(2).ok()??, integer, apart });
            if r.get::<bool>(5).ok().flatten() == Some(true) {
                out.always_keyed.insert(t);
            }
            Some(())
        },
    );
    // What a type reads, through views, is all at such a source, or here.
    rows(
        "WITH RECURSIVE reads(type_id, rel) AS (
             SELECT m.type_id, to_regclass(m.source_table)::oid
               FROM og_catalog.mapping m JOIN og_catalog.type t USING (type_id)
               JOIN pg_class c ON c.oid = to_regclass(t.storage_table)
              WHERE t.graph_id = $1 AND c.relkind = 'v'
             UNION
             SELECT r.type_id, d.refobjid FROM reads r JOIN pg_rewrite w ON w.ev_class = r.rel
               JOIN pg_depend d ON d.classid = 'pg_rewrite'::regclass AND d.objid = w.oid
                               AND d.refclassid = 'pg_class'::regclass)
         SELECT r.type_id FROM reads r
           LEFT JOIN pg_foreign_table ft ON ft.ftrelid = r.rel
           LEFT JOIN pg_foreign_server s ON s.oid = ft.ftserver
           LEFT JOIN pg_foreign_data_wrapper w ON w.oid = s.srvfdw
           LEFT JOIN pg_proc h ON h.oid = w.fdwhandler
          GROUP BY r.type_id
         HAVING bool_and(ft.ftrelid IS NULL OR h.proname IN ('postgres_fdw_handler', 'databricks_fdw_handler')
                         OR h.proname ~ '^og_[a-z]+_fdw_handler$')",
        &mut |r| {
            out.texts_apart.insert(r.get::<i32>(1).ok()??);
            Some(())
        },
    );
    out
}

/// The property that shows the key column of `tid`'s rows, if one does.
pub fn key_property(tid: i32) -> Option<String> {
    one::<String>(
        "SELECT p.name FROM og_catalog.mapping m, jsonb_each_text(m.property_map) p(name, col)
          WHERE m.type_id = $1 AND p.col = m.id_column ORDER BY p.name <> p.col, p.name LIMIT 1",
        &[tid.into()],
    )
    .ok()
    .flatten()
}

/// What a datasource-backed graph looks like, for an agent deciding what to ask.
#[pg_extern]
fn og_fabric_catalog(graph: &str) -> JsonB {
    let gid = types::graph_id(graph);
    let v = one::<JsonB>(
        "SELECT jsonb_build_object(
            'datasources', $2::jsonb,
            'virtual_types', (SELECT coalesce(jsonb_agg(jsonb_build_object('type', t.name,
                                    'source', m.source_table, 'key', m.id_column)), '[]')
                                FROM og_catalog.mapping m JOIN og_catalog.type t USING (type_id)
                                JOIN pg_class c ON c.oid = to_regclass(t.storage_table)
                               WHERE t.graph_id = $1 AND c.relkind = 'v'),
            'materialized_types', (SELECT coalesce(jsonb_agg(jsonb_build_object('type', t.name,
                                    'copied_from', m.source_table)), '[]')
                                FROM og_catalog.mapping m JOIN og_catalog.type t USING (type_id)
                                JOIN pg_class c ON c.oid = to_regclass(t.storage_table)
                               WHERE t.graph_id = $1 AND c.relkind <> 'v'),
            'virtual_rels', (SELECT coalesce(jsonb_agg(jsonb_build_object('rel', r.name,
                                    'from', s.name || '.' || v.src_prop, 'to', d.name || '.' || v.dst_prop)), '[]')
                               FROM og_catalog.virtual_rel v
                               JOIN og_catalog.type r ON r.type_id = v.type_id
                               JOIN og_catalog.type s ON s.type_id = v.src_type
                               JOIN og_catalog.type d ON d.type_id = v.dst_type
                              WHERE r.graph_id = $1))",
        &[gid.into(), JsonB(source::list()).into()],
    )
    .ok()
    .flatten();
    v.unwrap_or(JsonB(json!({})))
}

/// Write on a mapped type's view, and on the query's view of a node defined by one, which node type
/// it is: `og_data.n_12` says nothing to someone who is told that it still reads a table. Nothing
/// reads the comment back; `og_fabric` shows it when it refuses to drop a datasource.
pub fn label_views(tid: i32) {
    let views: Vec<(String, String)> = Spi::connect(|c| {
        c.select(
            "SELECT x.view, x.what || g.name || '.' || t.name FROM og_catalog.type t
               JOIN og_catalog.graph g USING (graph_id) JOIN og_catalog.mapping m USING (type_id)
              CROSS JOIN LATERAL (VALUES (t.storage_table, 'node type '),
                    (m.source_table, 'query of node type ')) x(view, what)
               JOIN pg_class c ON c.oid = to_regclass(x.view) AND c.relkind = 'v'
               JOIN pg_namespace n ON n.oid = c.relnamespace
              WHERE t.type_id = $1 AND (x.view = t.storage_table OR n.nspname = 'og_views')",
            None,
            &[tid.into()],
        )
        .map(|rows| {
            rows.filter_map(|r| Some((r.get::<String>(1).ok()??, r.get::<String>(2).ok()??))).collect()
        })
        .unwrap_or_default()
    });
    for (view, what) in views {
        Spi::run(&format!("COMMENT ON VIEW {view} IS {}", lit(&what)))
            .unwrap_or_else(|e| error!("could not label {view}: {e}"));
    }
}

/// Where a virtual type's rows live, if `tid` is one: its storage is a view
/// laid over a mapped relation rather than a table of its own.
pub fn virtual_source(tid: i32) -> Option<String> {
    one::<String>(
        "SELECT m.source_table FROM og_catalog.mapping m
           JOIN og_catalog.type t USING (type_id)
           JOIN pg_class c ON c.oid = to_regclass(t.storage_table)
          WHERE m.type_id = $1 AND c.relkind = 'v'",
        &[tid.into()],
    )
    .ok()
    .flatten()
}

/// What a Cypher query sends to each source, and what is left to do here.
///
/// One row per step of the plan that matters to federation: a `remote` step is
/// the SQL a source receives (a scan, or a whole join when both tables live on
/// one server); a `local` step is a join PostgreSQL performs on what came back.
/// With `analyze`, the query is run and `rows` is how many rows each step
/// produced — for a remote step, how many crossed the wire.
#[pg_extern]
fn og_fabric_explain(
    graph: &str,
    query: &str,
    analyze: default!(bool, false),
    params: default!(JsonB, "'{}'"),
) -> TableIterator<
    'static,
    (
        name!(step, i32),
        name!(place, String),
        name!(operation, String),
        name!(detail, String),
        name!(rows, Option<i64>),
    ),
> {
    let (sql, _) = crate::cypher::compile_cached(graph, query).unwrap_or_else(|e| error!("{e}"));
    let opts = if analyze { "ANALYZE, VERBOSE, FORMAT JSON" } else { "VERBOSE, FORMAT JSON" };
    // EXPLAIN's JSON format is `json`, not `jsonb`.
    let plan = crate::spiu::one_mut::<pgrx::Json>(&format!("EXPLAIN ({opts}) {sql}"), &[params.into()])
        .unwrap_or_else(|e| error!("{e}"))
        .map(|j| j.0)
        .unwrap_or(Value::Null);

    let mut out: Vec<(i32, String, String, String, Option<i64>)> = Vec::new();
    fn walk(n: &Value, out: &mut Vec<(i32, String, String, String, Option<i64>)>) {
        // Children first: the sources are read before anything joins them.
        if let Some(Value::Array(kids)) = n.get("Plans") {
            for k in kids {
                walk(k, out);
            }
        }
        let node_type = n.get("Node Type").and_then(Value::as_str).unwrap_or("");
        // Rows a node handed up, plus the ones it read and then discarded: for
        // a remote step that sum is what the source actually sent.
        let loops = n.get("Actual Loops").and_then(Value::as_f64).unwrap_or(1.0);
        let dropped = n.get("Rows Removed by Filter").and_then(Value::as_f64).unwrap_or(0.0);
        let rows = n
            .get("Actual Rows")
            .and_then(Value::as_f64)
            .map(|r| ((r + dropped) * loops) as i64);
        let text = |k: &str| n.get(k).and_then(Value::as_str).map(str::to_string);
        if node_type == "Foreign Scan" {
            let remote = text("Remote SQL").or_else(|| text("Remote query")).unwrap_or_default();
            // A single table names itself; a pushed-down join lists its members.
            let (rel, op) = match (text("Schema"), text("Relation Name"), text("Relations")) {
                (Some(s), Some(r), _) => (Some(format!("{s}.{r}")), "scan"),
                (_, _, Some(rels)) => {
                    let first = rels
                        .split(|c: char| c == '(' || c == ')' || c.is_whitespace())
                        .find(|t| t.contains('.'))
                        .map(str::to_string);
                    (first, if rels.starts_with("Aggregate") { "aggregate" } else { "join" })
                }
                _ => (None, "scan"),
            };
            let ds = rel.as_deref().and_then(source::place_of).unwrap_or_else(|| "?".into());
            // A condition the source could not be given is applied here, to
            // rows that have already crossed the wire.
            let detail = match text("Filter") {
                Some(f) => format!("{remote}\n   └ filtered here, after fetching: {f}"),
                None => remote,
            };
            out.push((0, format!("remote:{ds}"), op.to_string(), detail, rows));
        } else if node_type.ends_with("Join") || node_type == "Nested Loop" {
            let cond = text("Hash Cond")
                .or_else(|| text("Merge Cond"))
                .or_else(|| text("Join Filter"))
                .unwrap_or_default();
            // A join on `.nbr` is a hop over stored adjacency: the graph's own
            // edges, joined to whatever the sources returned. One with no
            // condition is the lateral lookup underneath it, which says nothing.
            if cond.contains(".nbr") {
                out.push((0, "local".into(), "stored edge".into(), cond, rows));
            } else if !cond.is_empty() {
                out.push((0, "local".into(), node_type.to_string(), cond, rows));
            }
        }
    }
    if let Some(root) = plan.get(0).and_then(|p| p.get("Plan")) {
        walk(root, &mut out);
    }
    for (i, row) in out.iter_mut().enumerate() {
        row.0 = i as i32 + 1;
    }
    TableIterator::new(out)
}
