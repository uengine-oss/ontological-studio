-- Ontological engine of 2026-12-16 (ontological-db main: storage v2 write path, D12–D48, and the
-- Studio patches 0001–0016 now upstream). The extension keeps version 0.1.0: the compiler and the
-- write path come with the .so, but a database created before this engine lacks these SQL objects:
--   og_catalog.property.inferred (D12), og__reach / og__vl_more (D21), og__trails (D20),
--   og_cypher / og_cypher_json with as_of (Cypher AS OF), og_cypher_run (Bolt single call, D14),
--   og__node_json / og__node_prop (D31), og__edge_json / og__edge_prop (D45), og__arith,
--   og__float_json, og__type_error, og__sum (D44), og__float_op (D45),
-- and og_node_json / og_edge_json keep a float column's fraction (D43, E45).
-- Run 0001–0004 first where they have not run (each is safe to rerun), then this one.
-- Without it the new .so still runs: the compiler asks for each function before using it and
-- falls back to the old SQL. Run once per project database, as the superuser, with the new .so
-- in place. Safe to rerun.
\set ON_ERROR_STOP on
BEGIN;
SELECT set_config('search_path',
       (SELECT quote_ident(n.nspname) FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
         WHERE e.extname = 'ontological') || ', pg_catalog', true);

ALTER TABLE og_catalog.property ADD COLUMN IF NOT EXISTS inferred bool;
ALTER TABLE og_catalog.property ALTER COLUMN inferred SET DEFAULT false;

CREATE OR REPLACE FUNCTION "og__reach"(
	"src" bigint, 
	"etypes" INT[], 
	"dir" "char", 
	"minhop" INT, 
	"maxhop" INT, 
	"capped" bool 
) RETURNS TABLE (
	"node" bigint,  
	"depth" INT  
)
STABLE PARALLEL RESTRICTED
LANGUAGE c 
AS '$libdir/ontological', 'og__reach_wrapper';

CREATE OR REPLACE FUNCTION "og__trails"(
	"src" bigint, 
	"etypes" INT[], 
	"dir" "char", 
	"minhop" INT, 
	"maxhop" INT, 
	"capped" bool 
) RETURNS TABLE (
	"node" bigint,  
	"depth" INT,  
	"path" bigint[]  
)
STABLE PARALLEL RESTRICTED
LANGUAGE c 
AS '$libdir/ontological', 'og__trails_wrapper';

CREATE OR REPLACE FUNCTION "og__vl_more"(
	"node" bigint, 
	"path" bigint[], 
	"etypes" INT[], 
	"dir" "char", 
	"maxhop" INT 
) RETURNS bool 
VOLATILE PARALLEL RESTRICTED
LANGUAGE c 
AS '$libdir/ontological', 'og__vl_more_wrapper';

CREATE OR REPLACE FUNCTION "og_cypher"(
	"graph" TEXT, 
	"query" TEXT, 
	"params" jsonb, 
	"as_of" timestamp with time zone, 
	"system_as_of" timestamp with time zone DEFAULT NULL 
) RETURNS SETOF jsonb 

LANGUAGE c 
AS '$libdir/ontological', 'og_cypher_as_of_wrapper';

CREATE OR REPLACE FUNCTION "og_cypher_json"(
	"graph" TEXT, 
	"query" TEXT, 
	"params" jsonb, 
	"as_of" timestamp with time zone, 
	"system_as_of" timestamp with time zone DEFAULT NULL 
) RETURNS jsonb 

LANGUAGE c 
AS '$libdir/ontological', 'og_cypher_json_as_of_wrapper';

CREATE OR REPLACE FUNCTION "og_cypher_run"(
	"graph" TEXT, 
	"query" TEXT, 
	"params" jsonb DEFAULT '{}' 
) RETURNS SETOF jsonb 
STRICT VOLATILE PARALLEL UNSAFE
LANGUAGE c 
AS '$libdir/ontological', 'og_cypher_run_wrapper';

ALTER FUNCTION og__reach(int8, int4[], "char", int4, int4, bool) ROWS 100;
ALTER FUNCTION og__trails(int8, int4[], "char", int4, int4, bool) ROWS 100;

CREATE OR REPLACE FUNCTION og__node_json(id int8, type_id int4, epoch int8) RETURNS jsonb
LANGUAGE c STABLE STRICT AS '$libdir/ontological', 'og__node_json';
CREATE OR REPLACE FUNCTION og__node_prop(id int8, type_id int4, prop text, epoch int8) RETURNS jsonb
LANGUAGE c STABLE STRICT AS '$libdir/ontological', 'og__node_prop';
GRANT EXECUTE ON FUNCTION og__node_json(int8, int4, int8) TO PUBLIC;
GRANT EXECUTE ON FUNCTION og__node_prop(int8, int4, text, int8) TO PUBLIC;
-- og__edge_json / og__edge_prop: `og_edge_json(id)` and `og_edge_json(id) -> prop`
-- likewise, for a relationship matched without a type (D45); its type is the
-- one in its id. Run as the caller, open to all, as the two above.
CREATE OR REPLACE FUNCTION og__edge_json(id int8, epoch int8) RETURNS jsonb
LANGUAGE c STABLE STRICT AS '$libdir/ontological', 'og__edge_json';
CREATE OR REPLACE FUNCTION og__edge_prop(id int8, prop text, epoch int8) RETURNS jsonb
LANGUAGE c STABLE STRICT AS '$libdir/ontological', 'og__edge_prop';
GRANT EXECUTE ON FUNCTION og__edge_json(int8, int8) TO PUBLIC;
GRANT EXECUTE ON FUNCTION og__edge_prop(int8, text, int8) TO PUBLIC;

-- Values typed only at run time (D44; cypher/value_fn.rs): `l op r` over two
-- jsonb values, the sum of jsonb values or of `l op r` over the rows, a float
-- as a JSON number that keeps its fraction, and the Cypher type error. The
-- Cypher compiler uses them where it used a CASE over jsonb_typeof, when the
-- database has them. They compute on their arguments only and read nothing,
-- so they are open to all.
CREATE OR REPLACE FUNCTION og__arith(l jsonb, r jsonb, op int4) RETURNS jsonb
LANGUAGE c IMMUTABLE STRICT PARALLEL SAFE AS '$libdir/ontological', 'og__arith';
CREATE OR REPLACE FUNCTION og__float_json(x float8) RETURNS jsonb
LANGUAGE c IMMUTABLE STRICT PARALLEL SAFE AS '$libdir/ontological', 'og__float_json';
CREATE OR REPLACE FUNCTION og__type_error(message text) RETURNS text
LANGUAGE c IMMUTABLE PARALLEL SAFE AS '$libdir/ontological', 'og__type_error';
CREATE OR REPLACE FUNCTION og__sum_step(internal, jsonb) RETURNS internal
LANGUAGE c IMMUTABLE PARALLEL SAFE AS '$libdir/ontological', 'og__sum_step';
CREATE OR REPLACE FUNCTION og__sum_step(internal, jsonb, jsonb, int4) RETURNS internal
LANGUAGE c IMMUTABLE PARALLEL SAFE AS '$libdir/ontological', 'og__sum_op_step';
CREATE OR REPLACE FUNCTION og__sum_final(internal) RETURNS numeric
LANGUAGE c IMMUTABLE PARALLEL SAFE AS '$libdir/ontological', 'og__sum_final';
CREATE OR REPLACE AGGREGATE og__sum(jsonb) (SFUNC = og__sum_step, STYPE = internal, FINALFUNC = og__sum_final);
CREATE OR REPLACE AGGREGATE og__sum(jsonb, jsonb, int4) (SFUNC = og__sum_step, STYPE = internal, FINALFUNC = og__sum_final);
GRANT EXECUTE ON FUNCTION og__arith(jsonb, jsonb, int4) TO PUBLIC;
GRANT EXECUTE ON FUNCTION og__float_json(float8) TO PUBLIC;
GRANT EXECUTE ON FUNCTION og__type_error(text) TO PUBLIC;
GRANT EXECUTE ON FUNCTION og__sum(jsonb) TO PUBLIC;
GRANT EXECUTE ON FUNCTION og__sum(jsonb, jsonb, int4) TO PUBLIC;

-- Float arithmetic over declared values (D45; cypher/value_fn.rs): `l op r`
-- of two float8s for `+ - * / ^`, null where float8's operators raise an
-- overflow error, as on the write path. Computes on its arguments only.
CREATE OR REPLACE FUNCTION og__float_op(l float8, r float8, op int4) RETURNS float8
LANGUAGE c IMMUTABLE STRICT PARALLEL SAFE AS '$libdir/ontological', 'og__float_op';
GRANT EXECUTE ON FUNCTION og__float_op(float8, float8, int4) TO PUBLIC;

GRANT EXECUTE ON FUNCTION og__reach(int8, int4[], "char", int4, int4, bool) TO PUBLIC;
GRANT EXECUTE ON FUNCTION og__vl_more(int8, int8[], int4[], "char", int4) TO PUBLIC;
GRANT EXECUTE ON FUNCTION og__trails(int8, int4[], "char", int4, int4, bool) TO PUBLIC;

CREATE OR REPLACE FUNCTION og_node_json(id int8)
RETURNS jsonb LANGUAGE plpgsql STABLE AS $$
DECLARE
    t    record;
    raw  jsonb;
    mapped jsonb;
BEGIN
    SELECT ty.type_id, ty.name, ty.storage_table INTO t
      FROM og_data.og_node n JOIN og_catalog.type ty ON ty.type_id = n.type_id
     WHERE n.id = og_node_json.id;
    IF NOT FOUND THEN RETURN NULL; END IF;

    EXECUTE format('SELECT to_jsonb(x) FROM %s x WHERE x.id = $1', t.storage_table)
      INTO raw USING og_node_json.id;
    IF raw IS NULL THEN RETURN NULL; END IF;

    -- Physical column -> declared property name.
    -- A float column's whole value keeps its fraction: to_jsonb writes 7, a
    -- Cypher float is 7.0 (E45).
    SELECT jsonb_object_agg(p.name, CASE WHEN p.data_type = 'float8'
                                          AND jsonb_typeof(raw -> p.column_name) = 'number'
                                         THEN to_jsonb((raw ->> p.column_name)::numeric + 0.0)
                                         ELSE raw -> p.column_name END) INTO mapped
      FROM og_catalog.property p
     WHERE p.type_id = t.type_id
       AND raw ? p.column_name
       AND jsonb_typeof(raw -> p.column_name) <> 'null';

    RETURN jsonb_build_object('_id', og_node_json.id, '_type', t.name)
           || COALESCE(mapped, '{}'::jsonb)
           || (CASE WHEN jsonb_typeof(raw -> '__ext') = 'object'
                     THEN raw -> '__ext' ELSE '{}'::jsonb END);
END $$;

CREATE OR REPLACE FUNCTION og_edge_json(id int8)
RETURNS jsonb LANGUAGE plpgsql STABLE AS $$
DECLARE
    t    record;
    raw  jsonb;
    mapped jsonb;
BEGIN
    SELECT ty.type_id, ty.name, ty.storage_table, e.src, e.dst INTO t
      FROM og_data.og_edge e JOIN og_catalog.type ty ON ty.type_id = e.type_id
     WHERE e.id = og_edge_json.id;
    IF NOT FOUND THEN RETURN NULL; END IF;

    EXECUTE format('SELECT to_jsonb(x) FROM %s x WHERE x.id = $1', t.storage_table)
      INTO raw USING og_edge_json.id;
    IF raw IS NULL THEN RETURN NULL; END IF;

    -- A float column's whole value keeps its fraction: to_jsonb writes 7, a
    -- Cypher float is 7.0 (E45).
    SELECT jsonb_object_agg(p.name, CASE WHEN p.data_type = 'float8'
                                          AND jsonb_typeof(raw -> p.column_name) = 'number'
                                         THEN to_jsonb((raw ->> p.column_name)::numeric + 0.0)
                                         ELSE raw -> p.column_name END) INTO mapped
      FROM og_catalog.property p
     WHERE p.type_id = t.type_id
       AND raw ? p.column_name
       AND jsonb_typeof(raw -> p.column_name) <> 'null';

    RETURN jsonb_build_object('_id', og_edge_json.id, '_type', t.name,
                              '_src', t.src, '_dst', t.dst)
           || COALESCE(mapped, '{}'::jsonb)
           || (CASE WHEN jsonb_typeof(raw -> '__ext') = 'object'
                     THEN raw -> '__ext' ELSE '{}'::jsonb END);
END $$;

DO $$
DECLARE o text;
BEGIN
  FOREACH o IN ARRAY ARRAY[
      'FUNCTION og__reach(int8, int4[], "char", int4, int4, bool)',
      'FUNCTION og__trails(int8, int4[], "char", int4, int4, bool)',
      'FUNCTION og__vl_more(int8, int8[], int4[], "char", int4)',
      'FUNCTION og_cypher(text, text, jsonb, timestamptz, timestamptz)',
      'FUNCTION og_cypher_json(text, text, jsonb, timestamptz, timestamptz)',
      'FUNCTION og_cypher_run(text, text, jsonb)',
      'FUNCTION og__node_json(int8, int4, int8)',
      'FUNCTION og__node_prop(int8, int4, text, int8)',
      'FUNCTION og__edge_json(int8, int8)',
      'FUNCTION og__edge_prop(int8, text, int8)',
      'FUNCTION og__arith(jsonb, jsonb, int4)',
      'FUNCTION og__float_json(float8)',
      'FUNCTION og__type_error(text)',
      'FUNCTION og__sum_step(internal, jsonb)',
      'FUNCTION og__sum_step(internal, jsonb, jsonb, int4)',
      'FUNCTION og__sum_final(internal)',
      'AGGREGATE og__sum(jsonb)',
      'AGGREGATE og__sum(jsonb, jsonb, int4)',
      'FUNCTION og__float_op(float8, float8, int4)'] LOOP
    BEGIN
      EXECUTE 'ALTER EXTENSION ontological ADD ' || o;
    EXCEPTION WHEN object_not_in_prerequisite_state THEN NULL;  -- a member already
    END;
  END LOOP;
END $$;
-- As in a fresh install, og_* functions are not PUBLIC; a role og_grant gave read (or more) to
-- gets the new entry points too, like og_cypher itself (og_cypher_run is the Bolt single call).
DO $$
DECLARE f text; r record;
BEGIN
  FOREACH f IN ARRAY ARRAY[
      'og_cypher(text, text, jsonb, timestamptz, timestamptz)',
      'og_cypher_json(text, text, jsonb, timestamptz, timestamptz)',
      'og_cypher_run(text, text, jsonb)'] LOOP
    EXECUTE 'REVOKE ALL ON FUNCTION ' || f || ' FROM PUBLIC';
    FOR r IN SELECT DISTINCT a.grantee::regrole::text AS g
               FROM pg_proc p, aclexplode(p.proacl) a
              WHERE p.oid = 'og_cypher(text, text, jsonb)'::regprocedure
                AND a.privilege_type = 'EXECUTE' AND a.grantee <> 0 AND a.grantee <> p.proowner LOOP
      EXECUTE 'GRANT EXECUTE ON FUNCTION ' || f || ' TO ' || r.g;
    END LOOP;
  END LOOP;
END $$;
-- 0003 created og__rls_ddl and og_refresh_rls (SECURITY DEFINER) with `SET search_path FROM
-- CURRENT` while its own search_path left pg_temp implicit, i.e. searched first. A fresh install
-- names pg_temp last; so does this.
DO $$
DECLARE s text := (SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
                    WHERE e.extname = 'ontological');
BEGIN
  IF to_regprocedure('og__rls_ddl()') IS NOT NULL THEN
    EXECUTE format('ALTER FUNCTION og__rls_ddl() SET search_path = %I, pg_temp', s);
  END IF;
  IF to_regprocedure('og_refresh_rls(boolean)') IS NOT NULL THEN
    EXECUTE format('ALTER FUNCTION og_refresh_rls(boolean) SET search_path = %I, pg_temp', s);
  END IF;
END $$;
COMMIT;
