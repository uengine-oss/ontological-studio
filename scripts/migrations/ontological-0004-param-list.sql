-- Ontological engine patch 0014 (`=` between expressions, UNWIND lists sent to foreign sources).
-- The extension keeps version 0.1.0: the compiler half comes with the .so, but a query that
-- matches an UNWIND $list against a typed column now calls og__param_list, an SQL function a
-- database installed before this patch does not have ("function og__param_list does not exist").
-- Run once per project database, as the superuser, with the new .so in place. Safe to rerun.
\set ON_ERROR_STOP on
BEGIN;
SELECT set_config('search_path',
       (SELECT quote_ident(n.nspname) FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
         WHERE e.extname = 'ontological') || ', pg_catalog', true);

CREATE OR REPLACE FUNCTION og__param_list(doc jsonb, key text) RETURNS text[]
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT array_agg(e ->> key)
      FROM jsonb_array_elements(CASE WHEN jsonb_typeof(doc) = 'array' THEN doc ELSE '[]'::jsonb END) AS e
     WHERE jsonb_typeof(e) = 'object'
$$;
GRANT EXECUTE ON FUNCTION og__param_list(jsonb, text) TO PUBLIC;

DO $$ BEGIN
  IF NOT EXISTS (
      SELECT 1 FROM pg_depend d JOIN pg_extension e ON e.oid = d.refobjid
       WHERE e.extname = 'ontological' AND d.deptype = 'e'
         AND d.objid = to_regprocedure('og__param_list(jsonb,text)')::oid) THEN
    ALTER EXTENSION ontological ADD FUNCTION og__param_list(jsonb, text);
  END IF;
END $$;
COMMIT;
