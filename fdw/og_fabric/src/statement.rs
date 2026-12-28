//! Datasource statements — a small SQL dialect for managing the fabric.
//!
//! PostgreSQL offers an extension no hook to add top-level grammar, so `CREATE DATASOURCE …`
//! cannot be a statement the server parses. It is text that is *translated* to SQL the server does
//! parse: `fabric.translate` returns that SQL, `fabric.run` runs it.
//!
//! ```text
//! CREATE DATASOURCE erp WITH ENGINE = 'postgres', PARAMETERS = {"host": …, "schema": "erp"}
//! DROP DATASOURCE erp            REFRESH DATASOURCE erp
//! SHOW DATASOURCES               SHOW TABLES FROM erp
//! SHOW COLUMNS FROM erp.item     SHOW ROWS FROM erp.item LIMIT 5
//! ```
//!
//! Graphs, virtual nodes and Cypher are the graph engine's statements, not these.

use crate::datasource::owns_sql;
use crate::spiu::{lit, one};
use pgrx::prelude::*;
use pgrx::JsonB;
use serde_json::{Map, Value};

type R<T> = Result<T, String>;

const NOT_OURS: &str = "not a datasource statement: expected CREATE, DROP or REFRESH DATASOURCE, or SHOW \
     DATASOURCES, TABLES, COLUMNS or ROWS";

#[derive(Debug, Clone, PartialEq)]
enum Tok {
    /// A bare or double-quoted identifier, as written.
    Word(String),
    Str(String),
    Sym(char),
    /// A `{ … }` block, kept verbatim: datasource parameters are JSON.
    Json(String),
}

fn tokenize(src: &str) -> R<Vec<Tok>> {
    let cs: Vec<char> = src.chars().collect();
    let mut out = Vec::new();
    let mut i = 0;
    while i < cs.len() {
        let c = cs[i];
        if c.is_whitespace() {
            i += 1;
        } else if c == '-' && cs.get(i + 1) == Some(&'-') {
            while i < cs.len() && cs[i] != '\n' {
                i += 1;
            }
        } else if c == '\'' {
            let mut s = String::new();
            i += 1;
            loop {
                match cs.get(i) {
                    None => return Err("unterminated string".into()),
                    Some('\'') if cs.get(i + 1) == Some(&'\'') => {
                        s.push('\'');
                        i += 2;
                    }
                    Some('\'') => {
                        i += 1;
                        break;
                    }
                    Some(ch) => {
                        s.push(*ch);
                        i += 1;
                    }
                }
            }
            out.push(Tok::Str(s));
        } else if c == '"' {
            let end = cs[i + 1..].iter().position(|&x| x == '"').ok_or("unterminated quoted identifier")?;
            out.push(Tok::Word(cs[i + 1..i + 1 + end].iter().collect()));
            i += end + 2;
        } else if c == '{' {
            // Balanced braces, minding strings inside the block.
            let (start, mut depth, mut in_str, mut quote) = (i, 0i32, false, '"');
            loop {
                match cs.get(i) {
                    None => return Err("unterminated { … } block".into()),
                    Some('\\') if in_str => i += 1,
                    Some(q @ ('"' | '\'')) if !in_str => {
                        in_str = true;
                        quote = *q;
                    }
                    Some(q) if in_str && *q == quote => in_str = false,
                    Some('{') if !in_str => depth += 1,
                    Some('}') if !in_str => depth -= 1,
                    _ => {}
                }
                i += 1;
                if depth == 0 {
                    break;
                }
            }
            out.push(Tok::Json(cs[start..i].iter().collect()));
        } else if c.is_alphanumeric() || c == '_' {
            let start = i;
            while i < cs.len() && (cs[i].is_alphanumeric() || cs[i] == '_') {
                i += 1;
            }
            out.push(Tok::Word(cs[start..i].iter().collect()));
        } else {
            out.push(Tok::Sym(c));
            i += 1;
        }
    }
    Ok(out)
}

struct P<'a> {
    t: Vec<Tok>,
    i: usize,
    params: &'a Map<String, Value>,
}

impl P<'_> {
    fn peek_kw(&self, kw: &str) -> bool {
        matches!(self.t.get(self.i), Some(Tok::Word(w)) if w.eq_ignore_ascii_case(kw))
    }
    fn kw(&mut self, kw: &str) -> bool {
        let hit = self.peek_kw(kw);
        if hit {
            self.i += 1;
        }
        hit
    }
    fn expect_kw(&mut self, kw: &str) -> R<()> {
        if self.kw(kw) {
            Ok(())
        } else {
            Err(format!("expected {kw}{}", self.near()))
        }
    }
    fn sym(&mut self, c: char) -> bool {
        let hit = self.t.get(self.i) == Some(&Tok::Sym(c));
        if hit {
            self.i += 1;
        }
        hit
    }
    fn word(&mut self, what: &str) -> R<String> {
        match self.t.get(self.i) {
            Some(Tok::Word(w)) => {
                self.i += 1;
                Ok(w.clone())
            }
            _ => Err(format!("expected {what}{}", self.near())),
        }
    }
    /// `name` or `schema.name`.
    fn qualified(&mut self, what: &str) -> R<String> {
        let mut s = self.word(what)?;
        while self.sym('.') {
            s.push('.');
            s.push_str(&self.word(what)?);
        }
        Ok(s)
    }
    fn near(&self) -> String {
        match self.t.get(self.i) {
            None => " at the end of the statement".into(),
            Some(Tok::Word(w)) => format!(", found '{w}'"),
            Some(Tok::Str(s)) => format!(", found '{s}'"),
            Some(Tok::Sym(c)) => format!(", found '{c}'"),
            Some(Tok::Json(_)) => ", found a { … } block".into(),
        }
    }
    fn end(&self) -> R<()> {
        if self.i == self.t.len() {
            Ok(())
        } else {
            Err(format!("unexpected text after the statement{}", self.near()))
        }
    }
}

/// A `PARAMETERS` block as strict JSON. It may be written as JSON or as a
/// map — bare keys, single-quoted strings — and may name query
/// parameters (`password: $pw`), which is how a secret stays out of the
/// statement text and so out of logs and query history.
fn resolve_block(raw: &str, params: &Map<String, Value>) -> R<String> {
    let cs: Vec<char> = raw.chars().collect();
    let mut out = String::with_capacity(raw.len());
    let mut i = 0;
    while i < cs.len() {
        let c = cs[i];
        if c == '"' {
            let start = i;
            i += 1;
            while i < cs.len() && cs[i] != '"' {
                if cs[i] == '\\' {
                    i += 1;
                }
                i += 1;
            }
            i += 1;
            out.extend(&cs[start..i.min(cs.len())]);
        } else if c == '\'' {
            let mut v = String::new();
            i += 1;
            loop {
                match cs.get(i) {
                    None => return Err("unterminated string in the parameter block".into()),
                    Some('\'') if cs.get(i + 1) == Some(&'\'') => {
                        v.push('\'');
                        i += 2;
                    }
                    Some('\'') => {
                        i += 1;
                        break;
                    }
                    Some(ch) => {
                        v.push(*ch);
                        i += 1;
                    }
                }
            }
            out.push_str(&Value::String(v).to_string());
        } else if c == '$' {
            let start = i + 1;
            i += 1;
            while i < cs.len() && (cs[i].is_alphanumeric() || cs[i] == '_') {
                i += 1;
            }
            let name: String = cs[start..i].iter().collect();
            let v = params.get(&name).ok_or(format!("parameter ${name} was not supplied"))?;
            out.push_str(&v.to_string());
        } else if c.is_alphabetic() || c == '_' {
            let start = i;
            while i < cs.len() && (cs[i].is_alphanumeric() || cs[i] == '_') {
                i += 1;
            }
            let word: String = cs[start..i].iter().collect();
            let is_key = cs[i..].iter().find(|x| !x.is_whitespace()) == Some(&':');
            if is_key {
                out.push_str(&Value::String(word).to_string());
            } else {
                out.push_str(&word); // true, false, null
            }
        } else {
            out.push(c);
            i += 1;
        }
    }
    serde_json::from_str::<Map<String, Value>>(&out)
        .map_err(|e| format!("the parameter block is not a map of settings: {e}"))?;
    Ok(out)
}

/// Leading whitespace and comments off, trailing semicolons off.
fn trim_statement(s: &str) -> &str {
    let mut s = s.trim();
    loop {
        if let Some(rest) = s.strip_prefix("--").or_else(|| s.strip_prefix("//")) {
            s = rest.split_once('\n').map_or("", |(_, r)| r).trim_start();
        } else if let Some(rest) = s.strip_prefix("/*") {
            s = rest.split_once("*/").map_or("", |(_, r)| r).trim_start();
        } else {
            break;
        }
    }
    s.trim_end_matches(|c: char| c == ';' || c.is_whitespace())
}

fn first_words(s: &str, n: usize) -> Vec<String> {
    s.split(|c: char| !(c.is_alphanumeric() || c == '_'))
        .filter(|w| !w.is_empty())
        .take(n)
        .map(|w| w.to_ascii_uppercase())
        .collect()
}

/// The statement with its parameter block blanked — what is safe to keep in an audit trail.
fn redacted(stmt: &str) -> String {
    match (stmt.find('{'), stmt.rfind('}')) {
        (Some(a), Some(b)) if a < b => format!("{}{{…}}{}", &stmt[..a], &stmt[b + 1..]),
        // a block that never closes: keep nothing of it
        (Some(a), _) => format!("{}{{…", &stmt[..a]),
        _ => stmt.to_string(),
    }
}

/// Whether a statement changes the fabric.
fn is_write(stmt: &str) -> bool {
    first_words(trim_statement(stmt), 1).first().map(String::as_str) != Some("SHOW")
}

fn check_registered(ds: &str) -> R<()> {
    let known = one::<bool>("SELECT true FROM fabric.datasource WHERE name = $1", &[ds.into()])
        .map_err(|e| e.to_string())?
        .unwrap_or(false);
    if known {
        Ok(())
    } else {
        Err(format!("datasource '{ds}' is not registered"))
    }
}

/// `FROM <datasource>.<table>`, split at the first dot.
fn source_table(p: &mut P) -> R<(String, String)> {
    if !(p.kw("FROM") || p.kw("IN")) {
        return Err(format!("expected FROM <datasource>.<table>{}", p.near()));
    }
    let name = p.qualified("a datasource table")?;
    let (ds, table) = name.split_once('.').ok_or_else(|| format!("expected <datasource>.<table>, found '{name}'"))?;
    check_registered(ds)?;
    Ok((ds.to_string(), table.to_string()))
}

/// A statement as SQL.
///
/// `bound` is the way out for what must not be written into the SQL: the parameter block of
/// `CREATE DATASOURCE`, which holds the source's password. PostgreSQL logs the text of a failed
/// statement, but not its bind values (`log_parameter_max_length_on_error` is 0 by default), so
/// the caller binds it as `$1`.
fn translate_statement(stmt: &str, params: &Map<String, Value>, bound: &mut Option<String>) -> R<String> {
    let s = trim_statement(stmt);
    if s.is_empty() {
        return Err("empty statement".into());
    }
    let mut p = P { t: tokenize(s)?, i: 0, params };
    let sql = if p.kw("CREATE") {
        if !(p.kw("DATASOURCE") || p.kw("DATABASE")) {
            return Err(NOT_OURS.into());
        }
        let name = p.word("a datasource name")?;
        p.kw("WITH");
        p.expect_kw("ENGINE")?;
        p.sym('=');
        let engine = match p.t.get(p.i) {
            Some(Tok::Str(e)) | Some(Tok::Word(e)) => e.clone(),
            _ => return Err(format!("expected an engine name{}", p.near())),
        };
        p.i += 1;
        p.sym(',');
        if !(p.kw("PARAMETERS") || p.kw("OPTIONS")) {
            return Err(format!("expected PARAMETERS = {{ … }}{}", p.near()));
        }
        p.sym('=');
        let json = match p.t.get(p.i) {
            Some(Tok::Json(j)) => resolve_block(j, p.params)?,
            _ => return Err(format!("expected PARAMETERS = {{ … }}{}", p.near())),
        };
        p.i += 1;
        *bound = Some(json);
        format!("SELECT fabric.create_datasource({}, {}, $1::jsonb) AS result", lit(&name), lit(&engine))
    } else if p.kw("DROP") {
        if !p.kw("DATASOURCE") {
            return Err(NOT_OURS.into());
        }
        format!("SELECT fabric.drop_datasource({}) AS result", lit(&p.word("a datasource name")?))
    } else if p.kw("REFRESH") {
        p.expect_kw("DATASOURCE")?;
        format!("SELECT fabric.refresh_datasource({}) AS result", lit(&p.word("a datasource name")?))
    } else if p.kw("SHOW") {
        if p.kw("DATASOURCES") {
            format!(
                "SELECT d.name, d.engine, d.options->>'host' AS host, \
                        (SELECT count(*) FROM pg_foreign_table ft JOIN pg_class c ON c.oid = ft.ftrelid \
                           JOIN pg_namespace n ON n.oid = c.relnamespace WHERE {}) AS tables \
                   FROM fabric.datasource d ORDER BY d.name",
                owns_sql("d.name", "n.nspname")
            )
        } else if p.kw("TABLES") {
            if !(p.kw("FROM") || p.kw("IN")) {
                return Err(format!("expected FROM <datasource>{}", p.near()));
            }
            let ds = p.word("a datasource name")?;
            check_registered(&ds)?;
            format!(
                "SELECT n.nspname || '.' || c.relname AS \"table\", \
                        (SELECT count(*) FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 \
                            AND NOT a.attisdropped) AS columns \
                   FROM pg_foreign_table ft \
                   JOIN pg_class c ON c.oid = ft.ftrelid JOIN pg_namespace n ON n.oid = c.relnamespace \
                   JOIN fabric.datasource d ON {} \
                  WHERE d.name = {} ORDER BY 1",
                owns_sql("d.name", "n.nspname"),
                lit(&ds)
            )
        } else if p.kw("COLUMNS") {
            let (ds, table) = source_table(&mut p)?;
            // The foreign table's own columns, as IMPORT FOREIGN SCHEMA brought them in (types and
            // NOT NULL come from the source).
            format!(
                "SELECT a.attname AS \"column\", format_type(a.atttypid, a.atttypmod) AS type, \
                        NOT a.attnotnull AS nullable \
                   FROM pg_attribute a \
                  WHERE a.attrelid = {}::regclass AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum",
                lit(&local_table(&ds, &table)?)
            )
        } else if p.kw("ROWS") {
            // SHOW ROWS FROM <datasource>.<table> [LIMIT n] — a few rows of a source table as it is
            let (ds, table) = source_table(&mut p)?;
            let limit = if p.kw("LIMIT") {
                let n = p.word("a row count")?;
                n.parse::<u32>().map_err(|_| format!("LIMIT expects a number, found '{n}'"))?
            } else {
                10
            };
            format!("SELECT to_jsonb(t) AS row FROM {} t LIMIT {}", local_table(&ds, &table)?, limit.clamp(1, 200))
        } else {
            return Err(NOT_OURS.into());
        }
    } else {
        return Err(NOT_OURS.into());
    };
    p.end()?;
    Ok(sql)
}

/// The foreign table behind `<datasource>.<table>`, quoted. The datasource's own schema wins over
/// the schemas of its single-table imports.
fn local_table(ds: &str, table: &str) -> R<String> {
    one::<String>(
        &format!(
            "SELECT format('%I.%I', n.nspname, c.relname) FROM pg_foreign_table ft
               JOIN pg_class c ON c.oid = ft.ftrelid JOIN pg_namespace n ON n.oid = c.relnamespace
              WHERE c.relname = $2 AND {}
              ORDER BY n.nspname = $1 DESC, n.nspname LIMIT 1",
            owns_sql("$1", "n.nspname")
        ),
        &[ds.into(), table.into()],
    )
    .map_err(|e| e.to_string())?
    .ok_or_else(|| format!("'{ds}.{table}' is not a table of that datasource"))
}

fn as_map(params: JsonB) -> Map<String, Value> {
    match params.0 {
        Value::Object(m) => m,
        _ => Map::new(),
    }
}

/// The SQL a datasource statement stands for. Translating has no effect of its own. A datasource's
/// parameters are not in it: they stay `$1`.
#[pg_extern]
fn translate(statement: &str, params: default!(JsonB, "'{}'")) -> String {
    translate_statement(statement, &as_map(params), &mut None).unwrap_or_else(|e| error!("datasource statement: {e}"))
}

/// Run a datasource statement, one jsonb object per result row. `params` supplies the `$name`s of
/// a parameter block, so a password need not be part of the statement text.
#[pg_extern]
fn run(statement: &str, params: default!(JsonB, "'{}'")) -> SetOfIterator<'static, JsonB> {
    let started = std::time::Instant::now();
    let mut bound: Option<String> = None;
    let sql = translate_statement(statement, &as_map(params), &mut bound)
        .unwrap_or_else(|e| error!("datasource statement: {e}"));
    let query = format!("SELECT to_jsonb(t) FROM ({sql}) t");
    let collect = |rows: Result<spi::SpiTupleTable<'_>, spi::Error>| -> Vec<JsonB> {
        rows.unwrap_or_else(|e| error!("{e}")).filter_map(|r| r.get::<JsonB>(1).ok().flatten()).collect()
    };
    if !is_write(statement) {
        return SetOfIterator::new(Spi::connect(|c| collect(c.select(&query, None, &[]))));
    }
    let rows = Spi::connect_mut(|c| match bound.as_deref() {
        Some(value) => collect(c.update(&query, None, &[value.into()])),
        None => collect(c.update(&query, None, &[])),
    });
    Spi::run_with_args(
        "INSERT INTO fabric.audit (statement, duration_ms) VALUES ($1, $2)",
        &[redacted(trim_statement(statement)).into(), (started.elapsed().as_secs_f64() * 1000.0).into()],
    )
    .expect("audit entry");
    SetOfIterator::new(rows)
}
