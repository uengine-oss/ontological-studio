//! MySQL and MariaDB over their own protocol, in pure Rust (the `mysql` crate, rustls for TLS) — for
//! builds without mysql_fdw and MariaDB Connector/C (Windows). The engine picks mysql_fdw where it is
//! installed and this wrapper otherwise; the import gives the same column types mysql_fdw does.
//!
//! ```sql
//! CREATE SERVER my FOREIGN DATA WRAPPER og_mysql_fdw OPTIONS (host 'db.example', port '3306');
//! CREATE USER MAPPING FOR PUBLIC SERVER my OPTIONS (username 'reader', password '…');
//! IMPORT FOREIGN SCHEMA sales FROM SERVER my INTO sales;
//! ```
//!
//! Each session reads in UTC (`time_zone '+00:00'`: TIMESTAMP columns come as UTC, read into
//! `timestamptz`), utf8mb4, read-only. Text comparisons are sent as a filter only — MySQL's usual
//! collations ignore case, accents and trailing spaces, so PostgreSQL checks what comes back.
//! Rows are read on a worker thread and handed over in batches; a scan stopped early kills its
//! query at the source.

use crate::core::*;
use crate::sql::{Dialect, Source, SqlFdw, Val};
use mysql::prelude::Queryable;
use pgrx::pg_sys;
use std::collections::HashMap;
use std::sync::mpsc::{sync_channel, Receiver};
use std::sync::{LazyLock, Mutex};
use supabase_wrappers::prelude::*;

pub struct MySql;

impl Dialect for MySql {
    fn ident(name: &str) -> String {
        format!("`{}`", name.replace('`', "``"))
    }
    fn string(s: &str) -> String {
        // the session's sql_mode is '' (set at connect): backslash escapes are on
        format!("'{}'", s.replace('\\', "\\\\").replace('\'', "''").replace('\0', "\\0"))
    }
    fn literal(c: &Cell) -> Option<String> {
        Some(match c {
            Cell::Bool(v) => if *v { "TRUE" } else { "FALSE" }.into(),
            Cell::I8(v) => v.to_string(),
            Cell::I16(v) => v.to_string(),
            Cell::I32(v) => v.to_string(),
            Cell::I64(v) => v.to_string(),
            // a FLOAT column holds single precision: `col = 0.1` is never true there
            Cell::F64(v) if v.is_finite() => format!("{v:?}"),
            Cell::Numeric(v) => v.to_string(),
            Cell::String(v) => Self::string(v),
            Cell::Date(_) => format!("DATE '{}'", iso_date(unix_days(c)?)),
            Cell::Timestamp(_) | Cell::Timestamptz(_) => format!("TIMESTAMP '{}'", iso_datetime(unix_us(c)?, ' ')),
            Cell::Uuid(v) => Self::string(&v.to_string()),
            _ => return None,
        })
    }
    const LIKE: Option<bool> = Some(false);
    const LIKE_ESCAPE: Option<&'static str> = Some("");
    const TEXT_EXACT: bool = false;
    fn order_item(expr: &str, desc: bool, nulls_first: bool) -> String {
        // no NULLS FIRST/LAST: order by "is null" first (false < true)
        format!("{expr} IS NULL {}, {expr} {}", if nulls_first { "DESC" } else { "ASC" }, if desc { "DESC" } else { "ASC" })
    }
    fn aggregate(a: &Aggregate, arg: &str) -> Option<String> {
        // AVG of integers and decimals is a DECIMAL with 4 more digits; PostgreSQL's has 16 or more
        if matches!(a.kind, AggregateKind::Avg) && !a.column.as_ref().is_some_and(|c| matches!(c.type_oid, pg_sys::FLOAT4OID | pg_sys::FLOAT8OID)) {
            return None;
        }
        Some(format!("{}({}{arg})", a.kind.sql_name(), if a.distinct { "DISTINCT " } else { "" }))
    }
    const FULL_JOIN: bool = false;
    fn text_eq(a: &str, b: &str) -> Option<String> {
        // The usual collations call 'a' = 'A ' equal. A binary collation (converted, so a latin1
        // column takes it too) with equal lengths (utf8mb4_bin pads spaces) is byte equality; the
        // plain `=` first keeps the index usable.
        Some(format!(
            "({a} = {b} AND CONVERT({a} USING utf8mb4) COLLATE utf8mb4_bin = CONVERT({b} USING utf8mb4) COLLATE utf8mb4_bin \
             AND CHAR_LENGTH({a}) = CHAR_LENGTH({b}))"
        ))
    }
    fn text_group(expr: &str) -> Option<(String, Vec<String>)> {
        // the session's sql_mode is '' (no ONLY_FULL_GROUP_BY): the column itself may be selected,
        // and within one such group all values are the same bytes
        Some((expr.to_string(), vec![format!("CONVERT({expr} USING utf8mb4) COLLATE utf8mb4_bin"), format!("CHAR_LENGTH({expr})")]))
    }
}

type Batch = Result<Vec<Vec<Val>>, String>;

pub struct MySqlSource {
    pool: mysql::Pool,
    database: Option<String>,
    rows: Option<Receiver<Batch>>,
    batch: std::vec::IntoIter<Vec<Val>>,
    /// the connection of the running query (to KILL QUERY when the scan stops early)
    running: Option<u32>,
    oids: Vec<pg_sys::Oid>,
}

static POOLS: LazyLock<Mutex<HashMap<String, mysql::Pool>>> = LazyLock::new(|| Mutex::new(HashMap::new()));

fn remote(e: impl std::fmt::Display) -> OgError {
    OgError::Remote(e.to_string())
}

/// MySQL's column type (information_schema DATA_TYPE, COLUMN_TYPE, precision, scale) → PostgreSQL's,
/// as mysql_fdw imports it, with what it leaves unreadable (year, set, bit, spatial) made readable.
pub fn pg_type(data_type: &str, column_type: &str, precision: Option<i64>, scale: Option<i64>) -> String {
    let unsigned = column_type.contains("unsigned");
    match data_type {
        "tinyint" => "smallint".into(),
        "smallint" => if unsigned { "integer" } else { "smallint" }.into(),
        "mediumint" => "integer".into(),
        "int" | "integer" => if unsigned { "bigint" } else { "integer" }.into(),
        "bigint" => if unsigned { "numeric(20)" } else { "bigint" }.into(),
        "decimal" | "numeric" => match (precision, scale) {
            (Some(p), Some(s)) => format!("numeric({p}, {s})"),
            _ => "numeric".into(),
        },
        "float" => "real".into(),
        "double" | "real" => "double precision".into(),
        "date" => "date".into(),
        "datetime" => "timestamp".into(),
        "timestamp" => "timestamptz".into(),
        "time" => "time".into(),
        "year" => "smallint".into(),
        "char" | "varchar" => column_type.replace(" binary", ""),
        "json" => "json".into(),
        "binary" | "varbinary" | "tinyblob" | "blob" | "mediumblob" | "longblob" | "bit" => "bytea".into(),
        "geometry" | "point" | "linestring" | "polygon" | "multipoint" | "multilinestring" | "multipolygon" | "geometrycollection" | "geomcollection" => "bytea".into(),
        _ => "text".into(), // text types, enum, set
    }
}

impl MySqlSource {
    fn kill(&mut self) {
        if let Some(id) = self.running.take() {
            if let Ok(mut c) = self.pool.get_conn() {
                let _ = c.query_drop(format!("KILL QUERY {id}"));
            }
        }
    }
}

impl Source for MySqlSource {
    type D = MySql;

    fn connect(server: &ForeignServer) -> R<Self> {
        let o = connection_options(server);
        let host = need(&o, "host")?.clone();
        let port: u16 = o.get("port").map(|p| p.parse().map_err(|_| opt_err(format!("port '{p}'")))).transpose()?.unwrap_or(3306);
        let user = o.get("username").or_else(|| o.get("user")).cloned().unwrap_or_default();
        let password = o.get("password").cloned().unwrap_or_default();
        let ssl = o.get("ssl").map(|s| s == "true").unwrap_or(false);
        let verify = o.get("tls_verify").map(|s| s != "false").unwrap_or(true);
        let key = format!("{host}\0{port}\0{user}\0{password}\0{ssl}\0{verify}");
        let pool = {
            let mut pools = POOLS.lock().unwrap();
            match pools.get(&key) {
                Some(p) => p.clone(),
                None => {
                    let mut b = mysql::OptsBuilder::new()
                        .ip_or_hostname(Some(host))
                        .tcp_port(port)
                        .user(Some(user))
                        .pass(Some(password))
                        .prefer_socket(false)
                        .tcp_connect_timeout(Some(std::time::Duration::from_secs(15)))
                        .pool_opts(mysql::PoolOpts::default().with_constraints(mysql::PoolConstraints::new(0, 4).unwrap()))
                        .init(vec![
                            "SET NAMES utf8mb4",
                            "SET time_zone = '+00:00'",
                            "SET SESSION sql_mode = ''",
                            "SET SESSION TRANSACTION READ ONLY",
                        ]);
                    if ssl {
                        b = b.ssl_opts(Some(mysql::SslOpts::default().with_danger_accept_invalid_certs(!verify)));
                    }
                    let p = mysql::Pool::new(b).map_err(|e| OgError::Http(e.to_string()))?;
                    pools.insert(key, p.clone());
                    p
                }
            }
        };
        Ok(Self {
            pool,
            database: o.get("database").or_else(|| o.get("dbname")).cloned().filter(|d| !d.is_empty()),
            rows: None,
            batch: Vec::new().into_iter(),
            running: None,
            oids: Vec::new(),
        })
    }

    fn run(&mut self, sql: &str, oids: &[pg_sys::Oid]) -> R<()> {
        let mut conn = self.pool.get_conn().map_err(|e| OgError::Http(e.to_string()))?;
        self.running = Some(conn.connection_id());
        self.oids = oids.to_vec();
        let (tx, rx) = sync_channel::<Batch>(8);
        let sql = sql.to_string();
        // the worker only talks to MySQL; cells are made on this (the backend's) thread
        std::thread::spawn(move || {
            let mut result = match conn.query_iter(&sql) {
                Ok(r) => r,
                Err(e) => {
                    let _ = tx.send(Err(format!("{e}\n  SQL: {sql}")));
                    return;
                }
            };
            let mut batch = Vec::with_capacity(512);
            for row in result.by_ref() {
                match row {
                    Ok(row) => {
                        batch.push(row.unwrap().into_iter().map(|v| match v {
                            mysql::Value::NULL => Val::Null,
                            mysql::Value::Bytes(b) => Val::Bytes(b),
                            mysql::Value::Int(i) => Val::Int(i),
                            mysql::Value::UInt(u) => Val::Text(u.to_string()),
                            mysql::Value::Float(f) => Val::Float(f as f64),
                            mysql::Value::Double(f) => Val::Float(f),
                            other => Val::Text(other.as_sql(true).trim_matches('\'').to_string()),
                        }).collect());
                        if batch.len() == 512 && tx.send(Ok(std::mem::replace(&mut batch, Vec::with_capacity(512)))).is_err() {
                            return; // the scan stopped; the rest is drained (or killed) on drop
                        }
                    }
                    Err(e) => {
                        let _ = tx.send(Err(format!("{e}\n  SQL: {sql}")));
                        return;
                    }
                }
            }
            if !batch.is_empty() {
                let _ = tx.send(Ok(batch));
            }
        });
        self.rows = Some(rx);
        self.batch = Vec::new().into_iter();
        Ok(())
    }

    fn next_row(&mut self) -> R<Option<Vec<Option<Cell>>>> {
        loop {
            if let Some(vals) = self.batch.next() {
                return vals.into_iter().zip(self.oids.iter()).map(|(v, oid)| mysql_cell(v, *oid)).collect::<R<Vec<_>>>().map(Some);
            }
            let Some(rx) = self.rows.as_ref() else { return Ok(None) };
            match rx.recv() {
                Ok(Ok(b)) => self.batch = b.into_iter(),
                Ok(Err(e)) => {
                    self.rows = None;
                    self.running = None;
                    return Err(OgError::Remote(e));
                }
                Err(_) => {
                    // the worker is done: every row was read
                    self.rows = None;
                    self.running = None;
                    return Ok(None);
                }
            }
        }
    }

    fn close(&mut self) {
        if self.rows.take().is_some() {
            self.kill();
        }
        self.batch = Vec::new().into_iter();
    }

    fn tables(&mut self, remote_schema: &str) -> R<Vec<RemoteTable>> {
        let db = if remote_schema.is_empty() { self.database.clone().ok_or_else(|| opt_err("name the database: IMPORT FOREIGN SCHEMA <database>"))? } else { remote_schema.to_string() };
        let mut conn = self.pool.get_conn().map_err(|e| OgError::Http(e.to_string()))?;
        let rows: Vec<(String, String, String, String, Option<i64>, Option<i64>)> = conn
            .exec(
                "SELECT c.TABLE_NAME, c.COLUMN_NAME, LOWER(c.DATA_TYPE), LOWER(c.COLUMN_TYPE), c.NUMERIC_PRECISION, c.NUMERIC_SCALE
                   FROM information_schema.COLUMNS c JOIN information_schema.TABLES t
                     ON t.TABLE_SCHEMA = c.TABLE_SCHEMA AND t.TABLE_NAME = c.TABLE_NAME
                  WHERE c.TABLE_SCHEMA = ? ORDER BY c.TABLE_NAME, c.ORDINAL_POSITION",
                (db.as_str(),),
            )
            .map_err(remote)?;
        let mut out: Vec<RemoteTable> = Vec::new();
        for (t, c, dt, ct, p, s) in rows {
            let ty = pg_type(&dt, &ct, p, s);
            match out.last_mut() {
                Some(last) if last.name == t => last.columns.push((c, ty)),
                _ => out.push(RemoteTable {
                    reference: format!("{}.{}", MySql::ident(&db), MySql::ident(&t)),
                    name: t,
                    columns: vec![(c, ty)],
                    local_only: Vec::new(),
                    options: Vec::new(),
                }),
            }
        }
        Ok(out)
    }
}

/// A value of MySQL's text protocol as a cell of `oid`.
fn mysql_cell(v: Val, oid: pg_sys::Oid) -> R<Option<Cell>> {
    match v {
        Val::Bytes(b) if oid == pg_sys::BYTEAOID => Ok(Some(bytea_cell(&b))),
        Val::Bytes(b) => {
            let s = String::from_utf8(b).map_err(|e| OgError::Value(format!("not UTF-8: {e}")))?;
            // MySQL's "zero" dates (0000-00-00) are no date at all
            if matches!(oid, pg_sys::DATEOID | pg_sys::TIMESTAMPOID | pg_sys::TIMESTAMPTZOID) && s.starts_with("0000-00-00") {
                return Ok(None);
            }
            if oid == pg_sys::TIMESTAMPTZOID {
                return text_cell(&format!("{s}+00"), oid);
            }
            text_cell(&s, oid)
        }
        other => other.cell(oid),
    }
}

impl Drop for MySqlSource {
    fn drop(&mut self) {
        self.close();
    }
}

#[supabase_wrappers::wrappers_fdw(
    version = "0.1.0",
    author = "ontological-studio",
    website = "https://dev.mysql.com/doc/",
    error_type = "OgError"
)]
pub struct OgMysqlFdw {
    inner: SqlFdw<MySqlSource>,
}

crate::sql_fdw_impl!(OgMysqlFdw, MySqlSource);

#[cfg(test)]
mod tests {
    use super::pg_type;
    #[test]
    fn types() {
        assert_eq!(pg_type("int", "int unsigned", Some(10), Some(0)), "bigint");
        assert_eq!(pg_type("varchar", "varchar(50)", None, None), "varchar(50)");
        assert_eq!(pg_type("decimal", "decimal(10,2)", Some(10), Some(2)), "numeric(10, 2)");
        assert_eq!(pg_type("timestamp", "timestamp", None, None), "timestamptz");
        assert_eq!(pg_type("enum", "enum('a','b')", None, None), "text");
        assert_eq!(pg_type("point", "point", None, None), "bytea");
    }
}
