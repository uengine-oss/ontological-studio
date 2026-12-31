-- Virtual relationships that one pair of columns does not say (engine patch 0027): several columns,
-- conditions on either end, any of several joins. The extension keeps version 0.1.0, so a database
-- made before it lacks the catalog column they are kept in and the function that makes them. Nothing
-- that is there changes: relationships of one pair stay as they are, and an engine from before this
-- reads the table as it did.
--
-- Studio runs it by itself when it opens a project (src/main/postgres.js, migrateVirtualJoins), as the
-- superuser and only with the new engine in place. One transaction. Safe to rerun.
\set ON_ERROR_STOP on
SET client_min_messages = warning;
BEGIN;
SET LOCAL lock_timeout = '30s';

ALTER TABLE og_catalog.virtual_rel ADD COLUMN IF NOT EXISTS joins jsonb;

-- where the engine's other functions are: `public` in every database Studio made
SELECT set_config('search_path', quote_ident(n.nspname) || ', pg_catalog', true) AS engine_schema
  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE p.proname = 'og_create_virtual_rel' \gset
CREATE OR REPLACE FUNCTION "og_create_virtual_join"(
	"graph" TEXT,
	"rel_name" TEXT,
	"src_type" TEXT,
	"dst_type" TEXT,
	"joins" jsonb
) RETURNS INT
STRICT
LANGUAGE c
AS '$libdir/ontological', 'og_create_virtual_join_wrapper';

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_depend d JOIN pg_extension e ON e.oid = d.refobjid
                  WHERE e.extname = 'ontological' AND d.deptype = 'e' AND d.classid = 'pg_proc'::regclass
                    AND d.objid = 'og_create_virtual_join(text,text,text,text,jsonb)'::regprocedure) THEN
    ALTER EXTENSION ontological ADD FUNCTION og_create_virtual_join(text, text, text, text, jsonb);
  END IF;
END $$;

-- Deny by default, as access.sql does for every og_ function; who may make a relationship of one
-- pair may make these.
REVOKE ALL ON FUNCTION og_create_virtual_join(text, text, text, text, jsonb) FROM PUBLIC;
DO $$ DECLARE r record; BEGIN
  FOR r IN SELECT DISTINCT a.grantee::regrole AS who FROM pg_proc p, aclexplode(p.proacl) a
            WHERE p.oid = 'og_create_virtual_rel(text,text,text,text,text,text)'::regprocedure
              AND a.privilege_type = 'EXECUTE' AND a.grantee <> 0 AND a.grantee <> p.proowner LOOP
    EXECUTE format('GRANT EXECUTE ON FUNCTION og_create_virtual_join(text, text, text, text, jsonb) TO %s', r.who);
  END LOOP;
END $$;
COMMIT;
