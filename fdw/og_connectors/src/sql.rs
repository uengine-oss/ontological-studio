//! A foreign table over a source that speaks SQL. Each source names its dialect (quoting,
//! literals, what it can be trusted to answer exactly) and how statements run; this module
//! writes the statements and turns PostgreSQL's scan callbacks into them.
//!
//! What goes to the source:
//! - `WHERE`: comparisons with constants, `IN` lists, `IS [NOT] NULL`, `LIKE` where the dialect
//!   has it. Text is only compared for (in)equality — ordering of text follows the source's
//!   collation, not PostgreSQL's, so `<`/`>` on text is checked here only.
//!   PostgreSQL re-checks every pushed condition; a condition the source answers only
//!   approximately (a superset, like SQLite's case-blind `LIKE`) still filters transfer.
//! - `ORDER BY` + `LIMIT`: the limit only when every condition went exactly and no text column
//!   is sorted (again: collation), so the source's first rows are PostgreSQL's first rows.
//! - `COUNT/SUM/AVG/MIN/MAX` with `GROUP BY` when every condition went exactly; `MIN/MAX` of text
//!   stay here.

use crate::core::*;
use pgrx::pg_sys;
use serde_json::Value;
use std::collections::HashMap;
use supabase_wrappers::interface::{Aggregate, Value as QValue};
use supabase_wrappers::prelude::*;

/// How a source writes SQL.
pub trait Dialect {
    fn ident(name: &str) -> String;
    fn string(s: &str) -> String;
    /// A cell as a literal of this dialect, None when it is not something we push.
    fn literal(c: &Cell) -> Option<String>;
    /// `LIKE` at the source: None (not sent), Some(true) answers exactly as PostgreSQL, Some(false)
    /// answers a superset (only sent to cut transfer).
    const LIKE: Option<bool> = Some(true);
    /// What follows a `LIKE` pattern in which `\` escapes, as it does in PostgreSQL: nothing where
    /// that is the source's default too, an `ESCAPE` clause where it has none. None: such a pattern is
    /// not sent (Snowflake reads a bare `\_` as a backslash and any character; BigQuery's emulator, the
    /// only one tested here, does too).
    const LIKE_ESCAPE: Option<&'static str> = None;
    /// `ORDER BY … NULLS FIRST|LAST` understood.
    const SORT: bool = true;
    /// COUNT/SUM/AVG/MIN/MAX (+ GROUP BY) at the source.
    const AGGREGATE: bool = true;
    /// `COUNT(DISTINCT …)` is exact at the source (Elasticsearch's is an estimate)
    const DISTINCT_EXACT: bool = true;
    /// the select list of a scan that needs no column (`SELECT 1 FROM t`)
    const NO_COLUMNS: &'static str = "1";
    /// whether comparisons with this cell's type are exact at the source (SQLite keeps dates as
    /// text in whatever format: such conditions are not sent)
    fn comparable(_c: &Cell) -> bool {
        true
    }
    /// Whether text compares as in PostgreSQL. When not (MySQL's and SQL Server's usual collations
    /// ignore case, accents, trailing spaces), `=`/`IN` on text are sent only as a filter, `<>` not
    /// at all, and nothing is grouped or counted DISTINCT by text at the source.
    const TEXT_EXACT: bool = true;
    /// One `ORDER BY` item.
    fn order_item(expr: &str, desc: bool, nulls_first: bool) -> String {
        format!("{expr} {} NULLS {}", if desc { "DESC" } else { "ASC" }, if nulls_first { "FIRST" } else { "LAST" })
    }
    /// `sql` limited to its first `n` rows.
    fn limit(sql: &str, n: i64) -> String {
        format!("{sql} LIMIT {n}")
    }
    /// An aggregate over `arg` (the remote column, or `*`), None when this source's result would
    /// not be PostgreSQL's (the aggregate is then computed here).
    fn aggregate(a: &Aggregate, arg: &str) -> Option<String> {
        Some(format!("{}({}{arg})", a.kind.sql_name(), if a.distinct { "DISTINCT " } else { "" }))
    }

    // ---- joins (pushdown.rs): PostgreSQL does not re-check a pushed join, so all of it is exact
    /// Joins of this source's tables go to the source as one statement.
    const JOIN: bool = true;
    /// `FULL JOIN` exists (not in MySQL).
    const FULL_JOIN: bool = true;
    /// A condition that always holds (`ON TRUE`).
    const TRUE_SQL: &'static str = "TRUE";
    /// Booleans are values that can stand as conditions (not in SQL Server: `bit` is a number).
    const BOOL_VALUES: bool = true;
    /// Whether the source compares (and groups) values of this PostgreSQL type as PostgreSQL does.
    fn type_exact(_oid: pg_sys::Oid) -> bool {
        true
    }
    /// Text `a = b` exactly as PostgreSQL (byte for byte), None when the source cannot say it.
    fn text_eq(a: &str, b: &str) -> Option<String> {
        Self::TEXT_EXACT.then(|| format!("({a} = {b})"))
    }
    /// Grouping by text `expr` byte for byte: what to select for it and the GROUP BY items. None
    /// when the source cannot group it so.
    fn text_group(expr: &str) -> Option<(String, Vec<String>)> {
        Self::TEXT_EXACT.then(|| (expr.to_string(), vec![expr.to_string()]))
    }
}

/// A source's value, owned and made without PostgreSQL (on a worker thread); `cell` makes it a
/// cell of the column's type on the backend's thread.
pub enum Val {
    Null,
    Int(i64),
    Float(f64),
    Text(String),
    Bytes(Vec<u8>),
    /// Unix days
    Date(i64),
    /// Unix microseconds, UTC
    Timestamp(i64),
    /// microseconds since midnight
    Time(i64),
}

impl Val {
    pub fn cell(self, oid: pg_sys::Oid) -> R<Option<Cell>> {
        Ok(match self {
            Val::Null => None,
            Val::Int(i) => match oid {
                pg_sys::BOOLOID => Some(Cell::Bool(i != 0)),
                pg_sys::INT2OID => Some(Cell::I16(i16::try_from(i).map_err(|_| OgError::Value(format!("{i} is out of range for smallint")))?)),
                pg_sys::INT4OID => Some(Cell::I32(i32::try_from(i).map_err(|_| OgError::Value(format!("{i} is out of range for integer")))?)),
                pg_sys::INT8OID => Some(Cell::I64(i)),
                _ => return text_cell(&i.to_string(), oid),
            },
            Val::Float(f) => match oid {
                pg_sys::FLOAT8OID => Some(Cell::F64(f)),
                pg_sys::FLOAT4OID => Some(Cell::F32(f as f32)),
                _ => return text_cell(&format!("{f:?}"), oid),
            },
            Val::Text(s) => return text_cell(&s, oid),
            Val::Bytes(b) if oid == pg_sys::BYTEAOID => Some(bytea_cell(&b)),
            Val::Bytes(b) => return text_cell(&String::from_utf8(b).map_err(|e| OgError::Value(format!("not UTF-8: {e}")))?, oid),
            Val::Date(d) => match oid {
                pg_sys::DATEOID => Some(cell_date(d)?),
                pg_sys::TIMESTAMPOID => Some(cell_timestamp(d * 86_400_000_000)?),
                _ => return text_cell(&iso_date(d), oid),
            },
            Val::Timestamp(us) => match oid {
                pg_sys::TIMESTAMPOID => Some(cell_timestamp(us)?),
                pg_sys::TIMESTAMPTZOID => Some(cell_timestamptz(us)?),
                pg_sys::DATEOID => Some(cell_date(us.div_euclid(86_400_000_000))?),
                _ => return text_cell(&iso_datetime(us, ' '), oid),
            },
            Val::Time(us) => {
                let s = us / 1_000_000;
                return text_cell(&format!("{:02}:{:02}:{:02}.{:06}", s / 3600, s / 60 % 60, s % 60, us % 1_000_000), oid);
            }
        })
    }
}

/// A source that runs SQL: one statement at a time, its rows read in order.
pub trait Source: Sized {
    type D: Dialect;
    fn connect(server: &ForeignServer) -> R<Self>;
    /// Run `sql`; its rows come from `next_row` as cells of `oids`, in select-list order.
    fn run(&mut self, sql: &str, oids: &[pg_sys::Oid]) -> R<()>;
    fn next_row(&mut self) -> R<Option<Vec<Option<Cell>>>>;
    /// Let go of the running statement (cancel it at the source if it still runs).
    fn close(&mut self) {}
    /// The tables of a remote schema (database, dataset, index pattern ...).
    fn tables(&mut self, remote_schema: &str) -> R<Vec<RemoteTable>>;
}

const OPS: &[&str] = &["=", "<>", "!=", "<", ">", "<=", ">="];

/// What to write after the `LIKE` pattern `p` (`Dialect::LIKE_ESCAPE`), None when it cannot go.
pub fn like_escape<D: Dialect>(p: &str) -> Option<&'static str> {
    if p.contains('\\') { D::LIKE_ESCAPE } else { Some("") }
}

/// `cond` at the source and whether the source answers it exactly.
pub fn deparse_qual<D: Dialect>(q: &Qual, names: &Names) -> Option<(String, bool)> {
    if !names.pushable(&q.field) {
        return None;
    }
    let field = D::ident(&names.of(&q.field));
    let value = match &q.param {
        Some(p) => p.eval_value.lock().ok()?.clone()?,
        None => q.value.clone(),
    };
    match value {
        QValue::Cell(c) => match q.operator.as_str() {
            "is" | "is not" => match &c {
                Cell::String(s) if s == "null" => Some((format!("{field} {} NULL", q.operator.to_uppercase()), true)),
                _ => None,
            },
            "~~" | "!~~" => {
                let exact = D::LIKE?;
                let Cell::String(p) = &c else { return None };
                if q.operator == "!~~" && !exact {
                    return None; // NOT of a superset is a subset
                }
                let not = if q.operator == "!~~" { "NOT " } else { "" };
                Some((format!("{field} {not}LIKE {}{}", D::literal(&c)?, like_escape::<D>(p)?), exact))
            }
            op if OPS.contains(&op) => {
                let text = matches!(c, Cell::String(_));
                if text && !matches!(op, "=" | "<>" | "!=") {
                    return None;
                }
                // NOT of a superset is a subset
                if text && !D::TEXT_EXACT && op != "=" {
                    return None;
                }
                if !D::comparable(&c) {
                    return None;
                }
                let op = if op == "!=" { "<>" } else { op };
                Some((format!("{field} {op} {}", D::literal(&c)?), !text || D::TEXT_EXACT))
            }
            _ => None,
        },
        QValue::Array(cells) if q.use_or && q.operator == "=" && !cells.is_empty() => {
            if !cells.iter().all(D::comparable) {
                return None;
            }
            let vals: Option<Vec<String>> = cells.iter().map(D::literal).collect();
            let text = cells.iter().any(|c| matches!(c, Cell::String(_)));
            Some((format!("{field} IN ({})", vals?.join(", ")), !text || D::TEXT_EXACT))
        }
        _ => None,
    }
}

/// The WHERE clause of the conditions we can send, and whether all of them went exactly.
fn where_clause<D: Dialect>(quals: &[Qual], names: &Names) -> (String, bool) {
    let mut exact = true;
    let mut parts = Vec::new();
    for q in quals {
        match deparse_qual::<D>(q, names) {
            Some((s, e)) => {
                exact &= e;
                parts.push(s);
            }
            None => exact = false,
        }
    }
    if parts.is_empty() {
        (String::new(), exact)
    } else {
        (format!(" WHERE {}", parts.join(" AND ")), exact)
    }
}

pub struct SqlFdw<S: Source> {
    pub src: S,
    statement: Option<(String, Vec<pg_sys::Oid>)>,
    cols: Vec<String>,
}

impl<S: Source> SqlFdw<S> {
    pub fn new(server: ForeignServer) -> R<Self> {
        Ok(Self { src: S::connect(&server)?, statement: None, cols: Vec::new() })
    }

    fn run(&mut self, sql: String, oids: Vec<pg_sys::Oid>) -> R<()> {
        self.src.close();
        self.src.run(&sql, &oids)?;
        self.statement = Some((sql, oids));
        Ok(())
    }

    pub fn get_rel_size(quals: &[Qual], limit: &Option<Limit>, options: &HashMap<String, String>) -> R<(i64, i32)> {
        let mut rows: f64 = options.get("rows").and_then(|r| r.parse().ok()).unwrap_or(100_000.0);
        for q in quals {
            rows /= if q.operator == "=" { 100.0 } else { 3.0 };
        }
        if let Some(l) = limit {
            rows = rows.min((l.count + l.offset) as f64);
        }
        Ok((rows.max(1.0) as i64, 64))
    }

    pub fn begin_scan(
        &mut self,
        quals: &[Qual],
        columns: &[Column],
        sorts: &[Sort],
        limit: &Option<Limit>,
        options: &HashMap<String, String>,
    ) -> R<()> {
        let table = remote_table(options)?;
        let names = remote_columns(options);
        let remote = |n: &String| S::D::ident(&names.of(n));
        self.cols = columns.iter().map(|c| c.name.clone()).collect();
        let list = if columns.is_empty() {
            S::D::NO_COLUMNS.to_string()
        } else {
            columns.iter().map(|c| remote(&c.name)).collect::<Vec<_>>().join(", ")
        };
        let (cond, exact) = where_clause::<S::D>(quals, &names);
        let mut sql = format!("SELECT {list} FROM {table}{cond}");

        let mut sorted = sorts.is_empty();
        if !sorts.is_empty() && S::D::SORT && sorts.iter().all(|s| names.pushable(&s.field)) {
            let s: Vec<String> = sorts
                .iter()
                .map(|s| S::D::order_item(&remote(&s.field), s.reversed, s.nulls_first))
                .collect();
            sql.push_str(&format!(" ORDER BY {}", s.join(", ")));
            // the source's order of text is its collation's: its first rows are not ours
            let text_sorted = sorts.iter().any(|s| {
                columns.iter().find(|c| c.name == s.field).map(|c| is_text_type(c.type_oid)).unwrap_or(true)
                    || s.collate.is_some()
            });
            sorted = !text_sorted;
        }
        if let Some(l) = limit.as_ref().filter(|_| exact && sorted) {
            // PostgreSQL's Limit node still skips the OFFSET rows itself
            sql = S::D::limit(&sql, l.count.saturating_add(l.offset));
        }
        let oids = columns.iter().map(|c| c.type_oid).collect();
        self.run(sql, oids)
    }

    pub fn iter_scan(&mut self, row: &mut Row) -> R<Option<()>> {
        pgrx::check_for_interrupts!();
        let Some(vals) = self.src.next_row()? else { return Ok(None) };
        for (i, name) in self.cols.iter().enumerate() {
            row.push(name, vals.get(i).cloned().flatten());
        }
        Ok(Some(()))
    }

    pub fn re_scan(&mut self) -> R<()> {
        if let Some((sql, oids)) = self.statement.clone() {
            self.run(sql, oids)?;
        }
        Ok(())
    }

    pub fn end_scan(&mut self) -> R<()> {
        self.src.close();
        Ok(())
    }

    pub fn supported_aggregates() -> Vec<AggregateKind> {
        if !S::D::AGGREGATE {
            return Vec::new();
        }
        vec![
            AggregateKind::Count,
            AggregateKind::CountColumn,
            AggregateKind::Sum,
            AggregateKind::Avg,
            AggregateKind::Min,
            AggregateKind::Max,
        ]
    }

    pub fn qual_pushable(q: &Qual) -> bool {
        // remote names are only known per table; the field itself only decides quoting
        matches!(deparse_qual::<S::D>(q, &Names::default()), Some((_, true)))
    }

    pub fn aggregate_pushable(a: &Aggregate) -> bool {
        if a.distinct && !S::D::DISTINCT_EXACT {
            return false;
        }
        let text = a.column.as_ref().map(|c| is_text_type(c.type_oid)).unwrap_or(false);
        if text && (matches!(a.kind, AggregateKind::Min | AggregateKind::Max) || (a.distinct && !S::D::TEXT_EXACT)) {
            return false;
        }
        S::D::aggregate(a, "x").is_some()
    }

    pub fn group_by_pushable(columns: &[Column]) -> bool {
        S::D::TEXT_EXACT || !columns.iter().any(|c| is_text_type(c.type_oid))
    }

    pub fn begin_aggregate_scan(
        &mut self,
        aggregates: &[Aggregate],
        group_by: &[Column],
        quals: &[Qual],
        options: &HashMap<String, String>,
    ) -> R<()> {
        let table = remote_table(options)?;
        let names = remote_columns(options);
        let remote = |n: &String| S::D::ident(&names.of(n));
        let mut items: Vec<String> = group_by.iter().map(|c| remote(&c.name)).collect();
        self.cols = group_by.iter().map(|c| c.name.clone()).collect();
        let mut oids: Vec<pg_sys::Oid> = group_by.iter().map(|c| c.type_oid).collect();
        for (i, a) in aggregates.iter().enumerate() {
            let arg = match (&a.kind, &a.column) {
                (AggregateKind::Count, _) | (_, None) => "*".to_string(),
                (_, Some(c)) => remote(&c.name),
            };
            let expr = S::D::aggregate(a, &arg).ok_or_else(|| OgError::Value(format!("aggregate {:?} is not sent to this source", a.kind)))?;
            items.push(format!("{expr} AS {}", S::D::ident(&format!("og_agg_{i}"))));
            self.cols.push(a.alias.clone());
            oids.push(a.type_oid);
        }
        let (cond, _) = where_clause::<S::D>(quals, &names);
        let mut sql = format!("SELECT {} FROM {table}{cond}", items.join(", "));
        if !group_by.is_empty() {
            sql.push_str(&format!(" GROUP BY {}", group_by.iter().map(|c| remote(&c.name)).collect::<Vec<_>>().join(", ")));
        }
        self.run(sql, oids)
    }

    pub fn import_foreign_schema(&mut self, stmt: ImportForeignSchemaStmt) -> R<Vec<String>> {
        let tables = self.src.tables(&stmt.remote_schema)?;
        Ok(import_statements(&stmt, tables))
    }
}

/// Each row of a JSON result (a list of values per row) as cells.
pub fn json_row(vals: &[Value], oids: &[pg_sys::Oid]) -> R<Vec<Option<Cell>>> {
    oids.iter()
        .enumerate()
        .map(|(i, oid)| match vals.get(i) {
            Some(v) => json_cell(v, *oid),
            None => Ok(None),
        })
        .collect()
}

/// The `ForeignDataWrapper` methods of a `SqlFdw` wrapper struct with one field `inner`.
#[macro_export]
macro_rules! sql_fdw_impl {
    ($fdw:ident, $src:ty) => {
        impl supabase_wrappers::prelude::ForeignDataWrapper<$crate::core::OgError> for $fdw {
            fn new(server: supabase_wrappers::prelude::ForeignServer) -> $crate::core::R<Self> {
                Ok(Self { inner: $crate::sql::SqlFdw::<$src>::new(server)? })
            }
            fn get_rel_size(
                quals: &[supabase_wrappers::prelude::Qual],
                _columns: &[supabase_wrappers::prelude::Column],
                _sorts: &[supabase_wrappers::prelude::Sort],
                limit: &Option<supabase_wrappers::prelude::Limit>,
                options: &std::collections::HashMap<String, String>,
            ) -> $crate::core::R<(i64, i32)> {
                $crate::sql::SqlFdw::<$src>::get_rel_size(quals, limit, options)
            }
            fn begin_scan(
                &mut self,
                quals: &[supabase_wrappers::prelude::Qual],
                columns: &[supabase_wrappers::prelude::Column],
                sorts: &[supabase_wrappers::prelude::Sort],
                limit: &Option<supabase_wrappers::prelude::Limit>,
                options: &std::collections::HashMap<String, String>,
            ) -> $crate::core::R<()> {
                self.inner.begin_scan(quals, columns, sorts, limit, options)
            }
            fn iter_scan(&mut self, row: &mut supabase_wrappers::prelude::Row) -> $crate::core::R<Option<()>> {
                self.inner.iter_scan(row)
            }
            fn re_scan(&mut self) -> $crate::core::R<()> {
                self.inner.re_scan()
            }
            fn end_scan(&mut self) -> $crate::core::R<()> {
                self.inner.end_scan()
            }
            fn supported_aggregates() -> Vec<supabase_wrappers::prelude::AggregateKind> {
                $crate::sql::SqlFdw::<$src>::supported_aggregates()
            }
            fn supports_group_by() -> bool {
                !$crate::sql::SqlFdw::<$src>::supported_aggregates().is_empty()
            }
            fn qual_pushable(q: &supabase_wrappers::prelude::Qual) -> bool {
                $crate::sql::SqlFdw::<$src>::qual_pushable(q)
            }
            fn aggregate_pushable(a: &supabase_wrappers::interface::Aggregate) -> bool {
                $crate::sql::SqlFdw::<$src>::aggregate_pushable(a)
            }
            fn group_by_pushable(columns: &[supabase_wrappers::prelude::Column]) -> bool {
                $crate::sql::SqlFdw::<$src>::group_by_pushable(columns)
            }
            fn begin_aggregate_scan(
                &mut self,
                aggregates: &[supabase_wrappers::interface::Aggregate],
                group_by: &[supabase_wrappers::prelude::Column],
                quals: &[supabase_wrappers::prelude::Qual],
                options: &std::collections::HashMap<String, String>,
            ) -> $crate::core::R<()> {
                self.inner.begin_aggregate_scan(aggregates, group_by, quals, options)
            }
            fn import_foreign_schema(
                &mut self,
                stmt: supabase_wrappers::prelude::ImportForeignSchemaStmt,
            ) -> $crate::core::R<Vec<String>> {
                self.inner.import_foreign_schema(stmt)
            }
            fn validator(
                _options: Vec<Option<String>>,
                _catalog: Option<pgrx::pg_sys::Oid>,
            ) -> $crate::core::R<()> {
                Ok(())
            }
            fn fdw_routine_hook(routine: &mut supabase_wrappers::FdwRoutine<pgrx::AllocatedByRust>) {
                $crate::pushdown::install::<$fdw>(routine);
            }
        }
        impl $crate::pushdown::Pushdown for $fdw {
            type S = $src;
            fn orig_cell() -> &'static std::sync::OnceLock<$crate::pushdown::Orig> {
                static ORIG: std::sync::OnceLock<$crate::pushdown::Orig> = std::sync::OnceLock::new();
                &ORIG
            }
        }
    };
}
