-- `count(e)` over virtual nodes is counted at the source. The id of a virtual node is made here
-- from its key, so `count(e.id)` had every joined row sent over to be counted: 1.7 million of
-- them for seven groups. The key column says the same (a row without a key has no id), and a
-- relationship a MATCH crossed is there in every row.
--
-- The answers are those of the same rows stored; the source is this database again, through a
-- postgres_fdw loopback, as in 13. These tables are small enough for PostgreSQL to rather join and
-- count them itself, whatever is asked: a row sent costs more here, and joins made here are off
-- when a plan is looked at.
\set ON_ERROR_STOP 1
CREATE SCHEMA src;
CREATE TABLE src.office (id bigint PRIMARY KEY, nm text, upper_id bigint);
CREATE TABLE src.equip (id int PRIMARY KEY, office_id bigint, kind text);
CREATE TABLE src.part (code text PRIMARY KEY, equip_id int);
INSERT INTO src.office SELECT i, 'o' || i % 7, i / 2 FROM generate_series(1, 40) i;
INSERT INTO src.equip SELECT i, i % 60, 'k' || i % 3 FROM generate_series(1, 3000) i;
INSERT INTO src.part SELECT CASE WHEN i % 2 = 0 THEN 'a' ELSE 'A' END || i / 2, i % 3100 FROM generate_series(1, 4000) i;
-- a view whose key is not one: missing in some rows, and the same in others
CREATE TABLE src.loose (id bigint, code text, office_id bigint);
INSERT INTO src.loose VALUES (1, 'x', 1), (1, 'x', 2), (2, 'X', 2), (NULL, NULL, 3), (NULL, NULL, 1);
ANALYZE src.office; ANALYZE src.equip; ANALYZE src.part;

CREATE EXTENSION IF NOT EXISTS postgres_fdw;
CREATE SCHEMA loop;
DO $$ BEGIN
    EXECUTE format('CREATE SERVER loop_srv FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host ''localhost'', port %L, dbname %L, fdw_tuple_cost ''1'')',
                   current_setting('port'), current_database());
    EXECUTE format('CREATE USER MAPPING FOR CURRENT_USER SERVER loop_srv OPTIONS (user %L, password '''')', current_user);
END $$;
IMPORT FOREIGN SCHEMA src FROM SERVER loop_srv INTO loop;
ANALYZE loop.office; ANALYZE loop.equip; ANALYZE loop.part;

SELECT og_create_graph('st') \gset
SELECT og_create_graph('vi') \gset
SELECT og_map_relation('vi', 'Office', 'loop.office', 'id')->>'type' AS a, og_map_relation('vi', 'Equip', 'loop.equip', 'id')->>'type' AS b,
       og_map_relation('vi', 'Part', 'loop.part', 'code')->>'type' AS c, og_map_relation('vi', 'Loose', 'loop.loose', 'id')->>'type' AS d,
       og_map_relation('vi', 'LooseCode', 'loop.loose', 'code')->>'type' AS e, og_map_relation('vi', 'Here', 'src.loose', 'code')->>'type' AS f \gset
SELECT og_create_virtual_rel('vi', 'AT', 'Equip', 'office_id', 'Office', 'id') \gset
SELECT og_create_virtual_rel('vi', 'OF', 'Part', 'equip_id', 'Equip', 'id') \gset
SELECT og_create_virtual_rel('vi', 'UPPER', 'Office', 'upper_id', 'Office', 'id') \gset
DO $$
DECLARE r jsonb; t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['Office', 'Equip', 'Part'] LOOP
        PERFORM og_cypher('st', format('UNWIND $rows AS r CREATE (n:%s) SET n += r', t), jsonb_build_object('rows', x.j))
           FROM (SELECT CASE t WHEN 'Office' THEN (SELECT jsonb_agg(to_jsonb(o)) FROM src.office o)
                               WHEN 'Equip' THEN (SELECT jsonb_agg(to_jsonb(o)) FROM src.equip o)
                               ELSE (SELECT jsonb_agg(to_jsonb(o)) FROM src.part o) END AS j) x;
    END LOOP;
END $$;
SELECT count(*) AS a FROM og_cypher('st', 'MATCH (a:Equip), (b:Office) WHERE a.office_id = b.id CREATE (a)-[:AT]->(b)') \gset
SELECT count(*) AS a FROM og_cypher('st', 'MATCH (a:Part), (b:Equip) WHERE a.equip_id = b.id CREATE (a)-[:OF]->(b)') \gset
SELECT count(*) AS a FROM og_cypher('st', 'MATCH (a:Office), (b:Office) WHERE a.upper_id = b.id CREATE (a)-[:UPPER]->(b)') \gset

CREATE FUNCTION pg_temp.answer(g text, q text) RETURNS jsonb LANGUAGE sql AS
$$ SELECT coalesce(jsonb_agg(r ORDER BY r), '[]') FROM og_cypher(g, q) r $$;
-- the same answer as over stored nodes, and it is not empty; `at_source`: one statement, already
-- counted, is all that the source is asked for
CREATE FUNCTION pg_temp.counted(q text, at_source boolean DEFAULT true) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s jsonb; v jsonb; p text;
BEGIN
    s := pg_temp.answer('st', q); v := pg_temp.answer('vi', q);
    IF s <> v OR s = '[]' THEN RAISE EXCEPTION '%: stored %, virtual %', q, left(s::text, 300), left(v::text, 300); END IF;
    IF NOT at_source THEN RETURN; END IF;
    SET LOCAL enable_hashjoin = off; SET LOCAL enable_mergejoin = off; SET LOCAL enable_nestloop = off;
    SELECT string_agg(place || ' ' || operation || ': ' || detail, E'\n') INTO p FROM og_fabric_explain('vi', q);
    RESET enable_hashjoin; RESET enable_mergejoin; RESET enable_nestloop;
    IF p !~ '^[^\n]*aggregate: [^\n]*$' THEN RAISE EXCEPTION '% is not counted at the source: %', q, p; END IF;
END $$;

-- 1. grouped, whole, DISTINCT, of either end, over one type, one hop and two
SELECT pg_temp.counted('MATCH (e:Equip)-[:AT]->(o:Office) RETURN o.nm AS k, count(e) AS n');
SELECT pg_temp.counted('MATCH (e:Equip)-[:AT]->(o:Office) RETURN o.nm AS k, count(DISTINCT e) AS n, count(DISTINCT o) AS m');
SELECT pg_temp.counted('MATCH (e:Equip)-[:AT]->(o:Office) RETURN count(e) AS n');
SELECT pg_temp.counted('MATCH (e:Equip) RETURN e.kind AS k, count(e) AS n');
SELECT pg_temp.counted('MATCH (e:Equip) WHERE e.id > 7 RETURN count(DISTINCT e) AS n');
SELECT pg_temp.counted('MATCH (p:Part)-[:OF]->(e:Equip)-[:AT]->(o:Office) RETURN o.nm AS k, count(p) AS n, count(DISTINCT p) AS d, count(DISTINCT e) AS m');
SELECT pg_temp.counted('MATCH (p:Part) RETURN count(p) AS n, count(DISTINCT p) AS d');
-- 2. used in an expression, an ORDER BY and a condition on the groups
SELECT pg_temp.counted('MATCH (e:Equip)-[:AT]->(o:Office) RETURN o.nm AS k, count(e) * 2 + 1 AS n');
SELECT pg_temp.counted('MATCH (e:Equip)-[:AT]->(o:Office) WITH o.nm AS k, count(e) AS n WHERE n > 250 RETURN k, n', false); -- a WITH groups by to_jsonb(o.nm), whatever is counted
SELECT pg_temp.counted('MATCH (e:Equip)-[:AT]->(o:Office) RETURN o.id AS k, count(e) AS n ORDER BY count(e) DESC, k LIMIT 3');
-- 3. what an OPTIONAL MATCH left without a match is not counted
SELECT pg_temp.counted('MATCH (e:Equip) OPTIONAL MATCH (e)-[:AT]->(o:Office) RETURN e.kind AS k, count(o) AS n, count(e) AS m, count(*) AS w');
SELECT pg_temp.counted('MATCH (o:Office) OPTIONAL MATCH (o)<-[:AT]-(e:Equip {kind: ''k1''}) RETURN o.nm AS k, count(e) AS n, count(DISTINCT e) AS d');
SELECT pg_temp.counted('MATCH (e:Equip) OPTIONAL MATCH (e)-[:AT]->(o:Office)-[:UPPER]->(u:Office) RETURN count(o) AS n, count(u) AS m, count(e) AS w', false);
-- 4. relationships
SELECT pg_temp.counted('MATCH (e:Equip)-[r:AT]->(o:Office) RETURN o.nm AS k, count(r) AS n');
SELECT pg_temp.counted('MATCH (p:Part)-[q:OF]->(e:Equip)-[r:AT]->(o:Office) RETURN count(q) AS n, count(r) AS m');
SELECT pg_temp.counted('MATCH (e:Equip) OPTIONAL MATCH (e)-[r:AT]->(o:Office) RETURN e.kind AS k, count(r) AS n, count(*) AS w');
SELECT pg_temp.counted('MATCH (e:Equip), (o:Office) WHERE e.id < 90 AND o.id < 9 OPTIONAL MATCH (e)-[r:AT]->(o) RETURN o.id AS k, count(r) AS n, count(*) AS w', false);
SELECT pg_temp.counted('MATCH (e:Equip) OPTIONAL MATCH (e)-[r:AT]->(o:Office)-[q:UPPER]->(u:Office) RETURN count(r) AS n, count(q) AS m, count(*) AS w', false);
SELECT pg_temp.counted('MATCH (e:Equip)-[r:AT]->(o:Office) RETURN count(DISTINCT r) AS n', false);
SELECT pg_temp.counted('MATCH (a:Office)-[r:UPPER]-(b:Office) RETURN a.id AS k, count(r) AS n, count(b) AS m, count(DISTINCT b) AS d', false);
SELECT pg_temp.counted('MATCH (a:Office)-[r]-(b) RETURN count(r) AS n, count(b) AS m, count(DISTINCT b) AS d', false);
SELECT pg_temp.counted('MATCH (e:Equip)-[r:AT]->(o:Office) WITH o, r, e WHERE o.id < 4 RETURN o.id AS k, count(r) AS n, count(e) AS m', false);
SELECT pg_temp.counted('MATCH (n:Office|Equip) RETURN count(n) AS n, count(DISTINCT n) AS d', false);

-- 5. a key that is missing, repeated, or text that a source may compare in its own way: counted as ids are
DO $$
DECLARE t text; q text; want jsonb; got jsonb; c text;
BEGIN
    FOREACH t IN ARRAY ARRAY['Loose', 'LooseCode', 'Here'] LOOP
        FOREACH q IN ARRAY ARRAY['count(%s)', 'count(DISTINCT %s)'] LOOP
            got := pg_temp.answer('vi', format('MATCH (n:%s) RETURN %s AS n', t, format(q, 'n')));
            -- `id(n)` is what was counted before
            want := pg_temp.answer('vi', format('MATCH (n:%s) RETURN %s AS n', t, format(q, 'id(n)')));
            IF got <> want OR got = '[{"n": 0}]' THEN RAISE EXCEPTION '% of %: %, not %', q, t, got, want; END IF;
        END LOOP;
    END LOOP;
    c := og_cypher_sql('vi', 'MATCH (n:Here) RETURN count(DISTINCT n) AS n');
    IF c !~ 'DISTINCT n\d+\.id\)' THEN RAISE EXCEPTION 'distinct text keys of a source that may fold case: %', c; END IF;
    c := og_cypher_sql('st', 'MATCH (n:Office) RETURN count(n) AS n');
    IF c !~ 'count\(n\d+\.id\)' THEN RAISE EXCEPTION 'a stored node is counted by its id: %', c; END IF;
END $$;
-- 6. a property declared before with a type its key may not have is not read to count
SELECT og_create_type('vi', 'Told', 'entity') \gset
SELECT og_add_property('vi', 'Told', 'code', 'long') \gset
SELECT og_map_relation('vi', 'Told', 'loop.part', 'code')->>'type' AS a \gset
DO $$ BEGIN
    IF pg_temp.answer('vi', 'MATCH (n:Told) RETURN count(n) AS n, count(DISTINCT n) AS d') <> '[{"n": 4000, "d": 4000}]' THEN RAISE EXCEPTION 'Told'; END IF;
END $$;
SELECT 'OG_TEST_END';
