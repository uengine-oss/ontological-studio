-- Ontological engine patch 0010 (fabric: one FDW server per connection).
-- The extension keeps version 0.1.0, so an installed database does not get the new function by
-- itself. Datasources registered against the same connection (engine, host, port, database or
-- warehouse, account) used to get a server each (og_ds_<name>), and PostgreSQL offers a join to
-- the FDW only when both tables are on one server — so kr_oss × kr_ran (one Databricks warehouse)
-- was joined here after fetching both tables. og_fabric_share_servers() moves the existing tables
-- onto one server per connection (og_src_<hash>), keeping the views, virtual types and grants on
-- them. Run once per project database, as the superuser, with the new .so in place. Safe to rerun.
\set ON_ERROR_STOP on
BEGIN;
DO $$ BEGIN
  IF to_regprocedure('og_fabric_share_servers()') IS NULL THEN
    CREATE FUNCTION og_fabric_share_servers() RETURNS jsonb
      STRICT LANGUAGE c AS '$libdir/ontological', 'og_fabric_share_servers_wrapper';
    ALTER EXTENSION ontological ADD FUNCTION og_fabric_share_servers();
  END IF;
END $$;
SELECT jsonb_pretty(og_fabric_share_servers());
COMMIT;
