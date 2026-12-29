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
//! | `fabric.source_table` | the datasource behind each foreign table — what others build on |
//! | `fabric.put_mapping(jsonb)`, `drop_mapping`, `mapping_document` | which table and columns the classes of an ontology read |
//! | `fabric.mapping`, `mapped_class`, `mapped_property`, `mapped_relation` | the same as tables |
//! | `fabric.mapped_table`, `fabric.mapping_issue` | the table each class reads now, and what does not fit |
//!
//! Only the owner may use the schema. A role that is to look at datasources needs `USAGE` on it and
//! `SELECT` on `fabric.datasource` and `fabric.source_table`; what changes a datasource stays the owner's.

use pgrx::prelude::*;

::pgrx::pg_module_magic!(name, version);

extension_sql_file!("../sql/bootstrap.sql", name = "bootstrap", bootstrap);
// the 0.1.0 → 0.2.0 upgrade script itself, so a new installation and an upgraded one are the same
extension_sql_file!("../sql/og_fabric--0.1.0--0.2.0.sql", name = "mapping", requires = ["bootstrap"]);
// a role let into the schema to look may call run() and translate(), not what changes a datasource
extension_sql!(
    "REVOKE EXECUTE ON FUNCTION fabric.create_datasource(text, text, jsonb), fabric.drop_datasource(text),
         fabric.refresh_datasource(text), fabric.import_table(text, text), fabric.share_servers() FROM PUBLIC;",
    name = "access",
    finalize
);

mod datasource;
mod spiu;
mod statement;
