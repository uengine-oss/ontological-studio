//! What every connector shares: errors, server/user-mapping options, remote names of local
//! columns, values → cells, and the `CREATE FOREIGN TABLE` statements of an import.

use pgrx::pg_sys;
use pgrx::pg_sys::panic::ErrorReport;
use pgrx::prelude::*;
use pgrx::{AnyNumeric, IntoDatum, JsonB, PgSqlErrorCode};
use serde_json::Value;
use std::collections::HashMap;
use std::ffi::{CStr, CString};
use std::fmt;
use supabase_wrappers::prelude::*;

// ------------------------------------------------------------------------------------------- errors
pub enum OgError {
    Option(String),
    Http(String),
    Remote(String),
    Value(String),
}

impl fmt::Display for OgError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            OgError::Option(m) => write!(f, "option: {m}"),
            OgError::Http(m) => write!(f, "connection: {m}"),
            OgError::Remote(m) => write!(f, "source: {m}"),
            OgError::Value(m) => write!(f, "value: {m}"),
        }
    }
}

impl From<OgError> for ErrorReport {
    fn from(e: OgError) -> Self {
        ErrorReport::new(PgSqlErrorCode::ERRCODE_FDW_ERROR, format!("og_connectors {e}"), "")
    }
}

pub type R<T> = Result<T, OgError>;

pub fn opt_err(m: impl Into<String>) -> OgError {
    OgError::Option(m.into())
}

/// A required server option.
pub fn need<'a>(o: &'a HashMap<String, String>, k: &str) -> R<&'a String> {
    o.get(k).filter(|v| !v.is_empty()).ok_or_else(|| opt_err(format!("server option '{k}' is required")))
}

// ------------------------------------------------------------------------------------------- options
/// Options of the current user's mapping for a server (`user`/`password`/`token`).
pub fn user_mapping(server_oid: pg_sys::Oid) -> HashMap<String, String> {
    let mut out = HashMap::new();
    unsafe {
        let um = pg_sys::GetUserMapping(pg_sys::GetUserId(), server_oid);
        if um.is_null() {
            return out;
        }
        defelems_into((*um).options, &mut out);
    }
    password_from_file(&mut out);
    out
}

/// A mapping's `password_file` stands for its `password`: the file's content without its final
/// line break. The data fabric writes the mapping that way for a datasource whose secret is a
/// reference (`credentials: 'keychain:…'` / `'vault:…'`) — the application keeping the secret writes
/// the file while it runs, so the catalog holds only the path. A file that cannot be read is an
/// error, not an empty password.
pub fn password_from_file(o: &mut HashMap<String, String>) {
    if o.contains_key("password") {
        return;
    }
    let Some(path) = o.get("password_file").cloned() else { return };
    match std::fs::read_to_string(&path) {
        Ok(s) => {
            o.insert("password".into(), s.trim_end_matches(['\r', '\n']).to_string());
        }
        Err(e) => pgrx::error!("could not read password file \"{path}\": {e}"),
    }
}

unsafe fn defelems_into(list: *mut pg_sys::List, out: &mut HashMap<String, String>) {
    if list.is_null() {
        return;
    }
    pgrx::memcx::current_context(|mcx| {
        if let Some(list) = pgrx::list::List::<*mut core::ffi::c_void>::downcast_ptr_in_memcx(list, mcx) {
            for p in list.iter() {
                let def = *p as *mut pg_sys::DefElem;
                let name = CStr::from_ptr((*def).defname).to_string_lossy().into_owned();
                let val = CStr::from_ptr(pg_sys::defGetString(def)).to_string_lossy().into_owned();
                out.insert(name, val);
            }
        }
    });
}

/// Server options merged with the user mapping's (`user`, `password`, ...) — the mapping wins.
pub fn connection_options(server: &ForeignServer) -> HashMap<String, String> {
    let mut o = server.options.clone();
    o.extend(user_mapping(server.server_oid));
    o
}

/// How a foreign table's columns are named and treated at the source, from each column's options:
/// `column_name` (an import sets it where the local name had to differ: case, characters
/// PostgreSQL names do not like, nesting) and `pushdown 'false'` (never filtered or sorted at the
/// source — an Elasticsearch `text` field compares by its analysis, not by value).
#[derive(Default)]
pub struct Names {
    pub remote: HashMap<String, String>,
    pub local_only: Vec<String>,
}

impl Names {
    pub fn of(&self, local: &str) -> String {
        self.remote.get(local).cloned().unwrap_or_else(|| local.to_string())
    }
    pub fn pushable(&self, local: &str) -> bool {
        !self.local_only.iter().any(|c| c == local)
    }
}

pub fn remote_columns(options: &HashMap<String, String>) -> Names {
    let mut out = Names::default();
    let Some(relid) = options.get("wrappers.ftable_oid").and_then(|v| v.parse::<u32>().ok()) else {
        return out;
    };
    let relid = pg_sys::Oid::from(relid);
    unsafe {
        for attnum in 1..=1600i16 {
            let name = pg_sys::get_attname(relid, attnum, true);
            if name.is_null() {
                break;
            }
            let local = CStr::from_ptr(name).to_string_lossy().into_owned();
            let mut opts = HashMap::new();
            defelems_into(pg_sys::GetForeignColumnOptions(relid, attnum), &mut opts);
            if let Some(remote) = opts.remove("column_name") {
                out.remote.insert(local.clone(), remote);
            }
            if opts.get("pushdown").map(|v| v == "false" || v == "off").unwrap_or(false) {
                out.local_only.push(local);
            }
        }
    }
    out
}

/// The remote table of a foreign table (option `table`, already quoted for the source).
pub fn remote_table(options: &HashMap<String, String>) -> R<String> {
    options
        .get("table")
        .or_else(|| options.get("object"))
        .cloned()
        .ok_or_else(|| opt_err("foreign table option 'table' is required"))
}

// ------------------------------------------------------------------------------------------- time
const PG_EPOCH_US: i64 = 946_684_800_000_000; // 2000-01-01 in Unix microseconds
const PG_EPOCH_DAYS: i64 = 10_957;

pub fn cell_timestamptz(unix_us: i64) -> R<Cell> {
    TimestampWithTimeZone::try_from(unix_us - PG_EPOCH_US)
        .map(Cell::Timestamptz)
        .map_err(|e| OgError::Value(format!("timestamp {unix_us}: {e}")))
}

pub fn cell_timestamp(unix_us: i64) -> R<Cell> {
    Timestamp::try_from(unix_us - PG_EPOCH_US)
        .map(Cell::Timestamp)
        .map_err(|e| OgError::Value(format!("timestamp {unix_us}: {e}")))
}

pub fn cell_date(unix_days: i64) -> R<Cell> {
    Date::try_from((unix_days - PG_EPOCH_DAYS) as i32)
        .map(Cell::Date)
        .map_err(|e| OgError::Value(format!("date {unix_days}: {e}")))
}

/// Unix microseconds of a timestamp cell (`timestamp` read as UTC), days of a date cell.
pub fn unix_us(c: &Cell) -> Option<i64> {
    match c {
        Cell::Timestamptz(v) => Some((*v).into_datum()?.value() as i64 + PG_EPOCH_US),
        Cell::Timestamp(v) => Some((*v).into_datum()?.value() as i64 + PG_EPOCH_US),
        Cell::Date(v) => Some(unix_days(c)? * 86_400_000_000).filter(|_| v.is_finite()),
        _ => None,
    }
}

pub fn unix_days(c: &Cell) -> Option<i64> {
    match c {
        Cell::Date(v) if v.is_finite() => Some(pg_sys::DateADT::from(*v) as i64 + PG_EPOCH_DAYS),
        _ => None,
    }
}

/// Days since 1970-01-01 → (year, month, day) (Howard Hinnant's civil_from_days).
fn civil(days: i64) -> (i64, u32, u32) {
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    (if m <= 2 { y + 1 } else { y }, m, d)
}

pub fn iso_date(unix_days: i64) -> String {
    let (y, m, d) = civil(unix_days);
    format!("{y:04}-{m:02}-{d:02}")
}

/// `YYYY-MM-DD HH:MM:SS.ffffff` (sep ' ' or 'T'), no zone.
pub fn iso_datetime(unix_us: i64, sep: char) -> String {
    let days = unix_us.div_euclid(86_400_000_000);
    let rest = unix_us.rem_euclid(86_400_000_000);
    let (s, us) = (rest / 1_000_000, rest % 1_000_000);
    format!("{}{sep}{:02}:{:02}:{:02}.{us:06}", iso_date(days), s / 3600, s / 60 % 60, s % 60)
}

/// RFC 3339 in UTC: `YYYY-MM-DDTHH:MM:SS.ffffffZ`.
pub fn rfc3339(unix_us: i64) -> String {
    format!("{}Z", iso_datetime(unix_us, 'T'))
}

// ------------------------------------------------------------------------------------------- values
fn input<T: FromDatum>(f: unsafe fn(pg_sys::FunctionCallInfo) -> pg_sys::Datum, s: &str) -> R<T> {
    let c = CString::new(s).map_err(|e| OgError::Value(e.to_string()))?;
    let r = PgTryBuilder::new(|| unsafe {
        pgrx::fcinfo::direct_function_call::<T>(
            f,
            &[c.as_c_str().into_datum(), pg_sys::InvalidOid.into_datum(), (-1i32).into_datum()],
        )
    })
    .catch_others(|_| None)
    .execute();
    r.ok_or_else(|| OgError::Value(format!("cannot read '{s}'")))
}

pub fn as_text(v: &Value) -> Option<String> {
    match v {
        Value::Null => None,
        Value::String(s) => Some(s.clone()),
        other => Some(other.to_string()),
    }
}

fn json_list(v: &Value) -> R<Vec<Value>> {
    match v {
        Value::Array(a) => Ok(a.clone()),
        Value::String(s) => match serde_json::from_str::<Value>(s) {
            Ok(Value::Array(a)) => Ok(a),
            _ => Err(OgError::Value(format!("not a list: {s}"))),
        },
        other => Err(OgError::Value(format!("not a list: {other}"))),
    }
}

pub fn bytea_cell(b: &[u8]) -> Cell {
    let v = pgrx::rust_byte_slice_to_bytea(b);
    Cell::Bytea(v.into_pg())
}

/// A text value as a cell of PostgreSQL type `oid`, read by that type's own input function.
pub fn text_cell(s: &str, oid: pg_sys::Oid) -> R<Option<Cell>> {
    let bad = |e: &dyn fmt::Display| OgError::Value(format!("'{s}': {e}"));
    Ok(Some(match oid {
        pg_sys::BOOLOID => Cell::Bool(match s.to_ascii_lowercase().as_str() {
            "true" | "t" | "1" | "yes" | "y" | "on" => true,
            "false" | "f" | "0" | "no" | "n" | "off" => false,
            _ => return Err(OgError::Value(format!("'{s}' is not a boolean"))),
        }),
        pg_sys::INT2OID => Cell::I16(int_of(s).and_then(|v| i16::try_from(v).ok()).ok_or_else(|| bad(&"smallint"))?),
        pg_sys::INT4OID => Cell::I32(int_of(s).and_then(|v| i32::try_from(v).ok()).ok_or_else(|| bad(&"integer"))?),
        pg_sys::INT8OID => Cell::I64(int_of(s).ok_or_else(|| bad(&"bigint"))?),
        pg_sys::FLOAT4OID => Cell::F32(s.trim().parse().map_err(|e| bad(&e))?),
        pg_sys::FLOAT8OID => Cell::F64(s.trim().parse().map_err(|e| bad(&e))?),
        pg_sys::NUMERICOID => Cell::Numeric(AnyNumeric::try_from(s.trim()).map_err(|e| bad(&e))?),
        pg_sys::DATEOID => Cell::Date(input(pg_sys::date_in, s)?),
        pg_sys::TIMEOID => Cell::Time(input(pg_sys::time_in, s)?),
        pg_sys::TIMESTAMPOID => Cell::Timestamp(input(pg_sys::timestamp_in, s)?),
        pg_sys::TIMESTAMPTZOID => Cell::Timestamptz(input(pg_sys::timestamptz_in, s)?),
        pg_sys::UUIDOID => Cell::Uuid(input(pg_sys::uuid_in, s)?),
        pg_sys::JSONBOID => Cell::Json(JsonB(serde_json::from_str(s).unwrap_or_else(|_| Value::String(s.to_string())))),
        // a `json` column keeps text: a Cell::Json would be stored as jsonb's binary form
        pg_sys::JSONOID => Cell::String(match serde_json::from_str::<Value>(s) {
            Ok(_) => s.to_string(),
            Err(_) => Value::String(s.to_string()).to_string(),
        }),
        pg_sys::BYTEAOID => bytea_cell(s.as_bytes()),
        o if is_array(o) => return json_cell(&Value::String(s.to_string()), oid),
        _ => Cell::String(s.to_string()),
    }))
}

/// An integer, also from a float text with no fraction (`3.0`, `1e3`) — JSON sources write those.
fn int_of(s: &str) -> Option<i64> {
    let t = s.trim();
    t.parse::<i64>().ok().or_else(|| {
        let f: f64 = t.parse().ok()?;
        (f.fract() == 0.0 && f.abs() < 9.2e18).then_some(f as i64)
    })
}

fn is_array(oid: pg_sys::Oid) -> bool {
    matches!(
        oid,
        pg_sys::INT2ARRAYOID
            | pg_sys::INT4ARRAYOID
            | pg_sys::INT8ARRAYOID
            | pg_sys::FLOAT4ARRAYOID
            | pg_sys::FLOAT8ARRAYOID
            | pg_sys::BOOLARRAYOID
            | pg_sys::TEXTARRAYOID
            | pg_sys::VARCHARARRAYOID
    )
}

/// A JSON value as a cell of `oid`: lists for array columns, the whole value for json columns,
/// otherwise its text through the type's input.
pub fn json_cell(v: &Value, oid: pg_sys::Oid) -> R<Option<Cell>> {
    if v.is_null() {
        return Ok(None);
    }
    let num = |x: &Value| as_text(x).and_then(|t| int_of(&t));
    let flt = |x: &Value| as_text(x).and_then(|t| t.parse::<f64>().ok());
    Ok(Some(match oid {
        pg_sys::JSONBOID => match v {
            Value::String(s) => Cell::Json(JsonB(serde_json::from_str(s).unwrap_or_else(|_| v.clone()))),
            _ => Cell::Json(JsonB(v.clone())),
        },
        pg_sys::JSONOID => match v {
            Value::String(s) => return text_cell(s, oid),
            _ => Cell::String(v.to_string()),
        },
        pg_sys::INT2ARRAYOID => Cell::I16Array(json_list(v)?.iter().map(|x| num(x).and_then(|n| i16::try_from(n).ok())).collect()),
        pg_sys::INT4ARRAYOID => Cell::I32Array(json_list(v)?.iter().map(|x| num(x).and_then(|n| i32::try_from(n).ok())).collect()),
        pg_sys::INT8ARRAYOID => Cell::I64Array(json_list(v)?.iter().map(num).collect()),
        pg_sys::FLOAT4ARRAYOID => Cell::F32Array(json_list(v)?.iter().map(|x| flt(x).map(|f| f as f32)).collect()),
        pg_sys::FLOAT8ARRAYOID => Cell::F64Array(json_list(v)?.iter().map(flt).collect()),
        pg_sys::BOOLARRAYOID => Cell::BoolArray(
            json_list(v)?.iter().map(|x| x.as_bool().or_else(|| as_text(x).map(|t| t == "true" || t == "1"))).collect(),
        ),
        pg_sys::TEXTARRAYOID | pg_sys::VARCHARARRAYOID => Cell::StringArray(json_list(v)?.iter().map(as_text).collect()),
        pg_sys::BOOLOID if v.is_boolean() => Cell::Bool(v.as_bool().unwrap_or(false)),
        _ => match as_text(v) {
            Some(s) => return text_cell(&s, oid),
            None => return Ok(None),
        },
    }))
}

pub fn is_text_type(oid: pg_sys::Oid) -> bool {
    matches!(oid, pg_sys::TEXTOID | pg_sys::VARCHAROID | pg_sys::BPCHAROID | pg_sys::NAMEOID)
}

// ------------------------------------------------------------------------------------------- import
/// A table of the source as an import found it.
pub struct RemoteTable {
    /// the source's name (the local one is made from it)
    pub name: String,
    /// the `table` option: how the source's SQL names it, quoted for the source
    pub reference: String,
    /// (remote column, PostgreSQL type)
    pub columns: Vec<(String, String)>,
    /// remote columns compared only here (column option `pushdown 'false'`)
    pub local_only: Vec<String>,
    /// more table options (InfluxDB: the database)
    pub options: Vec<(String, String)>,
}

/// A PostgreSQL-friendly name for a source's name: all-upper names (Snowflake, Oracle) fold to
/// lower case, anything but letters, digits and '_' becomes '_'. Tables are always lower case —
/// the fabric's statements name them unquoted.
pub fn local_name(remote: &str, table: bool) -> String {
    let folded = if table || (remote.chars().any(|c| c.is_ascii_alphabetic()) && !remote.chars().any(|c| c.is_ascii_lowercase())) {
        remote.to_lowercase()
    } else {
        remote.to_string()
    };
    let mut s: String = folded.chars().map(|c| if c.is_alphanumeric() || c == '_' { c } else { '_' }).collect();
    if s.is_empty() || s.starts_with(|c: char| c.is_ascii_digit()) {
        s.insert(0, '_');
    }
    s.truncate(63);
    s
}

fn pq(s: &str) -> String {
    format!("\"{}\"", s.replace('"', "\"\""))
}

fn pl(s: &str) -> String {
    format!("'{}'", s.replace('\'', "''"))
}

/// The `CREATE FOREIGN TABLE` statements for the tables of an import that its
/// `LIMIT TO`/`EXCEPT` list keeps (by local or remote name).
pub fn import_statements(stmt: &ImportForeignSchemaStmt, tables: Vec<RemoteTable>) -> Vec<String> {
    let listed = |local: &str, remote: &str| stmt.table_list.iter().any(|x| x == local || x == remote);
    let mut taken: Vec<String> = Vec::new();
    let mut out = Vec::new();
    for t in tables {
        let mut local = local_name(&t.name, true);
        let keep = match stmt.list_type {
            ImportSchemaType::FdwImportSchemaAll => true,
            ImportSchemaType::FdwImportSchemaLimitTo => listed(&local, &t.name),
            ImportSchemaType::FdwImportSchemaExcept => !listed(&local, &t.name),
        };
        if !keep || t.columns.is_empty() {
            continue;
        }
        unique(&mut local, &taken);
        taken.push(local.clone());
        let mut cols_taken: Vec<String> = Vec::new();
        let defs: Vec<String> = t
            .columns
            .iter()
            .map(|(remote, ty)| {
                let mut name = local_name(remote, false);
                unique(&mut name, &cols_taken);
                cols_taken.push(name.clone());
                let mut opts = Vec::new();
                if &name != remote {
                    opts.push(format!("column_name {}", pl(remote)));
                }
                if t.local_only.contains(remote) {
                    opts.push("pushdown 'false'".to_string());
                }
                if opts.is_empty() {
                    format!("{} {ty}", pq(&name))
                } else {
                    format!("{} {ty} OPTIONS ({})", pq(&name), opts.join(", "))
                }
            })
            .collect();
        let more: String = t.options.iter().map(|(k, v)| format!(", {} {}", pq(k), pl(v))).collect();
        out.push(format!(
            "CREATE FOREIGN TABLE IF NOT EXISTS {}.{} ({}) SERVER {} OPTIONS (table {}{more})",
            pq(&stmt.local_schema),
            pq(&local),
            defs.join(", "),
            pq(&stmt.server_name),
            pl(&t.reference)
        ));
    }
    out
}

fn unique(name: &mut String, taken: &[String]) {
    if !taken.iter().any(|t| t == name) {
        return;
    }
    let base = name.clone();
    for i in 2.. {
        let n = format!("{base}_{i}");
        if !taken.iter().any(|t| *t == n) {
            *name = n;
            return;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn civil_dates() {
        assert_eq!(iso_date(0), "1970-01-01");
        assert_eq!(iso_date(19_723), "2024-01-01");
        assert_eq!(iso_date(-1), "1969-12-31");
        assert_eq!(rfc3339(1_704_067_200_000_001), "2024-01-01T00:00:00.000001Z");
        assert_eq!(iso_datetime(-1, ' '), "1969-12-31 23:59:59.999999");
    }

    #[test]
    fn names() {
        assert_eq!(local_name("CUSTOMER_ID", false), "customer_id");
        assert_eq!(local_name("customerId", false), "customerId");
        assert_eq!(local_name("logs-2024.01", true), "logs_2024_01");
        assert_eq!(local_name("Orders", true), "orders");
        assert_eq!(local_name("1st", false), "_1st");
        assert_eq!(local_name("주문", true), "주문");
    }
}
