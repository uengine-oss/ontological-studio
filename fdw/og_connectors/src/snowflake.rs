//! Snowflake over its SQL API (`/api/v2/statements`, HTTPS) — no ODBC/JDBC driver needed.
//!
//! ```sql
//! CREATE SERVER sf FOREIGN DATA WRAPPER og_snowflake_fdw
//!   OPTIONS (account 'myorg-myaccount', warehouse 'COMPUTE_WH', database 'SALES', role 'ANALYST');
//! CREATE USER MAPPING FOR PUBLIC SERVER sf OPTIONS (user 'SVC_FABRIC', password '<programmatic access token or PEM key>');
//! IMPORT FOREIGN SCHEMA public FROM SERVER sf INTO sales;      -- or 'DB.SCHEMA'
//! ```
//!
//! Authentication by the user mapping's `password`: a programmatic access token, or an
//! unencrypted PKCS#8 private key (`-----BEGIN PRIVATE KEY-----`, key-pair JWT), or with
//! `auth 'oauth'` an OAuth access token. `host` may replace `account` (a full
//! `https://….snowflakecomputing.com`, or a test endpoint).
//! Names written unquoted in lower case (`public`, `sales`) mean Snowflake's upper-case names,
//! as they would in Snowflake SQL.

use crate::core::*;
use crate::http;
use crate::sql::{Dialect, Source, SqlFdw};
use pgrx::pg_sys;
use serde_json::{json, Value};
use std::collections::{HashMap, VecDeque};
use std::time::{Duration, Instant};
use supabase_wrappers::prelude::*;

pub struct Snowflake;

impl Dialect for Snowflake {
    fn ident(name: &str) -> String {
        format!("\"{}\"", name.replace('"', "\"\""))
    }
    fn string(s: &str) -> String {
        // backslash starts an escape in Snowflake string literals
        format!("'{}'", s.replace('\\', "\\\\").replace('\'', "\\'"))
    }
    fn literal(c: &Cell) -> Option<String> {
        Some(match c {
            Cell::Bool(v) => (if *v { "TRUE" } else { "FALSE" }).into(),
            Cell::I8(v) => v.to_string(),
            Cell::I16(v) => v.to_string(),
            Cell::I32(v) => v.to_string(),
            Cell::I64(v) => v.to_string(),
            Cell::F32(v) if v.is_finite() => format!("{v:?}::FLOAT"),
            Cell::F64(v) if v.is_finite() => format!("{v:?}::FLOAT"),
            Cell::Numeric(v) => v.to_string(),
            Cell::String(v) => Self::string(v),
            Cell::Date(_) => format!("DATE {}", Self::string(&iso_date(unix_days(c)?))),
            Cell::Timestamp(_) => format!("{}::TIMESTAMP_NTZ", Self::string(&iso_datetime(unix_us(c)?, ' '))),
            Cell::Timestamptz(_) => format!("TO_TIMESTAMP_TZ({}, 6)", unix_us(c)?),
            _ => return None,
        })
    }
}

/// A name as Snowflake resolves it: written in lower case like an unquoted identifier, it is the
/// upper-case object.
pub fn sf_name(s: &str) -> String {
    let unquoted = s.chars().next().is_some_and(|c| c.is_ascii_lowercase() || c == '_')
        && s.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_' || c == '$');
    if unquoted { s.to_ascii_uppercase() } else { s.to_string() }
}

enum Auth {
    Token(String, &'static str),
    KeyPair { pem: String, account: String, user: String, cached: Option<(String, u64)> },
}

pub struct SnowflakeSource {
    agent: ureq::Agent,
    base: String,
    auth: Auth,
    context: HashMap<&'static str, String>,
    timeout: u64,
    // the running statement
    handle: Option<String>,
    rows: VecDeque<Vec<Value>>,
    partitions: VecDeque<usize>,
    types: Vec<String>,
    oids: Vec<pg_sys::Oid>,
}

fn message(v: &Value) -> Option<String> {
    v["message"].as_str().map(|m| match v["sqlState"].as_str() {
        Some(st) => format!("{m} (SQLSTATE {st})"),
        None => m.to_string(),
    })
}

/// Snowflake's epoch text (`1700000000.123456789`, maybe negative) → microseconds.
fn epoch_us(s: &str) -> Option<i64> {
    let s = s.trim();
    let (neg, s) = match s.strip_prefix('-') {
        Some(r) => (true, r),
        None => (false, s),
    };
    let (int, frac) = s.split_once('.').unwrap_or((s, ""));
    let mut f: String = frac.chars().take(7).collect();
    while f.len() < 7 {
        f.push('0');
    }
    // to the nearest microsecond, as PostgreSQL reads a longer fraction
    let tenths = f.parse::<i64>().ok()?;
    let us = int.parse::<i64>().ok()? * 1_000_000 + (tenths + 5) / 10;
    Some(if neg { -us } else { us })
}

/// One value of the result (always text or null) by its Snowflake type into a cell of `oid`.
fn cell(v: &Value, sf_type: &str, oid: pg_sys::Oid) -> R<Option<Cell>> {
    let Some(s) = as_text(v) else { return Ok(None) };
    let bad = || OgError::Value(format!("'{s}' ({sf_type})"));
    match sf_type {
        "date" => {
            let days: i64 = s.parse().map_err(|_| bad())?;
            match oid {
                pg_sys::DATEOID => cell_date(days).map(Some),
                _ => text_cell(&iso_date(days), oid),
            }
        }
        "time" => {
            let us = epoch_us(&s).ok_or_else(bad)?;
            text_cell(&iso_datetime(us, ' ')[11..], oid)
        }
        "timestamp_ntz" | "timestamp_ltz" | "timestamp_tz" => {
            // timestamp_tz: "<epoch> <offset minutes + 1440>"; the epoch is already UTC
            let us = epoch_us(s.split_whitespace().next().unwrap_or("")).ok_or_else(bad)?;
            match oid {
                pg_sys::TIMESTAMPTZOID => cell_timestamptz(us).map(Some),
                pg_sys::TIMESTAMPOID => cell_timestamp(us).map(Some),
                pg_sys::DATEOID => cell_date(us.div_euclid(86_400_000_000)).map(Some),
                _ if sf_type == "timestamp_ntz" => text_cell(&iso_datetime(us, ' '), oid),
                _ => text_cell(&rfc3339(us), oid),
            }
        }
        "binary" if oid == pg_sys::BYTEAOID => {
            let bytes: Option<Vec<u8>> = (0..s.len() / 2).map(|i| u8::from_str_radix(&s[2 * i..2 * i + 2], 16).ok()).collect();
            Ok(Some(bytea_cell(&bytes.ok_or_else(bad)?)))
        }
        _ => json_cell(v, oid),
    }
}

/// A Snowflake column (information_schema data_type, precision, scale) → PostgreSQL type.
pub fn pg_type(t: &str, precision: Option<i64>, scale: Option<i64>) -> String {
    match t.to_ascii_uppercase().as_str() {
        "NUMBER" | "DECIMAL" | "NUMERIC" | "INT" | "INTEGER" | "BIGINT" | "SMALLINT" | "TINYINT" | "BYTEINT" => {
            // INT/INTEGER are NUMBER(38,0) in Snowflake: whole numbers read as bigint (a value
            // beyond its range is an error, not a wrong number)
            match (precision, scale.unwrap_or(0)) {
                (_, 0) => "bigint".into(),
                (Some(p), s) => format!("numeric({p}, {s})"),
                (None, _) => "numeric".into(),
            }
        }
        "FLOAT" | "FLOAT4" | "FLOAT8" | "DOUBLE" | "DOUBLE PRECISION" | "REAL" => "double precision".into(),
        "BOOLEAN" => "boolean".into(),
        "DATE" => "date".into(),
        "TIME" => "time".into(),
        "TIMESTAMP_NTZ" | "DATETIME" => "timestamp".into(),
        "TIMESTAMP_LTZ" | "TIMESTAMP_TZ" => "timestamptz".into(),
        "VARIANT" | "OBJECT" | "ARRAY" | "MAP" => "jsonb".into(),
        "BINARY" | "VARBINARY" => "bytea".into(),
        _ => "text".into(),
    }
}

impl SnowflakeSource {
    fn token(&mut self) -> R<(String, &'static str)> {
        match &mut self.auth {
            Auth::Token(t, kind) => Ok((t.clone(), *kind)),
            Auth::KeyPair { pem, account, user, cached } => {
                let now = http::now_secs();
                if let Some((jwt, exp)) = cached {
                    if *exp > now + 60 {
                        return Ok((jwt.clone(), "KEYPAIR_JWT"));
                    }
                }
                let fp = http::public_key_fingerprint(pem)?;
                let qualified = format!("{account}.{user}");
                let exp = now + 3000;
                let jwt = http::jwt_rs256(
                    &json!({"alg": "RS256", "typ": "JWT"}),
                    &json!({"iss": format!("{qualified}.{fp}"), "sub": qualified, "iat": now, "exp": exp}),
                    pem,
                )?;
                *cached = Some((jwt.clone(), exp));
                Ok((jwt, "KEYPAIR_JWT"))
            }
        }
    }

    fn request(&mut self, method: &str, path: &str) -> R<ureq::Request> {
        let (token, kind) = self.token()?;
        Ok(self
            .agent
            .request(method, &format!("{}{}", self.base, path))
            .set("Authorization", &format!("Bearer {token}"))
            .set("X-Snowflake-Authorization-Token-Type", kind)
            .set("Accept", "application/json"))
    }

    fn get(&mut self, path: &str) -> R<(u16, Value)> {
        let r = self.request("GET", path)?;
        match r.call() {
            Ok(resp) => {
                let st = resp.status();
                Ok((st, resp.into_json().map_err(|e| OgError::Http(e.to_string()))?))
            }
            Err(e) => Err(http::error(e, message)),
        }
    }

    /// Runs `sql` to its first partition; the rest are fetched as they are read.
    fn execute(&mut self, sql: &str) -> R<Value> {
        let mut body = json!({ "statement": sql, "timeout": self.timeout, "parameters": { "TIMEZONE": "UTC" } });
        for (k, v) in &self.context {
            body[*k] = Value::String(v.clone());
        }
        let r = self.request("POST", "/api/v2/statements")?;
        let resp = r.send_json(body).map_err(|e| {
            let mut err = http::error(e, message);
            if let OgError::Remote(m) = &mut err {
                m.push_str(&format!("\n  SQL: {sql}"));
            }
            err
        })?;
        let mut status = resp.status();
        let mut v: Value = resp.into_json().map_err(|e| OgError::Http(e.to_string()))?;
        let handle = v["statementHandle"].as_str().unwrap_or_default().to_string();
        self.handle = Some(handle.clone());
        let start = Instant::now();
        let mut pause = 100u64;
        while status == 202 {
            // a cancelled query unwinds from here; `close` (end of scan) cancels at Snowflake
            pgrx::check_for_interrupts!();
            if start.elapsed() > Duration::from_secs(self.timeout.max(60)) {
                return Err(OgError::Remote(format!("statement {handle} still running after {} s", self.timeout)));
            }
            std::thread::sleep(Duration::from_millis(pause));
            pause = (pause * 2).min(2000);
            (status, v) = self.get(&format!("/api/v2/statements/{handle}"))?;
        }
        Ok(v)
    }

    fn take(&mut self, v: &Value) {
        if let Some(rows) = v["data"].as_array() {
            self.rows.extend(rows.iter().map(|r| r.as_array().cloned().unwrap_or_default()));
        }
    }

    fn query_all(&mut self, sql: &str) -> R<Vec<Vec<Value>>> {
        let first = self.execute(sql)?;
        self.prepare(&first);
        let mut out = Vec::new();
        while let Some(r) = self.next_raw()? {
            out.push(r);
        }
        self.handle = None;
        Ok(out)
    }

    fn prepare(&mut self, first: &Value) {
        self.rows.clear();
        self.take(first);
        let n = first["resultSetMetaData"]["partitionInfo"].as_array().map(|a| a.len()).unwrap_or(1);
        self.partitions = (1..n).collect();
        self.types = first["resultSetMetaData"]["rowType"]
            .as_array()
            .map(|a| a.iter().map(|c| c["type"].as_str().unwrap_or("text").to_ascii_lowercase()).collect())
            .unwrap_or_default();
    }

    fn next_raw(&mut self) -> R<Option<Vec<Value>>> {
        while self.rows.is_empty() {
            let (Some(p), Some(h)) = (self.partitions.pop_front(), self.handle.clone()) else { return Ok(None) };
            pgrx::check_for_interrupts!();
            let (_, v) = self.get(&format!("/api/v2/statements/{h}?partition={p}"))?;
            self.take(&v);
        }
        Ok(self.rows.pop_front())
    }
}

impl Source for SnowflakeSource {
    type D = Snowflake;

    fn connect(server: &ForeignServer) -> R<Self> {
        let o = connection_options(server);
        let account = o.get("account").cloned().unwrap_or_default();
        let base = match o.get("host").filter(|h| !h.is_empty()) {
            Some(_) => http::base_url(&o, 443, &[443])?,
            None if !account.is_empty() => format!("https://{}.snowflakecomputing.com", account.to_ascii_lowercase()),
            None => return Err(opt_err("server option 'account' (or 'host') is required")),
        };
        // the account part of the JWT issuer: the account identifier, upper case, '.' → '-'
        let account_id = if account.is_empty() {
            base.trim_start_matches("https://").trim_start_matches("http://").split(".snowflakecomputing").next().unwrap_or("").to_string()
        } else {
            account.clone()
        }
        .split('.')
        .next()
        .unwrap_or("")
        .to_ascii_uppercase();
        let secret = o.get("password").or_else(|| o.get("token")).cloned().unwrap_or_default();
        let auth = if secret.contains("PRIVATE KEY") {
            let user = o.get("user").cloned().ok_or_else(|| opt_err("user mapping option 'user' is required for key-pair authentication"))?;
            Auth::KeyPair { pem: secret, account: account_id, user: user.to_ascii_uppercase(), cached: None }
        } else if o.get("auth").map(|a| a.eq_ignore_ascii_case("oauth")).unwrap_or(false) {
            Auth::Token(secret, "OAUTH")
        } else {
            Auth::Token(secret, "PROGRAMMATIC_ACCESS_TOKEN")
        };
        let mut context = HashMap::new();
        for k in ["warehouse", "database", "role"] {
            if let Some(v) = o.get(k).filter(|v| !v.is_empty()) {
                context.insert(k, sf_name(v));
            }
        }
        Ok(Self {
            agent: http::agent(&o),
            base,
            auth,
            context,
            timeout: o.get("statement_timeout").and_then(|v| v.parse().ok()).unwrap_or(3600),
            handle: None,
            rows: VecDeque::new(),
            partitions: VecDeque::new(),
            types: Vec::new(),
            oids: Vec::new(),
        })
    }

    fn run(&mut self, sql: &str, oids: &[pg_sys::Oid]) -> R<()> {
        let first = self.execute(sql)?;
        self.prepare(&first);
        self.oids = oids.to_vec();
        Ok(())
    }

    fn next_row(&mut self) -> R<Option<Vec<Option<Cell>>>> {
        let Some(vals) = self.next_raw()? else {
            self.handle = None;
            return Ok(None);
        };
        let mut out = Vec::with_capacity(self.oids.len());
        for (i, oid) in self.oids.iter().enumerate() {
            let ty = self.types.get(i).map(String::as_str).unwrap_or("text");
            out.push(match vals.get(i) {
                Some(v) => cell(v, ty, *oid)?,
                None => None,
            });
        }
        Ok(Some(out))
    }

    fn close(&mut self) {
        // a statement stopped before its last row: let Snowflake stop it too
        if let Some(h) = self.handle.take() {
            if let Ok(r) = self.request("POST", &format!("/api/v2/statements/{h}/cancel")) {
                let _ = r.send_json(json!({}));
            }
        }
        self.rows.clear();
        self.partitions.clear();
    }

    fn tables(&mut self, remote_schema: &str) -> R<Vec<RemoteTable>> {
        let (db, schema) = match remote_schema.split_once('.') {
            Some((d, s)) => (sf_name(d), sf_name(s)),
            None => (
                self.context.get("database").cloned().ok_or_else(|| opt_err("name the database: server option 'database' or 'DB.SCHEMA'"))?,
                sf_name(remote_schema),
            ),
        };
        let rows = self.query_all(&format!(
            "SELECT table_name, column_name, data_type, numeric_precision, numeric_scale \
               FROM {}.INFORMATION_SCHEMA.COLUMNS WHERE table_schema = {} ORDER BY table_name, ordinal_position",
            Snowflake::ident(&db),
            Snowflake::string(&schema)
        ))?;
        let mut out: Vec<RemoteTable> = Vec::new();
        for r in rows {
            let (Some(t), Some(c), Some(ty)) = (r.first().and_then(as_text), r.get(1).and_then(as_text), r.get(2).and_then(as_text)) else {
                continue;
            };
            let num = |i: usize| r.get(i).and_then(as_text).and_then(|x| x.parse::<i64>().ok());
            let pg = pg_type(&ty, num(3), num(4));
            match out.last_mut() {
                Some(last) if last.name == t => last.columns.push((c, pg)),
                _ => out.push(RemoteTable {
                    reference: format!("{}.{}.{}", Snowflake::ident(&db), Snowflake::ident(&schema), Snowflake::ident(&t)),
                    name: t,
                    columns: vec![(c, pg)],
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
    website = "https://docs.snowflake.com/en/developer-guide/sql-api/index",
    error_type = "OgError"
)]
pub struct OgSnowflakeFdw {
    inner: SqlFdw<SnowflakeSource>,
}

crate::sql_fdw_impl!(OgSnowflakeFdw, SnowflakeSource);

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn epochs() {
        assert_eq!(epoch_us("1700000000.123456789"), Some(1_700_000_000_123_457));
        assert_eq!(epoch_us("1717234200.122999907"), Some(1_717_234_200_123_000));
        assert_eq!(epoch_us("-1.500000000"), Some(-1_500_000));
        assert_eq!(epoch_us("5"), Some(5_000_000));
    }
    #[test]
    fn names() {
        assert_eq!(sf_name("public"), "PUBLIC");
        assert_eq!(sf_name("MixedCase"), "MixedCase");
        assert_eq!(sf_name("my-db"), "my-db");
    }
    #[test]
    fn types() {
        assert_eq!(pg_type("NUMBER", Some(38), Some(0)), "bigint");
        assert_eq!(pg_type("NUMBER", Some(10), Some(0)), "bigint");
        assert_eq!(pg_type("NUMBER", Some(12), Some(2)), "numeric(12, 2)");
        assert_eq!(pg_type("TIMESTAMP_LTZ", None, None), "timestamptz");
    }
}
