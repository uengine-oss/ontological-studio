//! SPI helpers: a single-value lookup that tells "no row" (`Ok(None)`) from a failure, and quoting.

use pgrx::datum::DatumWithOid;
use pgrx::prelude::*;
use pgrx::spi;

/// Read-only single-value lookup. `Ok(None)` when no row matches.
pub fn one<'a, T: FromDatum + IntoDatum>(sql: &str, args: &[DatumWithOid<'a>]) -> Result<Option<T>, spi::Error> {
    Spi::connect(|client| {
        let mut table = client.select(sql, Some(1), args)?;
        match table.next() {
            Some(row) => row.get::<T>(1),
            None => Ok(None),
        }
    })
}

/// A string literal. With a backslash in it, the `E''` form: its meaning does not depend on
/// `standard_conforming_strings`.
pub fn lit(s: &str) -> String {
    if s.contains('\\') {
        format!(" E'{}'", s.replace('\\', "\\\\").replace('\'', "''"))
    } else {
        format!("'{}'", s.replace('\'', "''"))
    }
}

/// A quoted identifier.
pub fn ident(s: &str) -> String {
    if s.contains('\0') {
        error!("identifier contains a NUL byte");
    }
    format!("\"{}\"", s.replace('"', "\"\""))
}
