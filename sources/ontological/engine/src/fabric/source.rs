//! Datasources, as far as the graph needs them.
//!
//! Registering an external database, importing its tables, keeping them read-only and dropping
//! them again is the `og_fabric` extension's work, in its schema `fabric`. The graph lays virtual
//! nodes over tables by name and does not care where a table came from, so that extension is
//! optional: a foreign table made by hand, or an ordinary one, does as well.
//!
//! What the two share is this module: the name of the extension, `fabric.source_table` (which
//! datasource a table belongs to, and its time zone), `fabric.datasource` for listing them,
//! `fabric.import_table`, and `fabric.run` / `fabric.translate` for the statements.

use crate::spiu::{one, one_mut};
use pgrx::prelude::*;
use pgrx::JsonB;
use serde_json::{json, Value};

fn installed() -> bool {
    one::<bool>("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'og_fabric')", &[])
        .ok()
        .flatten()
        .unwrap_or(false)
}

/// `Err` says what is missing, for a statement or function that is about datasources.
pub fn require() -> Result<(), String> {
    if installed() {
        return Ok(());
    }
    Err("datasources are kept by the og_fabric extension, which this database does not have: \
         CREATE EXTENSION og_fabric"
        .into())
}

/// Installed, and this role may ask it about tables (`og_grant` lets a reader).
fn readable() -> bool {
    // CASE, because looking a table up in a schema one may not use is itself an error
    installed()
        && one::<bool>(
            "SELECT CASE WHEN has_schema_privilege('fabric', 'USAGE')
                         THEN has_table_privilege('fabric.source_table', 'SELECT') ELSE false END",
            &[],
        )
        .ok()
        .flatten()
        .unwrap_or(false)
}

/// What a role needs to look at datasources and at what a query reads from them; nothing that
/// changes one. Empty without the extension, or when it is not the caller's to grant.
pub fn reader_privileges() -> Vec<&'static str> {
    let ours = one::<bool>(
        "SELECT pg_has_role(current_user, n.nspowner, 'USAGE') FROM pg_extension e
           JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'og_fabric'",
        &[],
    )
    .ok()
    .flatten()
    .unwrap_or(false);
    if ours {
        vec!["USAGE ON SCHEMA fabric", "SELECT ON fabric.datasource, fabric.source_table"]
    } else {
        Vec::new()
    }
}

/// Bring one table of a datasource in as a foreign table; its local schema and name.
pub fn import(datasource: &str, remote: &str) -> (String, String) {
    require().unwrap_or_else(|e| error!("{e}"));
    let local = one_mut::<String>("SELECT fabric.import_table($1, $2)", &[datasource.into(), remote.into()])
        .unwrap_or_else(|e| error!("{e}"))
        .unwrap_or_else(|| error!("'{remote}' of '{datasource}' was not imported"));
    match local.split_once('.') {
        Some((s, t)) => (s.to_string(), t.to_string()),
        None => error!("fabric.import_table returned '{local}', not schema.table"),
    }
}

/// The zone a source's zone-less date-times are in, when its datasource says so.
pub fn timezone(table: &str) -> Option<String> {
    if !readable() {
        return None;
    }
    one::<String>("SELECT timezone FROM fabric.source_table WHERE relation = to_regclass($1)", &[table.into()])
        .ok()
        .flatten()
}

/// Every datasource, without anything secret (`fabric.datasource` holds none).
pub fn list() -> Value {
    if !readable() {
        return json!([]);
    }
    one::<JsonB>(
        "SELECT coalesce(jsonb_agg(jsonb_build_object('name', name, 'engine', engine, 'options', options)
                         ORDER BY name), '[]') FROM fabric.datasource",
        &[],
    )
    .ok()
    .flatten()
    .map_or_else(|| json!([]), |j| j.0)
}

/// Where a foreign table named in a plan is read from: its datasource, or its server's name when
/// no datasource holds it (or this role may not ask).
///
/// postgres_fdw names the local foreign table in a plan; mysql_fdw names the remote
/// `database.table`, so that is tried second, against the table options.
pub fn place_of(relation: &str) -> Option<String> {
    let mut table = one::<pg_sys::Oid>(
        "SELECT ftrelid FROM pg_foreign_table WHERE ftrelid = to_regclass($1)",
        &[relation.into()],
    )
    .ok()
    .flatten();
    if table.is_none() {
        let (db, name) = relation.split_once('.')?;
        table = one::<pg_sys::Oid>(
            "SELECT ftrelid FROM pg_foreign_table
              WHERE ftoptions @> ARRAY['dbname=' || $1, 'table_name=' || $2]
              ORDER BY ftrelid::regclass::text LIMIT 1",
            &[db.into(), name.into()],
        )
        .ok()
        .flatten();
    }
    let table = table?;
    if readable() {
        let ds = one::<String>("SELECT datasource FROM fabric.source_table WHERE relation = $1::regclass", &[table.into()]);
        if let Some(ds) = ds.ok().flatten() {
            return Some(ds);
        }
    }
    one::<String>(
        "SELECT s.srvname::text FROM pg_foreign_table ft JOIN pg_foreign_server s ON s.oid = ft.ftserver
          WHERE ft.ftrelid = $1",
        &[table.into()],
    )
    .ok()
    .flatten()
}
