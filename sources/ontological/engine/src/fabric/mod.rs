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
//! Three objects, mirroring MindsDB's surface:
//!
//! | MindsDB                                   | here                       |
//! |-------------------------------------------|----------------------------|
//! | `CREATE DATABASE erp WITH ENGINE=postgres`| `og_create_datasource`     |
//! | a table of that database                  | `og_map_virtual` → a label |
//! | `CREATE VIEW … JOIN …` across databases   | `og_create_virtual_rel`    |
//!
//! The last row is where the two differ. MindsDB federates by letting the user
//! write the join; here the join is declared once, as a relationship type, and
//! every Cypher hop over it becomes that join.

use crate::catalog::types;
use crate::spiu::{ident, lit, one, one_mut};
use pgrx::prelude::*;

pub mod profile;
pub mod query;
pub mod sqlish;
use pgrx::JsonB;
use serde_json::{json, Map, Value};

/// 36 bits: the local part of a node identifier (see `id.rs`).
const LOCAL_MASK: i64 = (1_i64 << 36) - 1;

fn sanitize(s: &str) -> String {
    s.chars()
        .map(|c| if c.is_ascii_alphanumeric() { c.to_ascii_lowercase() } else { '_' })
        .collect()
}

/// One FDW server per distinct connection — engine, server options and the PUBLIC user mapping —
/// shared by every datasource registered with that connection. PostgreSQL offers a join to the
/// FDW (to run at the source) only when both tables are on the same server object, so
/// `kr_oss` and `kr_ran` registered separately against one warehouse were joined here, after
/// fetching both. Datasources stay what they were (a name, a local schema of tables); only
/// the server underneath is shared, named `og_src_<hash of the connection>`.
///
/// The server options are read back from the catalog as `k=v` (sorted); the mapping's are
/// given in the same form, so `og_fabric_share_servers` — which reads both from the catalog —
/// arrives at the same name for servers made before this.
///
/// A credentials file's path is not part of the connection (`login_opts`): postgres_fdw's
/// `passfile` is left out here, a mapping's `password_file` counts as `*`.
const SRV_OPTS_SQL: &str =
    "coalesce((SELECT string_agg(o, ',' ORDER BY o COLLATE \"C\") FROM unnest(s.srvoptions) o WHERE o NOT LIKE 'passfile=%'), '')";
/// The PUBLIC user mapping's part of the connection key, from the catalog (as `mapping_key`).
const MAPPING_OPTS_SQL: &str =
    "coalesce((SELECT string_agg(x, ',' ORDER BY x COLLATE \"C\") FROM pg_user_mapping m,
                LATERAL (SELECT CASE WHEN o LIKE 'password\\_file=%' THEN 'password_file=*' ELSE o END AS x FROM unnest(m.umoptions) o) u
               WHERE m.umserver = s.oid AND m.umuser = 0), '')";

fn attach_server(ds: &str, fdw: &str, server_opts: &str, mapping_opts: &str, mapping_key: &str) -> String {
    let tmp = format!("og_new_{}", sanitize(ds));
    Spi::run(&format!("DROP SERVER IF EXISTS {} CASCADE", ident(&tmp))).ok();
    Spi::run(&format!("CREATE SERVER {} FOREIGN DATA WRAPPER {fdw} OPTIONS ({server_opts})", ident(&tmp)))
        .unwrap_or_else(|e| error!("failed to create server for '{ds}': {e}"));
    let srv = one::<String>(
        &format!(
            "SELECT 'og_src_' || left(md5(s.srvfdw::text || '|' || {SRV_OPTS_SQL} || '|' || $2), 12)
               FROM pg_foreign_server s WHERE s.srvname = $1"
        ),
        &[tmp.as_str().into(), mapping_key.into()],
    )
    .ok()
    .flatten()
    .unwrap_or_else(|| error!("failed to name the server of '{ds}'"));
    let exists = one::<bool>("SELECT EXISTS (SELECT 1 FROM pg_foreign_server WHERE srvname = $1)", &[srv.as_str().into()])
        .ok()
        .flatten()
        .unwrap_or(false);
    if exists {
        Spi::run(&format!("DROP SERVER {} CASCADE", ident(&tmp))).expect("drop provisional server");
    } else {
        Spi::run(&format!("ALTER SERVER {} RENAME TO {}", ident(&tmp), ident(&srv))).expect("rename server");
        Spi::run(&format!("CREATE USER MAPPING FOR PUBLIC SERVER {} OPTIONS ({mapping_opts})", ident(&srv)))
            .unwrap_or_else(|e| error!("failed to create user mapping for '{ds}': {e}"));
    }
    srv
}

/// `k=v` pairs as `pg_user_mapping.umoptions` holds them, sorted and joined — the mapping's part
/// of the connection key.
fn mapping_key(pairs: &[(&str, &str)]) -> String {
    let mut kv: Vec<String> = pairs.iter().map(|(k, v)| format!("{k}={v}")).collect();
    kv.sort();
    kv.join(",")
}

fn like_ext(d: &str) -> String {
    format!("('og\\_ext\\_' || replace({d}, '_', '\\_') || '\\_\\_%')")
}

/// SQL: schema `nsp` holds tables of datasource `d` (both SQL expressions) — the datasource's own
/// schema, or one of its single-table import schemas `og_ext_<d>__<remote schema>` (when one
/// datasource name extends another, the longer one owns it). A server is no longer one
/// datasource's (see `attach_server`), so ownership is by schema.
pub(crate) fn owns_sql(d: &str, nsp: &str) -> String {
    format!(
        "({nsp} = {d} OR ({nsp} LIKE {} AND NOT EXISTS (SELECT 1 FROM og_catalog.datasource d2
                 WHERE length(d2.name) > length({d}) AND {nsp} LIKE {})))",
        like_ext(d),
        like_ext("d2.name")
    )
}

/// The datasource's foreign tables, qualified.
fn owned_tables(ds: &str) -> Vec<String> {
    Spi::connect(|c| {
        c.select(
            &format!(
                "SELECT format('%I.%I', n.nspname, c.relname) FROM pg_foreign_table ft
                   JOIN pg_class c ON c.oid = ft.ftrelid JOIN pg_namespace n ON n.oid = c.relnamespace
                  WHERE {}",
                owns_sql("$1", "n.nspname")
            ),
            None,
            &[ds.into()],
        )
        .expect("foreign table scan failed")
        .filter_map(|r| r.get::<String>(1).ok().flatten())
        .collect()
    })
}

/// Drop the datasource's foreign tables (and what was built on them, as dropping its own
/// server used to). The server stays: other datasources may share it.
fn drop_owned_tables(ds: &str) {
    for t in owned_tables(ds) {
        Spi::run(&format!("DROP FOREIGN TABLE IF EXISTS {t} CASCADE"))
            .unwrap_or_else(|e| error!("failed to drop {t}: {e}"));
    }
}

/// Fabric servers no datasource names and no foreign table uses any more.
fn drop_unused_servers() {
    let unused: Vec<String> = Spi::connect(|c| {
        c.select(
            "SELECT s.srvname::text FROM pg_foreign_server s
              WHERE (s.srvname LIKE 'og\\_src\\_%' OR s.srvname LIKE 'og\\_ds\\_%' OR s.srvname LIKE 'og\\_new\\_%')
                AND NOT EXISTS (SELECT 1 FROM og_catalog.datasource d WHERE d.server_name = s.srvname)
                AND NOT EXISTS (SELECT 1 FROM pg_foreign_table ft WHERE ft.ftserver = s.oid)",
            None,
            &[],
        )
        .expect("server scan failed")
        .filter_map(|r| r.get::<String>(1).ok().flatten())
        .collect()
    });
    for s in unused {
        Spi::run(&format!("DROP SERVER IF EXISTS {} CASCADE", ident(&s))).ok();
    }
}

fn foreign_table_count(schema: &str) -> i64 {
    one::<i64>(
        "SELECT count(*) FROM pg_foreign_table ft JOIN pg_class c ON c.oid = ft.ftrelid
           JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = $1",
        &[schema.into()],
    )
    .ok()
    .flatten()
    .unwrap_or(0)
}

/// Move the datasources registered before servers were shared onto one server per connection
/// (see `attach_server`). Tables are re-pointed in the catalog — PostgreSQL has no `ALTER
/// FOREIGN TABLE … SERVER` — so the views, virtual types and grants built on them stay as they
/// are. Superuser only (it writes `pg_foreign_table`). Safe to run again: a database already
/// shared reports no moves.
#[pg_extern]
fn og_fabric_share_servers() -> JsonB {
    if !unsafe { pg_sys::superuser() } {
        error!("og_fabric_share_servers: superuser only");
    }
    let rows: Vec<(String, String)> = Spi::connect(|c| {
        c.select(
            &format!(
                "SELECT s.srvname::text, 'og_src_' || left(md5(s.srvfdw::text || '|' || {SRV_OPTS_SQL} || '|' || {MAPPING_OPTS_SQL}), 12)
                   FROM pg_foreign_server s
                  WHERE s.srvname IN (SELECT server_name FROM og_catalog.datasource)
                  ORDER BY 1"
            ),
            None,
            &[],
        )
        .expect("server scan failed")
        .filter_map(|r| Some((r.get::<String>(1).ok()??, r.get::<String>(2).ok()??)))
        .collect()
    });
    let mut groups: Vec<(String, Vec<String>)> = Vec::new();
    for (srv, target) in rows {
        match groups.iter_mut().find(|(t, _)| *t == target) {
            Some((_, m)) => m.push(srv),
            None => groups.push((target, vec![srv])),
        }
    }
    let mut report = Map::new();
    for (target, members) in groups {
        let exists = |n: &str| {
            one::<bool>("SELECT EXISTS (SELECT 1 FROM pg_foreign_server WHERE srvname = $1)", &[n.into()])
                .ok()
                .flatten()
                .unwrap_or(false)
        };
        if !exists(&target) {
            Spi::run(&format!("ALTER SERVER {} RENAME TO {}", ident(&members[0]), ident(&target))).expect("rename server");
            Spi::run_with_args(
                "UPDATE og_catalog.datasource SET server_name = $2 WHERE server_name = $1",
                &[members[0].as_str().into(), target.as_str().into()],
            )
            .expect("datasource update");
        }
        let to = one::<pg_sys::Oid>("SELECT oid FROM pg_foreign_server WHERE srvname = $1", &[target.as_str().into()])
            .ok()
            .flatten()
            .unwrap_or_else(|| error!("server {target} vanished"));
        let mut moved = 0i64;
        for m in members.iter().filter(|m| **m != target && exists(m)) {
            let from = one::<pg_sys::Oid>("SELECT oid FROM pg_foreign_server WHERE srvname = $1", &[m.as_str().into()])
                .ok()
                .flatten()
                .unwrap_or_else(|| error!("server {m} vanished"));
            let tables: Vec<pg_sys::Oid> = Spi::connect_mut(|c| {
                c.update(
                    "UPDATE pg_foreign_table SET ftserver = $2 WHERE ftserver = $1 RETURNING ftrelid",
                    None,
                    &[from.into(), to.into()],
                )
                .expect("re-point foreign tables")
                .filter_map(|r| r.get::<pg_sys::Oid>(1).ok().flatten())
                .collect()
            });
            Spi::run_with_args(
                "UPDATE pg_depend SET refobjid = $2
                  WHERE classid = 'pg_class'::regclass AND refclassid = 'pg_foreign_server'::regclass AND refobjid = $1",
                &[from.into(), to.into()],
            )
            .expect("re-point dependencies");
            for t in &tables {
                // plans and relcache entries naming the old server
                unsafe { pg_sys::CacheInvalidateRelcacheByRelid(*t) };
            }
            moved += tables.len() as i64;
            Spi::run_with_args(
                "UPDATE og_catalog.datasource SET server_name = $2 WHERE server_name = $1",
                &[m.as_str().into(), target.as_str().into()],
            )
            .expect("datasource update");
            Spi::run(&format!("DROP SERVER {} CASCADE", ident(m))).expect("drop merged server");
        }
        let names: Vec<Value> = Spi::connect(|c| {
            c.select("SELECT name FROM og_catalog.datasource WHERE server_name = $1 ORDER BY 1", None, &[target.as_str().into()])
                .expect("datasource scan")
                .filter_map(|r| r.get::<String>(1).ok().flatten().map(Value::String))
                .collect()
        });
        report.insert(target, json!({ "datasources": names, "tables_moved": moved }));
    }
    JsonB(Value::Object(report))
}

fn param(params: &Map<String, Value>, k: &str) -> Option<String> {
    params.get(k).map(|v| match v {
        Value::String(s) => s.clone(),
        other => other.to_string(),
    })
}

fn need(params: &Map<String, Value>, k: &str) -> String {
    param(params, k).unwrap_or_else(|| error!("datasource parameter '{k}' is required"))
}

/// The connector family of an engine name: aliases and wire-compatible engines read the same way.
pub(crate) fn family(engine: &str) -> &'static str {
    match engine {
        "postgres" | "postgresql" | "timescaledb" | "timescale" => "postgres",
        "mysql" | "mariadb" | "mindsdb" => "mysql",
        "oracle" => "oracle",
        "sqlserver" | "mssql" => "sqlserver",
        "databricks" => "databricks",
        "sqlite" => "sqlite",
        "mongodb" | "mongo" => "mongodb",
        "influxdb" | "influx" => "influxdb",
        "clickhouse" => "clickhouse",
        "snowflake" => "snowflake",
        "bigquery" => "bigquery",
        "elasticsearch" | "elastic" | "opensearch" => "elasticsearch",
        _ => "",
    }
}

/// Whether this installation carries an extension (its control file is there).
fn extension_available(name: &str) -> bool {
    one::<bool>("SELECT EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = $1)", &[name.into()])
        .ok()
        .flatten()
        .unwrap_or(false)
}

/// Server options taken over as they are from the datasource parameters, when given.
fn push_opts(opts: &mut Vec<String>, p: &Map<String, Value>, keys: &[&str]) {
    for k in keys {
        if let Some(v) = param(p, k).filter(|v| !v.is_empty()) {
            opts.push(format!("{k} {}", lit(&v)));
        }
    }
}

/// A parameter whose value is a secret, under any of its usual names: never
/// written to the catalog.
fn is_secret_key(k: &str) -> bool {
    let k = k.to_ascii_lowercase();
    ["password", "passwd", "pwd", "secret", "token", "api_key", "apikey", "private_key"]
        .iter()
        .any(|s| k.contains(s))
}

/// What the catalog may keep of a datasource's parameters.
fn shown_params(p: &Map<String, Value>) -> Map<String, Value> {
    p.iter().filter(|(k, _)| !is_secret_key(k)).map(|(k, v)| (k.clone(), v.clone())).collect()
}

/// How a datasource logs in to its source.
enum Login {
    /// The password itself, in the user mapping — so in the catalog and the WAL, in clear.
    Inline(String),
    /// A reference to a secret the application keeps (`PARAMETERS = {…, credentials:
    /// 'keychain:ds/erp'}`, or `'vault:kv/ontological/erp#password'`): the connector reads it
    /// from a file that application writes outside the database (`credentials_file`); the
    /// catalog holds only the reference and the file's path.
    Reference,
}

/// `ontological.fabric_credentials_dir`: where credential files are written, set
/// by whoever starts the server (it is a placeholder setting, not a GUC this
/// extension defines, so it needs no preloading).
fn credentials_dir() -> String {
    let dir = one::<String>("SELECT current_setting('ontological.fabric_credentials_dir', true)", &[])
        .ok()
        .flatten()
        .unwrap_or_default();
    let dir = dir.trim().trim_end_matches(|c| c == '/' || c == '\\').to_string();
    if dir.is_empty() {
        error!(
            "a credentials reference needs ontological.fabric_credentials_dir: the directory where \
             the application that keeps the secrets writes them for the connectors"
        );
    }
    if !(dir.starts_with('/') || dir.as_bytes().get(1) == Some(&b':')) {
        error!("ontological.fabric_credentials_dir must be an absolute path");
    }
    dir
}

/// The file a datasource's connector reads its secret from: `og_ds_<datasource>.<kind>` under
/// `ontological.fabric_credentials_dir`. Named after the datasource, not its server — a server is
/// shared by every datasource with the same connection (`attach_server`) — and its kind follows
/// the connector: `pgpass` (a libpq passfile, postgres_fdw), `cnf` (a MySQL option file,
/// mysql_fdw) or `pw` (the secret alone: oracle_fdw and tds_fdw `password_file`, og_connectors'
/// wrappers, databricks_fdw).
fn credentials_file(ds: &str, kind: &str) -> String {
    format!("{}/og_ds_{}.{kind}", credentials_dir(), sanitize(ds))
}

/// The kind of credentials file a connector reads (see `credentials_file`).
fn file_kind(fdw: &str) -> &'static str {
    match fdw {
        "postgres_fdw" => "pgpass",
        "mysql_fdw" => "cnf",
        _ => "pw",
    }
}

/// The server option that names the credentials file, for connectors that take it there
/// (the others take `password_file` in the user mapping).
fn file_server_option(fdw: &str) -> Option<&'static str> {
    match fdw {
        "postgres_fdw" => Some("passfile"),
        "mysql_fdw" => Some("mysql_default_file"),
        _ => None,
    }
}

fn record_login(shown: &mut Map<String, Value>, login: &Login, file: Option<&str>) {
    match (login, file) {
        (Login::Reference, Some(f)) => {
            shown.insert("credentials_file".into(), Value::String(f.to_string()));
        }
        _ => {
            shown.insert("credentials".into(), Value::String("inline".into()));
            shown.remove("credentials_file");
        }
    }
}

/// The login a parameter block asks for.
fn login_of(p: &Map<String, Value>) -> Option<Login> {
    match (param(p, "credentials"), param(p, "password")) {
        (Some(_), Some(_)) => error!("give either a password or a credentials reference, not both"),
        (Some(r), None) if r == "inline" => error!("'inline' is not a credentials reference"),
        (Some(_), None) => Some(Login::Reference),
        (None, Some(pw)) => Some(Login::Inline(pw)),
        (None, None) => None,
    }
}

/// One datasource's login, as a connector takes it: the server options to add (postgres_fdw's
/// `passfile`, mysql_fdw's `mysql_default_file`), the user mapping's `k v` pairs, the part of
/// the connection key the mapping stands for (`attach_server`), and the credentials file.
///
/// The key leaves the file's path out (a `password_file` counts as `*`): two datasources that log
/// in to the same source as the same user share a server whichever datasource's file it names,
/// as they share it when the password is given inline. mysql_fdw's file holds the user too, so
/// there the path stays in the server options and such servers are not shared.
struct LoginOpts {
    server: Vec<String>,
    mapping: Vec<(&'static str, String)>,
    key: String,
    file: Option<String>,
}

fn login_opts(ds: &str, fdw: &str, user_key: &'static str, user: &str, login: &Login) -> LoginOpts {
    let pairs = |ps: &[(&'static str, String)]| ps.to_vec();
    match (login, fdw) {
        // a file and no secret
        (_, "og_sqlite_fdw") => {
            let m = pairs(&[(user_key, user.to_string())]);
            let key = mapping_key(&m.iter().map(|(k, v)| (*k, v.as_str())).collect::<Vec<_>>());
            LoginOpts { server: vec![], mapping: m, key, file: None }
        }
        (Login::Inline(pw), _) => {
            let m = pairs(&[(user_key, user.to_string()), ("password", pw.clone())]);
            let key = mapping_key(&m.iter().map(|(k, v)| (*k, v.as_str())).collect::<Vec<_>>());
            LoginOpts { server: vec![], mapping: m, key, file: None }
        }
        (Login::Reference, "postgres_fdw") => {
            // libpq reads the password from the passfile; a mapping without one needs
            // password_required off, which only a superuser may set
            let f = credentials_file(ds, "pgpass");
            let m = pairs(&[("user", user.to_string()), ("password_required", "false".into())]);
            let key = mapping_key(&m.iter().map(|(k, v)| (*k, v.as_str())).collect::<Vec<_>>());
            LoginOpts { server: vec![format!("passfile {}", lit(&f))], mapping: m, key, file: Some(f) }
        }
        (Login::Reference, "mysql_fdw") => {
            // mysql_fdw then takes host, port, user and password from the file's [client] group
            let f = credentials_file(ds, "cnf");
            LoginOpts {
                server: vec![format!("mysql_default_file {}", lit(&f))],
                mapping: vec![],
                key: mapping_key(&[("username", user)]),
                file: Some(f),
            }
        }
        (Login::Reference, other) => {
            let f = credentials_file(ds, file_kind(other));
            let m = pairs(&[(user_key, user.to_string()), ("password_file", f.clone())]);
            let key = mapping_key(&[(user_key, user), ("password_file", "*")]);
            LoginOpts { server: vec![], mapping: m, key, file: Some(f) }
        }
    }
}

/// What the source itself says about the tables a datasource imported: whether
/// each is a table, a view, a materialized view or a foreign table, and its
/// primary key. The connector's `IMPORT FOREIGN SCHEMA` keeps neither (a view
/// and a table import alike, and no key comes across), so it is read here, from
/// the source's own catalog, when the datasource is created or refreshed, and
/// kept in the datasource's options as
/// `source_catalog = {"schema": …, "relations": {"item": {"kind": "table", "pk": ["id"]}}}`.
///
/// PostgreSQL sources from `pg_catalog`; MySQL and MariaDB from
/// `information_schema` (TABLES.TABLE_TYPE, KEY_COLUMN_USAGE of the constraint
/// named PRIMARY), through the same server; Oracle from the import itself (oracle_fdw
/// marks primary key columns `key 'true'`) and `ALL_OBJECTS` for the kind. Any other
/// engine, a source whose catalog cannot be read, and a datasource made before this
/// existed have none, and `SHOW TABLES` / `SHOW COLUMNS` answer null for what they do
/// not know (`REFRESH DATASOURCE` reads it again).
fn probe_source_catalog(srv: &str, engine: &str, remote_schema: &str, local_schema: &str) -> Option<Value> {
    if family(engine) == "mysql" {
        return probe_mysql_catalog(srv, remote_schema);
    }
    if family(engine) == "oracle" {
        return probe_oracle_catalog(srv, remote_schema, local_schema);
    }
    if family(engine) != "postgres" {
        return None;
    }
    // Four foreign tables over the source's catalogs, in a throwaway schema inside a
    // subtransaction that is always rolled back: nothing of the probe outlives it, and
    // a source that refuses a catalog read costs the answer, not the datasource.
    let probe = || -> Option<Value> {
        let s = ident(srv);
        let ddl = [
            "CREATE SCHEMA og_probe".to_string(),
            format!("CREATE FOREIGN TABLE og_probe.cls (oid oid, relname name, relnamespace oid, relkind \"char\") SERVER {s} OPTIONS (schema_name 'pg_catalog', table_name 'pg_class')"),
            format!("CREATE FOREIGN TABLE og_probe.ns (oid oid, nspname name) SERVER {s} OPTIONS (schema_name 'pg_catalog', table_name 'pg_namespace')"),
            format!("CREATE FOREIGN TABLE og_probe.tc (constraint_schema text, constraint_name text, table_schema text, table_name text, constraint_type text) SERVER {s} OPTIONS (schema_name 'information_schema', table_name 'table_constraints')"),
            format!("CREATE FOREIGN TABLE og_probe.kcu (constraint_schema text, constraint_name text, table_schema text, table_name text, column_name text, ordinal_position int) SERVER {s} OPTIONS (schema_name 'information_schema', table_name 'key_column_usage')"),
        ];
        for d in &ddl {
            Spi::run(d).ok()?;
        }
        let q = format!(
            "WITH pks AS (
                 SELECT tc.table_name::text AS t, jsonb_agg(k.column_name::text ORDER BY k.ordinal_position) AS pk
                   FROM og_probe.tc tc JOIN og_probe.kcu k
                     ON k.constraint_schema = tc.constraint_schema AND k.constraint_name = tc.constraint_name
                    AND k.table_schema = tc.table_schema AND k.table_name = tc.table_name
                  WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema = {rs}
                  GROUP BY 1)
             SELECT jsonb_build_object('schema', {rs}, 'relations', coalesce(jsonb_object_agg(c.relname::text,
                        jsonb_build_object('kind', CASE c.relkind WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized'
                                                                  WHEN 'f' THEN 'foreign' ELSE 'table' END,
                                                  'pk', coalesce(p.pk, '[]'::jsonb))), '{{}}'::jsonb))
               FROM og_probe.cls c JOIN og_probe.ns n ON n.oid = c.relnamespace
               LEFT JOIN pks p ON p.t = c.relname::text
              WHERE n.nspname = {rs} AND c.relkind IN ('r', 'p', 'v', 'm', 'f')",
            rs = lit(remote_schema)
        );
        one::<JsonB>(&q, &[]).ok().flatten().map(|j| j.0)
    };
    in_rolled_back_subtransaction(probe).flatten()
}

/// `probe_source_catalog` for an Oracle schema. The keys need no round trip: oracle_fdw's
/// `IMPORT FOREIGN SCHEMA` sets the column option `key 'true'` on primary key columns. The
/// kinds come from `ALL_OBJECTS` of the owner, through a query foreign table in the same
/// throwaway schema and rolled-back subtransaction; names are folded the way the import
/// folds them (all upper case → lower case). If the kinds cannot be read, a table with a
/// key is a table and the rest stay unknown.
fn probe_oracle_catalog(srv: &str, owner: &str, local_schema: &str) -> Option<Value> {
    let kinds = in_rolled_back_subtransaction(|| -> Option<Value> {
        let q = format!(
            "(SELECT object_name, object_type FROM all_objects WHERE owner = '{}' \
               AND object_type IN ('TABLE', 'VIEW', 'MATERIALIZED VIEW'))",
            owner.replace('\'', "''")
        );
        Spi::run("CREATE SCHEMA og_probe").ok()?;
        Spi::run(&format!(
            "CREATE FOREIGN TABLE og_probe.oo (object_name text, object_type text) SERVER {} OPTIONS (table {}, readonly 'true')",
            ident(srv),
            lit(&q)
        ))
        .ok()?;
        // a materialized view is also a TABLE object: it is aggregated last, so it wins
        one::<JsonB>(
            "SELECT coalesce(jsonb_object_agg(CASE WHEN object_name = upper(object_name) THEN lower(object_name) ELSE object_name END,
                        CASE object_type WHEN 'VIEW' THEN 'view' WHEN 'MATERIALIZED VIEW' THEN 'materialized' ELSE 'table' END
                        ORDER BY object_type = 'MATERIALIZED VIEW'), '{}'::jsonb)
               FROM og_probe.oo",
            &[],
        )
        .ok()
        .flatten()
        .map(|j| j.0)
    })
    .flatten();
    let q = "SELECT jsonb_build_object('schema', $2::text, 'relations', coalesce(jsonb_object_agg(c.relname::text,
                    jsonb_build_object('kind', coalesce($3::jsonb ->> c.relname::text, CASE WHEN k.cols IS NOT NULL THEN 'table' END),
                                       'pk', coalesce(k.cols, '[]'::jsonb))), '{}'::jsonb))
               FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
               LEFT JOIN LATERAL (SELECT jsonb_agg(a.attname::text ORDER BY a.attnum) AS cols
                                    FROM pg_attribute a
                                   WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
                                     AND a.attfdwoptions @> ARRAY['key=true']) k ON true
              WHERE n.nspname = $1 AND c.relkind = 'f'";
    let kinds = kinds.map(JsonB);
    one::<JsonB>(q, &[local_schema.into(), owner.into(), kinds.into()])
        .ok()
        .flatten()
        .map(|j| j.0)
}

/// `probe_source_catalog` for a MySQL or MariaDB database: two foreign tables
/// over its `information_schema`, in the same throwaway schema and rolled-back
/// subtransaction. A MySQL database has tables and views; no materialized or
/// foreign ones.
fn probe_mysql_catalog(srv: &str, database: &str) -> Option<Value> {
    let probe = || -> Option<Value> {
        let s = ident(srv);
        // the table options of the connector the server uses: og_mysql_fdw names the remote
        // table whole (quoted), mysql_fdw by database and table
        // read-write SPI: a read-only one sees the statement's starting snapshot, without the
        // server CREATE DATASOURCE has just made — that took og_mysql_fdw for mysql_fdw
        let og = one_mut::<bool>(
            "SELECT w.fdwname = 'og_mysql_fdw' FROM pg_foreign_server fs JOIN pg_foreign_data_wrapper w ON w.oid = fs.srvfdw WHERE fs.srvname = $1",
            &[srv.into()],
        )
        .ok()
        .flatten()
        .unwrap_or(false);
        let at = |t: &str| {
            if og {
                format!("table '`information_schema`.`{t}`'")
            } else {
                format!("dbname 'information_schema', table_name '{t}'")
            }
        };
        let ddl = [
            "CREATE SCHEMA og_probe".to_string(),
            format!("CREATE FOREIGN TABLE og_probe.mt (table_schema text, table_name text, table_type text) SERVER {s} OPTIONS ({})", at("TABLES")),
            format!("CREATE FOREIGN TABLE og_probe.mk (constraint_name text, table_schema text, table_name text, column_name text, ordinal_position int8) SERVER {s} OPTIONS ({})", at("KEY_COLUMN_USAGE")),
        ];
        for d in &ddl {
            Spi::run(d).ok()?;
        }
        let q = format!(
            "WITH pks AS (
                 SELECT k.table_name AS t, jsonb_agg(k.column_name ORDER BY k.ordinal_position) AS pk
                   FROM og_probe.mk k
                  WHERE k.constraint_name = 'PRIMARY' AND k.table_schema = {db}
                  GROUP BY 1)
             SELECT jsonb_build_object('schema', {db}, 'relations', coalesce(jsonb_object_agg(t.table_name,
                        jsonb_build_object('kind', CASE WHEN t.table_type IN ('VIEW', 'SYSTEM VIEW') THEN 'view' ELSE 'table' END,
                                           'pk', coalesce(p.pk, '[]'::jsonb))), '{{}}'::jsonb))
               FROM og_probe.mt t LEFT JOIN pks p ON p.t = t.table_name
              WHERE t.table_schema = {db}",
            db = lit(database)
        );
        one::<JsonB>(&q, &[]).ok().flatten().map(|j| j.0)
    };
    in_rolled_back_subtransaction(probe).flatten()
}

/// `ontological.fabric_inline_passwords`: whether `CREATE DATASOURCE` and
/// `ALTER DATASOURCE … SET CREDENTIALS` may store a password given inline
/// (`password: …` rather than `credentials: '<reference>'`), which the user
/// mapping then holds in clear.
///
/// * `allow` (the default) — store it, with the warning in the result and a
///   PostgreSQL WARNING;
/// * `refuse` — fail the statement and ask for a credentials reference. This is
///   what a host that keeps the secrets itself (the desktop app's keychain, a
///   Vault agent) passes at server start: `-c ontological.fabric_inline_passwords=refuse`,
///   beside `-c ontological.fabric_credentials_dir=…`.
///
/// An empty password, or none, stores no secret and is never refused.
///
/// Unlike `ontological.fabric_credentials_dir` this is a defined setting —
/// defined the first time a datasource statement reads it — so that it can be
/// superuser-only (`PGC_SUSET`): the host's `-c`, `postgresql.conf`, `ALTER
/// SYSTEM` / `ALTER DATABASE`, or a superuser's `SET`. Another role cannot turn
/// the refusal off with a `SET` of its own.
#[derive(pgrx::guc::PostgresGucEnum, Clone, Copy, PartialEq, Eq, Debug)]
pub enum InlinePasswords {
    #[name = c"allow"]
    Allow,
    #[name = c"refuse"]
    Refuse,
}

static INLINE_PASSWORDS: pgrx::guc::GucSetting<InlinePasswords> =
    pgrx::guc::GucSetting::<InlinePasswords>::new(InlinePasswords::Allow);
static INLINE_PASSWORDS_DEFINED: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

fn inline_passwords() -> InlinePasswords {
    use std::sync::atomic::Ordering;
    if !INLINE_PASSWORDS_DEFINED.swap(true, Ordering::Relaxed) {
        pgrx::guc::GucRegistry::define_enum_guc(
            c"ontological.fabric_inline_passwords",
            c"Whether CREATE DATASOURCE may store a password given inline: allow or refuse.",
            c"An inline password is stored in clear in pg_user_mapping. refuse requires a credentials reference \
              (PARAMETERS = {credentials: 'keychain:…'}) whose secret the host writes under \
              ontological.fabric_credentials_dir.",
            &INLINE_PASSWORDS,
            pgrx::guc::GucContext::Suset,
            pgrx::guc::GucFlags::default(),
        );
    }
    INLINE_PASSWORDS.get()
}

/// Refuse an inline password when `ontological.fabric_inline_passwords = refuse`.
/// Called before anything is created or changed.
fn check_inline_password(name: &str, login: &Login) {
    if !matches!(login, Login::Inline(pw) if !pw.is_empty()) {
        return;
    }
    if inline_passwords() == InlinePasswords::Refuse {
        ereport!(
            ERROR,
            PgSqlErrorCode::ERRCODE_INSUFFICIENT_PRIVILEGE,
            format!(
                "datasource {name}: a password given inline is refused here (ontological.fabric_inline_passwords = refuse) — \
                 pass a credentials reference instead: PARAMETERS = {{…, credentials: 'keychain:ds/{name}'}} or \
                 'vault:<mount>/<path>#<field>', whose secret the application that keeps it writes under \
                 ontological.fabric_credentials_dir (SHOW CREDENTIALS says which file)"
            )
        );
    }
}

/// Run `f` in a subtransaction that is rolled back whatever happens; an error
/// inside it is `None` instead of a failed statement.
fn in_rolled_back_subtransaction<T>(f: impl FnOnce() -> T) -> Option<T> {
    use pgrx::pg_sys;
    let (memory, owner) = unsafe { (pg_sys::CurrentMemoryContext, pg_sys::CurrentResourceOwner) };
    unsafe {
        pg_sys::BeginInternalSubTransaction(std::ptr::null());
        pg_sys::MemoryContextSwitchTo(memory);
    }
    let out = PgTryBuilder::new(std::panic::AssertUnwindSafe(|| Some(f())))
        .catch_others(|_| {
            unsafe { pg_sys::FlushErrorState() };
            None
        })
        .execute();
    unsafe {
        pg_sys::RollbackAndReleaseCurrentSubTransaction();
        pg_sys::MemoryContextSwitchTo(memory);
        pg_sys::CurrentResourceOwner = owner;
    }
    out
}

/// Keep what `probe_source_catalog` found (or drop the stale answer when it found nothing).
fn store_source_catalog(name: &str, catalog: Option<Value>) {
    match catalog {
        Some(c) => Spi::run_with_args(
            "UPDATE og_catalog.datasource SET options = options || jsonb_build_object('source_catalog', $2::jsonb) WHERE name = $1",
            &[name.into(), JsonB(c).into()],
        ),
        None => Spi::run_with_args(
            "UPDATE og_catalog.datasource SET options = options - 'source_catalog' WHERE name = $1",
            &[name.into()],
        ),
    }
    .ok();
}

/// The SQL that reads a source table's entry of `source_catalog` (`d` the
/// datasource row, `ft` its foreign table, `c` the relation): `{"kind":…, "pk":[…]}`,
/// or null where nothing is known. One place for SHOW TABLES, SHOW COLUMNS and
/// the column statistics.
pub(crate) const SOURCE_ENTRY_SQL: &str = "d.options->'source_catalog'->'relations'->\
    coalesce((SELECT o.option_value FROM pg_options_to_table(ft.ftoptions) o WHERE o.option_name = 'table_name'), c.relname::text)";

/// What the inline-password warning says.
const INLINE_PASSWORD_WARNING: &str = "WARNING: the password is stored inline: in the user mapping, so in the catalog, \
    backups and the write-ahead log, in clear. Prefer credentials: '<reference>' (keychain:…, vault:…), where the \
    application that keeps the secrets writes the file and the database never holds the password";

/// Register an external database. `engine` is `postgres` (`timescaledb`), `mysql` (or `mariadb`;
/// og_connectors' og_mysql_fdw, else mysql_fdw), `databricks`, `mindsdb` (MindsDB's MySQL wire
/// endpoint, so that MindsDB itself can be the thing a virtual type points at), `oracle`
/// (oracle_fdw + Oracle Instant Client), `sqlserver` (og_sqlserver_fdw, else tds_fdw + FreeTDS),
/// or one of the og_connectors extension's: `sqlite`,
/// `mongodb`, `influxdb`, `clickhouse`, `snowflake`, `bigquery`, `elasticsearch` (`opensearch`).
///
/// `params`: `host`, `port`, `user`, `password`, and per engine `database` +
/// `schema` (postgres, sqlserver), `database` (mysql), `service` + `schema` (oracle),
/// `database` (sqlite: the file; mongodb, influxdb, clickhouse), `account` + `warehouse` +
/// `database` + `schema` (snowflake), `project` + `dataset` (bigquery), `index` (elasticsearch).
/// The secret is given either as `password` — which goes into a user mapping, in clear — or as
/// `credentials`, a reference to a secret the application keeps (`keychain:ds/erp`,
/// `vault:kv/ontological/erp#password`): the connector then reads it from a file under
/// `ontological.fabric_credentials_dir` (`credentials_file`), and the database never holds it.
#[pg_extern]
fn og_create_datasource(name: &str, engine: &str, params: JsonB) -> String {
    let Value::Object(p) = params.0 else { error!("params must be a JSON object") };
    check_datasource_name(name);
    if let Some(types) = dependent_types(name) {
        error!(
            "datasource '{name}' backs virtual types ({types}); replacing it would drop them. \
             Drop those first, or materialize them"
        );
    }
    let engine = engine.to_ascii_lowercase();
    let fam = family(&engine);
    // a file (sqlite) or a cloud account/project has no host; a key or token may be the only credential
    let host = match fam {
        "sqlite" | "bigquery" | "snowflake" => param(&p, "host").unwrap_or_default(),
        _ => need(&p, "host"),
    };
    let user = match fam {
        "postgres" | "mysql" | "oracle" | "sqlserver" | "databricks" => need(&p, "user"),
        _ => param(&p, "user").unwrap_or_default(),
    };
    // sqlite reads a file and takes no secret
    let login = if fam == "sqlite" { Login::Inline(String::new()) } else { login_of(&p).unwrap_or(Login::Inline(String::new())) };
    check_inline_password(name, &login);
    // The zone the source's zone-less date-times (MySQL DATETIME, PostgreSQL timestamp) are in;
    // without it they are read in this server's zone (UTC here), hours off from the source's clock.
    if let Some(tz) = param(&p, "timezone") {
        let known = one::<bool>("SELECT EXISTS (SELECT 1 FROM pg_timezone_names WHERE name = $1)", &[tz.as_str().into()])
            .ok()
            .flatten()
            .unwrap_or(false);
        if !known {
            error!("unknown timezone '{tz}': use a name such as 'Asia/Seoul' or 'UTC'");
        }
    }

    // (fdw, server options, the user mapping's user key — `user` or `username`)
    let (fdw, server_opts, user_key): (&str, String, &'static str) = match fam {
        "postgres" => {
            let port = param(&p, "port").unwrap_or_else(|| "5432".into());
            let db = need(&p, "database");
            (
                "postgres_fdw",
                format!(
                    "host {}, port {}, dbname {}, use_remote_estimate 'true', fetch_size '1000'",
                    lit(&host), lit(&port), lit(&db)
                ),
                "user",
            )
        }
        // `mariadb` 는 MySQL 과 같은 통신 규약이고 `mysql_fdw` 가 그대로 붙는다.
        // 이름이 없어서 화면이 고르게 해 둔 `mariadb` 가 "unsupported" 로
        // 떨어지고 있었다(ISS-70 · 2026-10-29).
        // og_connectors' pure-Rust wrapper wherever it is installed (every OS the same: text
        // compared byte for byte as PostgreSQL does, joins and GROUP BY sent along); mysql_fdw only
        // without it — and for MindsDB's MySQL endpoint, which mysql_fdw is known to read.
        "mysql" if extension_available("og_connectors") && (engine != "mindsdb" || !extension_available("mysql_fdw")) => {
            let mut opts = vec![format!("host {}", lit(&host))];
            push_opts(&mut opts, &p, &["port", "ssl", "tls_verify"]);
            if engine == "mindsdb" && param(&p, "port").is_none() {
                opts.push("port '47335'".into());
            }
            ("og_mysql_fdw", opts.join(", "), "username")
        }
        "mysql" => {
            let port = param(&p, "port")
                .unwrap_or_else(|| if engine == "mindsdb" { "47335".into() } else { "3306".into() });
            (
                "mysql_fdw",
                // the connection's character set; mysql_fdw's default ("auto") follows the server
                // process locale, which is C here — Korean text would come back as '?'
                format!("host {}, port {}, character_set 'utf8mb4'", lit(&host), lit(&port)),
                "username",
            )
        }
        // Oracle: an Easy Connect string. The schema is the owner, in Oracle's own case (usually upper).
        "oracle" => {
            let port = param(&p, "port").unwrap_or_else(|| "1521".into());
            let service = param(&p, "service")
                .or_else(|| param(&p, "database"))
                .unwrap_or_else(|| error!("datasource parameter 'service' is required"));
            (
                "oracle_fdw",
                format!("dbserver {}", lit(&format!("//{host}:{port}/{service}"))),
                "user",
            )
        }
        // SQL Server (and Azure SQL) over TDS 7.2. With 7.3+ the server sends DATE/TIME/DATETIME2 as
        // native types that DB-Library turns into text like "Sep 30 2026 12:00:00:AM", which a
        // PostgreSQL date column cannot read (FreeTDS' format comes from a compiled-in locales.conf
        // path). Under 7.2 the server sends them as ISO strings. SQL Server 2005+ and Azure SQL speak 7.2.
        // og_connectors' pure-Rust TDS client wherever it is installed (as for mysql); tds_fdw only without it
        "sqlserver" if extension_available("og_connectors") => {
            let db = need(&p, "database");
            let mut opts = vec![format!("servername {}", lit(&host)), format!("database {}", lit(&db))];
            push_opts(&mut opts, &p, &["port", "ssl", "tls_verify"]);
            ("og_sqlserver_fdw", opts.join(", "), "username")
        }
        "sqlserver" => {
            let port = param(&p, "port").unwrap_or_else(|| "1433".into());
            let db = need(&p, "database");
            (
                "tds_fdw",
                format!(
                    // FreeTDS converts to ISO-8859-1 unless told otherwise
                    "servername {}, port {}, database {}, tds_version '7.2', character_set 'UTF-8'",
                    lit(&host), lit(&port), lit(&db)
                ),
                "username",
            )
        }
        // Databricks SQL warehouse over its Statement Execution API (databricks_fdw, HTTPS + token).
        // `host` is the workspace host (or a full http(s):// base URL), `warehouse_id` (or `http_path`)
        // the SQL warehouse, `catalog` the Unity Catalog catalog; `user` is 'token', `password` the PAT.
        "databricks" => {
            let mut opts = vec![format!("host {}", lit(&host))];
            if let Some(port) = param(&p, "port") {
                opts.push(format!("port {}", lit(&port)));
            }
            match (param(&p, "warehouse_id"), param(&p, "http_path")) {
                (Some(w), _) => opts.push(format!("warehouse_id {}", lit(&w))),
                (None, Some(h)) => opts.push(format!("http_path {}", lit(&h))),
                _ => error!("datasource parameter 'warehouse_id' (or 'http_path') is required"),
            }
            if let Some(c) = param(&p, "catalog") {
                opts.push(format!("catalog {}", lit(&c)));
            }
            ("databricks_fdw", opts.join(", "), "user")
        }
        // og_connectors: one extension, a wrapper per source (no client library needed)
        "sqlite" => {
            let file = param(&p, "database")
                .or_else(|| param(&p, "file"))
                .unwrap_or_else(|| error!("datasource parameter 'database' (the SQLite file) is required"));
            ("og_sqlite_fdw", format!("database {}", lit(&file)), "user")
        }
        "mongodb" => {
            let mut opts = vec![format!("host {}", lit(&host))];
            push_opts(&mut opts, &p, &["port", "database", "auth_source", "tls", "sample"]);
            ("og_mongodb_fdw", opts.join(", "), "user")
        }
        "influxdb" => {
            let mut opts = vec![format!("host {}", lit(&host))];
            push_opts(&mut opts, &p, &["port", "database", "ssl", "tls_verify"]);
            ("og_influxdb_fdw", opts.join(", "), "user")
        }
        "clickhouse" => {
            let mut opts = vec![format!("host {}", lit(&host))];
            push_opts(&mut opts, &p, &["port", "database", "ssl", "tls_verify"]);
            ("og_clickhouse_fdw", opts.join(", "), "user")
        }
        // Snowflake SQL API: `account` (or `host`), `warehouse`, `database`, `role`; `password` is a
        // programmatic access token or a PKCS#8 private key (key-pair JWT)
        "snowflake" => {
            if param(&p, "account").is_none() && host.is_empty() {
                error!("datasource parameter 'account' is required");
            }
            let mut opts = Vec::new();
            if !host.is_empty() {
                opts.push(format!("host {}", lit(&host)));
            }
            push_opts(&mut opts, &p, &["account", "port", "warehouse", "database", "role", "auth", "ssl", "tls_verify"]);
            ("og_snowflake_fdw", opts.join(", "), "user")
        }
        // BigQuery REST API: `project`, `location`; `password` is a service account key (JSON) or an
        // access token; `host` only for an emulator
        "bigquery" => {
            let mut opts = Vec::new();
            if !host.is_empty() {
                opts.push(format!("host {}", lit(&host)));
            }
            push_opts(&mut opts, &p, &["project", "location", "billing_project", "port", "ssl"]);
            ("og_bigquery_fdw", opts.join(", "), "user")
        }
        // Elasticsearch SQL / OpenSearch SQL (each its own wrapper: their SQL quotes names differently)
        "elasticsearch" => {
            let mut opts = vec![format!("host {}", lit(&host))];
            push_opts(&mut opts, &p, &["port", "ssl", "tls_verify"]);
            let fdw = if engine == "opensearch" { "og_opensearch_fdw" } else { "og_elastic_fdw" };
            (fdw, opts.join(", "), "user")
        }
        _ => error!(
            "unsupported datasource engine '{engine}': postgres, timescaledb, mysql, mariadb, mindsdb, oracle, sqlserver, \
             databricks, sqlite, mongodb, influxdb, clickhouse, snowflake, bigquery, elasticsearch, opensearch"
        ),
    };

    // the og_* wrappers all come with one extension
    let extension = if fdw.starts_with("og_") { "og_connectors" } else { fdw };
    Spi::run(&format!("CREATE EXTENSION IF NOT EXISTS {extension}"))
        .unwrap_or_else(|e| error!("{extension} is not available: {e}"));
    // registered again: its old tables go (as they went with its own server before), the
    // server stays for whoever else shares it
    drop_owned_tables(name);
    let lo = login_opts(name, fdw, user_key, &user, &login);
    let server_opts = std::iter::once(server_opts).chain(lo.server.iter().cloned()).filter(|o| !o.is_empty()).collect::<Vec<_>>().join(", ");
    let mapping_opts = lo.mapping.iter().map(|(k, v)| format!("{k} {}", lit(v))).collect::<Vec<_>>().join(", ");
    let srv = attach_server(name, fdw, &server_opts, &mapping_opts, &lo.key);

    let mut shown = shown_params(&p);
    record_login(&mut shown, &login, lo.file.as_deref());
    Spi::run_with_args(
        "INSERT INTO og_catalog.datasource (name, engine, server_name, options)
         VALUES ($1, $2, $3, $4)
         ON CONFLICT (name) DO UPDATE SET engine = EXCLUDED.engine,
             server_name = EXCLUDED.server_name, options = EXCLUDED.options",
        &[name.into(), engine.as_str().into(), srv.as_str().into(), JsonB(Value::Object(shown)).into()],
    )
    .expect("datasource registration failed");
    drop_unused_servers();

    // A datasource that names its schema (PostgreSQL) or database (MySQL) is
    // imported whole, into a local schema of the datasource's own name — so its
    // tables read as `erp.supplier`, the way MindsDB addresses them.
    let imported = match default_remote_schema(&engine, &p) {
        Some(remote) => {
            let local = ident(name);
            let ours = one::<bool>(
                "SELECT NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                                     WHERE n.nspname = $1 AND c.relkind <> 'f')",
                &[name.into()],
            )
            .ok()
            .flatten()
            .unwrap_or(false);
            if !ours {
                error!("a schema named '{name}' already holds local tables; choose another datasource name");
            }
            Spi::run(&format!("CREATE SCHEMA IF NOT EXISTS {local}")).expect("schema");
            import_schema(&engine, &srv, &remote, "", name)
                .unwrap_or_else(|e| error!("failed to import '{remote}' from '{name}': {e}"));
            protect_tables(name);
            query::after_import();
            store_source_catalog(name, probe_source_catalog(&srv, &engine, &remote, name));
            Some(foreign_table_count(name))
        }
        None => None,
    };
    let mut result = match imported {
        Some(n) => format!("datasource {name} ({engine}): {n} tables as {name}.*"),
        None => format!("datasource {name} ({engine}): no schema named, import tables with og_import_foreign"),
    };
    if matches!(&login, Login::Inline(pw) if !pw.is_empty()) {
        warning!("datasource '{name}': {}", INLINE_PASSWORD_WARNING.trim_start_matches("WARNING: "));
        result.push_str(&format!(" — {INLINE_PASSWORD_WARNING}"));
    }
    result
}

/// Change how a datasource logs in, without touching what it backs: the server
/// and its foreign tables stay, so virtual nodes over them keep working. Takes
/// `user` and either `password` or `credentials` (see `og_create_datasource`).
///
/// The server may be shared with other datasources of the same connection (`attach_server`):
/// the new login is then theirs too — the same account's new password — and a different user
/// is refused (register the datasource again for that).
#[pg_extern]
fn og_alter_datasource_credentials(name: &str, params: JsonB) -> String {
    let Value::Object(np) = params.0 else { error!("credentials must be a JSON object") };
    let (srv, _engine, opts) = Spi::connect(|c| {
        c.select("SELECT server_name, engine, options FROM og_catalog.datasource WHERE name = $1", Some(1), &[name.into()])
            .ok()?
            .next()
            .and_then(|r| Some((r.get::<String>(1).ok()??, r.get::<String>(2).ok()??, r.get::<JsonB>(3).ok()??)))
    })
    .unwrap_or_else(|| error!("datasource '{name}' is not registered"));
    let Value::Object(mut p) = opts.0 else { error!("datasource options are not an object") };
    let fdw = one::<String>(
        "SELECT w.fdwname::text FROM pg_foreign_server s JOIN pg_foreign_data_wrapper w ON w.oid = s.srvfdw WHERE s.srvname = $1",
        &[srv.as_str().into()],
    )
    .ok()
    .flatten()
    .unwrap_or_else(|| error!("the server of datasource '{name}' is missing"));
    let old_user = param(&p, "user").unwrap_or_default();
    let user = param(&np, "user").unwrap_or_else(|| old_user.clone());
    let others: Vec<String> = Spi::connect(|c| {
        c.select("SELECT name FROM og_catalog.datasource WHERE server_name = $1 AND name <> $2 ORDER BY 1", None, &[srv.as_str().into(), name.into()])
            .expect("datasource scan")
            .filter_map(|r| r.get::<String>(1).ok().flatten())
            .collect()
    });
    if !others.is_empty() && user != old_user {
        error!(
            "datasource '{name}' shares its connection with {}: a new password applies to all of them, \
             another user does not — register '{name}' again to log in as '{user}'",
            others.join(", ")
        );
    }
    let login = login_of(&np).unwrap_or_else(|| error!("SET CREDENTIALS needs a password or a credentials reference"));
    check_inline_password(name, &login);
    p.remove("credentials");
    if let Some(r) = param(&np, "credentials") {
        p.insert("credentials".into(), Value::String(r));
    }
    p.insert("user".into(), Value::String(user.clone()));
    // the mapping keeps the user option name it has (user / username)
    let user_key: &'static str = if one::<bool>(
        "SELECT EXISTS (SELECT 1 FROM pg_user_mapping m JOIN pg_foreign_server s ON s.oid = m.umserver, unnest(m.umoptions) o
                         WHERE s.srvname = $1 AND m.umuser = 0 AND o LIKE 'username=%')",
        &[srv.as_str().into()],
    )
    .ok()
    .flatten()
    .unwrap_or(false)
    {
        "username"
    } else {
        "user"
    };
    let lo = login_opts(name, &fdw, user_key, &user, &login);

    if let Some(key) = file_server_option(&fdw) {
        let has = one::<bool>(
            "SELECT EXISTS (SELECT 1 FROM pg_foreign_server s, unnest(s.srvoptions) o
                             WHERE s.srvname = $1 AND o LIKE $2)",
            &[srv.as_str().into(), format!("{key}=%").as_str().into()],
        )
        .ok()
        .flatten()
        .unwrap_or(false);
        let change = match (&lo.file, has) {
            (Some(f), true) => Some(format!("SET {key} {}", lit(f))),
            (Some(f), false) => Some(format!("ADD {key} {}", lit(f))),
            (None, true) => Some(format!("DROP {key}")),
            (None, false) => None,
        };
        if let Some(c) = change {
            Spi::run(&format!("ALTER SERVER {} OPTIONS ({c})", ident(&srv)))
                .unwrap_or_else(|e| error!("failed to change the credentials of '{name}': {e}"));
        }
    }
    let mapping_opts = lo.mapping.iter().map(|(k, v)| format!("{k} {}", lit(v))).collect::<Vec<_>>().join(", ");
    Spi::run(&format!("DROP USER MAPPING IF EXISTS FOR PUBLIC SERVER {}", ident(&srv))).ok();
    create_mapping(name, &srv, &mapping_opts);

    let mut shown = shown_params(&p);
    record_login(&mut shown, &login, lo.file.as_deref());
    Spi::run_with_args(
        "UPDATE og_catalog.datasource SET options = $2 WHERE name = $1",
        &[name.into(), JsonB(Value::Object(shown.clone())).into()],
    )
    .expect("datasource update failed");
    disconnect(&fdw);
    let how = shown.get("credentials").and_then(Value::as_str).unwrap_or("inline").to_string();
    let shared = if others.is_empty() { String::new() } else { format!(" (and of {}, which share its connection)", others.join(", ")) };
    let mut result = format!("datasource {name}: credentials now {how}{shared}; its tables and virtual nodes are unchanged");
    if matches!(&login, Login::Inline(pw) if !pw.is_empty()) {
        warning!("datasource '{name}': {}", INLINE_PASSWORD_WARNING.trim_start_matches("WARNING: "));
        result.push_str(&format!(" — {INLINE_PASSWORD_WARNING}"));
    }
    result
}

fn create_mapping(name: &str, srv: &str, mapping_opts: &str) {
    let opts = if mapping_opts.is_empty() { String::new() } else { format!(" OPTIONS ({mapping_opts})") };
    Spi::run(&format!("CREATE USER MAPPING FOR PUBLIC SERVER {}{opts}", ident(srv)))
        .unwrap_or_else(|e| error!("failed to create user mapping for '{name}': {e}"));
}

/// Close the connector's cached connections, so the next query logs in again.
fn disconnect(fdw: &str) {
    let f = match fdw {
        "postgres_fdw" => "postgres_fdw_disconnect_all()",
        "oracle_fdw" => "oracle_close_connections()",
        _ => return,
    };
    let exists = one::<bool>("SELECT to_regprocedure($1) IS NOT NULL", &[f.into()]).ok().flatten().unwrap_or(false);
    if exists {
        Spi::run(&format!("SELECT {f}")).ok();
    }
}

/// A datasource left a server others still use: if the server read the secret from that
/// datasource's credentials file (which goes with it), point it at a remaining one's.
fn repoint_credentials(srv: &str, gone_file: &str) {
    let next = one::<String>(
        "SELECT options->>'credentials_file' FROM og_catalog.datasource
          WHERE server_name = $1 AND options->>'credentials_file' IS NOT NULL ORDER BY name LIMIT 1",
        &[srv.into()],
    )
    .ok()
    .flatten();
    let Some(next) = next else { return };
    let opt = format!("%={gone_file}");
    let in_server = one::<String>(
        "SELECT split_part(o, '=', 1) FROM pg_foreign_server s, unnest(s.srvoptions) o WHERE s.srvname = $1 AND o LIKE $2",
        &[srv.into(), opt.as_str().into()],
    )
    .ok()
    .flatten();
    if let Some(k) = in_server {
        Spi::run(&format!("ALTER SERVER {} OPTIONS (SET {k} {})", ident(srv), lit(&next))).ok();
    }
    let in_mapping = one::<String>(
        "SELECT split_part(o, '=', 1) FROM pg_user_mapping m JOIN pg_foreign_server s ON s.oid = m.umserver, unnest(m.umoptions) o
          WHERE s.srvname = $1 AND m.umuser = 0 AND o LIKE $2",
        &[srv.into(), opt.as_str().into()],
    )
    .ok()
    .flatten();
    if let Some(k) = in_mapping {
        Spi::run(&format!("ALTER USER MAPPING FOR PUBLIC SERVER {} OPTIONS (SET {k} {})", ident(srv), lit(&next))).ok();
    }
}

/// Give every foreign table of a datasource the trigger that refuses writes, where
/// it does not have it yet.
fn protect_tables(ds: &str) {
    let tables: Vec<String> = Spi::connect(|c| {
        c.select(
            &format!(
                "SELECT format('%I.%I', n.nspname, c.relname) FROM pg_foreign_table ft
                   JOIN pg_class c ON c.oid = ft.ftrelid JOIN pg_namespace n ON n.oid = c.relnamespace
                  WHERE {}
                    AND NOT EXISTS (SELECT 1 FROM pg_trigger t WHERE t.tgrelid = c.oid AND t.tgname = 'og_read_only')",
                owns_sql("$1", "n.nspname")
            ),
            None,
            &[ds.into()],
        )
        .expect("foreign table scan failed")
        .filter_map(|r| r.get::<String>(1).ok().flatten())
        .collect()
    });
    for t in tables {
        Spi::run(&format!(
            "CREATE TRIGGER og_read_only BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON {t} \
             FOR EACH STATEMENT EXECUTE FUNCTION og_catalog.og_refuse_source_write()"
        ))
        .unwrap_or_else(|e| error!("failed to protect {t}: {e}"));
    }
}

/// postgres_fdw copies each column's collation by default, which means reading the remote
/// `pg_collation` catalog — and read-only accounts on locked-down servers may not see it
/// ("permission denied for table pg_collation"). Reading through the fabric does not need
/// the remote collations, so they are not imported.
///
/// mysql_fdw would map each MySQL ENUM column to a PostgreSQL enum type it expects to exist
/// already ("type … does not exist"); read them as text.
fn import_options(engine: &str) -> &'static str {
    match family(engine) {
        "postgres" => " OPTIONS (import_collate 'false')",
        "mysql" => " OPTIONS (import_enum_as_text 'true')",
        _ => "",
    }
}

/// MySQL column types mysql_fdw's IMPORT writes under their MySQL names, which are no PostgreSQL
/// types (or the wrong ones: `point`, `polygon`) — "type linestring does not exist", "type year
/// does not exist" — with the type each is read as. Spatial values are MySQL's internal form, a
/// 4-byte SRID followed by WKB.
const MYSQL_SHIMS: &[(&str, &str)] = &[
    ("geometry", "bytea"), ("point", "bytea"), ("linestring", "bytea"), ("polygon", "bytea"),
    ("multipoint", "bytea"), ("multilinestring", "bytea"), ("multipolygon", "bytea"),
    ("geometrycollection", "bytea"), ("geomcollection", "bytea"),
    ("year", "smallint"), ("set", "text"), ("tinyblob", "bytea"),
];

/// `IMPORT FOREIGN SCHEMA` for one remote schema, taking the column types a plain import refuses:
///
/// - MySQL types with no PostgreSQL namesake (`MYSQL_SHIMS`): placeholder domains in `pg_temp`
///   (searched first for type names) let the import through; the columns then get their real type.
/// - PostgreSQL enums: postgres_fdw writes such a column as `remote_schema.enum_name`, a type that
///   does not exist here ("schema … does not exist"). A placeholder domain of that name lets the
///   import through; the column then gets a local enum with the remote labels, in the datasource's
///   schema. Comparisons on it run here, since postgres_fdw only ships built-in types — shipping
///   the column as text would send `enum = text` to the source, which it rejects.
///
/// `clause` is the `LIMIT TO (…)` / `EXCEPT (…)` part, `local` the (unquoted) local schema.
fn import_schema(engine: &str, srv: &str, remote: &str, clause: &str, local: &str) -> Result<(), String> {
    let mysql = family(engine) == "mysql";
    let enums = if family(engine) == "postgres" { remote_enums(srv) } else { Vec::new() };
    if mysql {
        for (t, to) in MYSQL_SHIMS {
            Spi::run(&format!("DROP DOMAIN IF EXISTS pg_temp.{t}; CREATE DOMAIN pg_temp.{t} AS {to}")).expect("shim");
        }
    }
    // remote enums with no local type of that name: (shim type, created its schema, remote schema, name, labels)
    let mut shims = Vec::new();
    for (nsp, typ, labels) in enums {
        let qualified = format!("{}.{}", ident(&nsp), ident(&typ));
        if one::<bool>("SELECT to_regtype($1) IS NOT NULL", &[qualified.as_str().into()]).ok().flatten().unwrap_or(false) {
            continue;
        }
        let new_schema = !one::<bool>("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname = $1)", &[nsp.as_str().into()])
            .ok()
            .flatten()
            .unwrap_or(false);
        if new_schema {
            Spi::run(&format!("CREATE SCHEMA {}", ident(&nsp))).expect("shim schema");
        }
        Spi::run(&format!("CREATE DOMAIN {qualified} AS text")).expect("shim");
        shims.push((qualified, new_schema, nsp, typ, labels));
    }

    Spi::run(&format!(
        "IMPORT FOREIGN SCHEMA {}{clause} FROM SERVER {} INTO {}{}",
        ident(remote), ident(srv), ident(local), import_options(engine)
    ))
    .map_err(|e| e.to_string())?;

    if mysql {
        for (t, to) in MYSQL_SHIMS {
            let shim = format!("pg_temp.{t}");
            for (table, column, _) in typed_columns(local, &format!("t.oid = {}::regtype", lit(&shim))) {
                Spi::run(&format!("ALTER FOREIGN TABLE {table} ALTER COLUMN {} TYPE {to}", ident(&column))).expect("retype");
            }
            Spi::run(&format!("DROP DOMAIN IF EXISTS {shim}")).ok();
        }
    }
    for (qualified, new_schema, nsp, typ, labels) in shims {
        let cols = typed_columns(local, &format!("t.oid = {}::regtype", lit(&qualified)));
        // off the placeholder first: the local enum may want its name (datasource named like the remote schema)
        for (table, column, array) in &cols {
            let to = if *array { "text[]" } else { "text" };
            Spi::run(&format!("ALTER FOREIGN TABLE {table} ALTER COLUMN {} TYPE {to}", ident(column))).expect("retype");
        }
        Spi::run(&format!("DROP DOMAIN {qualified}")).expect("shim");
        if new_schema {
            Spi::run(&format!("DROP SCHEMA {} RESTRICT", ident(&nsp))).ok();
        }
        if cols.is_empty() {
            continue;
        }
        let name = if nsp == remote { typ.clone() } else { format!("{nsp}__{typ}") };
        let local_type = format!("{}.{}", ident(local), ident(&name));
        let exists = one::<bool>("SELECT to_regtype($1) IS NOT NULL", &[local_type.as_str().into()]).ok().flatten().unwrap_or(false);
        if !exists {
            let list = labels.iter().map(|l| lit(l)).collect::<Vec<_>>().join(", ");
            Spi::run(&format!("CREATE TYPE {local_type} AS ENUM ({list})")).expect("local enum");
            Spi::run(&format!("COMMENT ON TYPE {local_type} IS {}", lit(&format!("og_fabric: enum {nsp}.{typ} of the source"))))
                .expect("local enum");
        }
        for (table, column, array) in &cols {
            let to = if *array { format!("{local_type}[]") } else { local_type.clone() };
            // a foreign table's column type is only a declaration: no rewrite, no cast needed
            Spi::run(&format!("ALTER FOREIGN TABLE {table} ALTER COLUMN {} TYPE {to}", ident(column))).expect("retype");
        }
    }
    Ok(())
}

/// Columns of the foreign tables in local schema `local` whose type (or element type) matches
/// `cond` on `pg_type t`: (qualified table, column, is it the array type). By schema, not server:
/// a server is shared by the datasources of one connection.
fn typed_columns(local: &str, cond: &str) -> Vec<(String, String, bool)> {
    Spi::connect(|c| {
        c.select(
            &format!(
                "SELECT format('%I.%I', n.nspname, cl.relname), a.attname::text, a.atttypid = t.typarray
                   FROM pg_foreign_table ft
                   JOIN pg_class cl ON cl.oid = ft.ftrelid JOIN pg_namespace n ON n.oid = cl.relnamespace
                   JOIN pg_attribute a ON a.attrelid = cl.oid AND a.attnum > 0 AND NOT a.attisdropped
                   JOIN pg_type t ON a.atttypid IN (t.oid, t.typarray)
                  WHERE n.nspname = $1 AND {cond}"
            ),
            None,
            &[local.into()],
        )
        .expect("column scan failed")
        .filter_map(|r| Some((r.get::<String>(1).ok()??, r.get::<String>(2).ok()??, r.get::<bool>(3).ok()??)))
        .collect()
    })
}

/// The source's enum types (outside its system schemas), read through the server itself:
/// (schema, name, labels in order).
fn remote_enums(srv: &str) -> Vec<(String, String, Vec<String>)> {
    let scan = "og_fabric_scan";
    Spi::run(&format!(
        "DROP SCHEMA IF EXISTS {scan} CASCADE; CREATE SCHEMA {scan};
         CREATE FOREIGN TABLE {scan}.t (oid oid, typname name, typnamespace oid, typtype \"char\") SERVER {s}
           OPTIONS (schema_name 'pg_catalog', table_name 'pg_type');
         CREATE FOREIGN TABLE {scan}.n (oid oid, nspname name) SERVER {s}
           OPTIONS (schema_name 'pg_catalog', table_name 'pg_namespace');
         CREATE FOREIGN TABLE {scan}.e (enumtypid oid, enumsortorder real, enumlabel name) SERVER {s}
           OPTIONS (schema_name 'pg_catalog', table_name 'pg_enum')",
        s = ident(srv)
    ))
    .expect("enum scan");
    let found: Vec<(String, String, String)> = Spi::connect(|c| {
        c.select(
            &format!(
                "SELECT n.nspname::text, t.typname::text, json_agg(e.enumlabel::text ORDER BY e.enumsortorder)::text
                   FROM {scan}.t t JOIN {scan}.n n ON n.oid = t.typnamespace JOIN {scan}.e e ON e.enumtypid = t.oid
                  WHERE t.typtype = 'e' AND n.nspname NOT IN ('pg_catalog', 'information_schema')
                  GROUP BY 1, 2"
            ),
            None,
            &[],
        )
        .map(|rows| {
            rows.filter_map(|r| Some((r.get::<String>(1).ok()??, r.get::<String>(2).ok()??, r.get::<String>(3).ok()??)))
                .collect()
        })
        .unwrap_or_default()
    });
    Spi::run(&format!("DROP SCHEMA {scan} CASCADE")).expect("enum scan");
    found
        .into_iter()
        .map(|(n, t, l)| (n, t, serde_json::from_str(&l).unwrap_or_default()))
        .collect()
}

/// The remote schema a datasource is about, if its parameters name one.
fn default_remote_schema(engine: &str, p: &Map<String, Value>) -> Option<String> {
    match family(engine) {
        "postgres" => param(p, "schema"),
        "mysql" => param(p, "database"),
        "oracle" => param(p, "schema"),
        "sqlserver" => Some(param(p, "schema").unwrap_or_else(|| "dbo".into())),
        // `schema` alone (the server's `catalog` is used) or `catalog.schema`
        "databricks" => param(p, "schema"),
        "sqlite" => Some("main".into()),
        "mongodb" | "influxdb" => param(p, "database"),
        "clickhouse" => Some(param(p, "database").unwrap_or_else(|| "default".into())),
        // `schema` (of the server's `database`) or `database.schema`
        "snowflake" => param(p, "schema"),
        // `dataset` (of `project`) or `project.dataset`
        "bigquery" => param(p, "dataset").or_else(|| param(p, "schema")),
        // an index pattern; all indices when none is named
        "elasticsearch" => Some(param(p, "index").or_else(|| param(p, "schema")).unwrap_or_else(|| "*".into())),
        _ => None,
    }
}

fn check_datasource_name(name: &str) {
    let ok = !name.is_empty()
        && name.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_')
        && !name.starts_with(|c: char| c.is_ascii_digit());
    let reserved = ["public", "og_catalog", "og_data", "information_schema"];
    if !ok || reserved.contains(&name) || name.starts_with("pg_") || name.starts_with("og_") {
        error!("'{name}' cannot name a datasource: use lower-case letters, digits and '_', and not a system schema");
    }
}

/// Virtual types whose storage reads this datasource's foreign tables — directly, or
/// through views built on them. Dropping the tables would take them along.
fn dependent_types(ds: &str) -> Option<String> {
    one::<String>(
        &format!("WITH RECURSIVE dep(oid) AS (
             SELECT ft.ftrelid FROM pg_foreign_table ft
               JOIN pg_class c ON c.oid = ft.ftrelid JOIN pg_namespace n ON n.oid = c.relnamespace
              WHERE {}
             UNION
             SELECT r.ev_class FROM dep
               JOIN pg_depend d ON d.refobjid = dep.oid AND d.classid = 'pg_rewrite'::regclass
               JOIN pg_rewrite r ON r.oid = d.objid)
         SELECT string_agg(DISTINCT t.name, ', ' ORDER BY t.name)
           FROM dep JOIN pg_class c ON c.oid = dep.oid AND c.relkind = 'v'
           JOIN pg_namespace n ON n.oid = c.relnamespace
           JOIN og_catalog.type t ON t.storage_table = n.nspname || '.' || c.relname", owns_sql("$1", "n.nspname")),
        &[ds.into()],
    )
    .ok()
    .flatten()
}

/// Forget a datasource: its server, its foreign tables and its local schema.
/// Refused while virtual types still read from it.
#[pg_extern]
fn og_drop_datasource(name: &str) -> String {
    let srv = one::<String>("SELECT server_name FROM og_catalog.datasource WHERE name = $1", &[name.into()])
        .ok()
        .flatten()
        .unwrap_or_else(|| error!("datasource '{name}' is not registered"));
    let file = one::<String>("SELECT options->>'credentials_file' FROM og_catalog.datasource WHERE name = $1", &[name.into()])
        .ok()
        .flatten();
    if let Some(types) = dependent_types(name) {
        error!("datasource '{name}' still backs virtual types ({types}); drop or materialize them first");
    }
    let ext_schemas: Vec<String> = Spi::connect(|c| {
        c.select(
            &format!("SELECT n.nspname::text FROM pg_namespace n WHERE n.nspname <> $1 AND {}", owns_sql("$1", "n.nspname")),
            None,
            &[name.into()],
        )
        .expect("schema scan failed")
        .filter_map(|r| r.get::<String>(1).ok().flatten())
        .collect()
    });
    drop_owned_tables(name);
    // Only ever held foreign tables, dropped just now, and the enums made for them
    // (import_schema) — those of the og_ext_* schemas of single imports too.
    let enums: Vec<String> = Spi::connect(|c| {
        c.select(
            "SELECT format('%I.%I', n.nspname, t.typname) FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
              WHERE t.typtype = 'e' AND obj_description(t.oid, 'pg_type') LIKE 'og_fabric:%'
                AND (n.nspname = $1 OR n.nspname LIKE 'og\\_ext\\_' || $2 || '\\_\\_%')",
            None,
            &[name.into(), sanitize(name).into()],
        )
        .expect("enum scan failed")
        .filter_map(|r| r.get::<String>(1).ok().flatten())
        .collect()
    });
    for t in enums {
        Spi::run(&format!("DROP TYPE IF EXISTS {t}")).ok();
    }
    Spi::run(&format!("DROP SCHEMA IF EXISTS {} RESTRICT", ident(name))).ok();
    for s in ext_schemas {
        Spi::run(&format!("DROP SCHEMA IF EXISTS {} RESTRICT", ident(&s))).ok();
    }
    Spi::run_with_args("DELETE FROM og_catalog.datasource WHERE name = $1", &[name.into()])
        .expect("datasource removal failed");
    // the server goes with the last datasource on it; until then it must not read the file of
    // the one that left (the application removes that file with it)
    if let Some(f) = file {
        repoint_credentials(&srv, &f);
    }
    drop_unused_servers();
    format!("datasource {name} dropped")
}

/// Pick up tables added at the source since the datasource was created.
#[pg_extern]
fn og_refresh_datasource(name: &str) -> String {
    let (srv, engine, opts) = Spi::connect(|c| {
        c.select("SELECT server_name, engine, options FROM og_catalog.datasource WHERE name = $1", Some(1), &[name.into()])
            .ok()?
            .next()
            .and_then(|r| Some((r.get::<String>(1).ok()??, r.get::<String>(2).ok()??, r.get::<JsonB>(3).ok()??)))
    })
    .unwrap_or_else(|| error!("datasource '{name}' is not registered"));
    let Value::Object(p) = opts.0 else { error!("datasource options are not an object") };
    let remote = default_remote_schema(&engine, &p)
        .unwrap_or_else(|| error!("datasource '{name}' names no schema to refresh"));
    let have: Vec<String> = Spi::connect(|c| {
        c.select(
            "SELECT c.relname::text FROM pg_foreign_table ft JOIN pg_class c ON c.oid = ft.ftrelid
               JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = $1",
            None,
            &[name.into()],
        )
        .expect("foreign table scan failed")
        .filter_map(|r| r.get::<String>(1).ok().flatten())
        .collect()
    });
    let except = if have.is_empty() {
        String::new()
    } else {
        format!(" EXCEPT ({})", have.iter().map(|t| ident(t)).collect::<Vec<_>>().join(", "))
    };
    import_schema(&engine, &srv, &remote, &except, name)
        .unwrap_or_else(|e| error!("failed to refresh '{name}': {e}"));
    protect_tables(name);
    query::after_import();
    store_source_catalog(name, probe_source_catalog(&srv, &engine, &remote, name));
    let now = foreign_table_count(name);
    format!("datasource {name}: {} new tables, {now} in all", now - have.len() as i64)
}


/// Local schema that holds the foreign tables of one remote schema.
fn local_schema(ds: &str, remote_schema: &str) -> String {
    let default = Spi::connect(|c| {
        c.select("SELECT engine, options FROM og_catalog.datasource WHERE name = $1", Some(1), &[ds.into()])
            .ok()?
            .next()
            .and_then(|r| Some((r.get::<String>(1).ok()??, r.get::<JsonB>(2).ok()??)))
    })
    .and_then(|(engine, opts)| match opts.0 {
        Value::Object(p) => default_remote_schema(&engine, &p),
        _ => None,
    });
    if default.as_deref() == Some(remote_schema) {
        return ds.to_string();
    }
    format!("og_ext_{}__{}", sanitize(ds), sanitize(remote_schema))
}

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

/// Bring one remote table in as a foreign table, columns and types read from
/// the source, and return its local name. Building block for views that give a
/// remote table a key it lacks, or join several (see `og_map_relation`).
#[pg_extern]
fn og_import_foreign(datasource: &str, remote: &str) -> String {
    let (s, t) = import_foreign(datasource, remote);
    format!("{s}.{t}")
}

fn import_foreign(datasource: &str, remote: &str) -> (String, String) {
    let srv = one::<String>(
        "SELECT server_name FROM og_catalog.datasource WHERE name = $1",
        &[datasource.into()],
    )
    .ok()
    .flatten()
    .unwrap_or_else(|| error!("datasource '{datasource}' is not registered"));
    let (rschema, rtable) = remote
        .split_once('.')
        .unwrap_or_else(|| error!("remote must be 'schema.table', got '{remote}'"));

    let lschema = local_schema(datasource, rschema);
    Spi::run(&format!("CREATE SCHEMA IF NOT EXISTS {}", ident(&lschema))).expect("schema");
    // Already imported: keep it. Views built on it (og_map_relation) depend on
    // it, and dropping it would take them along.
    let exists = one::<bool>(
        "SELECT to_regclass($1) IS NOT NULL",
        &[format!("{}.{}", ident(&lschema), ident(rtable)).into()],
    )
    .ok()
    .flatten()
    .unwrap_or(false);
    if exists {
        return (lschema, rtable.to_string());
    }
    let engine = one::<String>("SELECT engine FROM og_catalog.datasource WHERE name = $1", &[datasource.into()])
        .ok()
        .flatten()
        .unwrap_or_default();
    import_schema(&engine, &srv, rschema, &format!(" LIMIT TO ({})", ident(rtable)), &lschema)
        .unwrap_or_else(|e| error!("failed to import {remote} from '{datasource}': {e}"));
    protect_tables(datasource);
    query::after_import();
    (lschema, rtable.to_string())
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
    let (lschema, rtable) = import_foreign(datasource, remote);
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
    let id_expr = match key_type.as_str() {
        "smallint" | "integer" | "bigint" => format!("og_make_id(0, {tid}, ({key})::int8)"),
        _ => format!("og_make_id(0, {tid}, hashtextextended(({key})::text, 0) & {LOCAL_MASK})"),
    };
    let mut select = vec![format!("{id_expr} AS id")];
    // a datetime property is timestamptz: a zone-less source column is placed in the datasource's zone
    let tz = datasource_of(&format!("{}.{}", ident(lschema), ident(rtable))).and_then(|d| {
        one::<String>("SELECT options->>'timezone' FROM og_catalog.datasource WHERE name = $1", &[d.as_str().into()])
            .ok()
            .flatten()
    });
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
    crate::catalog::labeling::bump_schema_version(gid, &format!("virtual type {type_name} → {remote}"));

    JsonB(json!({
        "type": type_name, "type_id": tid,
        "foreign_table": ftable, "key": key_column, "properties": pmap,
    }))
}

/// Declare `(a:src_type)-[:rel_name]->(b:dst_type)` to hold exactly when
/// `a.src_prop = b.dst_prop`. Either side may be virtual or native, which is the
/// point: a node stored here can reach rows that are not.
#[pg_extern]
fn og_create_virtual_rel(
    graph: &str,
    rel_name: &str,
    src_type: &str,
    src_prop: &str,
    dst_type: &str,
    dst_prop: &str,
) -> i32 {
    let gid = types::graph_id(graph);
    let s = types::type_id(gid, src_type);
    let d = types::type_id(gid, dst_type);
    let mut declared = Vec::new();
    for (t, tn, p) in [(s, src_type, src_prop), (d, dst_type, dst_prop)] {
        let dtype = one::<String>(
            "SELECT data_type FROM og_catalog.property WHERE type_id = $1 AND name = $2",
            &[t.into(), p.into()],
        )
        .ok()
        .flatten()
        .unwrap_or_else(|| error!("'{tn}' has no declared property '{p}' to join on"));
        declared.push(dtype);
    }
    // The join is `a.src_prop = b.dst_prop`. Across type families (text vs int4: '00031' vs 31)
    // that has no operator, and it would only fail later, at query time, inside every query that
    // crosses the relationship. Refuse it here, while the cause is obvious.
    fn family(t: &str) -> &str {
        match t {
            "int4" | "int8" | "float4" | "float8" | "numeric" => "number",
            "date" | "timestamptz" => "date-time",
            other => if other.starts_with("vector(") { "vector" } else { other },
        }
    }
    if family(&declared[0]) != family(&declared[1]) {
        error!(
            "{src_type}.{src_prop} ({}) and {dst_type}.{dst_prop} ({}) are of different types, so a relationship \
             joining them on equal values cannot run. Give one side a converted column with a view node — \
             CREATE VIRTUAL NODE … KEY … AS SELECT <converted> AS <column>, … FROM … — and join on that",
            declared[0], declared[1]
        );
    }
    let rid = match types::try_type_id(gid, rel_name) {
        Some(r) => r,
        None => types::create_type_inner(graph, rel_name, "relation", &[], false),
    };
    Spi::run_with_args(
        "INSERT INTO og_catalog.virtual_rel (type_id, src_type, src_prop, dst_type, dst_prop)
         VALUES ($1, $2, $3, $4, $5)
         ON CONFLICT (type_id) DO UPDATE SET src_type = EXCLUDED.src_type,
             src_prop = EXCLUDED.src_prop, dst_type = EXCLUDED.dst_type, dst_prop = EXCLUDED.dst_prop",
        &[rid.into(), s.into(), src_prop.into(), d.into(), dst_prop.into()],
    )
    .expect("virtual relationship registration failed");
    crate::catalog::labeling::bump_schema_version(
        gid,
        &format!("virtual relationship {src_type}.{src_prop} -[{rel_name}]-> {dst_type}.{dst_prop}"),
    );
    rid
}

/// A virtual relationship's definition, if `rel_tid` is one.
#[derive(Clone)]
pub struct VirtualRel {
    pub src_type: i32,
    pub src_prop: String,
    pub dst_type: i32,
    pub dst_prop: String,
}

pub fn virtual_rel(rel_tid: i32) -> Option<VirtualRel> {
    Spi::connect(|client| {
        client
            .select(
                "SELECT src_type, src_prop, dst_type, dst_prop FROM og_catalog.virtual_rel
                  WHERE type_id = $1",
                Some(1),
                &[rel_tid.into()],
            )
            .ok()?
            .next()
            .and_then(|r| {
                Some(VirtualRel {
                    src_type: r.get::<i32>(1).ok()??,
                    src_prop: r.get::<String>(2).ok()??,
                    dst_type: r.get::<i32>(3).ok()??,
                    dst_prop: r.get::<String>(4).ok()??,
                })
            })
    })
}

/// Every virtual relationship of a graph: its type id, its name and its
/// definition, in the order they were declared. A hop that names no type may
/// be any of them.
pub fn virtual_rels(gid: i32) -> Vec<(i32, String, VirtualRel)> {
    Spi::connect(|client| {
        client
            .select(
                "SELECT v.type_id, t.name, v.src_type, v.src_prop, v.dst_type, v.dst_prop
                   FROM og_catalog.virtual_rel v JOIN og_catalog.type t ON t.type_id = v.type_id
                  WHERE t.graph_id = $1 ORDER BY v.type_id",
                None,
                &[gid.into()],
            )
            .map(|rows| {
                rows.filter_map(|r| {
                    Some((
                        r.get::<i32>(1).ok()??,
                        r.get::<String>(2).ok()??,
                        VirtualRel {
                            src_type: r.get::<i32>(3).ok()??,
                            src_prop: r.get::<String>(4).ok()??,
                            dst_type: r.get::<i32>(5).ok()??,
                            dst_prop: r.get::<String>(6).ok()??,
                        },
                    ))
                })
                .collect()
            })
            .unwrap_or_default()
    })
}

/// What a datasource-backed graph looks like, for an agent deciding what to ask.
#[pg_extern]
fn og_fabric_catalog(graph: &str) -> JsonB {
    let gid = types::graph_id(graph);
    let v = one::<JsonB>(
        "SELECT jsonb_build_object(
            'datasources', (SELECT coalesce(jsonb_agg(jsonb_build_object('name', name, 'engine', engine,
                                    'options', options)), '[]') FROM og_catalog.datasource),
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
        &[gid.into()],
    )
    .ok()
    .flatten();
    v.unwrap_or(JsonB(json!({})))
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

/// The datasource a foreign table belongs to, by its local name.
///
/// postgres_fdw names the local foreign table in a plan; mysql_fdw names the
/// remote `database.table`, so that is tried second, against the table options.
fn datasource_of(relation: &str) -> Option<String> {
    let by_local = one::<String>(
        &format!(
            "SELECT d.name FROM pg_foreign_table ft
               JOIN pg_class c ON c.oid = ft.ftrelid JOIN pg_namespace n ON n.oid = c.relnamespace
               JOIN og_catalog.datasource d ON {}
              WHERE ft.ftrelid = to_regclass($1)",
            owns_sql("d.name", "n.nspname")
        ),
        &[relation.into()],
    )
    .ok()
    .flatten();
    if by_local.is_some() {
        return by_local;
    }
    let (db, table) = relation.split_once('.')?;
    one::<String>(
        &format!(
            "SELECT d.name FROM pg_foreign_table ft
               JOIN pg_class c ON c.oid = ft.ftrelid JOIN pg_namespace n ON n.oid = c.relnamespace
               JOIN og_catalog.datasource d ON {}
              WHERE ft.ftoptions @> ARRAY['dbname=' || $1, 'table_name=' || $2]
              ORDER BY d.name LIMIT 1",
            owns_sql("d.name", "n.nspname")
        ),
        &[db.into(), table.into()],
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
    if analyze {
        // ANALYZE runs the query: same deadline as running it through og_cypher.
        crate::cypher::timeout::arm();
    }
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
            let ds = rel.as_deref().and_then(datasource_of).unwrap_or_else(|| "?".into());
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
