-- What a pattern over virtual relationships used to refuse, or answer wrongly without saying so:
-- `(n:A|B)`, a relationship variable matched twice, walks of several lengths, a hop from what a
-- WITH handed on, and more combinations than are compiled one statement each.
--
-- Of stored graphs too: a fixed hop and a variable-length one could take the same relationship
-- twice, an OPTIONAL MATCH that names a walk kept the part of it that matched, and no node,
-- relationship, map or list was ever IN a list.
-- The answers are Neo4j 5.15's over the same rows; the graphs are those of tests/sql/68.
\set ON_ERROR_STOP 1
CREATE SCHEMA src;
CREATE TABLE src.office (id bigint PRIMARY KEY, nm text, upper_id bigint);
CREATE TABLE src.equip (id bigint PRIMARY KEY, office_id bigint);
CREATE TABLE src.port (id bigint PRIMARY KEY, equip_id bigint);
INSERT INTO src.office VALUES (1, 'hq', 1), (2, 'br', 1), (3, 'a', 2), (4, 'b', 2), (7, 'c', 8), (8, 'd', 7);
INSERT INTO src.equip VALUES (10, 3), (11, 3), (13, 4);
INSERT INTO src.port VALUES (100, 10), (101, 10), (103, 13);

SELECT og_create_graph('st'); SELECT og_create_graph('vi');
SELECT og_map_relation('vi', 'Office', 'src.office', 'id');
SELECT og_map_relation('vi', 'Equip', 'src.equip', 'id');
SELECT og_map_relation('vi', 'Port', 'src.port', 'id');
SELECT og_create_virtual_rel('vi', 'AT', 'Equip', 'office_id', 'Office', 'id');
SELECT og_create_virtual_rel('vi', 'HAS', 'Equip', 'id', 'Port', 'equip_id');
SELECT og_create_virtual_rel('vi', 'UPPER', 'Office', 'upper_id', 'Office', 'id');
DO $$
DECLARE r jsonb; g text; t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['Office', 'Equip', 'Port'] LOOP
        FOR r IN EXECUTE format('SELECT to_jsonb(x) FROM src.%I x', lower(t)) LOOP
            PERFORM og_cypher('st', format('CREATE (n:%s) SET n += $p', t), jsonb_build_object('p', r));
        END LOOP;
    END LOOP;
    FOREACH g IN ARRAY ARRAY['st', 'vi'] LOOP
        PERFORM og_cypher(g, 'UNWIND $r AS r CREATE (n:Memo {id: r[0], office_id: r[1], next_id: r[2]})', '{"r": [[1, 3, 2], [2, 3, 2], [3, 7, 1], [4, 99, null]]}');
        PERFORM og_cypher(g, 'MATCH (a:Memo), (b:Memo) WHERE a.next_id = b.id CREATE (a)-[:NEXT {w: a.id}]->(b)');
    END LOOP;
END $$;
SELECT og_cypher('st', 'MATCH (a:Equip), (b:Office) WHERE a.office_id = b.id CREATE (a)-[:AT]->(b)');
SELECT og_cypher('st', 'MATCH (a:Equip), (b:Port) WHERE a.id = b.equip_id CREATE (a)-[:HAS]->(b)');
SELECT og_cypher('st', 'MATCH (a:Office), (b:Office) WHERE a.upper_id = b.id CREATE (a)-[:UPPER]->(b)');
SELECT og_cypher('st', 'MATCH (a:Memo), (b:Office) WHERE a.office_id = b.id CREATE (a)-[:ABOUT]->(b)');
SELECT og_create_virtual_rel('vi', 'ABOUT', 'Memo', 'office_id', 'Office', 'id');

CREATE FUNCTION pg_temp.expect_in(gs text[], q text, want text, params jsonb DEFAULT '{}') RETURNS void LANGUAGE plpgsql AS $$
DECLARE g text; got jsonb;
BEGIN
    FOREACH g IN ARRAY gs LOOP
        SELECT coalesce(jsonb_agg(r -> 'x' ORDER BY r -> 'x'), '[]') INTO got FROM og_cypher(g, q, params) r;
        IF got <> (SELECT coalesce(jsonb_agg(w ORDER BY w), '[]') FROM jsonb_array_elements(want::jsonb) w) THEN RAISE EXCEPTION '% in %: %, expected %', q, g, got, want; END IF;
    END LOOP;
END $$;
CREATE FUNCTION pg_temp.expect(q text, want text, params jsonb DEFAULT '{}') RETURNS void LANGUAGE sql AS
$$ SELECT pg_temp.expect_in(ARRAY['st', 'vi'], q, want, params) $$;

-- 1. one label of several
SELECT pg_temp.expect('MATCH (a:Office|Equip) RETURN [labels(a)[0], a.id] AS x',
                      '[["Equip", 10], ["Equip", 11], ["Equip", 13], ["Office", 1], ["Office", 2], ["Office", 3], ["Office", 4], ["Office", 7], ["Office", 8]]');
SELECT pg_temp.expect('MATCH (a:Memo|Office) RETURN [labels(a)[0], a.id] AS x',
                      '[["Memo", 1], ["Memo", 2], ["Memo", 3], ["Memo", 4], ["Office", 1], ["Office", 2], ["Office", 3], ["Office", 4], ["Office", 7], ["Office", 8]]');
SELECT pg_temp.expect('MATCH (a:Office)--(b:Equip|Memo) RETURN [a.id, labels(b)[0], b.id] AS x',
                      '[[3, "Equip", 10], [3, "Equip", 11], [3, "Memo", 1], [3, "Memo", 2], [4, "Equip", 13], [7, "Memo", 3]]');
SELECT pg_temp.expect('MATCH (a:Nosuch|Port) RETURN a.id AS x',
                      '[100, 101, 103]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3})--(b) WHERE b:Equip|Memo RETURN b.id AS x',
                      '[1, 10, 11, 2]');
SELECT pg_temp.expect('MATCH (a) WHERE a:Equip OR a:Port RETURN a.id AS x',
                      '[10, 100, 101, 103, 11, 13]');
SELECT pg_temp.expect('MATCH (a) WHERE a:Office AND a.id > 3 RETURN a.id AS x',
                      '[4, 7, 8]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE EXISTS { (a)--(:Equip|Port) } RETURN a.id AS x',
                      '[3, 4]');
SELECT pg_temp.expect('MATCH (a:Office) OPTIONAL MATCH (a)<--(b:Equip|Port) RETURN [a.id, b.id] AS x',
                      '[[1, null], [2, null], [3, 10], [3, 11], [4, 13], [7, null], [8, null]]');
SELECT pg_temp.expect('MATCH (a:Equip|Port)--(b:Equip|Office) RETURN [a.id, b.id] AS x',
                      '[[10, 3], [100, 10], [101, 10], [103, 13], [11, 3], [13, 4]]');
-- 2. a relationship variable matched again is the relationship it was
SELECT pg_temp.expect('MATCH (a:Office)<-[r:AT]-(b) MATCH (c)-[r]->(d) RETURN [a.id, b.id, c.id, d.id] AS x',
                      '[[3, 10, 10, 3], [3, 11, 11, 3], [4, 13, 13, 4]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3})-[r]-(b) MATCH (c)-[r]-(d) RETURN [type(r), c.id, d.id] AS x',
                      '[["ABOUT", 1, 3], ["ABOUT", 2, 3], ["ABOUT", 3, 1], ["ABOUT", 3, 2], ["AT", 10, 3], ["AT", 11, 3], ["AT", 3, 10], ["AT", 3, 11], ["UPPER", 2, 3], ["UPPER", 3, 2]]');
SELECT pg_temp.expect('MATCH (a:Memo)-[r:NEXT]->(b) OPTIONAL MATCH (b)-[r]->(c) RETURN [a.id, c.id] AS x',
                      '[[1, null], [2, 2], [3, null]]');
SELECT pg_temp.expect('MATCH (a:Office)<-[r]-(b) WHERE EXISTS { (b)-[r]->(:Office) } RETURN count(*) AS x',
                      '[12]');
-- 3. walks of several lengths
SELECT pg_temp.expect('MATCH (a:Office {id: 4})-[:UPPER*1..3]->(b) RETURN b.id AS x',
                      '[1, 1, 2]');
SELECT pg_temp.expect('MATCH (a:Office {id: 4})-[:UPPER*]->(b) RETURN b.id AS x',
                      '[1, 1, 2]');
SELECT pg_temp.expect('MATCH (a:Office {id: 4})-[r:UPPER*0..2]->(b) RETURN [b.id, size(r), [e IN r | type(e)]] AS x',
                      '[[1, 2, ["UPPER", "UPPER"]], [2, 1, ["UPPER"]], [4, 0, []]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3})-[*1..2]-(b) RETURN [labels(b)[0], b.id] AS x',
                      '[["Equip", 10], ["Equip", 11], ["Memo", 1], ["Memo", 1], ["Memo", 2], ["Memo", 2], ["Memo", 2], ["Memo", 3], ["Office", 1], ["Office", 2], ["Office", 4], ["Port", 100], ["Port", 101]]');
SELECT pg_temp.expect('MATCH (a:Memo)-[*2]->(b) RETURN [a.id, b.id] AS x',
                      '[[1, 2], [1, 2], [1, 3], [2, 2], [2, 3], [3, 2], [3, 3], [3, 8]]');
SELECT pg_temp.expect('MATCH (a:Port {id: 100})-[*1..4]-(b:Office) RETURN b.id AS x',
                      '[1, 2, 3, 4]');
SELECT pg_temp.expect('MATCH (a:Office {id: 1})-[*1..5]-(b) RETURN count(*) AS x',
                      '[37]');
SELECT pg_temp.expect('MATCH p = (a:Office {id: 3})-[*0..2]->(b) RETURN [length(p), [n IN nodes(p) | n.id]] AS x',
                      '[[0, [3]], [1, [3, 2]], [2, [3, 2, 1]]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 4})-[:UPPER*2..1]->(b) RETURN b.id AS x',
                      '[]');
SELECT pg_temp.expect('MATCH (a:Office) OPTIONAL MATCH (a)<-[:AT*1..2]-(b)-[:HAS]->(p) RETURN [a.id, p.id] AS x',
                      '[[1, null], [2, null], [3, 100], [3, 101], [4, 103], [7, null], [8, null]]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE NOT (a)-[*1..3]-(:Port) RETURN a.id AS x',
                      '[1, 7, 8]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE EXISTS { (a)-[:UPPER*2..3]-(b) WHERE b.id = 3 } RETURN a.id AS x',
                      '[1, 4]');
SELECT pg_temp.expect('MATCH (a:Office) RETURN [a.id, size([(a)-[:UPPER*1..2]-(b) | b.id])] AS x',
                      '[[1, 5], [2, 4], [3, 3], [4, 3], [7, 4], [8, 4]]');
-- 4. a hop and a walk of one MATCH share no relationship; an OPTIONAL MATCH is matched whole
SELECT pg_temp.expect('MATCH (a:Port {id: 101})-[r]-(b:Equip)-[*1..2]-(c) RETURN c.id AS x',
                      '[1, 100, 11, 2, 2, 3]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3})-[:UPPER]-(b)-[:UPPER*1..2]-(c) RETURN c.id AS x',
                      '[1, 1, 4]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3})-[:UPPER*1..2]-(b)-[:UPPER]-(c) RETURN count(DISTINCT c) AS x',
                      '[2]');
SELECT pg_temp.expect('MATCH (a:Office {id: 7})-[:UPPER]->(b)-[:UPPER*1..6]->(c) RETURN count(DISTINCT c) AS x',
                      '[1]');
SELECT pg_temp.expect('MATCH (a:Office {id: 7})-[:UPPER*1..2]->(b)-[:UPPER*1..2]->(c) RETURN [b.id, c.id] AS x',
                      '[[8, 7]]');
SELECT pg_temp.expect('MATCH (a:Office) OPTIONAL MATCH (a)-[:UPPER]-(b)-[r:AT*1..2]-(c:Memo) RETURN [a.id, b.id, c.id, size(r)] AS x',
                      '[[1, null, null, null], [2, null, null, null], [3, null, null, null], [4, null, null, null], [7, null, null, null], [8, null, null, null]]');
-- 5. rows after WITH
SELECT pg_temp.expect('MATCH (e:Equip)-->(o:Office) WITH o, count(*) AS n MATCH (o)<-[:AT]-(e)-[:HAS]->(p) RETURN [o.id, n, e.id, p.id] AS x',
                      '[[3, 2, 10, 100], [3, 2, 10, 101], [4, 1, 13, 103]]');
SELECT pg_temp.expect('MATCH (e:Equip)-->(o:Office) WITH o, count(*) AS n ORDER BY n DESC, o.id LIMIT 1 MATCH (o)-[r]-(b) RETURN [o.id, n, type(r), b.id] AS x',
                      '[[3, 2, "ABOUT", 1], [3, 2, "ABOUT", 2], [3, 2, "AT", 10], [3, 2, "AT", 11], [3, 2, "UPPER", 2]]');
SELECT pg_temp.expect('MATCH (a:Office)--(b) WITH b, count(*) AS n MATCH (b)--(c) RETURN [b.id, n, c.id] AS x',
                      '[[1, 1, 2], [1, 1, 3], [1, 1, 3], [1, 2, 1], [1, 2, 2], [10, 1, 100], [10, 1, 101], [10, 1, 3], [11, 1, 3], [13, 1, 103], [13, 1, 4], [2, 1, 1], [2, 1, 2], [2, 1, 3], [2, 3, 1], [2, 3, 3], [2, 3, 4], [3, 1, 10], [3, 1, 11], [3, 1, 1], [3, 1, 1], [3, 1, 2], [3, 1, 2], [3, 1, 7], [4, 1, 13], [4, 1, 2], [7, 2, 3], [7, 2, 8], [7, 2, 8], [8, 2, 7], [8, 2, 7]]');
SELECT pg_temp.expect('MATCH (a:Office)--(b) WITH DISTINCT b OPTIONAL MATCH (b)-[:HAS]->(p) RETURN [b.id, p.id] AS x',
                      '[[1, null], [1, null], [10, 100], [10, 101], [11, null], [13, 103], [2, null], [2, null], [3, null], [3, null], [4, null], [7, null], [8, null]]');
SELECT pg_temp.expect('MATCH (a:Office)--(b) WITH b, 1 AS one OPTIONAL MATCH (b)-[:NEXT]->(c) RETURN [b.id, c.id] AS x',
                      '[[1, 2], [1, null], [1, null], [10, null], [11, null], [13, null], [2, 2], [2, null], [2, null], [2, null], [3, 1], [3, null], [4, null], [7, null], [7, null], [8, null], [8, null]]');
SELECT pg_temp.expect('MATCH (e:Equip)-[:AT]->(o) WITH collect(DISTINCT o) AS os UNWIND os AS o MATCH (o)-[:UPPER]->(u) RETURN [o.id, u.id] AS x',
                      '[[3, 2], [4, 2]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3}) WITH a AS z, a.nm AS nm MATCH (z)<-[:AT]-(e) RETURN [nm, e.id] AS x',
                      '[["a", 10], ["a", 11]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3})<-[:AT]-(e) WITH * MATCH (e)-[:HAS]->(p) RETURN [a.id, e.id, p.id] AS x',
                      '[[3, 10, 100], [3, 10, 101]]');
SELECT pg_temp.expect('MATCH (a:Memo)--(b) WITH b, count(*) AS n MATCH (b)-[*0..1]-(c) RETURN [b.id, n, c.id] AS x',
                      '[[1, 2, 1], [1, 2, 2], [1, 2, 3], [1, 2, 3], [2, 2, 1], [2, 2, 2], [2, 2, 2], [2, 2, 3], [3, 1, 1], [3, 1, 3], [3, 1, 7], [3, 2, 10], [3, 2, 11], [3, 2, 1], [3, 2, 2], [3, 2, 2], [3, 2, 3], [7, 1, 3], [7, 1, 7], [7, 1, 8], [7, 1, 8]]');
-- 6. more ways than are written as one statement each
SELECT pg_temp.expect('MATCH (a:Office)--(b)--(c)--(d)--(e)--(f) RETURN count(*) AS x',
                      '[75]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3})--(b)--(c)--(d)--(e:Port) RETURN [b.id, d.id, e.id] AS x',
                      '[[2, 13, 103]]');
SELECT pg_temp.expect('MATCH (a:Office) OPTIONAL MATCH (a)--(b)--(c)--(d)--(e:Port) RETURN [a.id, e.id] AS x',
                      '[[1, 100], [1, 101], [1, 103], [2, null], [3, 103], [4, 100], [4, 101], [7, null], [8, null]]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE (a)--()--()--()--(:Port) RETURN a.id AS x',
                      '[1, 3, 4]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE NOT EXISTS { MATCH (a)--()--()--()--(z:Port) WHERE z.id = 103 } RETURN a.id AS x',
                      '[2, 4, 7, 8]');
-- 7. a node, a relationship, a map and a list in a list
SELECT pg_temp.expect('MATCH (e:Equip)-[:AT]->(o) WITH o, collect(e) AS l MATCH (f:Equip) WHERE f IN l RETURN [o.id, f.id] AS x',
                      '[[3, 10], [3, 11], [4, 13]]');
SELECT pg_temp.expect('MATCH (e:Equip)-[r:AT]->(o) WITH collect(r) AS l MATCH (f:Equip {id: 10})-[q]->(z) WHERE NOT q IN l RETURN z.id AS x',
                      '[100, 101]');
SELECT pg_temp.expect('RETURN [{a: 1} IN [{a: 1, b: 2}], {a: 1} IN [{a: 1}], [1] IN [[1, 2]], [1] IN [[1]], [1] IN [1]] AS x',
                      '[[false, true, false, true, false]]');
-- 8. a length of a type, aggregates of null
SELECT pg_temp.expect('MATCH (a:Office {id: 3})-[r]-(b) RETURN size(type(r)) AS x',
                      '[2, 2, 5, 5, 5]');
SELECT pg_temp.expect('RETURN [size(collect(null)), sum(null), count(null)] AS x',
                      '[[0, 0, 0]]');

-- a walk without an end stops at og.max_var_length; an end given is the query's own
SET og.max_var_length = 1;
SELECT pg_temp.expect('MATCH (a:Office {id: 4})-[:UPPER*]->(b) RETURN b.id AS x', '[2]');
SELECT pg_temp.expect('MATCH (a:Office {id: 4})-[:UPPER*1..2]->(b) RETURN b.id AS x', '[1, 2]');
RESET og.max_var_length;

-- the nodes a WITH handed on are a list of keys to the source, not a reason to read it whole
CREATE TABLE src.big (id int PRIMARY KEY, office_id int);
CREATE INDEX ON src.big (office_id);
INSERT INTO src.big SELECT i, i FROM generate_series(1, 50000) i;
ANALYZE src.big;
SELECT og_create_graph('k') \gset
SELECT og_map_relation('k', 'Big', 'src.big', 'id')->>'type' AS a, og_map_relation('k', 'Office', 'src.office', 'id')->>'type' AS b \gset
SELECT og_create_virtual_rel('k', 'AT', 'Big', 'office_id', 'Office', 'id') \gset
DO $$ DECLARE p text; BEGIN
    p := og_cypher_explain('k', 'MATCH (o:Office) WITH o ORDER BY o.id LIMIT 2 MATCH (o)<-[:AT]-(b) RETURN b.id')::text;
    IF p !~ 'big_office_id_idx' THEN RAISE EXCEPTION 'read whole: %', p; END IF;
END $$;
CREATE EXTENSION IF NOT EXISTS postgres_fdw;
DO $$ BEGIN
    EXECUTE format('CREATE SERVER loop_srv FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host ''localhost'', port %L, dbname %L)',
                   current_setting('port'), current_database());
    EXECUTE format('CREATE USER MAPPING FOR CURRENT_USER SERVER loop_srv OPTIONS (user %L, password '''')', current_user);
END $$;
CREATE SCHEMA loop;
CREATE TABLE src.many (id int PRIMARY KEY);
INSERT INTO src.many SELECT generate_series(1, 200010);
IMPORT FOREIGN SCHEMA src LIMIT TO (big, many) FROM SERVER loop_srv INTO loop;
SELECT og_create_graph('kf') \gset
SELECT og_map_relation('kf', 'Big', 'loop.big', 'id')->>'type' AS a, og_map_relation('kf', 'Many', 'loop.many', 'id')->>'type' AS b \gset
SELECT og_create_virtual_rel('kf', 'AT', 'Big', 'office_id', 'Many', 'id') \gset
DO $$ DECLARE p text; n int; BEGIN
    p := og_cypher_explain('kf', 'MATCH (o:Many) WITH o ORDER BY o.id LIMIT 2 MATCH (o)<-[:AT]-(b) RETURN b.id')::text;
    IF p !~ 'office_id = ANY' THEN RAISE EXCEPTION 'read whole: %', p; END IF;
    SELECT count(*) INTO n FROM og_cypher('kf', 'MATCH (o:Many) WITH o ORDER BY o.id LIMIT 2 MATCH (o)<-[:AT]-(b) RETURN b.id');
    IF n <> 2 THEN RAISE EXCEPTION 'two keys: % rows', n; END IF;
    -- no key at all, and more of them than one statement is given
    SELECT count(*) INTO n FROM og_cypher('kf', 'MATCH (o:Many) WHERE o.id < 0 WITH o LIMIT 2 MATCH (o)<-[:AT]-(b) RETURN b.id');
    IF n <> 0 THEN RAISE EXCEPTION 'no key: % rows', n; END IF;
    SELECT count(*) INTO n FROM og_cypher('kf', 'MATCH (o:Many) WITH o LIMIT 200005 MATCH (o)<-[:AT]-(b) RETURN b.id');
    IF n < 49995 THEN RAISE EXCEPTION 'too many keys: % rows', n; END IF;
END $$;
SELECT 'OG_TEST_END';
