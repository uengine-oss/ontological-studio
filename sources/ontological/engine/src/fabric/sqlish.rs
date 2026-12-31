//! Fabric statements — a small SQL dialect for managing the fabric, and the way
//! a Cypher query enters from a PostgreSQL client.
//!
//! PostgreSQL offers an extension no hook to add top-level grammar (ADR-008), so
//! `CREATE DATASOURCE …` cannot be a statement the server parses. What it can be
//! is text that is *translated* to SQL the server does parse: this module is
//! that translation, and nothing else. `og_fabric_translate` returns the SQL;
//! the gateway in `sql-gateway/` asks for it and sends the result in the
//! client's place, and `og_fabric` runs it for callers that have no gateway.
//!
//! Keeping the grammar here rather than in the gateway means the regression
//! suite covers it, and the gateway stays a relay that knows only which
//! statements to ask about.
//!
//! Statements about datasources are recognised here and handed to the `og_fabric` extension, which
//! holds their grammar (ADR-030); the rest is the graph's.
//!
//! ```text
//! CREATE DATASOURCE erp WITH ENGINE = 'postgres', PARAMETERS = {"host": …, "schema": "erp"}
//! DROP DATASOURCE erp            REFRESH DATASOURCE erp
//! SHOW DATASOURCES               SHOW TABLES FROM erp
//! SHOW COLUMNS FROM erp.item      SHOW ROWS FROM erp.item LIMIT 5
//! CREATE GRAPH scm               SHOW GRAPHS              USE GRAPH scm
//! CREATE VIRTUAL NODE Item FROM erp.item KEY item_id [PROPERTIES (name, safety_stock AS safety)]
//! CREATE VIRTUAL RELATIONSHIP SHIPS FROM Shipment(ref_po_no) TO PurchaseOrder(po_id)
//! CREATE VIRTUAL RELATIONSHIP ENDS_AT FROM Cable(end_id) WHERE end_kind = 'OFFICE' TO Office(id)
//!     -- several columns: FROM Log(equip, port) TO Port(equip, no); any of several: … OR FROM Log(peer) TO Port(id)
//! SHOW VIRTUAL NODES             SHOW VIRTUAL RELATIONSHIPS
//! DROP VIRTUAL NODE Item         DROP VIRTUAL RELATIONSHIP SHIPS
//! MATERIALIZE VIRTUAL NODE Customer
//! CREATE VIRTUAL NODE Score KEY supplier_id AS SELECT … FROM erp.a JOIN wms.b …
//! EXPLAIN FABRIC MATCH …
//! MATCH (s:Supplier) RETURN s.name          -- any Cypher query
//! ```
//!
//! `IN <graph>` may follow the name in any node or relationship statement;
//! without it the graph is the one `USE GRAPH` chose, or the only one there is.

use crate::catalog::types;
use crate::spiu::{lit, one};
use pgrx::prelude::*;
use pgrx::JsonB;
use serde_json::{Map, Value};

type R<T> = Result<T, String>;

#[derive(Debug, Clone, PartialEq)]
enum Tok {
    /// A bare or double-quoted identifier, as written.
    Word(String),
    Str(String),
    Sym(char),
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
    /// The graph the caller is in (`og_cypher`'s argument), when there is one.
    graph: Option<&'a str>,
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
    fn expect_sym(&mut self, c: char) -> R<()> {
        if self.sym(c) {
            Ok(())
        } else {
            Err(format!("expected '{c}'{}", self.near()))
        }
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
        }
    }
    fn end(&self) -> R<()> {
        if self.i == self.t.len() {
            Ok(())
        } else {
            Err(format!("unexpected text after the statement{}", self.near()))
        }
    }
    /// An optional `IN <graph>`, else the session's graph.
    fn graph(&mut self) -> R<String> {
        if self.kw("IN") {
            self.kw("GRAPH");
            let g = self.word("a graph name")?;
            return check_graph(&g);
        }
        default_graph(self.graph)
    }
}

fn check_graph(name: &str) -> R<String> {
    let known = one::<bool>("SELECT true FROM og_catalog.graph WHERE name = $1", &[name.into()])
        .ok()
        .flatten()
        .unwrap_or(false);
    if known {
        Ok(name.to_string())
    } else {
        Err(format!("graph '{name}' does not exist"))
    }
}

/// The graph a statement is about when it does not say: the caller's own, when
/// it arrived through `og_cypher`; otherwise the session's.
fn default_graph(given: Option<&str>) -> R<String> {
    match given {
        Some(g) => check_graph(g),
        None => current_graph(),
    }
}

/// The graph `USE GRAPH` set for this session, or the only graph in the database.
fn current_graph() -> R<String> {
    let set = one::<String>("SELECT nullif(current_setting('og.graph', true), '')", &[]).ok().flatten();
    if let Some(g) = set {
        return check_graph(&g);
    }
    let graphs: Vec<String> = Spi::connect(|c| {
        c.select("SELECT name::text FROM og_catalog.graph ORDER BY name", None, &[])
            .map(|rows| rows.filter_map(|r| r.get::<String>(1).ok().flatten()).collect())
            .unwrap_or_default()
    });
    match graphs.len() {
        1 => Ok(graphs[0].clone()),
        0 => Err("there is no graph yet: SELECT og_create_graph('name')".into()),
        _ => Err(format!("no graph selected: USE GRAPH <name> ({})", graphs.join(", "))),
    }
}

/// Dollar-quote a text that may itself contain dollar quotes.
fn dq(s: &str) -> String {
    let mut n = 0;
    loop {
        let tag = if n == 0 { "$og$".to_string() } else { format!("$og{n}$") };
        if !s.contains(&tag) {
            return format!("{tag}{s}{tag}");
        }
        n += 1;
    }
}

/// The statement with its parameter block blanked — what is safe to keep in an
/// audit trail or to show back.
pub fn redacted(stmt: &str) -> String {
    match (stmt.find('{'), stmt.rfind('}')) {
        (Some(a), Some(b)) if a < b && first_words(stmt, 2).get(1).map(String::as_str) != Some("VIRTUAL") => {
            format!("{}{{…}}{}", &stmt[..a], &stmt[b + 1..])
        }
        _ => stmt.to_string(),
    }
}

/// True for a fabric statement that is not itself Cypher: what `og_cypher`
/// hands to this module instead of to its own parser. `USE` is left out — in
/// Cypher it belongs to the query that follows it.
pub fn is_statement(stmt: &str) -> bool {
    let s = trim_statement(stmt);
    let w = first_words(s, 2);
    let (w0, w1) = (w.first().map(String::as_str).unwrap_or(""), w.get(1).map(String::as_str).unwrap_or(""));
    match w0 {
        "CREATE" => {
            matches!(w1, "DATASOURCE" | "VIRTUAL" | "GRAPH")
                || (w1 == "DATABASE" && s.to_ascii_uppercase().split_whitespace().any(|x| x.starts_with("ENGINE")))
        }
        "DROP" => matches!(w1, "DATASOURCE" | "VIRTUAL"),
        "SHOW" => matches!(w1, "DATASOURCES" | "TABLES" | "COLUMNS" | "ROWS" | "VIRTUAL" | "GRAPHS"),
        "REFRESH" => w1 == "DATASOURCE",
        "MATERIALIZE" => true,
        "EXPLAIN" => w1 == "FABRIC",
        _ => false,
    }
}

/// Whether a fabric statement changes anything.
pub fn is_write(stmt: &str) -> bool {
    !matches!(first_words(trim_statement(stmt), 1).first().map(String::as_str), Some("SHOW" | "EXPLAIN"))
}

/// The result columns of a fabric statement, in order. Known from its opening
/// words alone, which is what lets `og_cypher_columns` stay a pure function.
pub fn columns(stmt: &str) -> Vec<String> {
    let w = first_words(trim_statement(stmt), 3);
    let w: Vec<&str> = w.iter().map(String::as_str).collect();
    let cols: &[&str] = match w.as_slice() {
        ["SHOW", "GRAPHS", ..] => &["graph", "types"],
        ["SHOW", "DATASOURCES", ..] => &["name", "engine", "host", "tables"],
        ["SHOW", "TABLES", ..] => &["table", "columns", "virtual_node"],
        ["SHOW", "COLUMNS", ..] => &["column", "type", "nullable", "key"],
        ["SHOW", "ROWS", ..] => &["row"],
        ["SHOW", "VIRTUAL", "NODES"] => &["node", "source", "key", "properties", "storage"],
        ["SHOW", "VIRTUAL", ..] => &["relationship", "from", "to"],
        ["EXPLAIN", "FABRIC", ..] => &["step", "place", "operation", "rows", "detail"],
        _ => &["result"],
    };
    cols.iter().map(|c| c.to_string()).collect()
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

/// Cypher's own clause openers. `CREATE (` is Cypher; `CREATE DATASOURCE` is not.
fn is_cypher(s: &str) -> bool {
    let w = first_words(s, 1);
    match w.first().map(String::as_str) {
        Some("MATCH" | "OPTIONAL" | "MERGE" | "UNWIND" | "RETURN" | "DETACH") => true,
        Some("CREATE") => s[6..].trim_start().starts_with('('),
        _ => false,
    }
}

/// A Cypher query as SQL with one column per `RETURN` item.
fn cypher_sql(graph: &str, q: &str) -> R<String> {
    let cols = one::<Vec<String>>("SELECT og_cypher_columns($1)", &[q.into()])
        .map_err(|e| e.to_string())?
        .unwrap_or_default();
    let call = format!("og_cypher({}, {})", lit(graph), dq(q));
    if cols.is_empty() {
        return Ok(format!("SELECT r AS result FROM {call} r"));
    }
    // `->>` gives text, which is what a terminal wants; a nested value (a node,
    // a list) arrives as its JSON text.
    let list: Vec<String> = cols.iter().map(|c| format!("r ->> {} AS {}", lit(c), ident_always(c))).collect();
    Ok(format!("SELECT {} FROM {call} r", list.join(", ")))
}

/// Quote unconditionally: a column called `s.name` or `count(po)` is not an identifier.
fn ident_always(s: &str) -> String {
    format!("\"{}\"", s.replace('"', "\"\""))
}

/// A `CREATE VIRTUAL NODE … AS <query>` split at its `AS`, if it is one.
fn split_as_query(s: &str) -> Option<(&str, &str)> {
    let w = first_words(s, 3);
    if w != ["CREATE", "VIRTUAL", "NODE"] {
        return None;
    }
    let upper = s.to_ascii_uppercase();
    let mut from = 0;
    while let Some(at) = upper[from..].find("AS") {
        let a = from + at;
        let before = upper[..a].chars().last().map_or(true, |c| c.is_whitespace());
        let rest = upper[a + 2..].trim_start();
        let after = upper[a + 2..].starts_with(|c: char| c.is_whitespace());
        if before && after && (rest.starts_with("SELECT") || rest.starts_with("WITH") || rest.starts_with('(')) {
            return Some((s[..a].trim_end(), s[a + 2..].trim()));
        }
        from = a + 2;
    }
    None
}

/// A statement about datasources: what is registered, its tables, rows of them.
fn is_datasource_statement(s: &str) -> bool {
    let w = first_words(s, 2);
    matches!(
        (w.first().map(String::as_str), w.get(1).map(String::as_str)),
        (Some("CREATE"), Some("DATASOURCE" | "DATABASE"))
            | (Some("DROP" | "REFRESH"), Some("DATASOURCE"))
            | (Some("SHOW"), Some("DATASOURCES" | "TABLES" | "COLUMNS" | "ROWS"))
    )
}

/// The SQL that hands a datasource statement to `og_fabric`, which owns their grammar. Where the
/// answer lists tables or columns, what the graph knows about them is added: which node type reads
/// a table, which column is its key.
fn datasource_sql(s: &str, params: &Map<String, Value>, bound: &mut Vec<String>) -> R<String> {
    super::source::require()?;
    let w = first_words(s, 2);
    if w[0] == "CREATE" {
        // The source's password may be in the statement as well as in the parameters.
        *bound = vec![s.to_string(), Value::Object(params.clone()).to_string()];
        return Ok("SELECT r->>'result' AS result FROM fabric.run($1, $2::jsonb) r".into());
    }
    if w[0] != "SHOW" {
        return Ok(format!("SELECT r->>'result' AS result FROM fabric.run({}) r", dq(s)));
    }
    let sql = one::<String>("SELECT fabric.translate($1)", &[s.into()])
        .map_err(|e| e.to_string())?
        .ok_or("fabric.translate returned nothing")?;
    Ok(match w[1].as_str() {
        "TABLES" => format!(
            "SELECT t.\"table\", t.columns, v.nodes AS virtual_node FROM ({sql}) t \
               LEFT JOIN (SELECT n.nspname || '.' || c.relname AS rel, string_agg(ty.name, ', ' ORDER BY ty.name) AS nodes \
                            FROM og_catalog.mapping m JOIN og_catalog.type ty USING (type_id) \
                            JOIN pg_class c ON c.oid = to_regclass(m.source_table) \
                            JOIN pg_namespace n ON n.oid = c.relnamespace GROUP BY 1) v ON v.rel = t.\"table\" \
              ORDER BY 1"
        ),
        "COLUMNS" => {
            // SHOW COLUMNS FROM <datasource>.<table>, which og_fabric has just found to be right
            let mut p = P { t: tokenize(s)?, i: 3, graph: None };
            let table = p.qualified("a datasource table")?;
            let (ds, rel) = table.split_once('.').ok_or("expected <datasource>.<table>")?;
            format!(
                "SELECT t.\"column\", t.type, t.nullable, \
                        EXISTS (SELECT 1 FROM og_catalog.mapping m \
                                  JOIN fabric.source_table s ON s.relation = to_regclass(m.source_table) \
                                 WHERE s.datasource = {} AND s.name = {} AND m.id_column = t.\"column\") AS key \
                   FROM ({sql}) t",
                lit(ds),
                lit(rel)
            )
        }
        _ => sql,
    })
}

/// 문장을 SQL 로 옮긴다.
///
/// ⚠ `bound` 는 **문장에 박으면 안 되는 값**이 나가는 길이다. 지금은 `CREATE DATASOURCE`
/// 문장과 그 매개변수뿐이다 — 거기에 원천 DB 의 비밀번호가 들어 있고, 박아 넣으면 postgres 가
/// **실패한 문장을 서버 로그에 그대로 기록**한다(ISS-68). 돌려받은 쪽이 `$1`, `$2` 로 바인드한다.
fn translate(
    stmt: &str,
    graph: Option<&str>,
    params: &Map<String, Value>,
    bound: &mut Vec<String>,
) -> R<String> {
    let s = trim_statement(stmt);
    if s.is_empty() {
        return Err("empty statement".into());
    }
    if is_cypher(s) {
        return cypher_sql(&default_graph(graph)?, s);
    }
    if is_datasource_statement(s) {
        return datasource_sql(s, params, bound);
    }
    if let Some((head, query)) = split_as_query(s) {
        // CREATE VIRTUAL NODE <Type> [IN g] KEY <col> AS <query>
        let mut p = P { t: tokenize(head)?, i: 3, graph };
        let ty = p.word("a node type name")?;
        let g = p.graph()?;
        p.expect_kw("KEY")?;
        let key = p.word("the key column")?;
        p.end()?;
        return Ok(format!(
            "SELECT og_create_view_node({}, {}, {}, {}) AS result",
            lit(&g), lit(&ty), lit(&key), dq(query)
        ));
    }
    let head = first_words(s, 2);
    if head == ["EXPLAIN", "FABRIC"] {
        let at = s.to_ascii_uppercase().find("FABRIC").unwrap() + 6;
        let q = s[at..].trim();
        return Ok(format!(
            "SELECT step, place, operation, rows, detail FROM og_fabric_explain({}, {}, true, {}::jsonb)",
            lit(&default_graph(graph)?),
            dq(q),
            lit(&Value::Object(params.clone()).to_string())
        ));
    }

    let mut p = P { t: tokenize(s)?, i: 0, graph };
    let sql = if p.kw("CREATE") {
        if p.kw("GRAPH") {
            let name = p.word("a graph name")?;
            // Created, and chosen for the rest of a SQL session.
            format!(
                "SELECT format('graph %s created', {n}) AS result \
                 FROM og_create_graph({n}), set_config('og.graph', {n}, false)",
                n = lit(&name)
            )
        } else if p.kw("VIRTUAL") {
            if p.kw("NODE") {
                let ty = p.word("a node type name")?;
                let graph = p.graph()?;
                p.expect_kw("FROM")?;
                let rel = p.qualified("schema.table")?;
                if !rel.contains('.') {
                    return Err(format!("FROM needs schema.table (a datasource's table, or a view), got '{rel}'"));
                }
                p.expect_kw("KEY")?;
                let key = p.word("the key column")?;
                let mut pmap = "NULL".to_string();
                if p.kw("PROPERTIES") {
                    p.expect_sym('(')?;
                    let mut m = Map::new();
                    loop {
                        let col = p.word("a column name")?;
                        let prop = if p.kw("AS") { p.word("a property name")? } else { col.clone() };
                        m.insert(prop, Value::String(col));
                        if !p.sym(',') {
                            break;
                        }
                    }
                    p.expect_sym(')')?;
                    pmap = format!("{}::jsonb", lit(&Value::Object(m).to_string()));
                }
                format!(
                    "SELECT format('virtual node %s ← %s (%s properties)', j->>'type', {src}, \
                     (SELECT count(*) FROM jsonb_object_keys(j->'properties'))) AS result \
                     FROM og_map_relation({g}, {t}, {src}, {k}, {pmap}) j",
                    g = lit(&graph), t = lit(&ty), src = lit(&rel), k = lit(&key)
                )
            } else if p.kw("RELATIONSHIP") || p.kw("REL") {
                let name = p.word("a relationship name")?;
                let graph = p.graph()?;
                p.expect_kw("FROM")?;
                let (a, b, mut joins) = join(&mut p)?;
                while p.kw("OR") {
                    p.expect_kw("FROM")?;
                    let (a2, b2, j) = join(&mut p)?;
                    if (&a2, &b2) != (&a, &b) {
                        return Err(format!("a relationship joins one pair of node types: {a} and {b}, not {a2} and {b2}"));
                    }
                    joins.extend(j);
                }
                let (g, n, ta, tb) = (lit(&graph), lit(&name), lit(&a), lit(&b));
                let shown = lit(&format!(
                    "virtual relationship (:{a})-[:{name}]->(:{b}) on {} = {}",
                    format!("{a}.{}", super::shown_end(&joins, false)),
                    format!("{b}.{}", super::shown_end(&joins, true))
                ));
                let make = match joins.as_slice() {
                    [j] if j.plain() => {
                        format!("og_create_virtual_rel({g}, {n}, {ta}, {}, {tb}, {})", lit(&j.on[0].0), lit(&j.on[0].1))
                    }
                    _ => format!(
                        "og_create_virtual_join({g}, {n}, {ta}, {tb}, {}::jsonb)",
                        lit(&serde_json::json!(joins).to_string())
                    ),
                };
                format!("SELECT {shown}::text AS result FROM {make}")
            } else {
                return Err(format!("expected NODE or RELATIONSHIP after CREATE VIRTUAL{}", p.near()));
            }
        } else {
            return Err("not a fabric statement".into());
        }
    } else if p.kw("DROP") {
        if p.kw("VIRTUAL") {
            if p.kw("NODE") {
                let ty = p.word("a node type name")?;
                let graph = p.graph()?;
                format!("SELECT og_drop_virtual({}, {}, false) AS result", lit(&graph), lit(&ty))
            } else if p.kw("RELATIONSHIP") || p.kw("REL") {
                let name = p.word("a relationship name")?;
                let graph = p.graph()?;
                format!("SELECT og_drop_virtual({}, {}, true) AS result", lit(&graph), lit(&name))
            } else {
                return Err(format!("expected NODE or RELATIONSHIP after DROP VIRTUAL{}", p.near()));
            }
        } else {
            return Err("not a fabric statement".into());
        }
    } else if p.kw("MATERIALIZE") {
        p.kw("VIRTUAL");
        p.expect_kw("NODE")?;
        let ty = p.word("a node type name")?;
        let graph = p.graph()?;
        format!(
            "SELECT format('node %s materialized: %s rows copied, now stored and writable', {t}, n) AS result \
             FROM og_materialize_mapping({g}, {t}) n",
            g = lit(&graph), t = lit(&ty)
        )
    } else if p.kw("USE") {
        p.kw("GRAPH");
        let g = check_graph(&p.word("a graph name")?)?;
        format!("SELECT set_config('og.graph', {}, false) AS graph", lit(&g))
    } else if p.kw("SHOW") {
        if p.kw("GRAPHS") {
            "SELECT g.name AS graph, (SELECT count(*) FROM og_catalog.type t WHERE t.graph_id = g.graph_id) AS types \
               FROM og_catalog.graph g ORDER BY 1"
                .to_string()
        } else if p.kw("VIRTUAL") {
            if p.kw("NODES") {
                let graph = p.graph()?;
                format!(
                    "SELECT t.name AS node, replace(m.source_table, chr(34), '') AS source, m.id_column AS key, \
                            (SELECT count(*) FROM og_catalog.property p WHERE p.type_id = t.type_id) AS properties, \
                            CASE WHEN c.relkind = 'v' THEN 'virtual' ELSE 'materialized' END AS storage \
                       FROM og_catalog.mapping m JOIN og_catalog.type t USING (type_id) \
                       JOIN og_catalog.graph g USING (graph_id) \
                       JOIN pg_class c ON c.oid = to_regclass(t.storage_table) \
                      WHERE g.name = {} ORDER BY 1",
                    lit(&graph)
                )
            } else if p.kw("RELATIONSHIPS") || p.kw("RELS") {
                let graph = p.graph()?;
                format!(
                    "SELECT r.name AS relationship, s.name || '.' || v.src_prop AS \"from\", d.name || '.' || v.dst_prop AS \"to\" \
                       FROM og_catalog.virtual_rel v JOIN og_catalog.type r ON r.type_id = v.type_id \
                       JOIN og_catalog.type s ON s.type_id = v.src_type \
                       JOIN og_catalog.type d ON d.type_id = v.dst_type \
                       JOIN og_catalog.graph g ON g.graph_id = r.graph_id \
                      WHERE g.name = {} ORDER BY 1",
                    lit(&graph)
                )
            } else {
                return Err(format!("expected NODES or RELATIONSHIPS after SHOW VIRTUAL{}", p.near()));
            }
        } else {
            return Err("not a fabric statement".into());
        }
    } else {
        return Err("not a fabric statement".into());
    };
    p.end()?;
    Ok(sql)
}

/// `Type(property, …) [WHERE …] TO Type(property, …) [WHERE …]`.
fn join(p: &mut P) -> R<(String, String, Vec<super::Join>)> {
    let (a, ap, from) = endpoint(p)?;
    p.expect_kw("TO")?;
    let (b, bp, to) = endpoint(p)?;
    if ap.len() != bp.len() {
        return Err(format!("{a} and {b} are joined on pairs of properties: {} and {} given", ap.len(), bp.len()));
    }
    Ok((a, b, vec![super::Join { on: ap.into_iter().zip(bp).collect(), from, to }]))
}

/// `Type(property, …) [WHERE condition AND …]`.
fn endpoint(p: &mut P) -> R<(String, Vec<String>, Vec<super::Term>)> {
    let ty = p.word("a node type name")?;
    p.expect_sym('(')?;
    let mut props = vec![p.word("a property name")?];
    while p.sym(',') {
        props.push(p.word("a property name")?);
    }
    p.expect_sym(')')?;
    let mut terms = Vec::new();
    if p.kw("WHERE") {
        terms.push(term(p)?);
        while p.kw("AND") {
            terms.push(term(p)?);
        }
    }
    Ok((ty, props, terms))
}

/// `property = 'x'`, and the like: a property, an operator and constants.
fn term(p: &mut P) -> R<super::Term> {
    let prop = p.word("a property name")?;
    let not = |yes: bool, op: &str| if yes { format!("NOT {op}") } else { op.to_string() };
    if p.kw("IS") {
        let no = p.kw("NOT");
        p.expect_kw("NULL")?;
        return Ok(super::Term { prop, op: format!("IS {}", not(no, "NULL")), values: Vec::new() });
    }
    let no = p.kw("NOT");
    if no || p.peek_kw("IN") {
        p.expect_kw("IN")?;
        p.expect_sym('(')?;
        let mut values = vec![constant(p)?];
        while p.sym(',') {
            values.push(constant(p)?);
        }
        p.expect_sym(')')?;
        return Ok(super::Term { prop, op: not(no, "IN"), values });
    }
    let op = if p.sym('=') {
        "="
    } else if p.sym('!') {
        p.expect_sym('=')?;
        "<>"
    } else if p.sym('<') {
        if p.sym('>') {
            "<>"
        } else if p.sym('=') {
            "<="
        } else {
            "<"
        }
    } else if p.sym('>') {
        if p.sym('=') { ">=" } else { ">" }
    } else {
        return Err(format!("expected =, <>, <, <=, >, >=, IN or IS NULL after '{prop}'{}", p.near()));
    };
    Ok(super::Term { prop, op: op.into(), values: vec![constant(p)?] })
}

/// `'text'`, `-1.5`, `true`: as written.
fn constant(p: &mut P) -> R<String> {
    if let Some(Tok::Str(s)) = p.t.get(p.i) {
        let s = s.clone();
        p.i += 1;
        return Ok(s);
    }
    let mut out = if p.sym('-') { "-".to_string() } else { String::new() };
    let w = p.word("a constant")?;
    if !(w.starts_with(|c: char| c.is_ascii_digit()) || (out.is_empty() && ["true", "false"].contains(&w.to_ascii_lowercase().as_str()))) {
        p.i -= 1;
        return Err(format!("expected a constant, 'text' in quotes{}", p.near()));
    }
    out.push_str(&w);
    if p.sym('.') {
        out.push('.');
        out.push_str(&p.word("the digits after the point")?);
    }
    Ok(out)
}

/// The SQL a fabric statement or a Cypher query stands for. Translating has no
/// effect of its own; running the result does.
#[pg_extern]
fn og_fabric_translate(statement: &str, params: default!(JsonB, "'{}'")) -> String {
    let p = match params.0 {
        Value::Object(m) => m,
        _ => Map::new(),
    };
    // 보여 주기만 한다 — 가려야 할 값은 `$1` 로 남아 문장에 안 들어간다.
    let mut bound = Vec::new();
    translate(statement, None, &p, &mut bound).unwrap_or_else(|e| error!("fabric statement: {e}"))
}

/// Run a fabric statement or a Cypher query, one jsonb object per result row —
/// for callers with no gateway in front of them.
#[pg_extern]
fn og_fabric(statement: &str, params: default!(JsonB, "'{}'")) -> SetOfIterator<'static, JsonB> {
    let p = match params.0 {
        Value::Object(m) => m,
        _ => Map::new(),
    };
    SetOfIterator::new(run(statement, None, &p).into_iter().map(JsonB))
}

/// Translate and run, on behalf of `og_cypher` (which passes its graph) or of
/// `og_fabric`. The statement is recorded with its parameter block blanked.
pub fn run(statement: &str, graph: Option<&str>, params: &Map<String, Value>) -> Vec<Value> {
    let started = std::time::Instant::now();
    let shown = format!("[{}] {}", graph.unwrap_or("-"), redacted(statement));
    let audit = |rows: i64, err: Option<&str>| {
        Spi::run_with_args(
            "INSERT INTO og_data.og_audit (query, lang, rows_out, duration_ms, error_code)
             VALUES ($1, 'fabric', $2, $3, $4)",
            &[
                shown.as_str().into(),
                rows.into(),
                (started.elapsed().as_secs_f64() * 1000.0).into(),
                err.map(|e| e.chars().take(200).collect::<String>()).into(),
            ],
        )
        .ok();
    };
    let mut bound: Vec<String> = Vec::new();
    let sql = match translate(statement, graph, params, &mut bound) {
        Ok(sql) => sql,
        Err(e) => {
            audit(0, Some(&e));
            error!("fabric statement: {e}")
        }
    };
    let rows: Vec<Value> = Spi::connect_mut(|client| {
        let q = format!("SELECT to_jsonb(t) FROM ({sql}) t");
        // ⚠ 가려야 할 값은 **바인드로만** 간다(ISS-68). 문장에는 `$1`, `$2` 만 있다.
        let args: Vec<_> = bound.iter().map(|v| v.as_str().into()).collect();
        let result = client.update(&q, None, &args);
        result
            .unwrap_or_else(|e| error!("{e}"))
            .filter_map(|r| r.get::<JsonB>(1).ok().flatten().map(|j| j.0))
            .collect()
    });
    audit(rows.len() as i64, None);
    rows
}

/// The SQL a fabric statement stands for, safe to show: a datasource's
/// parameters are left out of it.
pub fn shown_sql(statement: &str, graph: &str) -> R<String> {
    if first_words(trim_statement(statement), 2).get(1).map(String::as_str) == Some("DATASOURCE")
        && first_words(statement, 1).first().map(String::as_str) == Some("CREATE")
    {
        return Ok("-- CREATE DATASOURCE runs fabric.run(statement, parameters) of the og_fabric \
                   extension; the parameters are not shown"
            .to_string());
    }
    let mut bound = Vec::new();
    translate(statement, Some(graph), &Map::new(), &mut bound)
}

/// A node type defined by a query: the query becomes a view, the view the type.
/// What `CREATE VIRTUAL NODE … KEY … AS SELECT …` runs.
#[pg_extern]
fn og_create_view_node(graph: &str, type_name: &str, key_column: &str, query: &str) -> String {
    // One statement, and a query: SPI would run whatever followed a `;`.
    let mut quote: Option<char> = None;
    for c in query.chars() {
        match quote {
            Some(q) if c == q => quote = None,
            Some(_) => {}
            None if c == '\'' || c == '"' => quote = Some(c),
            None if c == ';' => error!("the query of a virtual node is a single SELECT; found ';'"),
            None => {}
        }
    }
    let view = format!("og_views.{}", crate::spiu::ident(&format!("{}__{}", graph, type_name.to_lowercase())));
    Spi::run("CREATE SCHEMA IF NOT EXISTS og_views").expect("schema");
    Spi::run(&format!("CREATE OR REPLACE VIEW {view} AS {query}"))
        .unwrap_or_else(|e| error!("the query of virtual node '{type_name}' is not valid: {e}"));
    let j = super::map_relation(
        graph,
        type_name,
        "og_views",
        &format!("{}__{}", graph, type_name.to_lowercase()),
        key_column,
        None,
    );
    let n = j.0.get("properties").and_then(Value::as_object).map_or(0, |m| m.len());
    format!("virtual node {type_name} ← query ({n} properties)")
}

/// Remove a virtual node type or a virtual relationship. A node type that
/// relationships still join on is kept.
#[pg_extern]
fn og_drop_virtual(graph: &str, name: &str, relationship: bool) -> String {
    let gid = types::graph_id(graph);
    let tid = types::try_type_id(gid, name).unwrap_or_else(|| error!("'{name}' does not exist in graph '{graph}'"));
    if relationship {
        let n = one::<i64>(
            "WITH d AS (DELETE FROM og_catalog.virtual_rel WHERE type_id = $1 RETURNING 1) SELECT count(*) FROM d",
            &[tid.into()],
        )
        .ok()
        .flatten()
        .unwrap_or(0);
        if n == 0 {
            error!("'{name}' is not a virtual relationship");
        }
        Spi::run_with_args("SELECT og_drop_type($1, $2, false)", &[graph.into(), name.into()])
            .unwrap_or_else(|e| error!("{e}"));
        return format!("virtual relationship {name} dropped");
    }
    if super::virtual_source(tid).is_none() {
        error!("'{name}' is not a virtual node type");
    }
    let used = one::<String>(
        "SELECT string_agg(r.name, ', ' ORDER BY r.name) FROM og_catalog.virtual_rel v
           JOIN og_catalog.type r ON r.type_id = v.type_id WHERE v.src_type = $1 OR v.dst_type = $1",
        &[tid.into()],
    )
    .ok()
    .flatten();
    if let Some(rels) = used {
        error!("virtual relationships still join on '{name}' ({rels}); drop them first");
    }
    // `og_drop_type` drops the storage view itself, after taking the
    // ancestors' union views off it (D37); dropping it here first took those
    // views along.
    Spi::run_with_args("SELECT og_drop_type($1, $2, false)", &[graph.into(), name.into()])
        .unwrap_or_else(|e| error!("{e}"));
    // A node defined by a query owned its view; nothing else should read it.
    Spi::run(&format!(
        "DROP VIEW IF EXISTS og_views.{}",
        crate::spiu::ident(&format!("{}__{}", graph, name.to_lowercase()))
    ))
    .ok();
    format!("virtual node {name} dropped")
}
