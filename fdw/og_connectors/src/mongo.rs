//! MongoDB with its own Rust driver (no C driver next to PostgreSQL).
//!
//! ```sql
//! CREATE SERVER mongo FOREIGN DATA WRAPPER og_mongodb_fdw OPTIONS (host 'mongo.example', port '27017');
//! CREATE USER MAPPING FOR PUBLIC SERVER mongo OPTIONS (user 'reader', password '…');
//! IMPORT FOREIGN SCHEMA shop FROM SERVER mongo INTO shop;      -- a database
//! ```
//!
//! `host` may also be a whole connection string (`mongodb+srv://cluster0.example.net`, Atlas);
//! `auth_source` (default `admin`), `tls 'true'`, `sample` (documents read per collection by an
//! import, default 200).
//!
//! A collection has no schema: an import reads a sample of its documents and makes a column of
//! every top-level field (`_id` first) with the type seen; nested documents and arrays are
//! `jsonb`. A field seen with values of different kinds is text and compared only here.
//! Sent to the source: comparisons with constants, `IN`, `IS [NOT] NULL`, `LIKE` (as an
//! anchored regular expression), the projection, `ORDER BY` + `LIMIT` on number/date columns,
//! and `count(*)` without GROUP BY.

use crate::core::*;
use mongodb::bson::{self, doc, Bson, Document};
use mongodb::sync::{Client, Cursor};
use pgrx::pg_sys;
use serde_json::Value;
use std::collections::HashMap;
use std::str::FromStr;
use std::sync::Mutex;
use std::time::Duration;
use supabase_wrappers::interface::{Aggregate, Value as QValue};
use supabase_wrappers::prelude::*;

/// Clients by connection string: each holds a connection pool, kept for the backend's life.
static CLIENTS: Mutex<Vec<(String, Client)>> = Mutex::new(Vec::new());

fn enc(s: &str) -> String {
    s.bytes()
        .map(|b| match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'.' | b'_' | b'~' => (b as char).to_string(),
            _ => format!("%{b:02X}"),
        })
        .collect()
}

fn connection_string(o: &HashMap<String, String>) -> R<String> {
    let host = need(o, "host")?;
    let user = o.get("user").filter(|u| !u.is_empty());
    let cred = match user {
        Some(u) => format!("{}:{}@", enc(u), enc(o.get("password").map(String::as_str).unwrap_or(""))),
        None => String::new(),
    };
    let mut params = Vec::new();
    if user.is_some() {
        params.push(format!("authSource={}", enc(o.get("auth_source").map(String::as_str).unwrap_or("admin"))));
    }
    if let Some(t) = o.get("tls") {
        params.push(format!("tls={}", if t == "true" || t == "on" { "true" } else { "false" }));
    }
    if let Some(rest) = host.strip_prefix("mongodb+srv://").or_else(|| host.strip_prefix("mongodb://")) {
        let scheme = if host.starts_with("mongodb+srv://") { "mongodb+srv" } else { "mongodb" };
        let (hosts, query) = rest.split_once('?').unwrap_or((rest, ""));
        let hosts = hosts.trim_end_matches('/');
        let mut q: Vec<String> = query.split('&').filter(|p| !p.is_empty()).map(String::from).collect();
        q.extend(params);
        let has_cred = hosts.contains('@');
        return Ok(format!(
            "{scheme}://{}{hosts}/{}",
            if has_cred { "" } else { cred.as_str() },
            if q.is_empty() { String::new() } else { format!("?{}", q.join("&")) }
        ));
    }
    let port = o.get("port").filter(|p| !p.is_empty()).map(String::as_str).unwrap_or("27017");
    Ok(format!("mongodb://{cred}{host}:{port}/{}", if params.is_empty() { String::new() } else { format!("?{}", params.join("&")) }))
}

fn client(uri: &str) -> R<Client> {
    let mut cache = CLIENTS.lock().unwrap();
    if let Some((_, c)) = cache.iter().find(|(u, _)| u == uri) {
        return Ok(c.clone());
    }
    let mut opts = mongodb::options::ClientOptions::parse(uri).run().map_err(|e| opt_err(format!("connection string: {e}")))?;
    opts.app_name = Some("ontological-studio".into());
    opts.connect_timeout = Some(Duration::from_secs(15));
    opts.server_selection_timeout = Some(Duration::from_secs(20));
    let c = Client::with_options(opts).map_err(|e| OgError::Http(e.to_string()))?;
    cache.push((uri.to_string(), c.clone()));
    Ok(c)
}

fn remote_err(e: mongodb::error::Error) -> OgError {
    OgError::Remote(e.to_string())
}

// ------------------------------------------------------------------------------------------- filter
/// A cell as a BSON value for a filter; dates also give their rounding (BSON dates are
/// milliseconds): `(floor, ceil, exact)`.
fn bson_of(c: &Cell) -> Option<(Bson, Bson, bool)> {
    let same = |b: Bson| Some((b.clone(), b, true));
    match c {
        Cell::Bool(v) => same(Bson::Boolean(*v)),
        Cell::I8(v) => same(Bson::Int32(*v as i32)),
        Cell::I16(v) => same(Bson::Int32(*v as i32)),
        Cell::I32(v) => same(Bson::Int32(*v)),
        Cell::I64(v) => same(Bson::Int64(*v)),
        Cell::F32(v) => same(Bson::Double(*v as f64)),
        Cell::F64(v) => same(Bson::Double(*v)),
        Cell::Numeric(v) => same(Bson::Decimal128(bson::Decimal128::from_str(&v.to_string()).ok()?)),
        Cell::String(v) => same(Bson::String(v.clone())),
        Cell::Timestamptz(_) | Cell::Timestamp(_) | Cell::Date(_) => {
            let us = unix_us(c)?;
            let floor = us.div_euclid(1000);
            let ceil = floor + i64::from(us.rem_euclid(1000) != 0);
            Some((Bson::DateTime(bson::DateTime::from_millis(floor)), Bson::DateTime(bson::DateTime::from_millis(ceil)), floor == ceil))
        }
        _ => None,
    }
}

/// LIKE pattern → anchored regular expression (PostgreSQL's default escape `\`).
fn like_regex(p: &str) -> String {
    let mut out = String::from("^");
    let mut chars = p.chars();
    while let Some(c) = chars.next() {
        match c {
            '%' => out.push_str(".*"),
            '_' => out.push('.'),
            '\\' => {
                if let Some(n) = chars.next() {
                    out.push_str(&regex_escape(n));
                }
            }
            c => out.push_str(&regex_escape(c)),
        }
    }
    out.push('$');
    out
}

fn regex_escape(c: char) -> String {
    if "\\^$.|?*+()[]{}/".contains(c) { format!("\\{c}") } else { c.to_string() }
}

/// One condition as a filter (field, operator document), and whether MongoDB answers it exactly.
fn condition(q: &Qual, names: &Names) -> Option<(String, Bson, bool)> {
    if !names.pushable(&q.field) {
        return None;
    }
    let field = names.of(&q.field);
    let value = match &q.param {
        Some(p) => p.eval_value.lock().ok()?.clone()?,
        None => q.value.clone(),
    };
    let id = field == "_id";
    // `_id` reads as text here: match the ObjectId of that text, and the text itself
    let id_values = |s: &str| -> Vec<Bson> {
        let mut v = vec![Bson::String(s.to_string())];
        if let Ok(o) = bson::oid::ObjectId::parse_str(s) {
            v.push(Bson::ObjectId(o));
        }
        v
    };
    match value {
        QValue::Cell(c) => match (q.operator.as_str(), &c) {
            ("is", Cell::String(s)) if s == "null" => Some((field, Bson::Null, true)),
            ("is not", Cell::String(s)) if s == "null" => Some((field, Bson::Document(doc! {"$ne": Bson::Null}), true)),
            ("~~", Cell::String(p)) => Some((field, Bson::Document(doc! {"$regex": like_regex(p), "$options": "s"}), true)),
            ("=", Cell::String(s)) if id => Some((field, Bson::Document(doc! {"$in": id_values(s)}), true)),
            (op, Cell::String(_)) if !matches!(op, "=" | "<>" | "!=") => None,
            (op, _) => {
                let (floor, ceil, exact) = bson_of(&c)?;
                let (key, v, exact) = match op {
                    "=" => ("$eq", floor, exact),
                    "<>" | "!=" if exact => ("$ne", floor, false), // also keeps missing fields
                    "<" => ("$lt", ceil, exact),
                    "<=" => ("$lte", floor, exact),
                    ">" => ("$gt", floor, exact),
                    ">=" => ("$gte", ceil, exact),
                    _ => return None,
                };
                // a date compared off its millisecond: still a superset; '=' then matches nothing
                if key == "$eq" && !exact {
                    return None;
                }
                let mut d = Document::new();
                d.insert(key, v);
                Some((field, Bson::Document(d), exact))
            }
        },
        QValue::Array(cells) if q.use_or && q.operator == "=" && !cells.is_empty() => {
            let mut vals = Vec::new();
            for c in &cells {
                match c {
                    Cell::String(s) if id => vals.extend(id_values(s)),
                    _ => {
                        let (v, _, exact) = bson_of(c)?;
                        if !exact {
                            return None;
                        }
                        vals.push(v);
                    }
                }
            }
            Some((field, Bson::Document(doc! {"$in": vals}), true))
        }
        _ => None,
    }
}

fn filter(quals: &[Qual], names: &Names) -> (Document, bool) {
    let mut all: Vec<Document> = Vec::new();
    let mut exact = true;
    for q in quals {
        match condition(q, names) {
            Some((f, v, e)) => {
                exact &= e;
                let mut d = Document::new();
                d.insert(f, v);
                all.push(d);
            }
            None => exact = false,
        }
    }
    let f = match all.len() {
        0 => Document::new(),
        1 => all.pop().unwrap(),
        _ => doc! {"$and": all},
    };
    (f, exact)
}

// ------------------------------------------------------------------------------------------- values
fn path<'a>(d: &'a Document, p: &str) -> Option<&'a Bson> {
    if let Some(v) = d.get(p) {
        return Some(v);
    }
    let (head, rest) = p.split_once('.')?;
    match d.get(head)? {
        Bson::Document(sub) => path(sub, rest),
        _ => None,
    }
}

fn cell(v: Option<&Bson>, oid: pg_sys::Oid) -> R<Option<Cell>> {
    let Some(v) = v else { return Ok(None) };
    match v {
        Bson::Null | Bson::Undefined => Ok(None),
        Bson::ObjectId(o) => text_cell(&o.to_hex(), oid),
        Bson::String(s) | Bson::Symbol(s) => text_cell(s, oid),
        Bson::Int32(i) => json_cell(&Value::from(*i), oid),
        Bson::Int64(i) => json_cell(&Value::from(*i), oid),
        Bson::Double(f) if f.is_finite() => json_cell(&Value::from(*f), oid),
        Bson::Double(f) => text_cell(&f.to_string().replace("inf", "Infinity"), oid),
        Bson::Decimal128(d) => text_cell(&d.to_string(), oid),
        Bson::Boolean(b) => json_cell(&Value::Bool(*b), oid),
        Bson::DateTime(d) => {
            let us = d.timestamp_millis().saturating_mul(1000);
            match oid {
                pg_sys::TIMESTAMPTZOID => cell_timestamptz(us).map(Some),
                pg_sys::TIMESTAMPOID => cell_timestamp(us).map(Some),
                pg_sys::DATEOID => cell_date(us.div_euclid(86_400_000_000)).map(Some),
                _ => text_cell(&rfc3339(us), oid),
            }
        }
        Bson::Binary(b) if oid == pg_sys::BYTEAOID => Ok(Some(bytea_cell(&b.bytes))),
        other => json_cell(&other.clone().into_relaxed_extjson(), oid),
    }
}

// ------------------------------------------------------------------------------------------- import
#[derive(Default, Clone)]
struct Seen {
    int32: bool,
    int64: bool,
    double: bool,
    decimal: bool,
    string: bool,
    oid: bool,
    boolean: bool,
    date: bool,
    nested: bool,
    binary: bool,
    other: bool,
}

impl Seen {
    fn add(&mut self, v: &Bson) {
        match v {
            Bson::Null | Bson::Undefined => {}
            Bson::Int32(_) => self.int32 = true,
            Bson::Int64(_) => self.int64 = true,
            Bson::Double(_) => self.double = true,
            Bson::Decimal128(_) => self.decimal = true,
            Bson::String(_) | Bson::Symbol(_) => self.string = true,
            Bson::ObjectId(_) => self.oid = true,
            Bson::Boolean(_) => self.boolean = true,
            Bson::DateTime(_) => self.date = true,
            Bson::Document(_) | Bson::Array(_) => self.nested = true,
            Bson::Binary(_) => self.binary = true,
            _ => self.other = true,
        }
    }

    /// (PostgreSQL type, values of one kind only)
    fn pg(&self) -> (&'static str, bool) {
        let number = self.int32 || self.int64 || self.double || self.decimal;
        let kinds = [number, self.string, self.oid, self.boolean, self.date, self.nested, self.binary, self.other]
            .iter()
            .filter(|k| **k)
            .count();
        if kinds > 1 {
            return (if self.nested { "jsonb" } else { "text" }, false);
        }
        let ty = if self.decimal {
            "numeric"
        } else if self.double {
            "double precision"
        } else if self.int64 {
            "bigint"
        } else if self.int32 {
            "integer"
        } else if self.boolean {
            "boolean"
        } else if self.date {
            "timestamptz"
        } else if self.nested || self.other {
            "jsonb"
        } else if self.binary {
            "bytea"
        } else {
            "text"
        };
        (ty, true)
    }
}

// ------------------------------------------------------------------------------------------- the FDW
#[supabase_wrappers::wrappers_fdw(
    version = "0.1.0",
    author = "ontological-studio",
    website = "https://www.mongodb.com/docs/drivers/rust/",
    error_type = "OgError"
)]
pub struct OgMongodbFdw {
    client: Client,
    database: Option<String>,
    sample: i64,
    cursor: Option<Cursor<Document>>,
    count: Option<Vec<i64>>,
    cols: Vec<(String, String, pg_sys::Oid)>,
    last: Option<(String, String, Document, Option<Document>, Option<i64>, Option<Document>)>,
}

impl OgMongodbFdw {
    fn split(table: &str, default_db: &Option<String>) -> R<(String, String)> {
        // option `table`: 'db.collection' as an import writes it, or a collection of the server's database
        match default_db {
            Some(db) if !table.starts_with(&format!("{db}.")) => Ok((db.clone(), table.to_string())),
            _ => table
                .split_once('.')
                .map(|(d, c)| (d.to_string(), c.to_string()))
                .ok_or_else(|| opt_err("foreign table option 'table' must be 'database.collection'")),
        }
    }

    fn open(&mut self) -> R<()> {
        let Some((db, coll, filter, projection, limit, sort)) = self.last.clone() else { return Ok(()) };
        let c = self.client.database(&db).collection::<Document>(&coll);
        let mut f = c.find(filter).batch_size(1000);
        if let Some(p) = projection {
            f = f.projection(p);
        }
        if let Some(s) = sort {
            f = f.sort(s);
        }
        if let Some(l) = limit {
            f = f.limit(l);
        }
        self.cursor = Some(f.run().map_err(remote_err)?);
        Ok(())
    }
}

impl ForeignDataWrapper<OgError> for OgMongodbFdw {
    fn new(server: ForeignServer) -> R<Self> {
        let o = connection_options(&server);
        let uri = connection_string(&o)?;
        Ok(Self {
            client: client(&uri)?,
            database: o.get("database").cloned().filter(|d| !d.is_empty()),
            sample: o.get("sample").and_then(|s| s.parse().ok()).unwrap_or(200),
            cursor: None,
            count: None,
            cols: Vec::new(),
            last: None,
        })
    }

    fn get_rel_size(
        quals: &[Qual],
        _columns: &[Column],
        _sorts: &[Sort],
        limit: &Option<Limit>,
        options: &HashMap<String, String>,
    ) -> R<(i64, i32)> {
        let mut rows: f64 = options.get("rows").and_then(|r| r.parse().ok()).unwrap_or(100_000.0);
        for q in quals {
            rows /= if q.operator == "=" { 100.0 } else { 3.0 };
        }
        if let Some(l) = limit {
            rows = rows.min((l.count + l.offset) as f64);
        }
        Ok((rows.max(1.0) as i64, 96))
    }

    fn begin_scan(
        &mut self,
        quals: &[Qual],
        columns: &[Column],
        sorts: &[Sort],
        limit: &Option<Limit>,
        options: &HashMap<String, String>,
    ) -> R<()> {
        let (db, coll) = Self::split(&remote_table(options)?, &self.database)?;
        let names = remote_columns(options);
        self.cols = columns.iter().map(|c| (c.name.clone(), names.of(&c.name), c.type_oid)).collect();
        let (filter, exact) = filter(quals, &names);
        let mut projection = Document::new();
        for (_, remote, _) in &self.cols {
            projection.insert(remote.clone(), 1);
        }
        if !self.cols.iter().any(|(_, r, _)| r == "_id") {
            projection.insert("_id", 0);
        }
        if self.cols.is_empty() {
            projection = doc! {"_id": 1};
        }
        // MongoDB sorts missing/null first ascending, last descending; text by bytes
        let sort_ok = sorts.iter().all(|s| {
            let col = columns.iter().find(|c| c.name == s.field);
            names.pushable(&s.field)
                && s.collate.is_none()
                && col.map(|c| !is_text_type(c.type_oid) && c.type_oid != pg_sys::JSONBOID).unwrap_or(false)
                && s.nulls_first != s.reversed
        });
        let sort = (!sorts.is_empty() && sort_ok).then(|| {
            let mut d = Document::new();
            for s in sorts {
                d.insert(names.of(&s.field), if s.reversed { -1 } else { 1 });
            }
            d
        });
        let limit = limit.as_ref().filter(|_| exact && (sorts.is_empty() || sort.is_some())).map(|l| l.count.saturating_add(l.offset));
        self.count = None;
        self.last = Some((db, coll, filter, Some(projection), limit, sort));
        self.open()
    }

    fn iter_scan(&mut self, row: &mut Row) -> R<Option<()>> {
        if let Some(counts) = self.count.take() {
            for ((alias, _, _), n) in self.cols.iter().zip(counts) {
                row.push(alias, Some(Cell::I64(n)));
            }
            return Ok(Some(()));
        }
        let Some(cursor) = self.cursor.as_mut() else { return Ok(None) };
        pgrx::check_for_interrupts!();
        let Some(d) = cursor.next() else {
            self.cursor = None;
            return Ok(None);
        };
        let d = d.map_err(remote_err)?;
        for (local, remote, oid) in &self.cols {
            row.push(local, cell(path(&d, remote), *oid)?);
        }
        Ok(Some(()))
    }

    fn re_scan(&mut self) -> R<()> {
        self.open()
    }

    fn end_scan(&mut self) -> R<()> {
        self.cursor = None;
        Ok(())
    }

    fn supported_aggregates() -> Vec<AggregateKind> {
        vec![AggregateKind::Count, AggregateKind::CountColumn]
    }

    fn qual_pushable(q: &Qual) -> bool {
        matches!(condition(q, &Names::default()), Some((_, _, true)))
    }

    fn aggregate_pushable(a: &Aggregate) -> bool {
        !a.distinct
    }

    fn begin_aggregate_scan(
        &mut self,
        aggregates: &[Aggregate],
        group_by: &[Column],
        quals: &[Qual],
        options: &HashMap<String, String>,
    ) -> R<()> {
        if !group_by.is_empty() {
            return Err(OgError::Value("GROUP BY does not go to MongoDB".into()));
        }
        let (db, coll) = Self::split(&remote_table(options)?, &self.database)?;
        let names = remote_columns(options);
        let (base, _) = filter(quals, &names);
        let c = self.client.database(&db).collection::<Document>(&coll);
        let mut counts = Vec::new();
        self.cols.clear();
        for a in aggregates {
            let mut f = base.clone();
            if let (AggregateKind::CountColumn, Some(col)) = (&a.kind, &a.column) {
                let cond = doc! {names.of(&col.name): {"$ne": Bson::Null}};
                f = if f.is_empty() { cond } else { doc! {"$and": [f, cond]} };
            }
            counts.push(c.count_documents(f).run().map_err(remote_err)? as i64);
            self.cols.push((a.alias.clone(), String::new(), pg_sys::INT8OID));
        }
        self.count = Some(counts);
        self.cursor = None;
        Ok(())
    }

    fn supports_group_by() -> bool {
        false
    }

    fn import_foreign_schema(&mut self, stmt: ImportForeignSchemaStmt) -> R<Vec<String>> {
        let db = if stmt.remote_schema.is_empty() {
            self.database.clone().ok_or_else(|| opt_err("name the database"))?
        } else {
            stmt.remote_schema.clone()
        };
        let d = self.client.database(&db);
        let mut names = d.list_collection_names().run().map_err(remote_err)?;
        names.retain(|n| !n.starts_with("system."));
        names.sort();
        let mut tables = Vec::new();
        for coll in names {
            pgrx::check_for_interrupts!();
            let c = d.collection::<Document>(&coll);
            let docs: Vec<Document> = match c.aggregate([doc! {"$sample": {"size": self.sample}}]).run() {
                Ok(cur) => cur.filter_map(Result::ok).collect(),
                Err(_) => c.find(doc! {}).limit(self.sample).run().map_err(remote_err)?.filter_map(Result::ok).collect(),
            };
            let mut order: Vec<String> = vec!["_id".into()];
            let mut seen: HashMap<String, Seen> = HashMap::new();
            for doc in &docs {
                for (k, v) in doc {
                    if !order.contains(k) {
                        order.push(k.clone());
                    }
                    seen.entry(k.clone()).or_default().add(v);
                }
            }
            let mut columns = Vec::new();
            let mut local_only = Vec::new();
            for k in order {
                let s = seen.get(&k).cloned().unwrap_or_default();
                let (ty, pure) = if k == "_id" && (s.oid || docs.is_empty()) { ("text", true) } else { s.pg() };
                if !pure {
                    local_only.push(k.clone());
                }
                columns.push((k, ty.to_string()));
            }
            tables.push(RemoteTable { reference: format!("{db}.{coll}"), name: coll, columns, local_only, options: Vec::new() });
        }
        Ok(import_statements(&stmt, tables))
    }

    fn validator(_options: Vec<Option<String>>, _catalog: Option<pg_sys::Oid>) -> R<()> {
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn like() {
        assert_eq!(like_regex("a%b_c"), "^a.*b.c$");
        assert_eq!(like_regex("50\\%"), "^50%$");
        assert_eq!(like_regex("a.b"), "^a\\.b$");
    }
    #[test]
    fn uri() {
        let mut o = HashMap::new();
        o.insert("host".to_string(), "db.example".to_string());
        o.insert("user".to_string(), "u@x".to_string());
        o.insert("password".to_string(), "p:w".to_string());
        assert_eq!(connection_string(&o).ok().unwrap(), "mongodb://u%40x:p%3Aw@db.example:27017/?authSource=admin");
        o.insert("host".to_string(), "mongodb+srv://c0.example.net/?retryWrites=true".to_string());
        assert_eq!(
            connection_string(&o).ok().unwrap(),
            "mongodb+srv://u%40x:p%3Aw@c0.example.net/?retryWrites=true&authSource=admin"
        );
    }
}
