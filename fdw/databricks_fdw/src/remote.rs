//! `databricks_fdw_remote_query(server, sql)` — one statement, run whole on the warehouse.
//!
//! The planner pushes a join or an aggregate over one server's tables (`pushdown.rs`), but not
//! a grouped subquery joined to another table, `NOT IN` over a CTE, scalar subqueries or a
//! recursive CTE: those fetch every table and finish here, 16–77 s where the warehouse alone
//! takes 1–2 s. A caller that already knows every table of its query is on one Databricks
//! server — Studio, after translating its PostgreSQL to Databricks SQL — sends the statement
//! here instead, and falls back to the foreign tables when the warehouse refuses it.
//!
//! Rows come back as `(n, item)`: row 0 is `{"columns": [...], "types": [...]}` (Databricks
//! type names), then one JSON array of values per result row, in order. Values are typed by
//! the result manifest (numbers, booleans, strings; dates and timestamps as the warehouse
//! writes them).
//!
//! Read-only: one SELECT / WITH statement, no write or DDL keyword anywhere outside a quoted
//! string. The token in the user mapping may be able to write; this function must not.
//! EXECUTE is revoked from PUBLIC by whoever installs it (Studio grants its query role).

use super::{as_text, Client, DbxError, R};
use pgrx::pg_sys;
use pgrx::prelude::*;
use pgrx::Json;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::ffi::{CStr, CString};

const REFUSED: &[&str] = &[
    "INSERT", "UPDATE", "DELETE", "MERGE", "CREATE", "DROP", "ALTER", "TRUNCATE", "GRANT", "REVOKE", "COPY",
    "OPTIMIZE", "VACUUM", "REFRESH", "CACHE", "UNCACHE", "MSCK", "REPAIR", "RESTORE", "REPLACE", "LOAD",
];

/// The words of `sql` outside quotes, and the number of statements (`;` outside quotes).
fn words(sql: &str) -> (Vec<String>, usize) {
    let b: Vec<char> = sql.chars().collect();
    let (mut out, mut statements, mut i) = (Vec::new(), 1usize, 0usize);
    while i < b.len() {
        let c = b[i];
        if c == '\'' || c == '"' || c == '`' {
            let mut j = i + 1;
            while j < b.len() {
                if b[j] == '\\' && c != '`' {
                    j += 2;
                    continue;
                }
                if b[j] == c {
                    if j + 1 < b.len() && b[j + 1] == c {
                        j += 2;
                        continue;
                    }
                    break;
                }
                j += 1;
            }
            i = j + 1;
        } else if c == '-' && b.get(i + 1) == Some(&'-') || c == '/' && b.get(i + 1) == Some(&'*') {
            // comments are refused outright: they could hide nothing, but the caller never sends one
            out.push("--".into());
            i += 2;
        } else if c == ';' {
            if b[i + 1..].iter().any(|x| !x.is_whitespace()) {
                statements += 1;
            }
            i += 1;
        } else if c.is_alphanumeric() || c == '_' {
            let mut j = i;
            while j < b.len() && (b[j].is_alphanumeric() || b[j] == '_') {
                j += 1;
            }
            out.push(b[i..j].iter().collect::<String>().to_uppercase());
            i = j;
        } else {
            i += 1;
        }
    }
    (out, statements)
}

fn check(sql: &str) -> R<()> {
    let (w, statements) = words(sql);
    if statements > 1 {
        return Err(DbxError::Option("remote_query: one statement only".into()));
    }
    if !matches!(w.first().map(String::as_str), Some("SELECT" | "WITH")) {
        return Err(DbxError::Option("remote_query: only SELECT / WITH statements run here".into()));
    }
    if w.iter().any(|x| x == "--") {
        return Err(DbxError::Option("remote_query: comments are not accepted".into()));
    }
    if let Some(bad) = w.iter().find(|x| REFUSED.contains(&x.as_str())) {
        return Err(DbxError::Option(format!("remote_query: '{bad}' is not allowed (read-only)")));
    }
    Ok(())
}

/// Options of a databricks_fdw server, by name.
fn server(name: &str) -> R<(pg_sys::Oid, HashMap<String, String>)> {
    let cname = CString::new(name).map_err(|_| DbxError::Option("bad server name".into()))?;
    let mut out = HashMap::new();
    unsafe {
        let srv = pg_sys::GetForeignServerByName(cname.as_ptr(), true);
        if srv.is_null() {
            return Err(DbxError::Option(format!("server '{name}' does not exist")));
        }
        let fdw = pg_sys::GetForeignDataWrapper((*srv).fdwid);
        let fdwname = CStr::from_ptr((*fdw).fdwname).to_string_lossy().into_owned();
        if fdwname != "databricks_fdw" {
            return Err(DbxError::Option(format!("server '{name}' is not a databricks_fdw server ({fdwname})")));
        }
        let opts = (*srv).options;
        pgrx::memcx::current_context(|mcx| {
            if let Some(list) = pgrx::list::List::<*mut core::ffi::c_void>::downcast_ptr_in_memcx(opts, mcx) {
                for p in list.iter() {
                    let def = *p as *mut pg_sys::DefElem;
                    let k = CStr::from_ptr((*def).defname).to_string_lossy().into_owned();
                    let v = CStr::from_ptr(pg_sys::defGetString(def)).to_string_lossy().into_owned();
                    out.insert(k, v);
                }
            }
        });
        Ok(((*srv).serverid, out))
    }
}

fn typed(v: &Value, ty: &str) -> Value {
    let Some(s) = as_text(v) else { return Value::Null };
    match ty {
        "BYTE" | "SHORT" | "INT" | "LONG" => s.parse::<i64>().map(Value::from).unwrap_or(Value::String(s)),
        "FLOAT" | "DOUBLE" | "DECIMAL" => s
            .parse::<f64>()
            .ok()
            .and_then(|f| serde_json::Number::from_f64(f).map(Value::Number))
            .unwrap_or(Value::String(s)),
        "BOOLEAN" => Value::Bool(s == "true"),
        _ => Value::String(s),
    }
}

fn run(server_name: &str, sql: &str) -> R<Vec<(i64, Json)>> {
    check(sql)?;
    let (oid, opts) = server(server_name)?;
    let client = Client::of(&opts, oid)?;
    let mut resp = client.execute_waiting(sql, true, 5)?;
    let cols = resp["manifest"]["schema"]["columns"].as_array().cloned().unwrap_or_default();
    let names: Vec<Value> = cols.iter().map(|c| c["name"].clone()).collect();
    let types: Vec<String> = cols.iter().map(|c| c["type_name"].as_str().unwrap_or("STRING").to_string()).collect();
    let mut out = vec![(0i64, Json(json!({"columns": names, "types": types})))];
    loop {
        let page = &resp["result"];
        for r in page["data_array"].as_array().into_iter().flatten() {
            let vals: Vec<Value> = r
                .as_array()
                .map(|a| a.iter().enumerate().map(|(i, v)| typed(v, types.get(i).map(String::as_str).unwrap_or(""))).collect())
                .unwrap_or_default();
            out.push((out.len() as i64, Json(Value::Array(vals))));
        }
        match page["next_chunk_internal_link"].as_str() {
            Some(link) => {
                pgrx::check_for_interrupts!();
                let next = client.get(link)?;
                resp = json!({ "result": next });
            }
            None => break,
        }
    }
    Ok(out)
}

#[pg_extern(parallel_unsafe, volatile)]
fn databricks_fdw_remote_query(
    server: &str,
    sql: &str,
) -> TableIterator<'static, (name!(n, i64), name!(item, Json))> {
    match run(server, sql) {
        Ok(rows) => TableIterator::new(rows),
        Err(e) => {
            let report: pgrx::pg_sys::panic::ErrorReport = e.into();
            report.report(pgrx::PgLogLevel::ERROR);
            unreachable!()
        }
    }
}

#[cfg(test)]
mod tests {
    use super::check;
    #[test]
    fn guard() {
        assert!(check("SELECT 1").is_ok());
        assert!(check("WITH a AS (SELECT 1) SELECT * FROM a").is_ok());
        assert!(check("SELECT 'drop table x; insert' FROM t").is_ok());
        assert!(check("SELECT 1; SELECT 2").is_err());
        assert!(check("SELECT 1;").is_ok());
        assert!(check("WITH a AS (SELECT 1) INSERT INTO t SELECT * FROM a").is_err());
        assert!(check("DROP TABLE t").is_err());
        assert!(check("SELECT 1 -- x").is_err());
        assert!(check("SELECT `drop` FROM t").is_ok());
    }
}
