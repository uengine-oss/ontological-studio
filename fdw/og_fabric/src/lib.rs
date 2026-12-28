//! `og_fabric` — the data fabric as an extension of its own.
//!
//! It registers external databases as datasources and shows their tables as local, read-only
//! foreign tables (`erp.supplier`), so one PostgreSQL query can read and join several sources.
//! It knows nothing of the graph: the Ontological engine lays virtual nodes over these tables by
//! name, and with Neo4j as the graph store this extension is installed without that engine.
//!
//! Everything it owns is in the schema `fabric`:
//!
//! | object | what for |
//! |---|---|
//! | `fabric.run(statement, params)` | a datasource statement, one jsonb object per result row |
//! | `fabric.translate(statement, params)` | the SQL that statement stands for |
//! | `fabric.create_datasource`, `drop_…`, `refresh_…`, `import_table` | the same as functions |
//! | `fabric.datasource`, `fabric.audit` | what is registered, and what changed it |

use pgrx::prelude::*;

::pgrx::pg_module_magic!(name, version);

extension_sql_file!("../sql/bootstrap.sql", name = "bootstrap", bootstrap);

mod datasource;
mod spiu;
mod statement;
