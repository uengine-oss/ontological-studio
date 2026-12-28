//! SQLite — a database file on this machine (or a share it can read), opened read-only.
//!
//! ```sql
//! CREATE SERVER lite FOREIGN DATA WRAPPER og_sqlite_fdw OPTIONS (database '/data/shop.db');
//! IMPORT FOREIGN SCHEMA main FROM SERVER lite INTO shop;
//! ```
//!
//! SQLite keeps a column's values in whatever storage class they came in, and dates as text in
//! whatever format the writer chose — so dates and times are compared here, not there, and a
//! `LIKE` (case-blind in SQLite) only narrows what is read.

use crate::core::*;
use crate::sql::{Dialect, Source, SqlFdw};
use pgrx::pg_sys;
use rusqlite::types::ValueRef;
use std::collections::VecDeque;
use supabase_wrappers::prelude::*;

pub struct Sqlite;

impl Dialect for Sqlite {
    fn ident(name: &str) -> String {
        format!("\"{}\"", name.replace('"', "\"\""))
    }
    fn string(s: &str) -> String {
        format!("'{}'", s.replace('\'', "''"))
    }
    fn literal(c: &Cell) -> Option<String> {
        Some(match c {
            Cell::Bool(v) => (if *v { "1" } else { "0" }).into(),
            Cell::I8(v) => v.to_string(),
            Cell::I16(v) => v.to_string(),
            Cell::I32(v) => v.to_string(),
            Cell::I64(v) => v.to_string(),
            Cell::F32(v) if v.is_finite() => format!("{v:?}"),
            Cell::F64(v) if v.is_finite() => format!("{v:?}"),
            Cell::String(v) => Self::string(v),
            _ => return None,
        })
    }
    const LIKE: Option<bool> = Some(false);
    const LIKE_ESCAPE: Option<&'static str> = Some(" ESCAPE '\\'");
    fn comparable(c: &Cell) -> bool {
        // booleans may be stored as 0/1 or as 'true'/'false' text
        !matches!(c, Cell::Bool(_) | Cell::Numeric(_) | Cell::Date(_) | Cell::Timestamp(_) | Cell::Timestamptz(_) | Cell::Time(_))
    }
    fn type_exact(oid: pg_sys::Oid) -> bool {
        // the same for columns: such values are text in whatever format, or 0/1 next to 'true'
        !matches!(
            oid,
            pg_sys::BOOLOID | pg_sys::NUMERICOID | pg_sys::DATEOID | pg_sys::TIMESTAMPOID | pg_sys::TIMESTAMPTZOID | pg_sys::TIMEOID
        )
    }
}

pub struct SqliteSource {
    conn: rusqlite::Connection,
    rows: VecDeque<Vec<Option<Cell>>>,
}

/// One SQLite value as a cell of `oid`.
fn cell(v: ValueRef<'_>, oid: pg_sys::Oid) -> R<Option<Cell>> {
    Ok(match v {
        ValueRef::Null => None,
        ValueRef::Integer(i) => Some(match oid {
            pg_sys::BOOLOID => Cell::Bool(i != 0),
            pg_sys::INT2OID => Cell::I16(i16::try_from(i).map_err(|e| OgError::Value(format!("{i}: {e}")))?),
            pg_sys::INT4OID => Cell::I32(i32::try_from(i).map_err(|e| OgError::Value(format!("{i}: {e}")))?),
            pg_sys::INT8OID => Cell::I64(i),
            pg_sys::FLOAT4OID => Cell::F32(i as f32),
            pg_sys::FLOAT8OID => Cell::F64(i as f64),
            // a number in a date/time column: Unix seconds (SQLite's own unixepoch())
            pg_sys::TIMESTAMPTZOID => cell_timestamptz(i * 1_000_000)?,
            pg_sys::TIMESTAMPOID => cell_timestamp(i * 1_000_000)?,
            pg_sys::DATEOID => cell_date(i.div_euclid(86_400))?,
            _ => return text_cell(&i.to_string(), oid),
        }),
        ValueRef::Real(f) => Some(match oid {
            pg_sys::FLOAT4OID => Cell::F32(f as f32),
            pg_sys::FLOAT8OID => Cell::F64(f),
            pg_sys::TIMESTAMPTZOID => cell_timestamptz((f * 1e6).round() as i64)?,
            pg_sys::TIMESTAMPOID => cell_timestamp((f * 1e6).round() as i64)?,
            _ => return text_cell(&format!("{f:?}"), oid),
        }),
        ValueRef::Text(t) => {
            let s = String::from_utf8_lossy(t);
            return text_cell(&s, oid);
        }
        ValueRef::Blob(b) => match oid {
            pg_sys::BYTEAOID => Some(bytea_cell(b)),
            _ => return text_cell(&String::from_utf8_lossy(b), oid),
        },
    })
}

/// A declared SQLite column type → PostgreSQL type (SQLite's affinity rules, plus the usual
/// names for booleans and dates).
pub fn pg_type(declared: &str) -> String {
    let t = declared.to_ascii_uppercase();
    let base = t.split('(').next().unwrap_or("").trim();
    if base.contains("BOOL") {
        "boolean".into()
    } else if base == "DATE" {
        "date".into()
    } else if base.contains("DATETIME") || base.contains("TIMESTAMP") {
        "timestamp".into()
    } else if base.contains("INT") {
        "bigint".into()
    } else if base.contains("CHAR") || base.contains("CLOB") || base.contains("TEXT") {
        "text".into()
    } else if base.contains("BLOB") {
        "bytea".into()
    } else if base.contains("REAL") || base.contains("FLOA") || base.contains("DOUB") {
        "double precision".into()
    } else if base.contains("DEC") || base.contains("NUMERIC") {
        "numeric".into()
    } else if base.contains("JSON") {
        "jsonb".into()
    } else {
        "text".into()
    }
}

impl Source for SqliteSource {
    type D = Sqlite;

    fn connect(server: &ForeignServer) -> R<Self> {
        let o = connection_options(server);
        let path = o
            .get("database")
            .or_else(|| o.get("file"))
            .ok_or_else(|| opt_err("server option 'database' (the database file) is required"))?;
        use rusqlite::OpenFlags;
        let flags = OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_URI | OpenFlags::SQLITE_OPEN_NO_MUTEX;
        if !path.starts_with("file:") && !std::path::Path::new(path).is_file() {
            return Err(opt_err(format!("no SQLite database file at '{path}'")));
        }
        let conn = rusqlite::Connection::open_with_flags(path, flags)
            .map_err(|e| OgError::Remote(format!("cannot open '{path}': {e}")))?;
        let _ = conn.busy_timeout(std::time::Duration::from_secs(10));
        Ok(Self { conn, rows: VecDeque::new() })
    }

    fn run(&mut self, sql: &str, oids: &[pg_sys::Oid]) -> R<()> {
        self.rows.clear();
        let fail = |e: rusqlite::Error| OgError::Remote(format!("{e}\n  SQL: {sql}"));
        let mut st = self.conn.prepare(sql).map_err(fail)?;
        let mut rows = st.query([]).map_err(fail)?;
        let mut n = 0u32;
        while let Some(r) = rows.next().map_err(fail)? {
            let mut out = Vec::with_capacity(oids.len());
            for (i, oid) in oids.iter().enumerate() {
                out.push(cell(r.get_ref(i).map_err(fail)?, *oid)?);
            }
            self.rows.push_back(out);
            n += 1;
            if n % 10_000 == 0 {
                pgrx::check_for_interrupts!();
            }
        }
        Ok(())
    }

    fn next_row(&mut self) -> R<Option<Vec<Option<Cell>>>> {
        Ok(self.rows.pop_front())
    }

    fn close(&mut self) {
        self.rows.clear();
    }

    fn tables(&mut self, _remote_schema: &str) -> R<Vec<RemoteTable>> {
        let fail = |e: rusqlite::Error| OgError::Remote(e.to_string());
        let names: Vec<String> = {
            let mut st = self
                .conn
                .prepare("SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY name")
                .map_err(fail)?;
            let it = st.query_map([], |r| r.get::<_, String>(0)).map_err(fail)?;
            it.collect::<Result<_, _>>().map_err(fail)?
        };
        let mut out = Vec::new();
        for t in names {
            let mut st = self.conn.prepare(&format!("PRAGMA table_info({})", Sqlite::ident(&t))).map_err(fail)?;
            let cols: Vec<(String, String)> = st
                .query_map([], |r| Ok((r.get::<_, String>(1)?, r.get::<_, Option<String>>(2)?.unwrap_or_default())))
                .map_err(fail)?
                .collect::<Result<Vec<_>, _>>()
                .map_err(fail)?
                .into_iter()
                .map(|(c, ty)| (c, pg_type(&ty)))
                .collect();
            out.push(RemoteTable { reference: Sqlite::ident(&t), name: t, columns: cols, local_only: Vec::new(), options: Vec::new() });
        }
        Ok(out)
    }
}

#[supabase_wrappers::wrappers_fdw(
    version = "0.1.0",
    author = "ontological-studio",
    website = "https://www.sqlite.org",
    error_type = "OgError"
)]
pub struct OgSqliteFdw {
    inner: SqlFdw<SqliteSource>,
}

crate::sql_fdw_impl!(OgSqliteFdw, SqliteSource);
