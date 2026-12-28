-- The engine that leaves datasources to the og_fabric extension (ontological-db ADR-030).
-- The extension keeps version 0.1.0, so a database made before it still has the registrations in
-- og_catalog.datasource and functions the new library no longer has. This moves the registrations
-- to fabric.datasource, points the write protection of the foreign tables at og_fabric's function,
-- and removes what the engine gave up. The foreign tables, their servers and accounts, the
-- virtual nodes and relationships over them, and the graph's own data are not touched.
--
-- Studio runs it by itself when it opens a project (src/main/postgres.js, migrateFabric), as the
-- superuser and only with the new engine in place. One transaction: it is all done or nothing is.
-- Safe to rerun; on a database made by the new engine it only creates the extension.
\set ON_ERROR_STOP on
SET client_min_messages = warning;
BEGIN;
SET LOCAL lock_timeout = '30s';
CREATE EXTENSION IF NOT EXISTS og_fabric;

DO $$
DECLARE r record; before bigint; after bigint;
BEGIN
  IF to_regclass('og_catalog.datasource') IS NULL THEN RETURN; END IF;

  INSERT INTO fabric.datasource (name, engine, server_name, options, created_at)
    SELECT name, engine, server_name, options, created_at FROM og_catalog.datasource;

  -- the trigger refusing writes: same name, og_fabric's function
  SELECT count(*) INTO before FROM pg_trigger WHERE tgfoid = 'og_catalog.og_refuse_source_write()'::regprocedure;
  FOR r IN SELECT tgrelid::regclass AS tab, tgname FROM pg_trigger
            WHERE tgfoid = 'og_catalog.og_refuse_source_write()'::regprocedure LOOP
    EXECUTE format('DROP TRIGGER %I ON %s', r.tgname, r.tab);
    EXECUTE format('CREATE TRIGGER %I BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON %s
                      FOR EACH STATEMENT EXECUTE FUNCTION fabric.refuse_source_write()', r.tgname, r.tab);
  END LOOP;
  SELECT count(*) INTO after FROM pg_trigger WHERE tgfoid = 'fabric.refuse_source_write()'::regprocedure;
  IF after < before THEN
    RAISE EXCEPTION 'write protection: % tables had it, % have it now', before, after;
  END IF;

  ALTER EXTENSION ontological DROP TABLE og_catalog.datasource;
  DROP TABLE og_catalog.datasource;
  FOR r IN SELECT p.oid::regprocedure AS f FROM pg_proc p
             JOIN pg_depend d ON d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e'
             JOIN pg_extension e ON d.refclassid = 'pg_extension'::regclass AND e.oid = d.refobjid AND e.extname = 'ontological'
            WHERE p.proname IN ('og_create_datasource', 'og_drop_datasource', 'og_refresh_datasource',
                                'og_import_foreign', 'og_fabric_share_servers', 'og_refuse_source_write') LOOP
    EXECUTE format('ALTER EXTENSION ontological DROP FUNCTION %s', r.f);
    EXECUTE format('DROP FUNCTION %s', r.f);
  END LOOP;

  -- which node type each generated view is: og_fabric shows it when it refuses to drop a
  -- datasource. The engine writes these comments itself from now on (fabric::label_views).
  FOR r IN SELECT c.oid::regclass AS v, x.what || g.name || '.' || t.name AS label
             FROM og_catalog.type t JOIN og_catalog.graph g USING (graph_id) JOIN og_catalog.mapping m USING (type_id)
            CROSS JOIN LATERAL (VALUES (t.storage_table, 'node type '), (m.source_table, 'query of node type ')) x(view, what)
             JOIN pg_class c ON c.oid = to_regclass(x.view) AND c.relkind = 'v'
             JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE x.view = t.storage_table OR n.nspname = 'og_views' LOOP
    EXECUTE format('COMMENT ON VIEW %s IS %L', r.v, r.label);
  END LOOP;

  -- a role og_grant let read saw the datasources in the engine's catalog: it still does
  FOR r IN SELECT DISTINCT quote_ident(role) AS role FROM og_catalog.grantee
            WHERE EXISTS (SELECT 1 FROM pg_roles WHERE rolname = role) LOOP
    EXECUTE format('GRANT USAGE ON SCHEMA fabric TO %s', r.role);
    EXECUTE format('GRANT SELECT ON fabric.datasource, fabric.source_table TO %s', r.role);
  END LOOP;
END $$;
COMMIT;
