-- A WITH that groups rows of virtual nodes is grouped at the source, as a RETURN is: by the
-- columns themselves, made into JSON above. `WITH o.nm AS k, count(e) AS n` grouped by
-- to_jsonb(o.nm), and `WITH o, count(e) AS n` by the JSON of the whole node, which no source can
-- be asked for, so every joined row was sent over.
--
-- Not where a source takes two texts for one ('a' and 'A'): MySQL's and SQL Server's usual
-- collations do. Such a source is made here of numbers read as text: '1.0' and '1.00' are one
-- to it, and two here.
--
-- The answers are those of the same rows stored; the source is as in 70.
\set ON_ERROR_STOP 1
CREATE SCHEMA src;
CREATE TABLE src.office (id bigint PRIMARY KEY, nm text, grade int, opened date, area float8, seen timestamptz, fee numeric, open boolean, upper_id bigint);
CREATE TABLE src.equip (id int PRIMARY KEY, office_id bigint, kind text);
CREATE TABLE src.part (code text PRIMARY KEY, equip_id int, tags jsonb);
INSERT INTO src.office SELECT i, CASE i % 6 WHEN 0 THEN NULL WHEN 1 THEN 'Seoul' WHEN 2 THEN 'seoul' WHEN 3 THEN 'Busan' WHEN 4 THEN 'a "b"\' ELSE '' END, nullif(i % 4, 0),
       date '2026-01-01' + i % 3, i * 1.5, timestamptz '2026-01-01 00:00:00.5+09' + i * interval '1 h', i % 5 + 0.50, i % 2 = 0, i / 2 FROM generate_series(1, 40) i;
INSERT INTO src.equip SELECT i, i % 60, 'k' || i % 3 FROM generate_series(1, 3000) i;
INSERT INTO src.part SELECT CASE WHEN i % 2 = 0 THEN 'a' ELSE 'A' END || i / 2, i % 3100, jsonb_build_object('t', i % 2) FROM generate_series(1, 4000) i;
-- rows without a key, or with the same one
CREATE TABLE src.loose (id bigint, nm text);
INSERT INTO src.loose VALUES (1, 'x'), (1, 'x'), (1, 'y'), (2, 'X'), (NULL, 'p'), (NULL, 'q');
-- a source that takes two texts for one
CREATE TABLE src.fold (id bigint PRIMARY KEY, nm numeric, code numeric);
INSERT INTO src.fold VALUES (1, 1.0, 7), (2, 1.00, 7.0), (3, 2, 8), (4, 1, 7);
CREATE TABLE src.fold_no (id bigint PRIMARY KEY, grade int);
INSERT INTO src.fold_no VALUES (1, 1), (2, 1), (3, 2), (4, NULL);
ANALYZE src.office; ANALYZE src.equip; ANALYZE src.part;

CREATE EXTENSION IF NOT EXISTS postgres_fdw;
CREATE FUNCTION src.other_handler() RETURNS fdw_handler LANGUAGE c STRICT AS '$libdir/postgres_fdw', 'postgres_fdw_handler';
CREATE FOREIGN DATA WRAPPER other_fdw HANDLER src.other_handler VALIDATOR postgres_fdw_validator;
CREATE SCHEMA loop; CREATE SCHEMA other;
DO $$ DECLARE w text; BEGIN
    FOREACH w IN ARRAY ARRAY['postgres_fdw', 'other_fdw'] LOOP
        EXECUTE format('CREATE SERVER %I FOREIGN DATA WRAPPER %I OPTIONS (host ''localhost'', port %L, dbname %L, fdw_tuple_cost ''1'')',
                       w || '_srv', w, current_setting('port'), current_database());
        EXECUTE format('CREATE USER MAPPING FOR CURRENT_USER SERVER %I OPTIONS (user %L, password '''')', w || '_srv', current_user);
    END LOOP;
END $$;
IMPORT FOREIGN SCHEMA src EXCEPT (fold) FROM SERVER postgres_fdw_srv INTO loop;
IMPORT FOREIGN SCHEMA src LIMIT TO (fold_no) FROM SERVER other_fdw_srv INTO other;
CREATE FOREIGN TABLE other.fold (id bigint NOT NULL, nm text, code text) SERVER other_fdw_srv OPTIONS (schema_name 'src', table_name 'fold');
CREATE VIEW other.fold_view AS SELECT id, nm FROM other.fold;
CREATE VIEW loop.office_view AS SELECT id, nm, grade FROM loop.office;
ANALYZE loop.office; ANALYZE loop.equip; ANALYZE loop.part;

SELECT og_create_graph('st') \gset
SELECT og_create_graph('vi') \gset
SELECT count(og_map_relation('vi', t, r, k)) AS a FROM (VALUES ('Office', 'loop.office', 'id'), ('Equip', 'loop.equip', 'id'), ('Part', 'loop.part', 'code'),
    ('Loose', 'loop.loose', 'id'), ('Fold', 'other.fold', 'id'), ('FoldCode', 'other.fold', 'code'), ('FoldNo', 'other.fold_no', 'id'), ('FoldView', 'other.fold_view', 'id'),
    ('OfficeView', 'loop.office_view', 'id')) x(t, r, k) \gset
SELECT count(og_create_virtual_rel('vi', n, a, x, b, y)) AS a FROM (VALUES ('AT', 'Equip', 'office_id', 'Office', 'id'), ('OF', 'Part', 'equip_id', 'Equip', 'id'),
    ('UPPER', 'Office', 'upper_id', 'Office', 'id'), ('SEEN_AT', 'Equip', 'office_id', 'OfficeView', 'id')) v(n, a, x, b, y) \gset
DO $$
DECLARE t text; rows jsonb;
BEGIN
    FOREACH t IN ARRAY ARRAY['Office', 'Equip', 'Part'] LOOP
        EXECUTE format('SELECT jsonb_agg(to_jsonb(x)) FROM src.%I x', lower(t)) INTO rows;
        PERFORM og_cypher('st', format('UNWIND $rows AS r CREATE (n:%s) SET n += r', t), jsonb_build_object('rows', rows));
    END LOOP;
END $$;
SELECT count(*) AS a FROM og_cypher('st', 'MATCH (a:Equip), (b:Office) WHERE a.office_id = b.id CREATE (a)-[:AT]->(b)') \gset
SELECT count(*) AS a FROM og_cypher('st', 'MATCH (a:Part), (b:Equip) WHERE a.equip_id = b.id CREATE (a)-[:OF]->(b)') \gset
SELECT count(*) AS a FROM og_cypher('st', 'MATCH (a:Office), (b:Office) WHERE a.upper_id = b.id CREATE (a)-[:UPPER]->(b)') \gset

CREATE FUNCTION pg_temp.answer(g text, q text) RETURNS jsonb LANGUAGE sql AS
$$ SELECT coalesce(jsonb_agg(r ORDER BY r), '[]') FROM og_cypher(g, q) r $$;
-- One statement, grouped already, is all that the source is asked for, and no condition on the
-- groups is left to its scan: postgres_fdw applies one there itself, other connectors then do not
-- ask for the groups at all.
CREATE FUNCTION pg_temp.at_source(q text) RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE p text;
BEGIN
    SET LOCAL enable_hashjoin = off; SET LOCAL enable_mergejoin = off; SET LOCAL enable_nestloop = off;
    SELECT string_agg(place || ' ' || operation || ': ' || detail, E'\n') INTO p FROM og_fabric_explain('vi', q);
    RESET enable_hashjoin; RESET enable_mergejoin; RESET enable_nestloop;
    RETURN p ~ '^[^\n]*aggregate: [^\n]*$';
END $$;
CREATE FUNCTION pg_temp.grouped(q text, at_source boolean DEFAULT true, as_stored text DEFAULT NULL) RETURNS void LANGUAGE plpgsql AS $$
DECLARE s jsonb; v jsonb;
BEGIN
    s := pg_temp.answer('st', coalesce(as_stored, q)); v := pg_temp.answer('vi', q);
    IF s <> v OR s = '[]' THEN RAISE EXCEPTION '%: stored %, virtual %', q, left(s::text, 400), left(v::text, 400); END IF;
    IF at_source AND NOT pg_temp.at_source(q) THEN RAISE EXCEPTION '% is not grouped at the source', q; END IF;
END $$;

-- 1. by properties: every type, null, '' and quotes
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o.nm AS k, count(e) AS n RETURN k, n');
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o.nm AS k, count(e) AS n WHERE n > 250 RETURN k, n');
SELECT pg_temp.grouped(format('MATCH (e:Equip)-[:AT]->(o:Office) WITH o.%s AS k, count(*) AS n RETURN k, n', p)) FROM unnest('{grade,opened,seen,open}'::text[]) p;
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o.nm AS k, o.grade AS g, count(DISTINCT o) AS n, max(e.id) AS m RETURN g, k, n + 1 AS n, m');
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o.nm AS k, count(e) AS n ORDER BY n DESC, k LIMIT 3 RETURN k, n');
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o.nm AS k, count(e) AS n ORDER BY o.nm DESC LIMIT 3 RETURN k, n');
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o.nm AS k, count(e) AS n RETURN sum(n) AS s, collect(k) = [] AS none');
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o.nm AS k, count(e) AS n MATCH (x:Office {nm: k}) RETURN x.id AS id, n', false);
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o.grade AS g, count(e) AS n WHERE g IN [1, 2] AND n > 1 RETURN g + 1 AS g, n');
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o.nm AS k, {k: o.nm, n: count(*)} AS m, size(o.nm) + count(e) AS s RETURN k, m, s', true,
    'MATCH (e:Equip)-[:AT]->(o:Office) RETURN o.nm AS k, {k: o.nm, n: count(*)} AS m, size(o.nm) + count(e) AS s');
SELECT pg_temp.grouped('MATCH (p:Part) WITH p.tags AS k, count(*) AS n RETURN k, n', false);
-- 2. by nodes: the node is the one a MATCH gives, and goes on as one
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o, count(e) AS n RETURN o.id AS id, o.nm AS k, n');
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o, count(e) AS n ORDER BY n DESC, o.id LIMIT 4 RETURN o.id AS id, o.opened AS d, o.area AS a, o.fee AS f, o.seen AS s, n');
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office)-[:UPPER]->(u:Office) WITH o, u, count(e) AS n, collect(DISTINCT e.kind) AS ks RETURN o.id AS a, u.nm AS b, n, size(ks) AS k', false);
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office)-[:UPPER]->(u:Office) WITH o, u, count(e) AS n RETURN o.id AS a, u.nm AS b, n');
SELECT pg_temp.grouped('MATCH (p:Part)-[:OF]->(e:Equip) WITH e AS x, count(p) AS n WHERE n > 1 RETURN x.id AS id, n');
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o, count(e) AS n MATCH (o)-[:UPPER]->(u) RETURN o.id AS id, u.id AS u, n', false);
SELECT pg_temp.grouped('MATCH (e:Equip) OPTIONAL MATCH (e)-[:AT]->(o:Office) WITH o, count(e) AS n RETURN o.id AS id, o IS NULL AS none, n');
SELECT pg_temp.grouped('MATCH (o:Office) OPTIONAL MATCH (o)<-[r:AT]-(e:Equip {kind: ''k1''}) WITH o, count(e) AS n, count(r) AS m WHERE n = 0 RETURN o.id AS id, m');
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o, o.nm AS k, count(e) AS n RETURN o.id AS id, k, n');
-- the node itself read beside the count, or by the order
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o, {g: o.grade, n: count(*)} AS m RETURN o.id AS id, m', true,
    'MATCH (e:Equip)-[:AT]->(o:Office) WITH o, count(*) AS n RETURN o.id AS id, {g: o.grade, n: n} AS m');
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o, {o: o, n: count(*)} AS m RETURN o.id AS id, m.o.nm AS k, m.n AS n', false);
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o, labels(o)[0] AS l, count(*) AS n RETURN o.id AS id, l, n', false);
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o, count(*) AS n, count(DISTINCT o) AS d ORDER BY id(o) RETURN o.id AS id, n, d', false);
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o AS p, count(*) AS n ORDER BY p RETURN p.id AS id, n', false);
SELECT pg_temp.grouped('MATCH (e:Equip)-[:AT]->(o:Office) WITH o, count(*) AS n, size([(o)-[:UPPER]->(u) | u]) AS u RETURN o.id AS id, n, u', false);
SELECT pg_temp.grouped('MATCH (a:Office)-[r]-(b) WITH a, count(b) AS n RETURN a.id AS id, n', false);
DO $$
DECLARE a jsonb; b jsonb; q text; p text;
BEGIN
    -- the whole value, its _id too, is the one read without a group
    FOREACH q IN ARRAY ARRAY['Office', 'Part', 'Equip', 'Loose', 'Fold', 'FoldCode', 'FoldNo', 'OfficeView'] LOOP
        a := pg_temp.answer('vi', format('MATCH (n:%s) WHERE id(n) IS NOT NULL WITH n, 1 AS one RETURN DISTINCT n AS n', q));
        b := pg_temp.answer('vi', format('MATCH (n:%s) WHERE id(n) IS NOT NULL WITH n, count(*) AS c RETURN n AS n', q));
        IF a <> b OR a = '[]' THEN RAISE EXCEPTION '%: %, grouped %', q, left(a::text, 300), left(b::text, 300); END IF;
        b := pg_temp.answer('vi', format('MATCH (n:%s) WHERE id(n) IS NOT NULL RETURN n AS n, count(*) > 0 AS c', q));
        IF (SELECT jsonb_agg(x - 'c' ORDER BY x - 'c') FROM jsonb_array_elements(b) x) <> a THEN RAISE EXCEPTION 'RETURN %', q; END IF;
    END LOOP;
    -- 3. rows without a key are no node, all of them the same one
    a := pg_temp.answer('vi', 'MATCH (n:Loose) WITH n, count(*) AS c RETURN n.id AS id, n.nm AS nm, c');
    IF a <> '[{"c": 1, "id": 1, "nm": "y"}, {"c": 1, "id": 2, "nm": "X"}, {"c": 2, "id": null, "nm": null}, {"c": 2, "id": 1, "nm": "x"}]' THEN RAISE EXCEPTION 'Loose: %', a; END IF;
    -- 4. a source that takes two texts for one is not asked to tell them apart
    FOREACH q IN ARRAY ARRAY['Fold', 'FoldView'] LOOP
        a := pg_temp.answer('vi', format('MATCH (n:%s) WITH n.nm AS k, count(*) AS c RETURN k, c', q));
        IF a <> '[{"c": 1, "k": "1"}, {"c": 1, "k": "1.0"}, {"c": 1, "k": "1.00"}, {"c": 1, "k": "2"}]' THEN RAISE EXCEPTION '%: %', q, a; END IF;
    END LOOP;
    a := pg_temp.answer('vi', 'MATCH (n:FoldCode) WITH n, count(*) AS c RETURN count(*) AS n');
    IF a <> '[{"n": 4}]' THEN RAISE EXCEPTION 'FoldCode: %', a; END IF;
    a := pg_temp.answer('vi', 'MATCH (n:FoldCode) RETURN count(DISTINCT n) AS n');
    IF a <> '[{"n": 3}]' THEN RAISE EXCEPTION 'FoldCode, DISTINCT: %', a; END IF;
    -- its numbers it may
    IF NOT pg_temp.at_source('MATCH (n:FoldNo) WITH n.grade AS k, count(*) AS c RETURN k, c') THEN RAISE EXCEPTION 'FoldNo'; END IF;
    -- a RETURN of the node itself
    IF NOT pg_temp.at_source('MATCH (e:Equip)-[:AT]->(o:Office) RETURN o AS o, count(e) AS c') THEN RAISE EXCEPTION 'RETURN of a node'; END IF;
    -- a view is what it reads
    IF NOT pg_temp.at_source('MATCH (e:Equip)-[:SEEN_AT]->(o:OfficeView) WITH o.nm AS k, count(e) AS c RETURN k, c') THEN RAISE EXCEPTION 'OfficeView'; END IF;
    IF NOT pg_temp.at_source('MATCH (e:Equip)-[:SEEN_AT]->(o:OfficeView) WITH o, count(e) AS c RETURN o.nm AS k, c') THEN RAISE EXCEPTION 'OfficeView, node'; END IF;
END $$;
SELECT 'OG_TEST_END';
