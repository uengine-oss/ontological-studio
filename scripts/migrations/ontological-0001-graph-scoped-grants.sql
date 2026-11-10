-- Ontological engine snapshot exp/virtual-fabric(9df7acc) → ontological-db main(42bb77b).
-- The extension keeps version 0.1.0, so an installed database does not get the new catalog by
-- itself. Upstream 7148d99 scoped grants to a graph: og_catalog.grantee gains `graph`, and
-- og_grant/og_revoke take a graph argument. Run once, as the superuser, with the new .so in place.
\set ON_ERROR_STOP on
BEGIN;
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                  WHERE table_schema = 'og_catalog' AND table_name = 'grantee' AND column_name = 'graph') THEN
    ALTER TABLE og_catalog.grantee ADD COLUMN graph text NOT NULL DEFAULT '*';
    ALTER TABLE og_catalog.grantee DROP CONSTRAINT grantee_pkey;
    ALTER TABLE og_catalog.grantee ADD PRIMARY KEY (role, graph);
  END IF;
  IF to_regprocedure('og_grant(text,text)') IS NOT NULL THEN
    ALTER EXTENSION ontological DROP FUNCTION og_grant(text, text);
    DROP FUNCTION og_grant(text, text);
    CREATE FUNCTION og_grant("role" text, "level" text DEFAULT 'read', "graph" text DEFAULT '*') RETURNS void
      STRICT LANGUAGE c AS '$libdir/ontological', 'og_grant_wrapper';
    ALTER EXTENSION ontological ADD FUNCTION og_grant(text, text, text);
    REVOKE EXECUTE ON FUNCTION og_grant(text, text, text) FROM PUBLIC;
  END IF;
  IF to_regprocedure('og_revoke(text)') IS NOT NULL THEN
    ALTER EXTENSION ontological DROP FUNCTION og_revoke(text);
    DROP FUNCTION og_revoke(text);
    CREATE FUNCTION og_revoke("role" text, "graph" text DEFAULT '*') RETURNS void
      STRICT LANGUAGE c AS '$libdir/ontological', 'og_revoke_wrapper';
    ALTER EXTENSION ontological ADD FUNCTION og_revoke(text, text);
    REVOKE EXECUTE ON FUNCTION og_revoke(text, text) FROM PUBLIC;
  END IF;
END $$;
GRANT EXECUTE ON FUNCTION og__ensure_view(int4, bool) TO PUBLIC;
COMMIT;
