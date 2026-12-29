-- A pattern over virtual relationships that can be crossed in several ways:
--
--  1. `-[r]-` and `-[:A|B]-` found nothing from a virtual node, without an error: they were read
--     from the adjacency of stored nodes only.
--  2. The hop without a direction, with other hops around it, is one statement for each direction,
--     so that a source is sent the whole join (tests/sql/67 has the answers of one hop).
--  3. `EXISTS { MATCH … WHERE … }`.
--  4. A variable-length walk without a direction crossed a node's relationship to itself twice.
--
-- Also: `-[r {w: 1}]-` without one type matched every relationship, and where a hop cannot be read
-- whole it is an error, not part of the answer.
-- The answers are Neo4j 5.15's over the same rows. 'st' stores all of them; in 'vi' Office, Equip
-- and Port are virtual, Memo is stored, and Memo -ABOUT-> Office is virtual from a stored node.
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

-- 1. no type, or several
SELECT pg_temp.expect('MATCH (a:Office {id: 3})-[r]-(b) RETURN [type(r), labels(b)[0], b.id] AS x',
                      '[["AT", "Equip", 10], ["AT", "Equip", 11], ["ABOUT", "Memo", 1], ["ABOUT", "Memo", 2], ["UPPER", "Office", 2]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 1})-[r]-(b) RETURN [type(r), b.id] AS x', '[["UPPER", 1], ["UPPER", 2]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 2})-[r]->(b) RETURN [type(r), b.id] AS x', '[["UPPER", 1]]');
SELECT pg_temp.expect('MATCH (a:Equip {id: 10})-[r:AT|HAS]->(b) RETURN [type(r), b.id] AS x', '[["AT", 3], ["HAS", 100], ["HAS", 101]]');
SELECT pg_temp.expect('MATCH (a:Memo {id: 1})-[r]-(b) RETURN [type(r), b.id] AS x', '[["NEXT", 2], ["NEXT", 3], ["ABOUT", 3]]');
SELECT pg_temp.expect('MATCH (a:Memo {id: 4})-[r]-(b) RETURN type(r) AS x', '[]');
SELECT pg_temp.expect('MATCH (a:Port)-[r]->(b:Office) RETURN type(r) AS x', '[]');
SELECT pg_temp.expect('MATCH (a:Port)-[r]->(b:Office) WHERE a.id > 1 OR EXISTS { (a)-[]-(b) } RETURN [type(r), exists((a)--(:Equip))] AS x', '[]');
SELECT pg_temp.expect('MATCH (a:Port {id: 103})--(b)--(c) RETURN [labels(b)[0], labels(c)[0]] AS x', '[["Equip", "Office"]]');
SELECT pg_temp.expect('MATCH (a)-[:AT]->(b) RETURN [a.id, b.id] AS x', '[[10, 3], [11, 3], [13, 4]]');
SELECT pg_temp.expect('MATCH (a)-[r]->(b) RETURN DISTINCT [labels(a)[0], type(r), labels(b)[0]] AS x',
                      '[["Equip", "AT", "Office"], ["Equip", "HAS", "Port"], ["Memo", "NEXT", "Memo"], ["Memo", "ABOUT", "Office"], ["Office", "UPPER", "Office"]]');
SELECT pg_temp.expect('MATCH (a:Office)-[r]-(a) RETURN a.id AS x', '[1]');
SELECT pg_temp.expect('MATCH p = (a:Office {id: 4})-[]-(b)-[]-(c) RETURN [n IN nodes(p) | n.id] AS x', '[[4, 2, 1], [4, 2, 3], [4, 13, 103]]');
-- the projection: made of parts, or of the values
SELECT pg_temp.expect('MATCH (a:Office)-[r]-(b) WITH type(r) AS t, count(b) AS n RETURN [t, n] AS x', '[["AT", 3], ["ABOUT", 3], ["UPPER", 11]]');
SELECT pg_temp.expect('MATCH (a:Office)-[r]-(b) RETURN [count(DISTINCT b), min(b.id), max(b.id), sum(b.id)] AS x', '[[12, 1, 13, 85]]');
SELECT pg_temp.expect('MATCH (a:Office)-[r]-(b:Memo) RETURN avg(b.id) AS x', '[2.0]');
SELECT pg_temp.expect('MATCH (a:Office)-[r]-(b) WITH a, collect(b.id) AS l RETURN [a.id, size(l)] AS x', '[[1, 2], [2, 3], [3, 5], [4, 2], [7, 3], [8, 2]]');
SELECT pg_temp.expect('MATCH (a:Office)-[r]-(b) WITH a, count(*) AS n ORDER BY n DESC, a.id LIMIT 2 RETURN [a.id, n] AS x', '[[2, 3], [3, 5]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3})-[r]-(b) RETURN b.id AS x ORDER BY b.id DESC SKIP 1 LIMIT 2', '[2, 10]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3})-[r]-(b) WITH type(r) AS t, b WHERE b.id > 1 MATCH (c:Office {id: 2})-[q]->(d) RETURN [t, b.id, d.id] AS x',
                      '[["AT", 10, 1], ["AT", 11, 1], ["ABOUT", 2, 1], ["UPPER", 2, 1]]');
SELECT pg_temp.expect('UNWIND [3, 4, 5] AS i MATCH (a:Office {id: i})--(b) WITH i, count(b) AS n RETURN [i, n] AS x', '[[3, 5], [4, 2]]');
SELECT pg_temp.expect('MATCH (a:Office {id: $p})-[r]-(b) WHERE b.id > $q RETURN b.id AS x', '[10, 11]', '{"p": 3, "q": 2}');
-- OPTIONAL MATCH: one row where none of the ways matches
SELECT pg_temp.expect('MATCH (a:Office) OPTIONAL MATCH (a)<-[r]-(b) WHERE b.id > 10 RETURN [a.id, type(r), b.id] AS x',
                      '[[1, null, null], [2, null, null], [7, null, null], [8, null, null], [3, "AT", 11], [4, "AT", 13]]');
SELECT pg_temp.expect('MATCH (a:Office) OPTIONAL MATCH (a)-[r]-(b:Memo) OPTIONAL MATCH (b)-[q]-(c:Memo) WITH a, count(b) AS n, count(c) AS m RETURN [a.id, n, m] AS x',
                      '[[1, 0, 0], [2, 0, 0], [3, 4, 4], [4, 0, 0], [7, 1, 1], [8, 0, 0]]');
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]->(b:Office) OPTIONAL MATCH (a)<-[r]-(c) WITH type(r) AS t, count(c) AS n RETURN [t, n] AS x', '[["AT", 3], ["ABOUT", 3], ["UPPER", 6]]');
SELECT pg_temp.expect('MATCH (a:Office) OPTIONAL MATCH (a)<-[r]-(c:Equip) WITH labels(c)[0] AS t, count(c) AS n RETURN [t, n] AS x', '[["Equip", 3], [null, 0]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 99}) RETURN [1, count(*)] AS x', '[[1, 0]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 99}) WITH 1 AS k, count(*) AS n RETURN [k, n] AS x', '[]');
-- in a condition and in a list
SELECT pg_temp.expect('MATCH (a:Office) WHERE (a)--(:Memo) RETURN a.id AS x', '[3, 7]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE NOT (a)<--() RETURN a.id AS x', '[]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE NOT (a)--(:Memo) AND (a)--(:Equip) RETURN a.id AS x', '[4]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE (a)--(:Memo) OR (a)--(:Equip) RETURN a.id AS x', '[3, 4, 7]');
SELECT pg_temp.expect('MATCH (a:Office) RETURN [a.id, size([(a)-[r]-(b) WHERE b.id > 1 | type(r)])] AS x', '[[1, 1], [2, 2], [3, 4], [4, 2], [7, 3], [8, 2]]');
-- the properties of one without a type
SELECT pg_temp.expect('MATCH (a:Memo)-[r {w: 1}]->(b) RETURN [a.id, type(r)] AS x', '[[1, "NEXT"]]');
SELECT pg_temp.expect('MATCH (a:Memo) WHERE (a)-[{w: 3}]->() RETURN a.id AS x', '[3]');
-- a virtual node by its id: its type alone is read, and its row
DO $$
DECLARE i bigint; s text; n int;
BEGIN
    SELECT (r ->> 'x')::bigint INTO i FROM og_cypher('vi', 'MATCH (a:Office {id: 3}) RETURN id(a) AS x') r;
    SELECT count(*) INTO n FROM og_cypher('vi', format('MATCH (n)-[r]-(m) WHERE id(n) = %s RETURN n, r, m LIMIT 50', i));
    IF n <> 5 THEN RAISE EXCEPTION '% rows around a node, expected 5', n; END IF;
    s := og_cypher_sql('vi', format('MATCH (n)-[r]-(m) WHERE id(n) = %s RETURN n, r, m LIMIT 50', i));
    IF (SELECT count(*) FROM regexp_matches(s, 'p_id = 3\M', 'g')) <> 4 THEN RAISE EXCEPTION 'not read by its key: %', s; END IF;
    IF s ~ 'og_node_json|og_adj' THEN RAISE EXCEPTION 'read what is stored: %', s; END IF;
    PERFORM pg_temp.expect_in(ARRAY['vi'], format('MATCH (n) WHERE id(n) = %s RETURN n.nm AS x', i), '["a"]');
    PERFORM pg_temp.expect_in(ARRAY['vi'], format('MATCH (n:Equip) WHERE id(n) = %s RETURN n.id AS x', i), '[]');
END $$;

-- 2. a source is sent each way whole: no union inside the join, no OR
DO $$
DECLARE s text := og_cypher_sql('vi', 'MATCH (a:Office {id: 1})-[:UPPER]-(b:Office)<-[:AT]-(e:Equip) RETURN count(e) AS x');
BEGIN
    IF (SELECT count(*) FROM regexp_matches(s, 'UNION ALL', 'g')) <> 1 OR s ~ ' OR ' OR s !~ 'sum\(' THEN RAISE EXCEPTION 'not one statement for each way: %', s; END IF;
END $$;
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]-(b:Office)<-[:AT]-(e:Equip) RETURN [a.id, b.id, e.id] AS x', '[[2, 3, 10], [2, 3, 11], [2, 4, 13]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 2})-[:UPPER]-(b:Office)<-[:AT]-(e:Equip)-[:HAS]->(p:Port) RETURN count(p) AS x', '[3]');
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]-(b:Office)<-[:AT]-(e:Equip) WHERE a.id = 7 RETURN count(e) AS x', '[0]');
-- past the most ways compiled (2^7), the hops are read in place
SELECT pg_temp.expect('MATCH (a:Office {id: 7})-[:UPPER]-(b:Office), (c:Office {id: 7})-[:UPPER]-(d:Office), (e:Office {id: 7})-[:UPPER]-(f:Office) '
                      'MATCH (g:Office {id: 3})-[:UPPER]-(h:Office), (i:Office {id: 4})-[:UPPER]-(j:Office), (k:Office {id: 3})-[:UPPER]-(l:Office), (m:Office {id: 4})-[:UPPER]-(n:Office) RETURN count(*) AS x', '[0]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3})-[:UPPER]-(b:Office)-[:UPPER]-(c:Office)-[:UPPER]-(d:Office) RETURN [b.id, c.id, d.id] AS x', '[[2, 1, 1]]');

-- 3. EXISTS { … }
SELECT pg_temp.expect('MATCH (a:Office) WHERE EXISTS { (a)<-[:AT]-(:Equip) } RETURN a.id AS x', '[3, 4]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE EXISTS { MATCH (a)<-[:AT]-(e:Equip) WHERE e.id > 11 } RETURN a.id AS x', '[4]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE NOT EXISTS { MATCH (a)<-[:AT]-(e:Equip) WHERE e.id > 11 } RETURN a.id AS x', '[1, 2, 3, 7, 8]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE EXISTS { MATCH (a)<-[:AT]-(e:Equip) MATCH (e)-[:HAS]->(p:Port) WHERE p.id = 103 RETURN p } RETURN a.id AS x', '[4]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE EXISTS { MATCH (a)<-[:AT]-(e:Equip) WHERE NOT EXISTS { (e)-[:HAS]->(:Port) } } RETURN a.id AS x', '[3]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE EXISTS { MATCH (b:Office) WHERE b.upper_id = a.id AND b.id > 2 } RETURN a.id AS x', '[2, 7, 8]');
SELECT pg_temp.expect('MATCH (a:Office) RETURN [a.id, EXISTS { (a)--(:Memo) }] AS x',
                      '[[1, false], [2, false], [3, true], [4, false], [7, true], [8, false]]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE EXISTS { (a)-[:UPPER]-(:Office {id: 2}) } OR a.id = 7 RETURN a.id AS x', '[1, 3, 4, 7]');

-- 4. a walk over a relationship of a node to itself
SELECT pg_temp.expect_in('{st}', 'MATCH (a:Office {id: 1})-[:UPPER*1..1]-(b) RETURN b.id AS x', '[1, 2]');
SELECT pg_temp.expect_in('{st}', 'MATCH (a:Office {id: 1})-[:UPPER*1..2]-(b) RETURN b.id AS x', '[1, 2, 2, 3, 4]');
SELECT pg_temp.expect_in('{st}', 'MATCH (a:Office {id: 7})-[:UPPER*1..3]-(b) RETURN b.id AS x', '[7, 7, 8, 8]');
SELECT pg_temp.expect_in('{st}', 'MATCH p = (a:Office {id: 1})-[:UPPER*0..2]-(b) RETURN length(p) AS x', '[0, 1, 1, 2, 2, 2]');
SELECT pg_temp.expect('MATCH (a:Memo {id: 2})-[:NEXT*1..2]-(b) RETURN b.id AS x', '[1, 1, 2, 3]');

-- many patterns from one start node: each doubled the list of what anchors it, 15 ways took 4 s
DO $$
DECLARE t0 timestamptz := clock_timestamp();
BEGIN
    PERFORM pg_temp.expect('MATCH (a:Office {id: 3}) WHERE NOT EXISTS { (a)-[]-(b)-[]-(c)-[:UPPER]-(d) } RETURN count(*) AS x', '[0]');
    PERFORM length(og_cypher_sql('vi', 'MATCH (a:Office {id: 3}) WHERE ' ||
        (SELECT string_agg(format('NOT EXISTS { (a)-[:UPPER]-(:Office {id: %s})-[:UPPER]-(:Office) }', i), ' AND ') FROM generate_series(1, 30) i) || ' RETURN count(*) AS x'));
    IF clock_timestamp() - t0 > interval '10 s' THEN RAISE EXCEPTION 'took %', clock_timestamp() - t0; END IF;
END $$;

-- the check of a new virtual relationship reads that relationship, as far as its first row:
-- it did not see the one its own statement registered, and read both tables whole for nothing
CREATE TABLE src.big (id int PRIMARY KEY, office_id int);
INSERT INTO src.big SELECT i, i % 3 + 1 FROM generate_series(1, 20000) i;
ANALYZE src.big;
CREATE SEQUENCE src.reads;
CREATE VIEW src.counted AS SELECT id, office_id FROM src.big WHERE nextval('src.reads') > 0;
SELECT og_create_graph('chk') \gset
SELECT og_map_relation('chk', 'Big', 'src.counted', 'id')->>'type' AS a, og_map_relation('chk', 'Place', 'src.office', 'id')->>'type' AS b \gset
SELECT setval('src.reads', 1) \gset
SELECT og_create_virtual_rel('chk', 'IN', 'Big', 'office_id', 'Place', 'id') \gset
DO $$ DECLARE n bigint; BEGIN SELECT last_value INTO n FROM src.reads;
  IF n NOT BETWEEN 2 AND 10000 THEN RAISE EXCEPTION 'the check read % rows', n - 1; END IF; END $$;

-- what cannot be read whole says so
CREATE FUNCTION pg_temp.refused(q text, why text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    PERFORM og_cypher('vi', q);
    RAISE EXCEPTION 'answered: %', q;
EXCEPTION WHEN OTHERS THEN
    IF SQLERRM !~ why THEN RAISE; END IF;
END $$;
SELECT pg_temp.refused('MATCH (a:Office)-[*1..2]-(b) RETURN count(*) AS x', 'Office.* is virtual');
SELECT pg_temp.refused('MATCH (a:Memo)-[*1..2]-(b) RETURN count(*) AS x', 'ABOUT.* is virtual');
SELECT pg_temp.refused('MATCH (a:Office) WITH a MATCH (a)--(b) RETURN count(*) AS x', 'Office.* only a value after WITH');
SELECT pg_temp.refused('MATCH (a:Office)-[r]-(b:Memo) SET b.seen = true', 'Office.* is virtual');
SELECT pg_temp.refused('MATCH (a:Office)--(b)--(c)--(d)--(e)--(f) RETURN count(*) AS x', 'more than 64 ways');
SELECT pg_temp.refused('MATCH (a:Office) WHERE EXISTS { MATCH (a)--(b) RETURN b LIMIT 1 } RETURN a.id AS x', 'without SKIP, LIMIT');
SELECT pg_temp.refused('MATCH (a:Office) WHERE EXISTS { WITH a RETURN a } RETURN a.id AS x', 'takes MATCH and WHERE');
SELECT 'OG_TEST_END';
