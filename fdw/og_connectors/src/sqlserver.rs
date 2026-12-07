//! SQL Server and Azure SQL over TDS, in pure Rust (tiberius, rustls) — for builds without tds_fdw
//! and FreeTDS (Windows). The engine picks tds_fdw where it is installed and this wrapper otherwise;
//! the import gives the same column types tds_fdw does.
//!
//! ```sql
//! CREATE SERVER ms FOREIGN DATA WRAPPER og_sqlserver_fdw OPTIONS (servername 'db.example', port '1433', database 'sales');
//! CREATE USER MAPPING FOR PUBLIC SERVER ms OPTIONS (username 'reader', password '…');
//! IMPORT FOREIGN SCHEMA dbo FROM SERVER ms INTO sales;
//! ```
//!
//! The connection is encrypted; the server's certificate is checked only with `tls_verify 'true'`
//! (on-premises servers mostly present a self-signed one — FreeTDS does not check either).
//! `ssl 'false'` encrypts the login only. Text comparisons are sent as a filter only: the usual
//! collations ignore case and trailing spaces, so PostgreSQL checks what comes back.

use crate::core::*;
use crate::sql::{Dialect, Source, SqlFdw, Val};
use pgrx::pg_sys;
use std::sync::{Arc, LazyLock, Mutex};
use supabase_wrappers::prelude::*;
use tiberius::{AuthMethod, Client, ColumnData, Config, EncryptionLevel, QueryItem};
use tokio::net::TcpStream;
use tokio::sync::mpsc;
use tokio_util::compat::{Compat, TokioAsyncWriteCompatExt};

type Conn = Client<Compat<TcpStream>>;

static RT: LazyLock<tokio::runtime::Runtime> = LazyLock::new(|| {
    tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build().expect("tokio runtime")
});

pub struct SqlServer;

impl Dialect for SqlServer {
    fn ident(name: &str) -> String {
        format!("[{}]", name.replace(']', "]]"))
    }
    fn string(s: &str) -> String {
        format!("N'{}'", s.replace('\'', "''"))
    }
    fn literal(c: &Cell) -> Option<String> {
        Some(match c {
            Cell::Bool(v) => if *v { "1" } else { "0" }.into(),
            Cell::I8(v) => v.to_string(),
            Cell::I16(v) => v.to_string(),
            Cell::I32(v) => v.to_string(),
            Cell::I64(v) => v.to_string(),
            Cell::F64(v) if v.is_finite() => format!("CAST({v:?} AS float)"),
            Cell::Numeric(v) => v.to_string(),
            Cell::String(v) => Self::string(v),
            Cell::Date(_) => format!("CAST('{}' AS date)", iso_date(unix_days(c)?)),
            Cell::Timestamp(_) => format!("CAST('{}' AS datetime2(7))", iso_datetime(unix_us(c)?, 'T')),
            Cell::Timestamptz(_) => format!("CAST('{}+00:00' AS datetimeoffset(7))", iso_datetime(unix_us(c)?, 'T')),
            Cell::Uuid(v) => format!("CAST('{v}' AS uniqueidentifier)"),
            _ => return None,
        })
    }
    // `[` is a wildcard in SQL Server's LIKE: a pattern does not mean the same there
    const LIKE: Option<bool> = None;
    const TEXT_EXACT: bool = false;
    fn order_item(expr: &str, desc: bool, nulls_first: bool) -> String {
        format!(
            "CASE WHEN {expr} IS NULL THEN {} ELSE 1 END, {expr} {}",
            if nulls_first { 0 } else { 2 },
            if desc { "DESC" } else { "ASC" }
        )
    }
    fn limit(sql: &str, n: i64) -> String {
        match sql.strip_prefix("SELECT ") {
            Some(rest) => format!("SELECT TOP ({n}) {rest}"),
            None => sql.to_string(),
        }
    }
    fn aggregate(a: &Aggregate, arg: &str) -> Option<String> {
        let ty = a.column.as_ref().map(|c| c.type_oid);
        let d = if a.distinct { "DISTINCT " } else { "" };
        Some(match a.kind {
            // COUNT is an int there (overflows past 2^31)
            AggregateKind::Count | AggregateKind::CountColumn => format!("COUNT_BIG({d}{arg})"),
            // SUM of int is an int there; PostgreSQL's is bigint (of bigint, numeric)
            AggregateKind::Sum => match ty {
                Some(pg_sys::INT2OID | pg_sys::INT4OID) => format!("SUM({d}CAST({arg} AS bigint))"),
                Some(pg_sys::INT8OID) => format!("SUM({d}CAST({arg} AS decimal(38, 0)))"),
                _ => format!("SUM({d}{arg})"),
            },
            // AVG of int is an int there (truncated); only floats agree
            AggregateKind::Avg => match ty {
                Some(pg_sys::FLOAT4OID | pg_sys::FLOAT8OID) => format!("AVG({d}{arg})"),
                _ => return None,
            },
            _ => format!("{}({d}{arg})", a.kind.sql_name()),
        })
    }
    const TRUE_SQL: &'static str = "1 = 1";
    const BOOL_VALUES: bool = false;
    fn text_eq(a: &str, b: &str) -> Option<String> {
        // The usual collations ignore case, and `=` ignores trailing spaces under any collation:
        // a binary (code point) collation plus equal byte lengths is equality; the plain `=` first
        // keeps the index usable.
        let n = |x: &str| format!("CAST({x} AS nvarchar(max))");
        Some(format!(
            "({a} = {b} AND {} COLLATE Latin1_General_BIN2 = {} COLLATE Latin1_General_BIN2 AND DATALENGTH({}) = DATALENGTH({}))",
            n(a), n(b), n(a), n(b)
        ))
    }
    fn text_group(expr: &str) -> Option<(String, Vec<String>)> {
        // what is selected must be what is grouped: the binary-collated value (same code points)
        let bin = format!("CAST({expr} AS nvarchar(max)) COLLATE Latin1_General_BIN2");
        Some((bin.clone(), vec![bin, format!("DATALENGTH(CAST({expr} AS nvarchar(max)))")]))
    }
}

/// A column type of INFORMATION_SCHEMA.COLUMNS → PostgreSQL's, as tds_fdw's import writes it.
pub fn pg_type(dt: &str, chars: Option<i64>, precision: Option<i64>, scale: Option<i64>, dt_precision: Option<i64>) -> String {
    let p6 = dt_precision.unwrap_or(6).min(6);
    match dt {
        "bit" | "tinyint" | "smallint" => "smallint".into(),
        "int" => "integer".into(),
        "bigint" => "bigint".into(),
        "decimal" | "numeric" => match (precision, scale) {
            (Some(p), Some(0)) => format!("numeric({p})"),
            (Some(p), Some(s)) => format!("numeric({p}, {s})"),
            _ => "numeric".into(),
        },
        "money" => "numeric(19,4)".into(),
        "smallmoney" => "numeric(10,4)".into(),
        "float" => match precision {
            Some(p) if p <= 24 => "real".into(),
            _ => "double precision".into(),
        },
        "real" => "real".into(),
        "date" => "date".into(),
        "datetime" | "datetime2" | "smalldatetime" => format!("timestamp({p6}) without time zone"),
        "datetimeoffset" => format!("timestamp({p6}) with time zone"),
        "time" => "time".into(),
        "char" | "nchar" => match chars {
            Some(n) if n > 0 => format!("char({n})"),
            _ => "text".into(),
        },
        "varchar" | "nvarchar" => match chars {
            Some(n) if n > 0 => format!("varchar({n})"),
            _ => "text".into(),
        },
        "binary" | "varbinary" | "image" | "rowversion" | "timestamp" => "bytea".into(),
        "xml" => "xml".into(),
        "uniqueidentifier" => "uuid".into(),
        _ => "text".into(),
    }
}

// TDS dates: days since 0001-01-01 (date, datetime2) or 1900-01-01 (datetime, smalldatetime)
const DAYS_0001_TO_1970: i64 = 719_162;
const DAYS_1900_TO_1970: i64 = 25_567;

fn time_us(increments: u64, scale: u8) -> i64 {
    (increments as i128 * 1_000_000 / 10i128.pow(scale as u32)) as i64
}

/// A TDS value as an owned value (on the worker; cells are made on the backend's thread).
fn val(d: ColumnData<'static>) -> Val {
    match d {
        ColumnData::U8(Some(v)) => Val::Int(v as i64),
        ColumnData::I16(Some(v)) => Val::Int(v as i64),
        ColumnData::I32(Some(v)) => Val::Int(v as i64),
        ColumnData::I64(Some(v)) => Val::Int(v),
        ColumnData::F32(Some(v)) => Val::Float(v as f64),
        ColumnData::F64(Some(v)) => Val::Float(v),
        ColumnData::Bit(Some(v)) => Val::Int(v as i64),
        ColumnData::String(Some(s)) => Val::Text(s.into_owned()),
        ColumnData::Guid(Some(g)) => Val::Text(g.to_string()),
        ColumnData::Binary(Some(b)) => Val::Bytes(b.into_owned()),
        ColumnData::Numeric(Some(n)) => Val::Text(n.to_string()),
        ColumnData::Xml(Some(x)) => Val::Text(x.to_string()),
        ColumnData::DateTime(Some(dt)) => {
            // 1/300 s since midnight
            let us = (dt.seconds_fragments() as i64 * 10_000 + 1) / 3;
            Val::Timestamp((dt.days() as i64 - DAYS_1900_TO_1970) * 86_400_000_000 + us)
        }
        ColumnData::SmallDateTime(Some(dt)) => {
            Val::Timestamp((dt.days() as i64 - DAYS_1900_TO_1970) * 86_400_000_000 + dt.seconds_fragments() as i64 * 60_000_000)
        }
        ColumnData::Date(Some(d)) => Val::Date(d.days() as i64 - DAYS_0001_TO_1970),
        ColumnData::Time(Some(t)) => Val::Time(time_us(t.increments(), t.scale())),
        ColumnData::DateTime2(Some(dt)) => Val::Timestamp(
            (dt.date().days() as i64 - DAYS_0001_TO_1970) * 86_400_000_000 + time_us(dt.time().increments(), dt.time().scale()),
        ),
        // the date and time of a datetimeoffset are in UTC on the wire
        ColumnData::DateTimeOffset(Some(o)) => {
            let dt = o.datetime2();
            Val::Timestamp((dt.date().days() as i64 - DAYS_0001_TO_1970) * 86_400_000_000 + time_us(dt.time().increments(), dt.time().scale()))
        }
        _ => Val::Null,
    }
}

type Batch = Result<Vec<Vec<Val>>, String>;

pub struct SqlServerSource {
    config: Config,
    database: Option<String>,
    /// an idle connection, given back by the worker when a statement was read to its end
    idle: Arc<Mutex<Option<Conn>>>,
    rows: Option<mpsc::Receiver<Batch>>,
    batch: std::vec::IntoIter<Vec<Val>>,
    oids: Vec<pg_sys::Oid>,
}

async fn connect(config: Config) -> Result<Conn, String> {
    let tcp = TcpStream::connect(config.get_addr()).await.map_err(|e| e.to_string())?;
    tcp.set_nodelay(true).ok();
    Client::connect(config, tcp.compat_write()).await.map_err(|e| e.to_string())
}

impl SqlServerSource {
    fn conn(&self) -> R<Conn> {
        if let Some(c) = self.idle.lock().unwrap().take() {
            return Ok(c);
        }
        let config = self.config.clone();
        RT.block_on(async move { tokio::time::timeout(std::time::Duration::from_secs(20), connect(config)).await })
            .map_err(|_| OgError::Http("connect: timed out".into()))?
            .map_err(OgError::Http)
    }

    /// All rows of a small statement (the import's).
    fn all(&self, sql: &str) -> R<Vec<Vec<Val>>> {
        let mut c = self.conn()?;
        let sql = sql.to_string();
        let (rows, c) = RT.block_on(async move {
            let rows = async {
                let s = c.simple_query(sql).await.map_err(|e| e.to_string())?;
                let rows = s.into_first_result().await.map_err(|e| e.to_string())?;
                Ok::<_, String>(rows.into_iter().map(|r| r.into_iter().map(val).collect()).collect::<Vec<Vec<Val>>>())
            }
            .await;
            (rows, c)
        });
        *self.idle.lock().unwrap() = Some(c);
        rows.map_err(OgError::Remote)
    }
}

impl Source for SqlServerSource {
    type D = SqlServer;

    fn connect(server: &ForeignServer) -> R<Self> {
        let o = connection_options(server);
        let mut config = Config::new();
        config.host(o.get("servername").or_else(|| o.get("host")).filter(|h| !h.is_empty()).ok_or_else(|| opt_err("server option 'servername' (or 'host') is required"))?);
        config.port(o.get("port").map(|p| p.parse().map_err(|_| opt_err(format!("port '{p}'")))).transpose()?.unwrap_or(1433));
        if let Some(db) = o.get("database").filter(|d| !d.is_empty()) {
            config.database(db);
        }
        let user = o.get("username").or_else(|| o.get("user")).cloned().unwrap_or_default();
        config.authentication(AuthMethod::sql_server(user, o.get("password").cloned().unwrap_or_default()));
        config.application_name("ontological fabric");
        config.readonly(true);
        config.encryption(match o.get("ssl").map(String::as_str) {
            Some("false") => EncryptionLevel::Off,
            Some("true") => EncryptionLevel::Required,
            _ => EncryptionLevel::On,
        });
        if o.get("tls_verify").map(String::as_str) != Some("true") {
            config.trust_cert();
        }
        Ok(Self {
            config,
            database: o.get("database").cloned(),
            idle: Arc::new(Mutex::new(None)),
            rows: None,
            batch: Vec::new().into_iter(),
            oids: Vec::new(),
        })
    }

    fn run(&mut self, sql: &str, oids: &[pg_sys::Oid]) -> R<()> {
        let mut c = self.conn()?;
        self.oids = oids.to_vec();
        let (tx, rx) = mpsc::channel::<Batch>(8);
        let idle = self.idle.clone();
        let sql = sql.to_string();
        RT.spawn(async move {
            use futures_util::TryStreamExt;
            let done = async {
                let mut s = c.simple_query(&sql).await.map_err(|e| e.to_string())?;
                let mut batch = Vec::with_capacity(512);
                let mut first = true;
                while let Some(item) = s.try_next().await.map_err(|e| e.to_string())? {
                    match item {
                        // rows of the first result only
                        QueryItem::Metadata(_) if !first => break,
                        QueryItem::Metadata(_) => first = false,
                        QueryItem::Row(r) => {
                            batch.push(r.into_iter().map(val).collect::<Vec<_>>());
                            if batch.len() == 512 && tx.send(Ok(std::mem::replace(&mut batch, Vec::with_capacity(512)))).await.is_err() {
                                return Ok(false); // the scan stopped: drop the connection, the server cancels
                            }
                        }
                    }
                }
                drop(s);
                if !batch.is_empty() {
                    let _ = tx.send(Ok(batch)).await;
                }
                Ok::<bool, String>(true)
            }
            .await;
            match done {
                Ok(true) => *idle.lock().unwrap() = Some(c),
                Ok(false) => {}
                Err(e) => {
                    let _ = tx.send(Err(format!("{e}\n  SQL: {sql}"))).await;
                }
            }
        });
        self.rows = Some(rx);
        self.batch = Vec::new().into_iter();
        Ok(())
    }

    fn next_row(&mut self) -> R<Option<Vec<Option<Cell>>>> {
        loop {
            if let Some(vals) = self.batch.next() {
                return vals.into_iter().zip(self.oids.iter()).map(|(v, oid)| v.cell(*oid)).collect::<R<Vec<_>>>().map(Some);
            }
            let Some(rx) = self.rows.as_mut() else { return Ok(None) };
            match rx.blocking_recv() {
                Some(Ok(b)) => self.batch = b.into_iter(),
                Some(Err(e)) => {
                    self.rows = None;
                    return Err(OgError::Remote(e));
                }
                None => {
                    self.rows = None;
                    return Ok(None);
                }
            }
        }
    }

    fn close(&mut self) {
        self.rows = None;
        self.batch = Vec::new().into_iter();
    }

    fn tables(&mut self, remote_schema: &str) -> R<Vec<RemoteTable>> {
        let schema = if remote_schema.is_empty() { "dbo".to_string() } else { remote_schema.to_string() };
        let _ = &self.database;
        let rows = self.all(&format!(
            "SELECT c.TABLE_NAME, c.COLUMN_NAME, c.DATA_TYPE, c.CHARACTER_MAXIMUM_LENGTH, c.NUMERIC_PRECISION, c.NUMERIC_SCALE, c.DATETIME_PRECISION
               FROM INFORMATION_SCHEMA.COLUMNS c JOIN INFORMATION_SCHEMA.TABLES t
                 ON t.TABLE_SCHEMA = c.TABLE_SCHEMA AND t.TABLE_NAME = c.TABLE_NAME
              WHERE c.TABLE_SCHEMA = {} ORDER BY c.TABLE_NAME, c.ORDINAL_POSITION",
            SqlServer::string(&schema)
        ))?;
        let text = |v: Option<&Val>| match v {
            Some(Val::Text(s)) => Some(s.clone()),
            _ => None,
        };
        let int = |v: Option<&Val>| match v {
            Some(Val::Int(i)) => Some(*i),
            _ => None,
        };
        let mut out: Vec<RemoteTable> = Vec::new();
        for r in &rows {
            let (Some(t), Some(c), Some(dt)) = (text(r.first()), text(r.get(1)), text(r.get(2))) else { continue };
            let ty = pg_type(&dt.to_lowercase(), int(r.get(3)), int(r.get(4)), int(r.get(5)), int(r.get(6)));
            match out.last_mut() {
                Some(last) if last.name == t => last.columns.push((c, ty)),
                _ => out.push(RemoteTable {
                    reference: format!("{}.{}", SqlServer::ident(&schema), SqlServer::ident(&t)),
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

#[supabase_wrappers::wrappers_fdw(
    version = "0.1.0",
    author = "ontological-studio",
    website = "https://learn.microsoft.com/sql/",
    error_type = "OgError"
)]
pub struct OgSqlserverFdw {
    inner: SqlFdw<SqlServerSource>,
}

crate::sql_fdw_impl!(OgSqlserverFdw, SqlServerSource);

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn types() {
        assert_eq!(pg_type("nvarchar", Some(-1), None, None, None), "text");
        assert_eq!(pg_type("nvarchar", Some(50), None, None, None), "varchar(50)");
        assert_eq!(pg_type("decimal", None, Some(10), Some(2), None), "numeric(10, 2)");
        assert_eq!(pg_type("datetime2", None, None, None, Some(7)), "timestamp(6) without time zone");
        assert_eq!(pg_type("float", None, Some(53), None, None), "double precision");
    }
    #[test]
    fn limit() {
        assert_eq!(SqlServer::limit("SELECT [a] FROM [t]", 5), "SELECT TOP (5) [a] FROM [t]");
    }
}
