-- src/remote.rs — one statement run whole on the warehouse (read-only; see the module comment)
CREATE OR REPLACE FUNCTION "databricks_fdw_remote_query"(
	"server" TEXT,
	"sql" TEXT
) RETURNS TABLE (
	"n" bigint,
	"item" json
)
STRICT VOLATILE PARALLEL UNSAFE
LANGUAGE c /* Rust */
AS 'MODULE_PATHNAME', 'databricks_fdw_remote_query_wrapper';
-- the user mapping's token may write; only roles granted here may send it statements
REVOKE ALL ON FUNCTION "databricks_fdw_remote_query"(TEXT, TEXT) FROM PUBLIC;
