//! og_connectors — the Ontological data fabric's connectors that need no client library next to
//! PostgreSQL: SQLite (compiled in), MongoDB (its Rust driver), the HTTP sources InfluxDB,
//! ClickHouse, Snowflake, BigQuery and Elasticsearch/OpenSearch, and MySQL/MariaDB and SQL Server
//! in pure Rust (the engine prefers them to mysql_fdw and tds_fdw on every OS). One extension, one shared
//! library, the same on Linux, macOS and Windows.
//!
//! Each source is a foreign data wrapper of its own (`og_<source>_fdw`); every one takes
//! `IMPORT FOREIGN SCHEMA`, sends what it can of a query to the source (see `sql.rs`), and is
//! read-only. Joins of one SQL source go to it as one statement (`pushdown.rs`).

pub mod core;
pub mod http;
pub mod pushdown;
pub mod sql;

mod bigquery;
mod clickhouse;
mod elastic;
mod influx;
mod mongo;
mod mysql;
mod snowflake;
mod sqlite;
mod sqlserver;

pgrx::pg_module_magic!();

/// Two rustls crypto back ends are compiled in (ring, and aws-lc through tiberius' tokio-rustls):
/// rustls then needs a process default, or the drivers that ask for "the" provider panic.
#[pgrx::pg_guard]
pub extern "C-unwind" fn _PG_init() {
    #[allow(deprecated)] // ring has no post-quantum key exchange; http.rs builds on it too
    let _ = rustls::crypto::ring::default_provider().install_default();
    pushdown::define_gucs();
}

pgrx::extension_sql!(
    r#"
CREATE FOREIGN DATA WRAPPER og_sqlite_fdw HANDLER og_sqlite_fdw_handler VALIDATOR og_sqlite_fdw_validator;
COMMENT ON FOREIGN DATA WRAPPER og_sqlite_fdw IS 'SQLite database file (read-only)';
CREATE FOREIGN DATA WRAPPER og_mongodb_fdw HANDLER og_mongodb_fdw_handler VALIDATOR og_mongodb_fdw_validator;
COMMENT ON FOREIGN DATA WRAPPER og_mongodb_fdw IS 'MongoDB (Rust driver)';
CREATE FOREIGN DATA WRAPPER og_influxdb_fdw HANDLER og_influxdb_fdw_handler VALIDATOR og_influxdb_fdw_validator;
COMMENT ON FOREIGN DATA WRAPPER og_influxdb_fdw IS 'InfluxDB 1.x/2.x/3.x (InfluxQL /query)';
CREATE FOREIGN DATA WRAPPER og_clickhouse_fdw HANDLER og_clickhouse_fdw_handler VALIDATOR og_clickhouse_fdw_validator;
COMMENT ON FOREIGN DATA WRAPPER og_clickhouse_fdw IS 'ClickHouse (HTTP interface)';
CREATE FOREIGN DATA WRAPPER og_snowflake_fdw HANDLER og_snowflake_fdw_handler VALIDATOR og_snowflake_fdw_validator;
COMMENT ON FOREIGN DATA WRAPPER og_snowflake_fdw IS 'Snowflake (SQL API)';
CREATE FOREIGN DATA WRAPPER og_bigquery_fdw HANDLER og_bigquery_fdw_handler VALIDATOR og_bigquery_fdw_validator;
COMMENT ON FOREIGN DATA WRAPPER og_bigquery_fdw IS 'Google BigQuery (REST API)';
CREATE FOREIGN DATA WRAPPER og_elastic_fdw HANDLER og_elastic_fdw_handler VALIDATOR og_elastic_fdw_validator;
COMMENT ON FOREIGN DATA WRAPPER og_elastic_fdw IS 'Elasticsearch (SQL endpoint)';
CREATE FOREIGN DATA WRAPPER og_opensearch_fdw HANDLER og_opensearch_fdw_handler VALIDATOR og_opensearch_fdw_validator;
COMMENT ON FOREIGN DATA WRAPPER og_opensearch_fdw IS 'OpenSearch (SQL plugin)';
CREATE FOREIGN DATA WRAPPER og_mysql_fdw HANDLER og_mysql_fdw_handler VALIDATOR og_mysql_fdw_validator;
COMMENT ON FOREIGN DATA WRAPPER og_mysql_fdw IS 'MySQL / MariaDB (pure Rust client)';
CREATE FOREIGN DATA WRAPPER og_sqlserver_fdw HANDLER og_sqlserver_fdw_handler VALIDATOR og_sqlserver_fdw_validator;
COMMENT ON FOREIGN DATA WRAPPER og_sqlserver_fdw IS 'SQL Server / Azure SQL (pure Rust TDS client)';
"#,
    name = "og_connectors_create",
    finalize
);

#[cfg(test)]
pub mod pg_test {
    pub fn setup(_options: Vec<&str>) {}
    pub fn postgresql_conf_options() -> Vec<&'static str> {
        vec![]
    }
}
