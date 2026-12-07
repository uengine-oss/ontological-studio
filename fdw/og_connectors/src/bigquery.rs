//! Google BigQuery over its REST API (`jobs.query` / `getQueryResults`).
//!
//! ```sql
//! CREATE SERVER bq FOREIGN DATA WRAPPER og_bigquery_fdw OPTIONS (project 'my-project', location 'asia-northeast3');
//! CREATE USER MAPPING FOR PUBLIC SERVER bq OPTIONS (password '<service account key JSON>');
//! IMPORT FOREIGN SCHEMA sales FROM SERVER bq INTO sales;      -- a dataset, or 'project.dataset'
//! ```
//!
//! Authentication by the user mapping's `password`: a service account key (the JSON file's
//! content), or an OAuth access token (`ya29.…`). `host` points elsewhere than
//! `https://bigquery.googleapis.com` — the BigQuery emulator, for one, which needs no key.
//! `billing_project` bills the queries to another project than the data's.

use crate::core::*;
use crate::http;
use crate::sql::{Dialect, Source, SqlFdw};
use pgrx::pg_sys;
use serde_json::{json, Value};
use std::collections::VecDeque;
use std::sync::Mutex;
use std::time::{Duration, Instant};
use supabase_wrappers::prelude::*;

pub struct BigQuery;

impl Dialect for BigQuery {
    fn ident(name: &str) -> String {
        format!("`{}`", name.replace('\\', "\\\\").replace('`', "\\`"))
    }
    fn string(s: &str) -> String {
        format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'").replace('\n', "\\n").replace('\r', "\\r"))
    }
    fn literal(c: &Cell) -> Option<String> {
        Some(match c {
            Cell::Bool(v) => (if *v { "TRUE" } else { "FALSE" }).into(),
            Cell::I8(v) => v.to_string(),
            Cell::I16(v) => v.to_string(),
            Cell::I32(v) => v.to_string(),
            Cell::I64(v) => v.to_string(),
            Cell::F32(v) if v.is_finite() => format!("CAST({v:?} AS FLOAT64)"),
            Cell::F64(v) if v.is_finite() => format!("CAST({v:?} AS FLOAT64)"),
            Cell::Numeric(v) => format!("BIGNUMERIC {}", Self::string(&v.to_string())),
            Cell::String(v) => Self::string(v),
            Cell::Date(_) => format!("DATE {}", Self::string(&iso_date(unix_days(c)?))),
            Cell::Timestamp(_) => format!("DATETIME {}", Self::string(&iso_datetime(unix_us(c)?, ' '))),
            Cell::Timestamptz(_) => format!("TIMESTAMP_MICROS({})", unix_us(c)?),
            _ => return None,
        })
    }
}

enum Auth {
    None,
    Token(String),
    ServiceAccount { email: String, key: String, token_uri: String },
}

/// Access tokens of service accounts, by account, for this backend's lifetime (they last an hour).
static TOKENS: Mutex<Vec<(String, String, u64)>> = Mutex::new(Vec::new());

pub struct BigQuerySource {
    agent: ureq::Agent,
    base: String,
    project: String,
    billing: String,
    location: Option<String>,
    auth: Auth,
    job: Option<(String, Option<String>)>,
    page: Option<String>,
    rows: VecDeque<Value>,
    fields: Vec<Value>,
    oids: Vec<pg_sys::Oid>,
}

fn message(v: &Value) -> Option<String> {
    v["error"]["message"].as_str().map(String::from)
}

/// A BigQuery value (the `{v: …}` of a row) as plain JSON, by its schema field:
/// records become objects, repeated fields lists.
fn plain(v: &Value, field: &Value) -> Value {
    let v = if v.is_object() && v.get("v").is_some() { &v["v"] } else { v };
    if v.is_null() {
        return Value::Null;
    }
    if field["mode"].as_str() == Some("REPEATED") {
        let mut single = field.clone();
        single["mode"] = json!("NULLABLE");
        return Value::Array(v.as_array().map(|a| a.iter().map(|x| plain(x, &single)).collect()).unwrap_or_default());
    }
    match field["type"].as_str().unwrap_or("") {
        "RECORD" | "STRUCT" => {
            let subs = field["fields"].as_array().cloned().unwrap_or_default();
            let vals = v["f"].as_array().cloned().unwrap_or_default();
            Value::Object(
                subs.iter()
                    .zip(vals.iter())
                    .map(|(s, x)| (s["name"].as_str().unwrap_or("").to_string(), plain(x, s)))
                    .collect(),
            )
        }
        "INTEGER" | "INT64" => v.as_str().and_then(|s| s.parse::<i64>().ok()).map(Value::from).unwrap_or_else(|| v.clone()),
        "FLOAT" | "FLOAT64" => v.as_str().and_then(|s| s.parse::<f64>().ok()).map(Value::from).unwrap_or_else(|| v.clone()),
        "BOOLEAN" | "BOOL" => v.as_str().map(|s| Value::Bool(s == "true")).unwrap_or_else(|| v.clone()),
        "JSON" => v.as_str().and_then(|s| serde_json::from_str(s).ok()).unwrap_or_else(|| v.clone()),
        "TIMESTAMP" => v.as_str().and_then(|s| s.parse::<i64>().ok()).map(|us| Value::String(rfc3339(us))).unwrap_or_else(|| v.clone()),
        _ => v.clone(),
    }
}

fn cell(v: &Value, field: &Value, oid: pg_sys::Oid) -> R<Option<Cell>> {
    let raw = if v.is_object() && v.get("v").is_some() { &v["v"] } else { v };
    if raw.is_null() {
        return Ok(None);
    }
    let repeated = field["mode"].as_str() == Some("REPEATED");
    match (field["type"].as_str().unwrap_or(""), repeated) {
        // micro-seconds since the epoch (formatOptions.useInt64Timestamp)
        ("TIMESTAMP", false) => {
            let us: i64 = raw.as_str().and_then(|s| s.parse().ok()).ok_or_else(|| OgError::Value(format!("timestamp {raw}")))?;
            match oid {
                pg_sys::TIMESTAMPTZOID => cell_timestamptz(us).map(Some),
                pg_sys::TIMESTAMPOID => cell_timestamp(us).map(Some),
                _ => text_cell(&rfc3339(us), oid),
            }
        }
        ("BYTES", false) if oid == pg_sys::BYTEAOID => {
            use base64::Engine;
            let b = base64::engine::general_purpose::STANDARD
                .decode(raw.as_str().unwrap_or(""))
                .map_err(|e| OgError::Value(e.to_string()))?;
            Ok(Some(bytea_cell(&b)))
        }
        _ => json_cell(&plain(v, field), oid),
    }
}

/// A BigQuery column type (INFORMATION_SCHEMA `data_type`) → PostgreSQL type.
pub fn pg_type(t: &str) -> String {
    let t = t.trim().to_ascii_uppercase();
    let base = t.split(['<', '(']).next().unwrap_or("").trim();
    match base {
        "INT64" | "INT" | "INTEGER" | "BIGINT" | "SMALLINT" | "TINYINT" | "BYTEINT" => "bigint".into(),
        "FLOAT64" | "FLOAT" => "double precision".into(),
        "NUMERIC" | "DECIMAL" | "BIGNUMERIC" | "BIGDECIMAL" => "numeric".into(),
        "BOOL" | "BOOLEAN" => "boolean".into(),
        "DATE" => "date".into(),
        "DATETIME" => "timestamp".into(),
        "TIMESTAMP" => "timestamptz".into(),
        "TIME" => "time".into(),
        "BYTES" => "bytea".into(),
        "JSON" | "STRUCT" | "RECORD" | "RANGE" => "jsonb".into(),
        "ARRAY" => {
            let inner = t.trim_start_matches("ARRAY<").trim_end_matches('>');
            match pg_type(inner).as_str() {
                ty @ ("bigint" | "double precision" | "boolean" | "text") => format!("{ty}[]"),
                _ => "jsonb".into(),
            }
        }
        _ => "text".into(), // STRING, GEOGRAPHY, INTERVAL
    }
}

impl BigQuerySource {
    fn token(&self) -> R<Option<String>> {
        match &self.auth {
            Auth::None => Ok(None),
            Auth::Token(t) => Ok(Some(t.clone())),
            Auth::ServiceAccount { email, key, token_uri } => {
                let now = http::now_secs();
                if let Some((_, t, _)) = TOKENS.lock().unwrap().iter().find(|(e, _, exp)| e == email && *exp > now + 60) {
                    return Ok(Some(t.clone()));
                }
                let jwt = http::jwt_rs256(
                    &json!({"alg": "RS256", "typ": "JWT"}),
                    &json!({
                        "iss": email,
                        "scope": "https://www.googleapis.com/auth/bigquery.readonly",
                        "aud": token_uri,
                        "iat": now,
                        "exp": now + 3600,
                    }),
                    key,
                )?;
                let v = http::json(
                    self.agent
                        .post(token_uri)
                        .send_form(&[("grant_type", "urn:ietf:params:oauth:grant-type:jwt-bearer"), ("assertion", &jwt)]),
                    |v| v["error_description"].as_str().or(v["error"].as_str()).map(String::from),
                )?;
                let t = v["access_token"].as_str().ok_or_else(|| OgError::Remote("no access_token from Google".into()))?.to_string();
                let exp = now + v["expires_in"].as_u64().unwrap_or(3600);
                let mut cache = TOKENS.lock().unwrap();
                cache.retain(|(e, _, _)| e != email);
                cache.push((email.clone(), t.clone(), exp));
                Ok(Some(t))
            }
        }
    }

    fn call(&self, req: ureq::Request, body: Option<Value>) -> R<Value> {
        let req = match self.token()? {
            Some(t) => req.set("Authorization", &format!("Bearer {t}")),
            None => req,
        };
        http::json(
            match body {
                Some(b) => req.send_json(b),
                None => req.call(),
            },
            message,
        )
    }

    fn results(&self, job: &str, location: &Option<String>, page: Option<&str>, wait_ms: u64) -> R<Value> {
        let mut r = self
            .agent
            .get(&format!("{}/bigquery/v2/projects/{}/queries/{job}", self.base, self.billing))
            .query("formatOptions.useInt64Timestamp", "true")
            .query("maxResults", "20000")
            .query("timeoutMs", &wait_ms.to_string());
        if let Some(l) = location {
            r = r.query("location", l);
        }
        if let Some(p) = page {
            r = r.query("pageToken", p);
        }
        self.call(r, None)
    }

    fn execute(&mut self, sql: &str) -> R<()> {
        self.rows.clear();
        self.page = None;
        let mut body = json!({
            "query": sql,
            "useLegacySql": false,
            "timeoutMs": 10000,
            "maxResults": 20000,
            "formatOptions": { "useInt64Timestamp": true },
        });
        if let Some(l) = &self.location {
            body["location"] = json!(l);
        }
        let r = self.agent.post(&format!("{}/bigquery/v2/projects/{}/queries", self.base, self.billing));
        let mut v = self.call(r, Some(body)).map_err(|e| match e {
            OgError::Remote(m) => OgError::Remote(format!("{m}\n  SQL: {sql}")),
            e => e,
        })?;
        let job = v["jobReference"]["jobId"].as_str().unwrap_or_default().to_string();
        let location = v["jobReference"]["location"].as_str().map(String::from).or_else(|| self.location.clone());
        self.job = Some((job.clone(), location.clone()));
        let start = Instant::now();
        while !v["jobComplete"].as_bool().unwrap_or(true) {
            pgrx::check_for_interrupts!();
            if start.elapsed() > Duration::from_secs(6 * 3600) {
                return Err(OgError::Remote(format!("job {job} still running")));
            }
            v = self.results(&job, &location, None, 10_000)?;
        }
        if let Some(errs) = v["errors"].as_array().filter(|e| !e.is_empty()) {
            return Err(OgError::Remote(format!("{}\n  SQL: {sql}", errs[0]["message"].as_str().unwrap_or(""))));
        }
        self.fields = v["schema"]["fields"].as_array().cloned().unwrap_or_default();
        self.take(&v);
        Ok(())
    }

    fn take(&mut self, v: &Value) {
        if let Some(rows) = v["rows"].as_array() {
            self.rows.extend(rows.iter().map(|r| r["f"].clone()));
        }
        self.page = v["pageToken"].as_str().map(String::from);
    }

    fn next_raw(&mut self) -> R<Option<Value>> {
        while self.rows.is_empty() {
            let (Some(page), Some((job, loc))) = (self.page.take(), self.job.clone()) else { return Ok(None) };
            pgrx::check_for_interrupts!();
            let v = self.results(&job, &loc, Some(&page), 10_000)?;
            self.take(&v);
        }
        Ok(self.rows.pop_front())
    }
}

impl Source for BigQuerySource {
    type D = BigQuery;

    fn connect(server: &ForeignServer) -> R<Self> {
        let o = connection_options(server);
        let secret = o.get("password").or_else(|| o.get("token")).cloned().unwrap_or_default();
        let (auth, key_project) = if secret.trim_start().starts_with('{') {
            let k: Value = serde_json::from_str(&secret).map_err(|e| opt_err(format!("service account key is not JSON: {e}")))?;
            let email = k["client_email"].as_str().ok_or_else(|| opt_err("service account key has no client_email"))?;
            let key = k["private_key"].as_str().ok_or_else(|| opt_err("service account key has no private_key"))?;
            let uri = k["token_uri"].as_str().unwrap_or("https://oauth2.googleapis.com/token");
            (
                Auth::ServiceAccount { email: email.into(), key: key.into(), token_uri: uri.into() },
                k["project_id"].as_str().map(String::from),
            )
        } else if secret.is_empty() {
            (Auth::None, None)
        } else {
            (Auth::Token(secret), None)
        };
        let project = o
            .get("project")
            .filter(|p| !p.is_empty())
            .cloned()
            .or(key_project)
            .ok_or_else(|| opt_err("server option 'project' is required"))?;
        let base = match o.get("host").filter(|h| !h.is_empty()) {
            Some(_) => http::base_url(&o, 443, &[443])?,
            None => "https://bigquery.googleapis.com".to_string(),
        };
        if matches!(auth, Auth::None) && o.get("host").map(|h| h.is_empty()).unwrap_or(true) {
            return Err(opt_err("a service account key (or access token) is required as the user mapping's 'password'"));
        }
        Ok(Self {
            agent: http::agent(&o),
            base,
            billing: o.get("billing_project").filter(|p| !p.is_empty()).cloned().unwrap_or_else(|| project.clone()),
            project,
            location: o.get("location").filter(|l| !l.is_empty()).cloned(),
            auth,
            job: None,
            page: None,
            rows: VecDeque::new(),
            fields: Vec::new(),
            oids: Vec::new(),
        })
    }

    fn run(&mut self, sql: &str, oids: &[pg_sys::Oid]) -> R<()> {
        self.execute(sql)?;
        self.oids = oids.to_vec();
        Ok(())
    }

    fn next_row(&mut self) -> R<Option<Vec<Option<Cell>>>> {
        let Some(f) = self.next_raw()? else {
            self.job = None;
            return Ok(None);
        };
        let vals = f.as_array().cloned().unwrap_or_default();
        let mut out = Vec::with_capacity(self.oids.len());
        for (i, oid) in self.oids.iter().enumerate() {
            out.push(match (vals.get(i), self.fields.get(i)) {
                (Some(v), Some(field)) => cell(v, field, *oid)?,
                _ => None,
            });
        }
        Ok(Some(out))
    }

    fn close(&mut self) {
        // the job is done once jobComplete; only its unread pages are dropped
        self.job = None;
        self.page = None;
        self.rows.clear();
    }

    /// The dataset's tables and views with their schemas, through `tables.list` / `tables.get`
    /// (no query, nothing billed).
    fn tables(&mut self, remote_schema: &str) -> R<Vec<RemoteTable>> {
        let (project, dataset) = match remote_schema.split_once('.') {
            Some((p, d)) => (p.to_string(), d.to_string()),
            None => (self.project.clone(), remote_schema.to_string()),
        };
        let base = format!("{}/bigquery/v2/projects/{project}/datasets/{dataset}/tables", self.base);
        let mut names = Vec::new();
        let mut page: Option<String> = None;
        loop {
            let mut r = self.agent.get(&base).query("maxResults", "1000");
            if let Some(p) = &page {
                r = r.query("pageToken", p);
            }
            let v = self.call(r, None)?;
            for t in v["tables"].as_array().cloned().unwrap_or_default() {
                if let Some(id) = t["tableReference"]["tableId"].as_str() {
                    names.push(id.to_string());
                }
            }
            page = v["nextPageToken"].as_str().map(String::from);
            if page.is_none() {
                break;
            }
        }
        names.sort();
        let mut out = Vec::new();
        for t in names {
            pgrx::check_for_interrupts!();
            let v = self.call(self.agent.get(&format!("{base}/{t}")), None)?;
            let columns = v["schema"]["fields"]
                .as_array()
                .map(|fs| fs.iter().map(|f| (f["name"].as_str().unwrap_or("").to_string(), field_type(f))).collect())
                .unwrap_or_default();
            out.push(RemoteTable {
                reference: BigQuery::ident(&format!("{project}.{dataset}.{t}")),
                name: t,
                columns,
                local_only: Vec::new(),
                options: Vec::new(),
            });
        }
        Ok(out)
    }
}

/// A schema field (type + mode) → PostgreSQL type.
fn field_type(f: &Value) -> String {
    let base = pg_type(f["type"].as_str().unwrap_or("STRING"));
    if f["mode"].as_str() == Some("REPEATED") {
        match base.as_str() {
            "bigint" | "double precision" | "boolean" | "text" => format!("{base}[]"),
            _ => "jsonb".into(),
        }
    } else {
        base
    }
}

#[supabase_wrappers::wrappers_fdw(
    version = "0.1.0",
    author = "ontological-studio",
    website = "https://cloud.google.com/bigquery/docs/reference/rest",
    error_type = "OgError"
)]
pub struct OgBigqueryFdw {
    inner: SqlFdw<BigQuerySource>,
}

crate::sql_fdw_impl!(OgBigqueryFdw, BigQuerySource);

#[cfg(test)]
mod tests {
    #[test]
    fn types() {
        assert_eq!(super::pg_type("ARRAY<INT64>"), "bigint[]");
        assert_eq!(super::pg_type("STRUCT<a INT64>"), "jsonb");
        assert_eq!(super::pg_type("NUMERIC(10, 2)"), "numeric");
        assert_eq!(super::pg_type("TIMESTAMP"), "timestamptz");
    }
}
