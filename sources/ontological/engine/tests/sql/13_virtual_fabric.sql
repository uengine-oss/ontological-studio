-- Virtual fabric: external rows as graph types, read in place.
--
-- The "external" database is this one, reached back through postgres_fdw — a
-- loopback keeps the suite self-contained while still exercising the real
-- path: foreign server, user mapping, IMPORT FOREIGN SCHEMA, remote SQL.
-- Asserts rather than prints; the expected errors are at the end.
\set ON_ERROR_STOP on

CREATE SCHEMA src;
CREATE TABLE src.supplier (code text PRIMARY KEY, name text, country text);
CREATE TABLE src.purchase (po_no text PRIMARY KEY, supplier_code text, amount numeric);
INSERT INTO src.supplier VALUES ('S1','Acme','KR'), ('S2','Bolt','CN'), ('S3','Core', NULL);
INSERT INTO src.purchase VALUES ('P1','S1',100), ('P2','S1',300), ('P3','S2',50), ('P4','S9',10);

SELECT og_create_graph('fab');
-- The foreign tables are made by hand here: virtual nodes need tables, not the
-- og_fabric extension that keeps datasources (64 and 65 are about the two together).
CREATE EXTENSION IF NOT EXISTS postgres_fdw;
CREATE SCHEMA loop;
DO $$ BEGIN
    EXECUTE format('CREATE SERVER loop_srv FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host ''localhost'', port %L, dbname %L)',
                   current_setting('port'), current_database());
    EXECUTE format('CREATE USER MAPPING FOR CURRENT_USER SERVER loop_srv OPTIONS (user %L, password '''')', current_user);
END $$;
IMPORT FOREIGN SCHEMA src FROM SERVER loop_srv INTO loop;
SELECT og_map_relation('fab', 'Supplier', 'loop.supplier', 'code');
SELECT og_map_relation('fab', 'Purchase', 'loop.purchase', 'po_no');
SELECT og_create_virtual_rel('fab', 'FROM_SUPPLIER', 'Purchase', 'supplier_code', 'Supplier', 'code');

-- A native type that points at virtual rows by key.
SELECT og_create_type('fab', 'Risk', 'entity');
SELECT og_add_property('fab', 'Risk', 'title', 'string');
SELECT og_add_property('fab', 'Risk', 'supplier_code', 'string');
SELECT og_create_virtual_rel('fab', 'AFFECTS', 'Risk', 'supplier_code', 'Supplier', 'code');
SELECT og_cypher('fab', 'CREATE (:Risk {title:"flood", supplier_code:"S1"})');

DO $$
DECLARE n int; got jsonb; sql text;
BEGIN
    -- Label scan and a pushed filter.
    SELECT count(*) INTO n FROM og_cypher('fab', 'MATCH (s:Supplier) WHERE s.country = ''KR'' RETURN s.name');
    IF n <> 1 THEN RAISE EXCEPTION 'filter on a virtual type: expected 1, got %', n; END IF;

    -- A virtual hop, outgoing and incoming, and an unmatched key that must not join.
    SELECT count(*) INTO n FROM og_cypher('fab', 'MATCH (p:Purchase)-[:FROM_SUPPLIER]->(s:Supplier) RETURN p.po_no');
    IF n <> 3 THEN RAISE EXCEPTION 'virtual hop: expected 3 (P4 has no supplier), got %', n; END IF;
    SELECT og_cypher('fab', 'MATCH (s:Supplier {code:''S1''})<-[:FROM_SUPPLIER]-(p) RETURN sum(p.amount) AS t') INTO got;
    IF (got->>'t')::numeric <> 400 THEN RAISE EXCEPTION 'incoming hop with an inferred label: expected 400, got %', got; END IF;

    -- Native → virtual.
    SELECT og_cypher('fab', 'MATCH (r:Risk)-[:AFFECTS]->(s:Supplier)<-[:FROM_SUPPLIER]-(p:Purchase) RETURN count(p) AS c') INTO got;
    IF (got->>'c')::int <> 2 THEN RAISE EXCEPTION 'native → virtual → virtual: expected 2, got %', got; END IF;

    -- OPTIONAL MATCH keeps the supplier with no purchases.
    SELECT count(*) INTO n FROM og_cypher('fab',
        'MATCH (s:Supplier) OPTIONAL MATCH (s)<-[:FROM_SUPPLIER]-(p:Purchase) RETURN s.code, p.po_no');
    IF n <> 4 THEN RAISE EXCEPTION 'OPTIONAL over a virtual hop: expected 4 rows, got %', n; END IF;

    -- A relationship variable is returned with both ends.
    SELECT og_cypher('fab', 'MATCH (p:Purchase {po_no:''P3''})-[r:FROM_SUPPLIER]->(s:Supplier) RETURN r') INTO got;
    IF got->'r'->>'_type' <> 'FROM_SUPPLIER' OR got->'r'->'_src' IS NULL THEN
        RAISE EXCEPTION 'virtual relationship value: %', got;
    END IF;

    -- The unmatched end of an OPTIONAL MATCH is null, so count() skips it:
    -- suppliers with no purchase are found by counting to zero.
    SELECT count(*) INTO n FROM og_cypher('fab',
        'MATCH (s:Supplier) OPTIONAL MATCH (s)<-[:FROM_SUPPLIER]-(p:Purchase) WITH s, count(p) AS c WHERE c = 0 RETURN s.code');
    IF n <> 1 THEN RAISE EXCEPTION 'anti-join through OPTIONAL MATCH: expected 1 (S3), got %', n; END IF;
    SELECT og_cypher('fab', 'MATCH (s:Supplier {code:''S3''}) OPTIONAL MATCH (s)<-[:FROM_SUPPLIER]-(p:Purchase) RETURN p') INTO got;
    IF got->'p' <> 'null'::jsonb THEN RAISE EXCEPTION 'unmatched optional node should be null, got %', got; END IF;

    -- A stored edge can hang off a virtual node.
    PERFORM og_cypher('fab', 'MATCH (s:Supplier {code:''S2''}), (r:Risk) CREATE (r)-[:WATCHES]->(s)');
    SELECT count(*) INTO n FROM og_cypher('fab', 'MATCH (r:Risk)-[:WATCHES]->(s:Supplier) RETURN s.name');
    IF n <> 1 THEN RAISE EXCEPTION 'stored edge onto a virtual node: expected 1, got %', n; END IF;

    -- What reached the source is reported, per step. No datasource holds these
    -- tables, so the step names their server.
    SELECT count(*) INTO n FROM og_fabric_explain('fab',
        'MATCH (p:Purchase)-[:FROM_SUPPLIER]->(s:Supplier) WHERE s.country = ''KR'' RETURN p.po_no', true)
     WHERE place = 'remote:loop_srv' AND detail LIKE '%JOIN%';
    IF n <> 1 THEN RAISE EXCEPTION 'same-server hop should be one pushed-down join, got % such steps', n; END IF;

    -- Equality against a constant is plain `=`: null = 'x' is null, so a
    -- supplier with no country is neither equal nor unequal to 'KR'.
    SELECT count(*) INTO n FROM og_cypher('fab', 'MATCH (s:Supplier) WHERE s.country <> ''KR'' RETURN s.code');
    IF n <> 1 THEN RAISE EXCEPTION '<> against a constant: expected 1 (S2; S3 is null), got %', n; END IF;

    -- The filter, IN list included, reaches the source rather than running here.
    SELECT og_cypher_sql('fab', 'MATCH (s:Supplier) WHERE s.country IN [''KR'',''CN''] RETURN s.code') INTO sql;
    EXECUTE 'EXPLAIN (VERBOSE, COSTS OFF) ' || sql;
    IF sql NOT LIKE '%IN (%' THEN RAISE EXCEPTION 'IN over literals should compile to SQL IN: %', sql; END IF;

    -- The generated views say which node type they are.
    IF (SELECT string_agg(obj_description(to_regclass(t.storage_table), 'pg_class'), ', ' ORDER BY t.name)
          FROM og_catalog.mapping m JOIN og_catalog.type t USING (type_id)) IS DISTINCT FROM 'node type fab.Purchase, node type fab.Supplier' THEN
        RAISE EXCEPTION 'comments on the views of virtual nodes';
    END IF;
END
$$;

-- Several refusals follow, and each has to be reached.
\set ON_ERROR_STOP off

-- EXPECT_ERROR: virtual types are read-only, whatever the source account may do.
SELECT og_cypher('fab', 'CREATE (:Supplier {code:"S9", name:"x"})');
-- EXPECT_ERROR: SET on a virtual node is refused before it reaches the source.
SELECT og_cypher('fab', 'MATCH (s:Supplier {code:"S3"}) SET s.name = "y"');
-- EXPECT_ERROR: so is DELETE — the loopback account here could delete the row.
SELECT og_cypher('fab', 'MATCH (s:Supplier {code:"S3"}) DELETE s');
SELECT 1 / (SELECT count(*) FILTER (WHERE code = 'S3' AND name = 'Core') FROM src.supplier) AS source_untouched;

-- EXPECT_ERROR: a virtual relationship is a join, so it has no variable-length form yet.
SELECT og_cypher('fab', 'MATCH (p:Purchase)-[:FROM_SUPPLIER*1..2]->(s:Supplier) RETURN s');

-- EXPECT_ERROR: a remote table is brought in by og_fabric, which is not here; the error names it.
SELECT og_map_virtual('fab', 'Other', 'loop', 'src.supplier', 'code');

-- The view of a renamed node type says the new name, whichever way it was renamed.
SELECT og_cypher('fab', 'MATCH (n:Supplier) SET n:Vendor REMOVE n:Supplier RETURN count(n) AS c');
SELECT 1 / (obj_description(to_regclass(storage_table), 'pg_class') = 'node type fab.Vendor')::int AS renamed_by_cypher FROM og_catalog.type WHERE name = 'Vendor';
SELECT og_schema_apply('fab', '{"kind":"rename_type","type":"Vendor","new_name":"Supplier"}');
SELECT 1 / (obj_description(to_regclass(storage_table), 'pg_class') = 'node type fab.Supplier')::int AS renamed_by_schema_change FROM og_catalog.type WHERE name = 'Supplier';
SELECT 1 / (count(*) = 2)::int AS both_renames_were_checked FROM og_catalog.type WHERE name IN ('Supplier', 'Purchase');

-- The suite counts a file as run only if this prints: a file that dies on its
-- first statement produces one error and stops, which by count alone looks the
-- same as a file that reached its one expected error (tests/run.sh).
\echo 'OG_TEST_END'
