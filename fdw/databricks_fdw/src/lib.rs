//! databricks_fdw — Databricks SQL warehouse as PostgreSQL foreign tables.
//!
//! Talks to the warehouse through the SQL Statement Execution API (`/api/2.0/sql/statements`,
//! personal access token) — plain HTTPS, so no ODBC/JDBC driver is needed next to PostgreSQL.
//! Built on supabase-wrappers, which hands us the pushable parts of a query:
//!
//! - `WHERE` (=, <>, <, >, <=, >=, LIKE, IS [NOT] NULL, IN), `ORDER BY`, `LIMIT/OFFSET`
//! - `COUNT/SUM/AVG/MIN/MAX` with `GROUP BY` — so `count(*)` over a billion rows is one row on the wire
//!
//! Everything pushed is also re-checked locally (the framework keeps the scan clauses), so an
//! operator we do not push only costs transfer, never correctness.
//!
//! ```sql
//! CREATE SERVER dbx FOREIGN DATA WRAPPER databricks_fdw
//!   OPTIONS (host 'dbc-xxxx.cloud.databricks.com', warehouse_id 'abcd1234', catalog 'telecom_kr_100m');
//! CREATE USER MAPPING FOR PUBLIC SERVER dbx OPTIONS (user 'token', password 'dapi…');
//! IMPORT FOREIGN SCHEMA src_gis FROM SERVER dbx INTO kr_gis;      -- or 'catalog.schema'
//! ```
//!
//! Server options: `host` (name, or a full `http(s)://…` base URL), `warehouse_id` or `http_path`
//! (`/sql/1.0/warehouses/<id>`), `catalog`, optional `wait_timeout` (seconds, 5–50), `inline_limit`
//! (rows; a query with a smaller LIMIT, and every aggregate, is answered inline instead of through
//! presigned links). Token: user mapping `password` (or `token`), else server option `token`.
//! Table options: `table` — the remote name, already quoted (`` `cat`.`schema`.`tbl` ``).
//!
//! Joins of tables on the same server, and GROUP BY/aggregates over such a join, are sent as one
//! statement too (`pushdown.rs`), and so is a single table's WHERE the framework cannot send (an
//! OR, a comparison of two columns); EXPLAIN VERBOSE shows it as `Remote SQL`.
//!
//! `databricks_fdw_remote_query(server, sql)` runs one read-only statement whole on the warehouse
//! (`remote.rs`) — for a caller that translated a query whose tables are all on that server.

use pgrx::pg_sys;
use pgrx::pg_sys::panic::ErrorReport;
use pgrx::prelude::*;
use pgrx::{AnyNumeric, IntoDatum, JsonB, PgSqlErrorCode};
use serde_json::{json, Value};
use std::cell::RefCell;
use std::collections::{HashMap, VecDeque};
use std::ffi::{CStr, CString};
use std::fmt;
use std::time::{Duration, Instant};
use supabase_wrappers::prelude::*;

mod pushdown;
mod remote;

#[pg_guard]
pub extern "C-unwind" fn _PG_init() {
    pushdown::define_gucs();
}

pgrx::pg_module_magic!();

pgrx::extension_sql!(
    r#"
CREATE FOREIGN DATA WRAPPER databricks_fdw HANDLER databricks_fdw_handler VALIDATOR databricks_fdw_validator;
COMMENT ON FOREIGN DATA WRAPPER databricks_fdw IS 'Databricks SQL warehouse (Statement Execution API)';
"#,
    name = "databricks_fdw_create",
    finalize
);

// ------------------------------------------------------------------------------------------- errors
pub enum DbxError {
    Option(String),
    Http(String),
    Api(String),
    Value(String),
}

impl fmt::Display for DbxError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            DbxError::Option(m) => write!(f, "option: {m}"),
            DbxError::Http(m) => write!(f, "http: {m}"),
            DbxError::Api(m) => write!(f, "databricks: {m}"),
            DbxError::Value(m) => write!(f, "value: {m}"),
        }
    }
}

impl From<DbxError> for ErrorReport {
    fn from(e: DbxError) -> Self {
        ErrorReport::new(PgSqlErrorCode::ERRCODE_FDW_ERROR, format!("databricks_fdw {e}"), "")
    }
}

type R<T> = Result<T, DbxError>;

// ------------------------------------------------------------------------------------------- SQL text
fn qi(name: &str) -> String {
    format!("`{}`", name.replace('`', "``"))
}

fn qs(s: &str) -> String {
    // Databricks string literals treat backslash as an escape character
    format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'"))
}

fn datum_text(f: unsafe fn(pg_sys::FunctionCallInfo) -> pg_sys::Datum, d: pg_sys::Datum) -> String {
    unsafe {
        let out = pgrx::fcinfo::direct_function_call_as_datum(f, &[Some(d)]).expect("output function");
        CStr::from_ptr(out.cast_mut_ptr()).to_string_lossy().into_owned()
    }
}

/// A cell as a Databricks SQL literal, or None when it is not something we push.
fn literal(c: &Cell) -> Option<String> {
    Some(match c {
        Cell::Bool(v) => v.to_string(),
        Cell::I8(v) => v.to_string(),
        Cell::I16(v) => v.to_string(),
        Cell::I32(v) => v.to_string(),
        Cell::I64(v) => v.to_string(),
        Cell::F32(v) => format!("CAST({v} AS FLOAT)"),
        Cell::F64(v) => format!("CAST({v} AS DOUBLE)"),
        Cell::Numeric(v) => format!("{v}BD"),
        Cell::String(v) => qs(v),
        Cell::Date(v) => format!("DATE{}", qs(&datum_text(pg_sys::date_out, (*v).into_datum()?))),
        Cell::Timestamp(v) => format!("TIMESTAMP_NTZ{}", qs(&datum_text(pg_sys::timestamp_out, (*v).into_datum()?))),
        Cell::Timestamptz(v) => {
            // microseconds since 2000-01-01 UTC → Unix microseconds: no time-zone text to misread
            let us = (*v).into_datum()?.value() as i64 + 946_684_800_000_000;
            format!("timestamp_micros({us})")
        }
        _ => return None,
    })
}

const OPS: &[&str] = &["=", "<>", "!=", "<", ">", "<=", ">="];

fn deparse_qual(q: &Qual) -> Option<String> {
    let field = qi(&q.field);
    let value = match &q.param {
        Some(p) => p.eval_value.lock().ok()?.clone()?,
        None => q.value.clone(),
    };
    match value {
        Value_::Cell(c) => match q.operator.as_str() {
            "is" | "is not" => match &c {
                Cell::String(s) if s == "null" => Some(format!("{field} {} NULL", q.operator.to_uppercase())),
                Cell::Bool(b) => Some(format!("{field} {} {}", q.operator.to_uppercase(), b)),
                _ => None,
            },
            "~~" => Some(format!("{field} LIKE {}", literal(&c)?)),
            "!~~" => Some(format!("{field} NOT LIKE {}", literal(&c)?)),
            op if OPS.contains(&op) => Some(format!("{field} {op} {}", literal(&c)?)),
            _ => None,
        },
        Value_::Array(cells) if q.use_or && q.operator == "=" => {
            let vals: Option<Vec<String>> = cells.iter().map(literal).collect();
            Some(format!("{field} IN ({})", vals?.join(", ")))
        }
        _ => None,
    }
}

use supabase_wrappers::interface::Value as Value_;

fn where_clause(quals: &[Qual]) -> String {
    let parts: Vec<String> = quals.iter().filter_map(deparse_qual).collect();
    if parts.is_empty() {
        String::new()
    } else {
        format!(" WHERE {}", parts.join(" AND "))
    }
}

// ------------------------------------------------------------------------------------------- values
fn input<T: FromDatum>(f: unsafe fn(pg_sys::FunctionCallInfo) -> pg_sys::Datum, s: &str) -> R<T> {
    let c = CString::new(s).map_err(|e| DbxError::Value(e.to_string()))?;
    unsafe {
        pgrx::fcinfo::direct_function_call::<T>(
            f,
            &[c.as_c_str().into_datum(), pg_sys::InvalidOid.into_datum(), (-1i32).into_datum()],
        )
    }
    .ok_or_else(|| DbxError::Value(format!("cannot read '{s}'")))
}

fn json_list(s: &str) -> R<Vec<Value>> {
    match serde_json::from_str::<Value>(s) {
        Ok(Value::Array(a)) => Ok(a),
        _ => Err(DbxError::Value(format!("not a JSON array: {s}"))),
    }
}

fn as_text(v: &Value) -> Option<String> {
    match v {
        Value::Null => None,
        Value::String(s) => Some(s.clone()),
        other => Some(other.to_string()),
    }
}

/// One JSON_ARRAY value (Databricks sends every value as a string, or null) as a cell of `oid`.
fn to_cell(v: &Value, oid: pg_sys::Oid) -> R<Option<Cell>> {
    let Some(s) = as_text(v) else { return Ok(None) };
    let bad = |e: &dyn fmt::Display| DbxError::Value(format!("'{s}': {e}"));
    Ok(Some(match oid {
        pg_sys::BOOLOID => Cell::Bool(matches!(s.as_str(), "true" | "1" | "TRUE" | "True")),
        pg_sys::INT2OID => Cell::I16(s.parse().map_err(|e| bad(&e))?),
        pg_sys::INT4OID => Cell::I32(s.parse().map_err(|e| bad(&e))?),
        pg_sys::INT8OID => Cell::I64(s.parse().map_err(|e| bad(&e))?),
        pg_sys::FLOAT4OID => Cell::F32(s.parse().map_err(|e| bad(&e))?),
        pg_sys::FLOAT8OID => Cell::F64(s.parse().map_err(|e| bad(&e))?),
        pg_sys::NUMERICOID => Cell::Numeric(AnyNumeric::try_from(s.as_str()).map_err(|e| bad(&e))?),
        pg_sys::DATEOID => Cell::Date(input(pg_sys::date_in, &s)?),
        pg_sys::TIMESTAMPOID => Cell::Timestamp(input(pg_sys::timestamp_in, &s)?),
        pg_sys::TIMESTAMPTZOID => Cell::Timestamptz(input(pg_sys::timestamptz_in, &s)?),
        pg_sys::JSONBOID | pg_sys::JSONOID => {
            Cell::Json(JsonB(serde_json::from_str(&s).unwrap_or(Value::String(s.clone()))))
        }
        pg_sys::INT2ARRAYOID => Cell::I16Array(json_list(&s)?.iter().map(|x| as_text(x).and_then(|t| t.parse().ok())).collect()),
        pg_sys::INT4ARRAYOID => Cell::I32Array(json_list(&s)?.iter().map(|x| as_text(x).and_then(|t| t.parse().ok())).collect()),
        pg_sys::INT8ARRAYOID => Cell::I64Array(json_list(&s)?.iter().map(|x| as_text(x).and_then(|t| t.parse().ok())).collect()),
        pg_sys::FLOAT8ARRAYOID => Cell::F64Array(json_list(&s)?.iter().map(|x| as_text(x).and_then(|t| t.parse().ok())).collect()),
        pg_sys::BOOLARRAYOID => Cell::BoolArray(json_list(&s)?.iter().map(|x| as_text(x).map(|t| t == "true")).collect()),
        pg_sys::TEXTARRAYOID | pg_sys::VARCHARARRAYOID => Cell::StringArray(json_list(&s)?.iter().map(as_text).collect()),
        _ => Cell::String(s),
    }))
}

/// Databricks column type (information_schema `full_data_type`) → PostgreSQL type.
fn pg_type(t: &str) -> String {
    let t = t.trim().to_ascii_lowercase();
    let base = t.split(['(', '<']).next().unwrap_or("").trim();
    match base {
        "string" | "varchar" | "char" => "text".into(),
        "tinyint" | "byte" | "smallint" | "short" => "smallint".into(),
        "int" | "integer" => "integer".into(),
        "bigint" | "long" => "bigint".into(),
        "float" | "real" => "real".into(),
        "double" => "double precision".into(),
        "decimal" | "dec" | "numeric" => {
            if t.contains('(') { t.replacen("decimal", "numeric", 1).replacen("dec(", "numeric(", 1) } else { "numeric".into() }
        }
        "boolean" => "boolean".into(),
        "date" => "date".into(),
        "timestamp" | "timestamp_ltz" => "timestamp with time zone".into(),
        "timestamp_ntz" => "timestamp without time zone".into(),
        "array" => {
            let inner = t.trim_start_matches("array<").trim_end_matches('>');
            match pg_type(inner).as_str() {
                ty @ ("smallint" | "integer" | "bigint" | "double precision" | "boolean" | "text") => format!("{ty}[]"),
                _ => "jsonb".into(),
            }
        }
        "map" | "struct" | "variant" | "object" => "jsonb".into(),
        _ => "text".into(),
    }
}

// ------------------------------------------------------------------------------------------- HTTP client
struct Client {
    base: String,
    token: String,
    warehouse: String,
    wait: u64,
}

/// How long a connection may sit unused and still be used again. Below the idle limits of the
/// warehouse front end and of the NAT/firewalls on the way: one of those drops a connection
/// without telling us, and a request on it would hang until the read timeout.
const IDLE_MAX: Duration = Duration::from_secs(180);

thread_local! {
    /// This backend's HTTP agent and when it last finished a request. The agent keeps one
    /// connection per host open; a new agent per scan paid for TCP + TLS on every statement
    /// (about half a second to a warehouse abroad), and again for the result store. Nothing of
    /// a user is in it — the token goes with each request — so roles can share it.
    static AGENT: RefCell<Option<(ureq::Agent, Instant)>> = const { RefCell::new(None) };
}

fn new_agent() -> ureq::Agent {
    let a = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(15))
        .timeout_read(Duration::from_secs(120))
        .build();
    AGENT.with(|c| *c.borrow_mut() = Some((a.clone(), Instant::now())));
    a
}

/// The kept agent, or a new one when there is none or it sat unused too long; true = kept.
fn agent() -> (ureq::Agent, bool) {
    let kept = AGENT.with(|c| c.borrow().as_ref().filter(|(_, t)| t.elapsed() < IDLE_MAX).map(|(a, _)| a.clone()));
    match kept {
        Some(a) => (a, true),
        None => (new_agent(), false),
    }
}

/// The connection broke before an answer came (not a timeout, not an HTTP status).
fn broken(r: &Result<ureq::Response, ureq::Error>) -> bool {
    use std::error::Error;
    use std::io::ErrorKind::{TimedOut, WouldBlock};
    let Err(ureq::Error::Transport(t)) = r else { return false };
    t.kind() == ureq::ErrorKind::Io
        && !t
            .source()
            .and_then(|e| e.downcast_ref::<std::io::Error>())
            .is_some_and(|e| matches!(e.kind(), TimedOut | WouldBlock))
}

/// One request on the kept connection. If the other side had closed it, once more on a new one:
/// every statement sent here is read-only, so sending it twice changes nothing.
fn request(send: impl Fn(&ureq::Agent) -> Result<ureq::Response, ureq::Error>) -> R<Value> {
    let (a, kept) = agent();
    let mut r = send(&a);
    if kept && broken(&r) {
        r = send(&new_agent());
    }
    let v = read(r);
    AGENT.with(|c| {
        if let Some((_, t)) = c.borrow_mut().as_mut() {
            *t = Instant::now();
        }
    });
    v
}

impl Client {
    /// The client for a server's options and the current user's mapping.
    fn of(o: &HashMap<String, String>, server_oid: pg_sys::Oid) -> R<Self> {
        let host = o.get("host").ok_or_else(|| DbxError::Option("server option 'host' is required".into()))?;
        let base = if host.starts_with("http://") || host.starts_with("https://") {
            host.trim_end_matches('/').to_string()
        } else {
            let port = o.get("port").filter(|p| p.as_str() != "443").map(|p| format!(":{p}")).unwrap_or_default();
            format!("https://{}{}", host.trim_end_matches('/'), port)
        };
        let warehouse = o
            .get("warehouse_id")
            .cloned()
            .or_else(|| o.get("http_path").and_then(|p| p.trim_end_matches('/').rsplit('/').next().map(String::from)))
            .ok_or_else(|| DbxError::Option("server option 'warehouse_id' (or 'http_path') is required".into()))?;
        let um = user_mapping(server_oid);
        let token = um
            .get("password")
            .or_else(|| um.get("token"))
            .or_else(|| o.get("token"))
            .cloned()
            .unwrap_or_default();
        let wait = o.get("wait_timeout").and_then(|w| w.parse::<u64>().ok()).unwrap_or(30).clamp(5, 50);
        Ok(Client { base, token, warehouse, wait })
    }

    fn post(&self, path: &str, body: Value) -> R<Value> {
        let (url, auth) = (format!("{}{}", self.base, path), format!("Bearer {}", self.token));
        request(|a| a.post(&url).set("Authorization", &auth).send_json(&body))
    }
    fn get(&self, path: &str) -> R<Value> {
        let (url, auth) = (format!("{}{}", self.base, path), format!("Bearer {}", self.token));
        request(|a| a.get(&url).set("Authorization", &auth).call())
    }
    /// presigned link: no Authorization header (the cloud store refuses it)
    fn get_external(&self, url: &str) -> R<Value> {
        request(|a| a.get(url).call())
    }

    /// Runs `sql` and returns the first result page (status SUCCEEDED).
    fn execute(&self, sql: &str, inline: bool) -> R<Value> {
        self.execute_waiting(sql, inline, self.wait)
    }

    /// `execute`, holding the first request at most `wait` seconds (5–50). A query cancel is
    /// only seen between polls, so a shorter first wait answers statement_timeout sooner.
    fn execute_waiting(&self, sql: &str, inline: bool, wait: u64) -> R<Value> {
        let mut resp = self.post(
            "/api/2.0/sql/statements",
            json!({
                "statement": sql,
                "warehouse_id": self.warehouse,
                "wait_timeout": format!("{}s", wait.clamp(5, 50)),
                "on_wait_timeout": "CONTINUE",
                "disposition": if inline { "INLINE" } else { "EXTERNAL_LINKS" },
                "format": "JSON_ARRAY",
            }),
        )?;
        let id = resp["statement_id"].as_str().unwrap_or_default().to_string();
        // A query cancelled here (statement_timeout, pg_cancel_backend) leaves this frame by
        // unwinding; the warehouse statement is cancelled too instead of running on.
        let mut guard = CancelOnDrop { client: self, id: id.clone(), armed: true };
        let start = Instant::now();
        let mut pause = 100u64;
        loop {
            let state = resp["status"]["state"].as_str().unwrap_or("").to_string();
            match state.as_str() {
                "SUCCEEDED" => {
                    guard.armed = false;
                    return Ok(resp);
                }
                "PENDING" | "RUNNING" => {
                    pgrx::check_for_interrupts!();
                    if start.elapsed() > Duration::from_secs(3600) {
                        let _ = self.post(&format!("/api/2.0/sql/statements/{id}/cancel"), json!({}));
                        return Err(DbxError::Api(format!("statement {id} still running after an hour")));
                    }
                    std::thread::sleep(Duration::from_millis(pause));
                    pause = (pause * 2).min(2000);
                    resp = self.get(&format!("/api/2.0/sql/statements/{id}"))?;
                }
                _ => {
                    guard.armed = false;
                    let msg = resp["status"]["error"]["message"].as_str().unwrap_or("").to_string();
                    return Err(DbxError::Api(format!("{state}: {msg}\n  SQL: {sql}")));
                }
            }
        }
    }
}

struct CancelOnDrop<'a> {
    client: &'a Client,
    id: String,
    armed: bool,
}

impl Drop for CancelOnDrop<'_> {
    fn drop(&mut self) {
        if self.armed && !self.id.is_empty() {
            let _ = self.client.post(&format!("/api/2.0/sql/statements/{}/cancel", self.id), json!({}));
        }
    }
}

fn read(r: Result<ureq::Response, ureq::Error>) -> R<Value> {
    match r {
        Ok(resp) => resp.into_json::<Value>().map_err(|e| DbxError::Http(e.to_string())),
        Err(ureq::Error::Status(code, resp)) => {
            let body = resp.into_string().unwrap_or_default();
            let msg = serde_json::from_str::<Value>(&body)
                .ok()
                .and_then(|v| v["message"].as_str().map(String::from))
                .unwrap_or(body);
            Err(DbxError::Api(format!("HTTP {code}: {msg}")))
        }
        Err(e) => Err(DbxError::Http(e.to_string())),
    }
}

/// Options of the current user's mapping for a server (`password`/`token`/`user`).
fn user_mapping(server_oid: pg_sys::Oid) -> HashMap<String, String> {
    let mut out = HashMap::new();
    unsafe {
        let um = pg_sys::GetUserMapping(pg_sys::GetUserId(), server_oid);
        if um.is_null() {
            return out;
        }
        let opts = (*um).options;
        pgrx::memcx::current_context(|mcx| {
            if let Some(list) = pgrx::list::List::<*mut core::ffi::c_void>::downcast_ptr_in_memcx(opts, mcx) {
                for p in list.iter() {
                    let def = *p as *mut pg_sys::DefElem;
                    let name = CStr::from_ptr((*def).defname).to_string_lossy().into_owned();
                    let val = CStr::from_ptr(pg_sys::defGetString(def)).to_string_lossy().into_owned();
                    out.insert(name, val);
                }
            }
        });
    }
    out
}

// ------------------------------------------------------------------------------------------- the FDW
#[wrappers_fdw(
    version = "0.1.0",
    author = "ontological-studio",
    website = "https://docs.databricks.com/api/workspace/statementexecution",
    error_type = "DbxError"
)]
pub struct DatabricksFdw {
    client: Client,
    catalog: Option<String>,
    inline_limit: i64,
    cols: Vec<(String, pg_sys::Oid)>,
    buf: VecDeque<Vec<Value>>,
    next: Option<String>,
    statement: Option<String>,
}

impl DatabricksFdw {
    fn table(options: &HashMap<String, String>) -> R<String> {
        options
            .get("table")
            .or_else(|| options.get("object"))
            .cloned()
            .ok_or_else(|| DbxError::Option("foreign table option 'table' is required".into()))
    }

    fn run(&mut self, sql: String, inline: bool) -> R<()> {
        self.buf.clear();
        self.next = None;
        let resp = self.client.execute(&sql, inline)?;
        self.statement = Some(sql);
        self.take(&resp["result"])
    }

    /// Buffer one result page — inline rows or the rows behind its presigned links.
    fn take(&mut self, page: &Value) -> R<()> {
        if let Some(rows) = page["data_array"].as_array() {
            self.buf.extend(rows.iter().map(|r| r.as_array().cloned().unwrap_or_default()));
            self.next = page["next_chunk_internal_link"].as_str().map(String::from);
        } else if let Some(links) = page["external_links"].as_array() {
            self.next = None;
            for l in links {
                if let Some(url) = l["external_link"].as_str() {
                    if let Value::Array(rows) = self.client.get_external(url)? {
                        self.buf.extend(rows.into_iter().map(|r| match r {
                            Value::Array(a) => a,
                            _ => Vec::new(),
                        }));
                    }
                }
                self.next = l["next_chunk_internal_link"].as_str().map(String::from);
            }
        } else {
            self.next = None;
        }
        Ok(())
    }
}

impl ForeignDataWrapper<DbxError> for DatabricksFdw {
    fn new(server: ForeignServer) -> R<Self> {
        let o = &server.options;
        let client = Client::of(o, server.server_oid)?;
        Ok(Self {
            client,
            catalog: o.get("catalog").cloned(),
            inline_limit: o.get("inline_limit").and_then(|v| v.parse().ok()).unwrap_or(10_000),
            cols: Vec::new(),
            buf: VecDeque::new(),
            next: None,
            statement: None,
        })
    }

    fn get_rel_size(
        quals: &[Qual],
        _columns: &[Column],
        _sorts: &[Sort],
        limit: &Option<Limit>,
        options: &HashMap<String, String>,
    ) -> R<(i64, i32)> {
        // remote tables are large; a table may say how large with option `rows`
        let mut rows: f64 = options.get("rows").and_then(|r| r.parse().ok()).unwrap_or(1_000_000.0);
        for q in quals {
            rows /= if q.operator == "=" { 100.0 } else { 3.0 };
        }
        if let Some(l) = limit {
            rows = rows.min((l.count + l.offset) as f64);
        }
        Ok((rows.max(1.0) as i64, 64))
    }

    fn begin_scan(
        &mut self,
        quals: &[Qual],
        columns: &[Column],
        sorts: &[Sort],
        limit: &Option<Limit>,
        options: &HashMap<String, String>,
    ) -> R<()> {
        let table = Self::table(options)?;
        self.cols = columns.iter().map(|c| (c.name.clone(), c.type_oid)).collect();
        let list = if columns.is_empty() {
            "1".to_string()
        } else {
            columns.iter().map(|c| qi(&c.name)).collect::<Vec<_>>().join(", ")
        };
        let mut sql = format!("SELECT {list} FROM {table}{}", where_clause(quals));
        if !sorts.is_empty() {
            let s: Vec<String> = sorts
                .iter()
                .map(|s| {
                    format!(
                        "{} {} NULLS {}",
                        qi(&s.field),
                        if s.reversed { "DESC" } else { "ASC" },
                        if s.nulls_first { "FIRST" } else { "LAST" }
                    )
                })
                .collect();
            sql.push_str(&format!(" ORDER BY {}", s.join(", ")));
        }
        let mut inline = false;
        // a qual we cannot say in Databricks SQL is only checked here, after the source has
        // already stopped at LIMIT rows — then the LIMIT must not go
        let all_quals_sent = quals.iter().all(|q| deparse_qual(q).is_some());
        if let Some(l) = limit.as_ref().filter(|_| all_quals_sent) {
            // PostgreSQL's Limit node above the scan still skips the OFFSET rows itself, so
            // the source returns them too (LIMIT 5 OFFSET 3 came back as 2 rows when the
            // OFFSET was also sent)
            sql.push_str(&format!(" LIMIT {}", l.count.saturating_add(l.offset)));
            inline = l.count + l.offset <= self.inline_limit;
        }
        self.run(sql, inline)
    }

    fn iter_scan(&mut self, row: &mut Row) -> R<Option<()>> {
        while self.buf.is_empty() {
            let Some(link) = self.next.take() else { return Ok(None) };
            pgrx::check_for_interrupts!();
            let page = self.client.get(&link)?;
            self.take(&page)?;
        }
        let Some(vals) = self.buf.pop_front() else { return Ok(None) };
        for (i, (name, oid)) in self.cols.iter().enumerate() {
            let cell = match vals.get(i) {
                Some(v) => to_cell(v, *oid)?,
                None => None,
            };
            row.push(name, cell);
        }
        Ok(Some(()))
    }

    fn re_scan(&mut self) -> R<()> {
        if let Some(sql) = self.statement.clone() {
            self.run(sql, false)?;
        }
        Ok(())
    }

    fn end_scan(&mut self) -> R<()> {
        self.buf.clear();
        self.next = None;
        Ok(())
    }

    fn supported_aggregates() -> Vec<AggregateKind> {
        vec![
            AggregateKind::Count,
            AggregateKind::CountColumn,
            AggregateKind::Sum,
            AggregateKind::Avg,
            AggregateKind::Min,
            AggregateKind::Max,
        ]
    }

    fn supports_group_by() -> bool {
        true
    }

    fn qual_pushable(qual: &Qual) -> bool {
        deparse_qual(qual).is_some()
    }

    fn begin_aggregate_scan(
        &mut self,
        aggregates: &[supabase_wrappers::interface::Aggregate],
        group_by: &[Column],
        quals: &[Qual],
        options: &HashMap<String, String>,
    ) -> R<()> {
        let table = Self::table(options)?;
        let mut items: Vec<String> = group_by.iter().map(|c| qi(&c.name)).collect();
        self.cols = group_by.iter().map(|c| (c.name.clone(), c.type_oid)).collect();
        for a in aggregates {
            let arg = match (&a.kind, &a.column) {
                (AggregateKind::Count, _) => "*".to_string(),
                (_, Some(c)) => format!("{}{}", if a.distinct { "DISTINCT " } else { "" }, qi(&c.name)),
                (_, None) => "*".to_string(),
            };
            items.push(format!("{}({arg}) AS {}", a.kind.sql_name(), qi(&a.alias)));
            self.cols.push((a.alias.clone(), a.type_oid));
        }
        let mut sql = format!("SELECT {} FROM {table}{}", items.join(", "), where_clause(quals));
        if !group_by.is_empty() {
            sql.push_str(&format!(" GROUP BY {}", group_by.iter().map(|c| qi(&c.name)).collect::<Vec<_>>().join(", ")));
        }
        self.run(sql, true)
    }

    fn import_foreign_schema(&mut self, stmt: ImportForeignSchemaStmt) -> R<Vec<String>> {
        let (catalog, schema) = match stmt.remote_schema.split_once('.') {
            Some((c, s)) => (c.to_string(), s.to_string()),
            None => (
                self.catalog
                    .clone()
                    .ok_or_else(|| DbxError::Option("name the catalog: server option 'catalog' or 'catalog.schema'".into()))?,
                stmt.remote_schema.clone(),
            ),
        };
        let sql = format!(
            "SELECT table_name, column_name, full_data_type FROM {}.information_schema.columns \
             WHERE table_schema = {} ORDER BY table_name, ordinal_position",
            qi(&catalog),
            qs(&schema)
        );
        self.cols = vec![("t".into(), pg_sys::TEXTOID), ("c".into(), pg_sys::TEXTOID), ("ty".into(), pg_sys::TEXTOID)];
        self.run(sql, true)?;
        let mut rows = Vec::new();
        loop {
            while let Some(r) = self.buf.pop_front() {
                rows.push(r);
            }
            match self.next.take() {
                Some(link) => {
                    let page = self.client.get(&link)?;
                    self.take(&page)?;
                }
                None => break,
            }
        }
        let mut tables: Vec<(String, Vec<(String, String)>)> = Vec::new();
        for r in rows {
            let (Some(t), Some(c), Some(ty)) = (r.first().and_then(as_text), r.get(1).and_then(as_text), r.get(2).and_then(as_text))
            else {
                continue;
            };
            match tables.last_mut() {
                Some((name, cols)) if *name == t => cols.push((c, ty)),
                _ => tables.push((t, vec![(c, ty)])),
            }
        }
        let wanted = |t: &str| match stmt.list_type {
            ImportSchemaType::FdwImportSchemaAll => true,
            ImportSchemaType::FdwImportSchemaLimitTo => stmt.table_list.iter().any(|x| x == t),
            ImportSchemaType::FdwImportSchemaExcept => !stmt.table_list.iter().any(|x| x == t),
        };
        let pq = |s: &str| format!("\"{}\"", s.replace('"', "\"\""));
        let pl = |s: &str| format!("'{}'", s.replace('\'', "''"));
        Ok(tables
            .into_iter()
            .filter(|(t, _)| wanted(t))
            .map(|(t, cols)| {
                let defs: Vec<String> = cols.iter().map(|(c, ty)| format!("{} {}", pq(c), pg_type(ty))).collect();
                let remote = format!("{}.{}.{}", qi(&catalog), qi(&schema), qi(&t));
                format!(
                    "CREATE FOREIGN TABLE IF NOT EXISTS {}.{} ({}) SERVER {} OPTIONS (table {})",
                    pq(&stmt.local_schema),
                    pq(&t),
                    defs.join(", "),
                    pq(&stmt.server_name),
                    pl(&remote)
                )
            })
            .collect())
    }

    fn fdw_routine_hook(routine: &mut supabase_wrappers::FdwRoutine<pgrx::AllocatedByRust>) {
        pushdown::install(routine);
    }

    fn validator(_options: Vec<Option<String>>, _catalog: Option<pg_sys::Oid>) -> R<()> {
        Ok(())
    }
}

#[cfg(test)]
pub mod pg_test {
    pub fn setup(_options: Vec<&str>) {}
    pub fn postgresql_conf_options() -> Vec<&'static str> {
        vec![]
    }
}
