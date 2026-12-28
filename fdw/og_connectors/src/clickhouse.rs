//! ClickHouse over its HTTP interface (port 8123, or 8443 with TLS; ClickHouse Cloud is 8443).
//! Rows stream as `JSONCompactEachRow`, one line per row, so a large result is never held whole.
//!
//! ```sql
//! CREATE SERVER ch FOREIGN DATA WRAPPER og_clickhouse_fdw OPTIONS (host 'ch.example', port '8123');
//! CREATE USER MAPPING FOR PUBLIC SERVER ch OPTIONS (user 'default', password '…');
//! IMPORT FOREIGN SCHEMA analytics FROM SERVER ch INTO analytics;
//! ```
//!
//! Date-times are read as ISO text in UTC (`date_time_output_format=iso`) into `timestamptz`. A cancelled
//! query closes the connection, and ClickHouse stops the query with it.

use crate::core::*;
use crate::http;
use crate::sql::{json_row, Dialect, Source, SqlFdw};
use pgrx::pg_sys;
use serde_json::Value;
use std::io::{BufRead, BufReader, Read};
use supabase_wrappers::prelude::*;

pub struct ClickHouse;

impl Dialect for ClickHouse {
    fn ident(name: &str) -> String {
        format!("`{}`", name.replace('\\', "\\\\").replace('`', "\\`"))
    }
    fn string(s: &str) -> String {
        format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'"))
    }
    fn literal(c: &Cell) -> Option<String> {
        Some(match c {
            Cell::Bool(v) => v.to_string(),
            Cell::I8(v) => v.to_string(),
            Cell::I16(v) => v.to_string(),
            Cell::I32(v) => v.to_string(),
            Cell::I64(v) => v.to_string(),
            Cell::F32(v) if v.is_finite() => format!("toFloat32({v:?})"),
            Cell::F64(v) if v.is_finite() => format!("toFloat64({v:?})"),
            // a Decimal column does not compare with a Float64 literal
            Cell::Numeric(v) => {
                let t = v.to_string();
                let scale = t.split_once('.').map(|(_, f)| f.len()).unwrap_or(0);
                if t.len() > 38 {
                    return None;
                }
                format!("toDecimal128({}, {scale})", Self::string(&t))
            }
            Cell::String(v) => Self::string(v),
            Cell::Date(_) => format!("toDate({})", Self::string(&iso_date(unix_days(c)?))),
            Cell::Timestamptz(_) | Cell::Timestamp(_) => format!("fromUnixTimestamp64Micro(toInt64({}), 'UTC')", unix_us(c)?),
            Cell::Uuid(v) => format!("toUUID({})", Self::string(&v.to_string())),
            _ => return None,
        })
    }
    const LIKE_ESCAPE: Option<&'static str> = Some("");
    // outer joins fill missing columns with defaults, not NULL (join_use_nulls), and correlated
    // EXISTS is not there: joins stay in PostgreSQL for now
    const JOIN: bool = false;
}

pub struct ClickHouseSource {
    agent: ureq::Agent,
    base: String,
    user: String,
    password: String,
    database: Option<String>,
    reader: Option<BufReader<Box<dyn Read + Send + Sync>>>,
    oids: Vec<pg_sys::Oid>,
}

fn message(v: &Value) -> Option<String> {
    v["exception"].as_str().map(String::from)
}

/// A ClickHouse column type → PostgreSQL type.
pub fn pg_type(t: &str) -> String {
    let t = t.trim();
    for wrap in ["Nullable(", "LowCardinality("] {
        if let Some(inner) = t.strip_prefix(wrap).and_then(|r| r.strip_suffix(')')) {
            return pg_type(inner);
        }
    }
    let base = t.split('(').next().unwrap_or("").trim();
    match base {
        "Bool" => "boolean".into(),
        "Int8" | "UInt8" | "Int16" => "smallint".into(),
        "UInt16" | "Int32" => "integer".into(),
        "UInt32" | "Int64" => "bigint".into(),
        "UInt64" | "Int128" | "UInt128" | "Int256" | "UInt256" => "numeric".into(),
        "Float32" => "real".into(),
        "Float64" => "double precision".into(),
        "Decimal" | "Decimal32" | "Decimal64" | "Decimal128" | "Decimal256" => {
            // Decimal(P, S) — the 32/64/… forms only carry S
            match t.split_once('(').map(|(_, r)| r.trim_end_matches(')').split(',').map(str::trim).collect::<Vec<_>>()) {
                Some(ps) if base == "Decimal" && ps.len() == 2 => format!("numeric({}, {})", ps[0], ps[1]),
                _ => "numeric".into(),
            }
        }
        "Date" | "Date32" => "date".into(),
        "DateTime" | "DateTime64" => "timestamptz".into(),
        "UUID" => "uuid".into(),
        "Array" => {
            let inner = t.trim_start_matches("Array(").trim_end_matches(')');
            match pg_type(inner).as_str() {
                ty @ ("smallint" | "integer" | "bigint" | "real" | "double precision" | "boolean" | "text") => format!("{ty}[]"),
                _ => "jsonb".into(),
            }
        }
        "Map" | "Tuple" | "Nested" | "JSON" | "Object" | "Variant" | "Dynamic" => "jsonb".into(),
        _ => "text".into(), // String, FixedString, Enum, IPv4/6, …
    }
}

impl ClickHouseSource {
    fn post(&self, sql: &str) -> R<ureq::Response> {
        let mut r = self
            .agent
            .post(&format!("{}/", self.base))
            .set("X-ClickHouse-User", &self.user)
            .set("X-ClickHouse-Key", &self.password)
            .query("date_time_output_format", "iso")
            .query("output_format_json_quote_64bit_integers", "1")
            .query("output_format_json_quote_decimals", "1")
            .query("output_format_json_named_tuples_as_objects", "1")
            .query("cancel_http_readonly_queries_on_client_close", "1");
        if let Some(db) = &self.database {
            r = r.query("database", db);
        }
        r.send_string(sql).map_err(|e| {
            let mut err = http::error(e, message);
            if let OgError::Remote(m) = &mut err {
                m.push_str(&format!("\n  SQL: {sql}"));
            }
            err
        })
    }

    fn all(&self, sql: &str) -> R<Vec<Vec<Value>>> {
        let resp = self.post(&format!("{sql} FORMAT JSONCompactEachRow"))?;
        let mut out = Vec::new();
        for line in BufReader::new(resp.into_reader()).lines() {
            let line = line.map_err(|e| OgError::Http(e.to_string()))?;
            if let Ok(Value::Array(a)) = serde_json::from_str::<Value>(&line) {
                out.push(a);
            }
        }
        Ok(out)
    }
}

impl Source for ClickHouseSource {
    type D = ClickHouse;

    fn connect(server: &ForeignServer) -> R<Self> {
        let o = connection_options(server);
        Ok(Self {
            agent: http::agent(&o),
            base: http::base_url(&o, 8123, &[8443, 443])?,
            user: o.get("user").cloned().unwrap_or_else(|| "default".into()),
            password: o.get("password").cloned().unwrap_or_default(),
            database: o.get("database").cloned().filter(|d| !d.is_empty()),
            reader: None,
            oids: Vec::new(),
        })
    }

    fn run(&mut self, sql: &str, oids: &[pg_sys::Oid]) -> R<()> {
        let resp = self.post(&format!("{sql} FORMAT JSONCompactEachRow"))?;
        self.reader = Some(BufReader::with_capacity(1 << 16, resp.into_reader()));
        self.oids = oids.to_vec();
        Ok(())
    }

    fn next_row(&mut self) -> R<Option<Vec<Option<Cell>>>> {
        let Some(reader) = self.reader.as_mut() else { return Ok(None) };
        let mut line = String::new();
        loop {
            line.clear();
            let n = reader.read_line(&mut line).map_err(|e| OgError::Http(e.to_string()))?;
            if n == 0 {
                self.reader = None;
                return Ok(None);
            }
            if line.trim().is_empty() {
                continue;
            }
            return match serde_json::from_str::<Value>(&line) {
                Ok(Value::Array(vals)) => json_row(&vals, &self.oids).map(Some),
                // an error after the first rows comes as text in the stream
                _ => Err(OgError::Remote(line.trim().to_string())),
            };
        }
    }

    fn close(&mut self) {
        // dropping the response closes the connection; ClickHouse cancels the query
        self.reader = None;
    }

    fn tables(&mut self, remote_schema: &str) -> R<Vec<RemoteTable>> {
        let db = if remote_schema.is_empty() { self.database.clone().unwrap_or_else(|| "default".into()) } else { remote_schema.to_string() };
        let rows = self.all(&format!(
            "SELECT table, name, type FROM system.columns WHERE database = {} ORDER BY table, position",
            ClickHouse::string(&db)
        ))?;
        let mut out: Vec<RemoteTable> = Vec::new();
        for r in rows {
            let (Some(t), Some(c), Some(ty)) = (r.first().and_then(as_text), r.get(1).and_then(as_text), r.get(2).and_then(as_text)) else {
                continue;
            };
            match out.last_mut() {
                Some(last) if last.name == t => last.columns.push((c, pg_type(&ty))),
                _ => out.push(RemoteTable {
                    reference: format!("{}.{}", ClickHouse::ident(&db), ClickHouse::ident(&t)),
                    name: t,
                    columns: vec![(c, pg_type(&ty))],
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
    website = "https://clickhouse.com/docs/interfaces/http",
    error_type = "OgError"
)]
pub struct OgClickhouseFdw {
    inner: SqlFdw<ClickHouseSource>,
}

crate::sql_fdw_impl!(OgClickhouseFdw, ClickHouseSource);

#[cfg(test)]
mod tests {
    #[test]
    fn types() {
        assert_eq!(super::pg_type("Nullable(Int32)"), "integer");
        assert_eq!(super::pg_type("LowCardinality(Nullable(String))"), "text");
        assert_eq!(super::pg_type("Decimal(18, 4)"), "numeric(18, 4)");
        assert_eq!(super::pg_type("DateTime64(3, 'UTC')"), "timestamptz");
        assert_eq!(super::pg_type("Array(UInt32)"), "bigint[]");
        assert_eq!(super::pg_type("Map(String, UInt64)"), "jsonb");
    }
}
