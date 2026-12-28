//! Elasticsearch and OpenSearch through their SQL endpoints (`/_sql`, `/_plugins/_sql`), paged
//! with cursors. Each index (and data stream) is a table; object fields are flattened to
//! columns named by their path (`host.name` → column `host_name`).
//!
//! ```sql
//! CREATE SERVER es FOREIGN DATA WRAPPER og_elastic_fdw OPTIONS (host 'es.example', port '9200', tls_verify 'false');
//! CREATE USER MAPPING FOR PUBLIC SERVER es OPTIONS (user 'elastic', password '…');   -- or user 'apikey'
//! IMPORT FOREIGN SCHEMA "logs-*" FROM SERVER es INTO logs;      -- an index pattern ('*': all)
//! ```
//!
//! OpenSearch is the same with `og_opensearch_fdw` (its SQL quotes names with backticks).
//! A `text` field compares by its analysis, so its conditions are checked here
//! (column option `pushdown 'false'`); `keyword` fields compare by value at the source.

use crate::core::*;
use crate::http;
use crate::sql::{Dialect, Source, SqlFdw};
use pgrx::pg_sys;
use serde_json::{json, Map, Value};
use std::collections::VecDeque;
use supabase_wrappers::prelude::*;

/// Elasticsearch SQL (`OS = false`) or OpenSearch SQL (`OS = true`).
pub struct Elastic<const OS: bool>;

impl<const OS: bool> Dialect for Elastic<OS> {
    fn ident(name: &str) -> String {
        if OS {
            format!("`{}`", name.replace('`', "``"))
        } else {
            format!("\"{}\"", name.replace('"', "\"\""))
        }
    }
    fn string(s: &str) -> String {
        format!("'{}'", s.replace('\'', "''"))
    }
    fn literal(c: &Cell) -> Option<String> {
        let cast = if OS { "TIMESTAMP" } else { "DATETIME" };
        Some(match c {
            Cell::Bool(v) => (if *v { "TRUE" } else { "FALSE" }).into(),
            Cell::I8(v) => v.to_string(),
            Cell::I16(v) => v.to_string(),
            Cell::I32(v) => v.to_string(),
            Cell::I64(v) => v.to_string(),
            Cell::F32(v) if v.is_finite() => format!("{v:?}"),
            Cell::F64(v) if v.is_finite() => format!("{v:?}"),
            Cell::String(v) => Self::string(v),
            Cell::Date(_) => format!("CAST({} AS {cast})", Self::string(&format!("{}T00:00:00Z", iso_date(unix_days(c)?)))),
            Cell::Timestamptz(_) | Cell::Timestamp(_) => format!("CAST({} AS {cast})", Self::string(&rfc3339(unix_us(c)?))),
            _ => return None,
        })
    }
    // OpenSearch's SQL has no ESCAPE
    const LIKE_ESCAPE: Option<&'static str> = if OS { None } else { Some(" ESCAPE '\\'") };
    const DISTINCT_EXACT: bool = false;
    // OpenSearch's paged (cursor) queries run on its older SQL engine, which takes no NULLS FIRST/LAST
    const SORT: bool = !OS;
    // their SQL has no joins
    const JOIN: bool = false;
}

pub struct ElasticSource<const OS: bool> {
    agent: ureq::Agent,
    base: String,
    auth: Option<String>,
    cursor: Option<String>,
    rows: VecDeque<Vec<Value>>,
    oids: Vec<pg_sys::Oid>,
}

fn message(v: &Value) -> Option<String> {
    let e = &v["error"];
    e["root_cause"][0]["reason"]
        .as_str()
        .or(e["reason"].as_str())
        .or(e["details"].as_str())
        .or(e.as_str())
        .map(String::from)
}

/// An Elasticsearch field type → PostgreSQL type.
pub fn pg_type(t: &str) -> String {
    match t {
        "long" => "bigint".into(),
        "integer" => "integer".into(),
        "short" | "byte" => "smallint".into(),
        "double" | "float" | "half_float" | "scaled_float" => "double precision".into(),
        "unsigned_long" => "numeric".into(),
        "boolean" => "boolean".into(),
        "date" | "date_nanos" => "timestamptz".into(),
        _ => "text".into(),
    }
}

/// The fields of a mapping's `properties`, objects flattened by path: (path, type).
fn fields(props: &Map<String, Value>, prefix: &str, out: &mut Vec<(String, String)>) {
    for (name, def) in props {
        let path = if prefix.is_empty() { name.clone() } else { format!("{prefix}.{name}") };
        let ty = def["type"].as_str().unwrap_or("object");
        match (ty, def["properties"].as_object()) {
            ("nested" | "alias" | "join" | "percolator" | "dense_vector" | "sparse_vector" | "rank_features", _) => {}
            (_, Some(sub)) => fields(sub, &path, out),
            ("object" | "flattened", None) => {}
            (t, None) => out.push((path, t.to_string())),
        }
    }
}

impl<const OS: bool> ElasticSource<OS> {
    fn post(&self, path: &str, body: Value) -> R<Value> {
        let mut r = self.agent.post(&format!("{}{}", self.base, path));
        if let Some(a) = &self.auth {
            r = r.set("Authorization", a);
        }
        http::json(r.send_json(body), message)
    }

    fn get(&self, path: &str) -> R<Value> {
        let mut r = self.agent.get(&format!("{}{}", self.base, path));
        if let Some(a) = &self.auth {
            r = r.set("Authorization", a);
        }
        http::json(r.call(), message)
    }

    fn endpoint(&self) -> &'static str {
        if OS { "/_plugins/_sql?format=jdbc" } else { "/_sql?format=json" }
    }

    fn take(&mut self, v: &Value) {
        let rows = if OS { &v["datarows"] } else { &v["rows"] };
        if let Some(rows) = rows.as_array() {
            self.rows.extend(rows.iter().map(|r| r.as_array().cloned().unwrap_or_default()));
        }
        self.cursor = v["cursor"].as_str().filter(|c| !c.is_empty()).map(String::from);
    }
}

impl<const OS: bool> Source for ElasticSource<OS> {
    type D = Elastic<OS>;

    fn connect(server: &ForeignServer) -> R<Self> {
        let o = connection_options(server);
        let user = o.get("user").cloned().unwrap_or_default();
        let password = o.get("password").cloned().unwrap_or_default();
        let auth = if user.eq_ignore_ascii_case("apikey") {
            Some(format!("ApiKey {password}"))
        } else if !user.is_empty() {
            Some(http::basic(&user, &password))
        } else {
            None
        };
        let mut s = Self {
            agent: http::agent(&o),
            // Elasticsearch 8 and OpenSearch answer HTTPS on 9200 out of the box, a cluster without
            // security plain HTTP: unless `ssl` says, the first that answers
            base: http::base_url_tls(&o, 9200, http::ssl_option(&o).unwrap_or(true))?,
            auth,
            cursor: None,
            rows: VecDeque::new(),
            oids: Vec::new(),
        };
        let root = match s.get("/") {
            Err(OgError::Http(m)) if http::ssl_option(&o).is_none() => {
                // no TLS there: plain HTTP
                s.base = http::base_url_tls(&o, 9200, false)?;
                s.get("/").map_err(|e| match e {
                    OgError::Http(m2) => OgError::Http(format!("{m} / {m2}")),
                    e => e,
                })?
            }
            r => r?,
        };
        let opensearch = root["version"]["distribution"].as_str() == Some("opensearch");
        if opensearch != OS {
            return Err(opt_err(if opensearch {
                "this cluster is OpenSearch: register it with engine 'opensearch' (og_opensearch_fdw)"
            } else {
                "this cluster is Elasticsearch: register it with engine 'elasticsearch' (og_elastic_fdw)"
            }));
        }
        Ok(s)
    }

    fn run(&mut self, sql: &str, oids: &[pg_sys::Oid]) -> R<()> {
        self.rows.clear();
        let body = if OS {
            json!({"query": sql, "fetch_size": 1000})
        } else {
            json!({"query": sql, "fetch_size": 1000, "time_zone": "Z", "field_multi_value_leniency": true})
        };
        let v = self.post(self.endpoint(), body).map_err(|e| match e {
            OgError::Remote(m) => OgError::Remote(format!("{m}\n  SQL: {sql}")),
            e => e,
        })?;
        self.take(&v);
        self.oids = oids.to_vec();
        Ok(())
    }

    fn next_row(&mut self) -> R<Option<Vec<Option<Cell>>>> {
        while self.rows.is_empty() {
            let Some(c) = self.cursor.take() else { return Ok(None) };
            pgrx::check_for_interrupts!();
            let v = self.post(self.endpoint(), json!({ "cursor": c }))?;
            self.take(&v);
        }
        let Some(vals) = self.rows.pop_front() else { return Ok(None) };
        // date-times come as ISO text, as text in UTC without a zone (OpenSearch), or as epoch
        // milliseconds (OpenSearch's older engine, and aggregates of dates)
        let mut out = Vec::with_capacity(self.oids.len());
        for (i, oid) in self.oids.iter().enumerate() {
            let v = vals.get(i).unwrap_or(&Value::Null);
            let dated = matches!(*oid, pg_sys::TIMESTAMPTZOID | pg_sys::TIMESTAMPOID | pg_sys::DATEOID);
            let ms = match v {
                Value::Number(n) if dated => n.as_f64(),
                Value::String(t) if dated => t.parse::<f64>().ok(),
                _ => None,
            };
            out.push(match (ms, v) {
                (Some(ms), _) => {
                    let us = (ms * 1000.0).round() as i64;
                    Some(match *oid {
                        pg_sys::TIMESTAMPTZOID => cell_timestamptz(us)?,
                        pg_sys::TIMESTAMPOID => cell_timestamp(us)?,
                        _ => cell_date(us.div_euclid(86_400_000_000))?,
                    })
                }
                (None, Value::String(t)) if *oid == pg_sys::TIMESTAMPTZOID && !t.ends_with('Z') && !t.get(19..).unwrap_or("").contains(['+', '-']) => {
                    json_cell(&Value::String(format!("{t}Z")), *oid)?
                }
                _ => json_cell(v, *oid)?,
            });
        }
        Ok(Some(out))
    }

    fn close(&mut self) {
        if let Some(c) = self.cursor.take() {
            let path = if OS { "/_plugins/_sql/close" } else { "/_sql/close" };
            let _ = self.post(path, json!({ "cursor": c }));
        }
        self.rows.clear();
    }

    fn tables(&mut self, remote_schema: &str) -> R<Vec<RemoteTable>> {
        let pattern = if remote_schema.is_empty() { "*" } else { remote_schema };
        let mapping = self.get(&format!("/{pattern}/_mapping?expand_wildcards=open"))?;
        let mut mappings: Vec<(String, Value)> = Vec::new();
        if let Some(m) = mapping.as_object() {
            for (index, def) in m {
                mappings.push((index.clone(), def["mappings"]["properties"].clone()));
            }
        }
        // data streams read by their own name; their newest backing index holds the mapping
        let mut out = Vec::new();
        let mut backing: Vec<String> = Vec::new();
        if let Ok(ds) = self.get(&format!("/_data_stream/{pattern}")) {
            for d in ds["data_streams"].as_array().cloned().unwrap_or_default() {
                let name = d["name"].as_str().unwrap_or("").to_string();
                let indices: Vec<String> =
                    d["indices"].as_array().map(|a| a.iter().filter_map(|i| i["index_name"].as_str().map(String::from)).collect()).unwrap_or_default();
                backing.extend(indices.iter().cloned());
                let props = indices.last().and_then(|last| mappings.iter().find(|(i, _)| i == last)).map(|(_, p)| p.clone());
                if let Some(Value::Object(p)) = props {
                    out.push(table::<OS>(&name, &p));
                }
            }
        }
        mappings.sort_by(|a, b| a.0.cmp(&b.0));
        for (index, props) in mappings {
            if index.starts_with('.') || backing.contains(&index) {
                continue;
            }
            if let Value::Object(p) = props {
                out.push(table::<OS>(&index, &p));
            }
        }
        Ok(out)
    }
}

fn table<const OS: bool>(name: &str, props: &Map<String, Value>) -> RemoteTable {
    let mut fs = Vec::new();
    fields(props, "", &mut fs);
    RemoteTable {
        reference: Elastic::<OS>::ident(name),
        name: name.to_string(),
        local_only: fs.iter().filter(|(_, t)| t == "text" || t == "match_only_text").map(|(p, _)| p.clone()).collect(),
        columns: fs.into_iter().map(|(p, t)| (p, pg_type(&t))).collect(),
        options: Vec::new(),
    }
}

#[supabase_wrappers::wrappers_fdw(
    version = "0.1.0",
    author = "ontological-studio",
    website = "https://www.elastic.co/docs/explore-analyze/query-filter/languages/sql",
    error_type = "OgError"
)]
pub struct OgElasticFdw {
    inner: SqlFdw<ElasticSource<false>>,
}

crate::sql_fdw_impl!(OgElasticFdw, ElasticSource<false>);

#[supabase_wrappers::wrappers_fdw(
    version = "0.1.0",
    author = "ontological-studio",
    website = "https://docs.opensearch.org/latest/search-plugins/sql/index/",
    error_type = "OgError"
)]
pub struct OgOpensearchFdw {
    inner: SqlFdw<ElasticSource<true>>,
}

crate::sql_fdw_impl!(OgOpensearchFdw, ElasticSource<true>);

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn flatten() {
        let p = json!({"host": {"properties": {"name": {"type": "keyword"}, "ip": {"type": "ip"}}},
                       "msg": {"type": "text", "fields": {"keyword": {"type": "keyword"}}},
                       "tags": {"type": "nested", "properties": {"k": {"type": "keyword"}}},
                       "@timestamp": {"type": "date"}});
        let mut out = Vec::new();
        fields(p.as_object().unwrap(), "", &mut out);
        out.sort();
        assert_eq!(
            out,
            vec![
                ("@timestamp".into(), "date".into()),
                ("host.ip".into(), "ip".into()),
                ("host.name".into(), "keyword".into()),
                ("msg".into(), "text".into())
            ]
        );
    }
}
