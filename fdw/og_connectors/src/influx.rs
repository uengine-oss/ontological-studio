//! InfluxDB through the InfluxQL `/query` endpoint — InfluxDB 1.x, 2.x (v1 compatibility, a
//! bucket mapped to a database) and 3.x (its v1 query API). Results stream in chunks.
//!
//! ```sql
//! CREATE SERVER influx FOREIGN DATA WRAPPER og_influxdb_fdw OPTIONS (host 'influx.example', port '8086');
//! CREATE USER MAPPING FOR PUBLIC SERVER influx OPTIONS (user 'token', password '<API token>');  -- or user/password
//! IMPORT FOREIGN SCHEMA telemetry FROM SERVER influx INTO telemetry;   -- a database (bucket)
//! ```
//!
//! A measurement is a table: `time` (timestamptz), its tags (text) and its fields. Sent to the
//! source: comparisons of `time` and of tags/fields with constants, `IN` lists, `ORDER BY time`,
//! `LIMIT`. Everything else is evaluated here.

use crate::core::*;
use crate::http;
use pgrx::pg_sys;
use serde_json::Value;
use std::collections::{HashMap, VecDeque};
use std::io::Read;
use supabase_wrappers::interface::Value as QValue;
use supabase_wrappers::prelude::*;

fn ident(name: &str) -> String {
    format!("\"{}\"", name.replace('\\', "\\\\").replace('"', "\\\""))
}

fn string(s: &str) -> String {
    format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'"))
}

fn literal(c: &Cell, time: bool) -> Option<String> {
    Some(match c {
        Cell::Timestamptz(_) | Cell::Timestamp(_) | Cell::Date(_) if time => string(&rfc3339(unix_us(c)?)),
        _ if time => return None,
        Cell::Bool(v) => v.to_string(),
        Cell::I8(v) => v.to_string(),
        Cell::I16(v) => v.to_string(),
        Cell::I32(v) => v.to_string(),
        Cell::I64(v) => v.to_string(),
        Cell::F32(v) if v.is_finite() => format!("{v:?}"),
        Cell::F64(v) if v.is_finite() => format!("{v:?}"),
        Cell::String(v) => string(v),
        _ => return None,
    })
}

/// A condition in InfluxQL, and whether InfluxDB answers it exactly. A tag that is not set reads
/// as '' there and as NULL here, so `<>` there also keeps rows without the tag (a superset).
fn deparse(q: &Qual, names: &Names) -> Option<(String, bool)> {
    if !names.pushable(&q.field) {
        return None;
    }
    let remote = names.of(&q.field);
    let time = remote == "time";
    let field = if time { "time".to_string() } else { ident(&remote) };
    let value = match &q.param {
        Some(p) => p.eval_value.lock().ok()?.clone()?,
        None => q.value.clone(),
    };
    match value {
        QValue::Cell(c) => {
            // time is stored in nanoseconds; equality with a microsecond value is not ours to decide
            let op = match q.operator.as_str() {
                "=" if !time => "=",
                "<>" | "!=" if !time => "<>",
                o @ ("<" | ">" | "<=" | ">=") if time || !matches!(c, Cell::String(_)) => o,
                _ => return None,
            };
            Some((format!("{field} {op} {}", literal(&c, time)?), op != "<>"))
        }
        QValue::Array(cells) if q.use_or && q.operator == "=" && !time && !cells.is_empty() => {
            let parts: Option<Vec<String>> = cells.iter().map(|c| literal(c, false).map(|l| format!("{field} = {l}"))).collect();
            Some((format!("({})", parts?.join(" OR ")), true))
        }
        _ => None,
    }
}

type Stream = serde_json::StreamDeserializer<'static, serde_json::de::IoRead<Box<dyn Read + Send + Sync>>, Value>;

#[supabase_wrappers::wrappers_fdw(
    version = "0.1.0",
    author = "ontological-studio",
    website = "https://docs.influxdata.com/influxdb/v1/tools/api/#query-http-endpoint",
    error_type = "OgError"
)]
pub struct OgInfluxdbFdw {
    agent: ureq::Agent,
    base: String,
    auth: Option<String>,
    database: Option<String>,
    stream: Option<Stream>,
    rows: VecDeque<Vec<Value>>,
    /// for each wanted column: its position in the result's columns, its type
    picks: Vec<(Option<usize>, pg_sys::Oid)>,
    wanted: Vec<(String, String, pg_sys::Oid)>,
    statement: Option<(String, Option<String>)>,
}

fn message(v: &Value) -> Option<String> {
    v["error"].as_str().map(String::from)
}

impl OgInfluxdbFdw {
    fn query(&self, q: &str, db: Option<&str>, chunked: bool) -> R<ureq::Response> {
        let mut r = self.agent.post(&format!("{}/query", self.base)).query("epoch", "u");
        if let Some(db) = db.or(self.database.as_deref()) {
            r = r.query("db", db);
        }
        if chunked {
            r = r.query("chunked", "true").query("chunk_size", "10000");
        }
        if let Some(a) = &self.auth {
            r = r.set("Authorization", a);
        }
        r.send_form(&[("q", q)]).map_err(|e| match http::error(e, message) {
            OgError::Remote(m) => OgError::Remote(format!("{m}\n  InfluxQL: {q}")),
            e => e,
        })
    }

    /// The series of a (non-chunked) statement: (measurement, columns, values).
    fn series(&self, q: &str, db: &str) -> R<Vec<(String, Vec<String>, Vec<Vec<Value>>)>> {
        let v: Value = self.query(q, Some(db), false)?.into_json().map_err(|e| OgError::Http(e.to_string()))?;
        let res = &v["results"][0];
        if let Some(e) = res["error"].as_str() {
            return Err(OgError::Remote(format!("{e}\n  InfluxQL: {q}")));
        }
        Ok(res["series"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .into_iter()
            .map(|s| {
                let cols = s["columns"].as_array().map(|a| a.iter().filter_map(as_text).collect()).unwrap_or_default();
                let vals = s["values"].as_array().map(|a| a.iter().map(|r| r.as_array().cloned().unwrap_or_default()).collect()).unwrap_or_default();
                (s["name"].as_str().unwrap_or("").to_string(), cols, vals)
            })
            .collect())
    }

    fn start(&mut self, q: String, db: Option<String>) -> R<()> {
        self.rows.clear();
        self.picks.clear();
        let resp = self.query(&q, db.as_deref(), true)?;
        let reader: Box<dyn Read + Send + Sync> = Box::new(resp.into_reader());
        self.stream = Some(serde_json::Deserializer::from_reader(reader).into_iter::<Value>());
        self.statement = Some((q, db));
        Ok(())
    }

    /// Reads the next chunk into `rows`; false at the end.
    fn chunk(&mut self) -> R<bool> {
        let Some(stream) = self.stream.as_mut() else { return Ok(false) };
        let Some(next) = stream.next() else {
            self.stream = None;
            return Ok(false);
        };
        let v = next.map_err(|e| OgError::Http(e.to_string()))?;
        if let Some(e) = v["error"].as_str() {
            return Err(OgError::Remote(e.to_string()));
        }
        for res in v["results"].as_array().cloned().unwrap_or_default() {
            if let Some(e) = res["error"].as_str() {
                return Err(OgError::Remote(e.to_string()));
            }
            for s in res["series"].as_array().cloned().unwrap_or_default() {
                let cols: Vec<String> = s["columns"].as_array().map(|a| a.iter().filter_map(as_text).collect()).unwrap_or_default();
                self.picks = self.wanted.iter().map(|(_, remote, oid)| (cols.iter().position(|c| c == remote), *oid)).collect();
                for r in s["values"].as_array().cloned().unwrap_or_default() {
                    self.rows.push_back(r.as_array().cloned().unwrap_or_default());
                }
            }
        }
        Ok(true)
    }
}

impl ForeignDataWrapper<OgError> for OgInfluxdbFdw {
    fn new(server: ForeignServer) -> R<Self> {
        let o = connection_options(&server);
        let user = o.get("user").cloned().unwrap_or_default();
        let password = o.get("password").or_else(|| o.get("token")).cloned().unwrap_or_default();
        let auth = if password.is_empty() {
            None
        } else if user.is_empty() || user.eq_ignore_ascii_case("token") {
            Some(format!("Token {password}"))
        } else {
            Some(http::basic(&user, &password))
        };
        Ok(Self {
            agent: http::agent(&o),
            base: http::base_url(&o, 8086, &[443])?,
            auth,
            database: o.get("database").cloned().filter(|d| !d.is_empty()),
            stream: None,
            rows: VecDeque::new(),
            picks: Vec::new(),
            wanted: Vec::new(),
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
        let mut rows: f64 = options.get("rows").and_then(|r| r.parse().ok()).unwrap_or(1_000_000.0);
        for q in quals {
            rows /= if q.operator == "=" { 50.0 } else { 4.0 };
        }
        if let Some(l) = limit {
            rows = rows.min((l.count + l.offset) as f64);
        }
        Ok((rows.max(1.0) as i64, 48))
    }

    fn begin_scan(
        &mut self,
        quals: &[Qual],
        columns: &[Column],
        sorts: &[Sort],
        limit: &Option<Limit>,
        options: &HashMap<String, String>,
    ) -> R<()> {
        let measurement = remote_table(options)?;
        let names = remote_columns(options);
        self.wanted = columns.iter().map(|c| (c.name.clone(), names.of(&c.name), c.type_oid)).collect();
        let mut exact = true;
        let mut conds = Vec::new();
        for q in quals {
            match deparse(q, &names) {
                Some((s, e)) => {
                    exact &= e;
                    conds.push(s);
                }
                None => exact = false,
            }
        }
        // a measurement's rows are read whole (`*`): a select list of tags alone returns nothing
        let mut q = format!("SELECT * FROM {measurement}");
        if !conds.is_empty() {
            q.push_str(&format!(" WHERE {}", conds.join(" AND ")));
        }
        let time_sort = match sorts {
            [] => Some(""),
            [s] if names.of(&s.field) == "time" => Some(if s.reversed { " ORDER BY time DESC" } else { "" }),
            _ => None,
        };
        if let Some(order) = time_sort {
            q.push_str(order);
            if let Some(l) = limit.as_ref().filter(|_| exact) {
                q.push_str(&format!(" LIMIT {}", l.count.saturating_add(l.offset)));
            }
        }
        self.start(q, options.get("database").cloned())
    }

    fn iter_scan(&mut self, row: &mut Row) -> R<Option<()>> {
        while self.rows.is_empty() {
            pgrx::check_for_interrupts!();
            if !self.chunk()? {
                return Ok(None);
            }
        }
        let Some(vals) = self.rows.pop_front() else { return Ok(None) };
        for (i, (local, remote, _)) in self.wanted.iter().enumerate() {
            let (pos, oid) = self.picks.get(i).copied().unwrap_or((None, pg_sys::TEXTOID));
            let v = pos.and_then(|p| vals.get(p)).unwrap_or(&Value::Null);
            let cell = if remote == "time" {
                match v.as_i64() {
                    Some(us) => match oid {
                        pg_sys::TIMESTAMPOID => Some(cell_timestamp(us)?),
                        pg_sys::TIMESTAMPTZOID => Some(cell_timestamptz(us)?),
                        _ => text_cell(&rfc3339(us), oid)?,
                    },
                    None => json_cell(v, oid)?,
                }
            } else {
                json_cell(v, oid)?
            };
            row.push(local, cell);
        }
        Ok(Some(()))
    }

    fn re_scan(&mut self) -> R<()> {
        if let Some((q, db)) = self.statement.clone() {
            self.start(q, db)?;
        }
        Ok(())
    }

    fn end_scan(&mut self) -> R<()> {
        self.stream = None;
        self.rows.clear();
        Ok(())
    }

    fn import_foreign_schema(&mut self, stmt: ImportForeignSchemaStmt) -> R<Vec<String>> {
        let db = if stmt.remote_schema.is_empty() {
            self.database.clone().ok_or_else(|| opt_err("name the database"))?
        } else {
            stmt.remote_schema.clone()
        };
        let mut tables: Vec<RemoteTable> = self
            .series("SHOW MEASUREMENTS", &db)?
            .into_iter()
            .flat_map(|(_, _, vals)| vals)
            .filter_map(|r| r.first().and_then(as_text))
            .map(|m| RemoteTable {
                reference: ident(&m),
                name: m,
                columns: vec![("time".into(), "timestamptz".into())],
                local_only: Vec::new(),
                options: vec![("database".into(), db.clone())],
            })
            .collect();
        for (m, _, vals) in self.series("SHOW TAG KEYS", &db)? {
            if let Some(t) = tables.iter_mut().find(|t| t.name == m) {
                for r in vals {
                    if let Some(k) = r.first().and_then(as_text) {
                        if !t.columns.iter().any(|(c, _)| *c == k) {
                            t.columns.push((k, "text".into()));
                        }
                    }
                }
            }
        }
        for (m, _, vals) in self.series("SHOW FIELD KEYS", &db)? {
            if let Some(t) = tables.iter_mut().find(|t| t.name == m) {
                for r in vals {
                    let (Some(k), ty) = (r.first().and_then(as_text), r.get(1).and_then(as_text).unwrap_or_default()) else { continue };
                    if t.columns.iter().any(|(c, _)| *c == k) {
                        continue;
                    }
                    let pg = match ty.as_str() {
                        "float" => "double precision",
                        "integer" => "bigint",
                        "unsigned" => "numeric",
                        "boolean" => "boolean",
                        _ => "text",
                    };
                    t.columns.push((k, pg.into()));
                }
            }
        }
        Ok(import_statements(&stmt, tables))
    }

    fn validator(_options: Vec<Option<String>>, _catalog: Option<pg_sys::Oid>) -> R<()> {
        Ok(())
    }
}
