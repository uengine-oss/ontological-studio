-- Ontological engine patch 0013 (RLS on the shared registries, RLS changes outside og_enable_rls,
-- og_disable_rls, og_refresh_rls, og.max_rows, map-valued parameters).
-- The extension keeps version 0.1.0, so an installed database gets only the .so half by itself:
-- og.max_rows and map parameters work at once, but the registry policies, the visibility probe,
-- the event trigger and og_disable_rls are SQL objects. This creates them, adds them to the
-- extension, and runs og_refresh_rls() so a database that already has RLS types is in line.
-- Run once per project database, as the superuser, with the new .so in place. Safe to rerun.
\set ON_ERROR_STOP on
BEGIN;
-- SET search_path FROM CURRENT in the functions below must capture the extension's schema.
SELECT set_config('search_path',
       (SELECT quote_ident(n.nspname) FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
         WHERE e.extname = 'ontological') || ', pg_catalog', true);

CREATE TABLE IF NOT EXISTS og_catalog.rls_seen (types int4[] NOT NULL);
INSERT INTO og_catalog.rls_seen SELECT '{}' WHERE NOT EXISTS (SELECT 1 FROM og_catalog.rls_seen);

-- Node types whose storage table has row-level security enabled, in order.
CREATE OR REPLACE FUNCTION og__rls_node_types() RETURNS int4[]
LANGUAGE sql STABLE AS $$
    SELECT COALESCE(array_agg(t.type_id ORDER BY t.type_id), '{}')
      FROM og_catalog.type t
      JOIN pg_class c ON c.oid = to_regclass(t.storage_table)
     WHERE t.storage_table LIKE 'og\_data.n\_%'
       AND c.relkind = 'r'
       AND c.relrowsecurity
$$;

-- Can the current role see node `nid` of type `tid` in its storage table?
--
-- The body is generated: og__rls_ddl (below) rewrites it whenever the set of
-- RLS node types changes, with one static branch per type. Static statements
-- keep their plans for the session, where a dynamic EXECUTE planned the probe
-- again on every row — about 56µs a row, which made a reader's traversal 4-5x
-- slower. A branch checks the table privilege first and runs only for rows of
-- its type, so a role with no SELECT on some other graph's table sees nothing
-- of it instead of failing the whole scan. Until a type is under RLS, every
-- node is visible here, as it is through its table.
CREATE OR REPLACE FUNCTION og__row_visible(tid int4, nid int8) RETURNS bool
LANGUAGE plpgsql STABLE AS $$ BEGIN RETURN true; END $$;

-- The registry read policies for a given set of RLS node types.
CREATE OR REPLACE FUNCTION og__rls_write_policies(rls int4[]) RETURNS void
LANGUAGE plpgsql AS $$
DECLARE
    lit text := quote_literal(rls::text) || '::int4[]';
    node text;
    vis  text := '(og_id_type(%1$s) <> ALL (%2$s) OR og__row_visible(og_id_type(%1$s), %1$s))';
BEGIN
    IF cardinality(rls) = 0 THEN
        EXECUTE 'ALTER POLICY og_read ON og_data.og_node        USING (true)';
        EXECUTE 'ALTER POLICY og_read ON og_data.og_edge        USING (true)';
        EXECUTE 'ALTER POLICY og_read ON og_data.og_adj         USING (true)';
        EXECUTE 'ALTER POLICY og_read ON og_data.og_role_player USING (true)';
        RETURN;
    END IF;
    node := format('(type_id <> ALL (%s) OR og__row_visible(type_id, id))', lit);
    EXECUTE format('ALTER POLICY og_read ON og_data.og_node USING %s', node);
    EXECUTE format('ALTER POLICY og_read ON og_data.og_edge USING (%s AND %s)',
                   format(vis, 'src', lit), format(vis, 'dst', lit));
    EXECUTE format('ALTER POLICY og_read ON og_data.og_adj USING %s', format(vis, 'src', lit));
    EXECUTE format('ALTER POLICY og_read ON og_data.og_role_player USING %s', format(vis, 'player_id', lit));
END
$$;

-- Bring the registry policies, the visibility probe and the plan cache in line
-- with which node types are under RLS now. The event trigger below calls it
-- with force = false, so it does nothing unless the set changed.
--
-- Call it yourself (force defaults to true) after pg_dump / pg_restore: the
-- policies and the probe belong to the extension, so a dump does not carry
-- what was written into them and a restore brings back the install-time
-- `true`, while the storage tables come back with RLS on. Also after
-- installing this version into a database that already has RLS types.
-- Returns the RLS node types it found.
CREATE OR REPLACE FUNCTION og_refresh_rls(force bool DEFAULT true) RETURNS int4[]
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
DECLARE
    now_t int4[] := og__rls_node_types();
    was   int4[];
    g     int4;
    r     record;
    body  text := 'BEGIN' || chr(10);
BEGIN
    SELECT types INTO was FROM og_catalog.rls_seen;
    IF NOT force AND now_t = was THEN
        RETURN now_t;
    END IF;
    UPDATE og_catalog.rls_seen SET types = now_t;

    -- Regenerate the visibility probe used by the registry policies.
    FOR r IN
        SELECT t.type_id, t.storage_table, to_regclass(t.storage_table)::oid AS rel
          FROM og_catalog.type t
         WHERE t.type_id = ANY (now_t)
         ORDER BY t.type_id
    LOOP
        body := body || format(
            '  IF tid = %s THEN' || chr(10) ||
            '    IF NOT has_table_privilege(%s::oid, ''SELECT'') THEN RETURN false; END IF;' || chr(10) ||
            '    RETURN EXISTS (SELECT 1 FROM %s WHERE id = nid);' || chr(10) ||
            '  END IF;' || chr(10),
            r.type_id, r.rel, r.storage_table);
    END LOOP;
    body := body || '  RETURN true;' || chr(10) || 'END';
    EXECUTE format(
        'CREATE OR REPLACE FUNCTION og__row_visible(tid int4, nid int8) RETURNS bool '
        'LANGUAGE plpgsql STABLE AS %L', body);

    -- Rewrite the registry read policies with the new list as a constant.
    PERFORM og__rls_write_policies(now_t);

    -- Plans compiled under the old set are stale.
    FOR g IN
        SELECT DISTINCT t.graph_id
          FROM og_catalog.type t
         WHERE (t.type_id = ANY (now_t)) <> (t.type_id = ANY (was))
    LOOP
        INSERT INTO og_catalog.schema_version (version, graph_id, description, snapshot)
        VALUES (nextval('og_catalog.schema_version_seq'), g,
                'row-level security changed', og__schema_snapshot(g));
    END LOOP;
    RETURN now_t;
END
$$;

CREATE OR REPLACE FUNCTION og__rls_ddl() RETURNS event_trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path FROM CURRENT AS $$
BEGIN
    PERFORM og_refresh_rls(false);
END
$$;

DO $$ BEGIN
  IF to_regprocedure('og_disable_rls(text,text)') IS NULL THEN
    CREATE FUNCTION og_disable_rls("graph" text, "type_name" text) RETURNS void
      STRICT LANGUAGE c AS '$libdir/ontological', 'og_disable_rls_wrapper';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_event_trigger WHERE evtname = 'og_rls_ddl') THEN
    CREATE EVENT TRIGGER og_rls_ddl ON ddl_command_end
        WHEN TAG IN ('ALTER TABLE', 'DROP TABLE')
        EXECUTE FUNCTION og__rls_ddl();
  END IF;
END $$;

-- Members of the extension, as they are in a fresh install.
DO $$
DECLARE o record;
BEGIN
  FOR o IN SELECT * FROM (VALUES
      ('function', 'og__rls_node_types()'),
      ('function', 'og__row_visible(int4,int8)'),
      ('function', 'og__rls_write_policies(int4[])'),
      ('function', 'og_refresh_rls(bool)'),
      ('function', 'og__rls_ddl()'),
      ('function', 'og_disable_rls(text,text)'),
      ('table',    'og_catalog.rls_seen'),
      ('event trigger', 'og_rls_ddl')) v(kind, name)
  LOOP
    IF NOT EXISTS (
        SELECT 1 FROM pg_depend d JOIN pg_extension e ON e.oid = d.refobjid
         WHERE e.extname = 'ontological' AND d.deptype = 'e'
           AND d.objid = CASE o.kind
                 WHEN 'function' THEN to_regprocedure(o.name)::oid
                 WHEN 'table' THEN to_regclass(o.name)::oid
                 ELSE (SELECT oid FROM pg_event_trigger WHERE evtname = o.name) END) THEN
      EXECUTE format('ALTER EXTENSION ontological ADD %s %s', o.kind, o.name);
    END IF;
  END LOOP;
END $$;

-- Deny by default, as access.sql does for every og_ function; the registry
-- policies call og__row_visible as the reading role.
REVOKE ALL ON FUNCTION og__rls_node_types(), og__rls_write_policies(int4[]), og_refresh_rls(bool),
                       og__rls_ddl(), og_disable_rls(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION og__row_visible(int4, int8) TO PUBLIC;

-- Write the policies and the probe for the RLS types this database already has.
SELECT og_refresh_rls() AS rls_node_types;
COMMIT;
