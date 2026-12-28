-- Two more answers that were wrong:
--
--  1. A relationship crossed without a direction, `(a)-[:UPPER]-(b)`. A virtual one whose two ends
--     are of one type was read one way only, so half its rows were missing; a stored one from a node
--     to itself was matched twice.
--  2. `exists((a)-[:R]->(b))` was true of every row: the pattern compiles to true or false, and it
--     was asked whether that is null.
--
-- Also: the relationship of a virtual hop that an OPTIONAL MATCH did not find is null.
-- The answers are Neo4j 5.15's over the same rows, stored here and read through virtual nodes.
\set ON_ERROR_STOP 1
CREATE SCHEMA src;
CREATE TABLE src.office (id bigint PRIMARY KEY, nm text, upper_id bigint);
CREATE TABLE src.equip (id bigint PRIMARY KEY, office_id bigint);
-- 1 is its own upper office; 7 and 8 are each other's
INSERT INTO src.office VALUES (1, 'hq', 1), (2, 'br', 1), (3, 'a', 2), (4, 'b', 2), (7, 'c', 8), (8, 'd', 7);
INSERT INTO src.equip VALUES (10, 3), (11, 3), (13, 4);

SELECT og_create_graph('st'); SELECT og_create_graph('vi');
SELECT og_map_relation('vi', 'Office', 'src.office', 'id');
SELECT og_map_relation('vi', 'Equip', 'src.equip', 'id');
SELECT og_create_virtual_rel('vi', 'AT', 'Equip', 'office_id', 'Office', 'id');
SELECT og_create_virtual_rel('vi', 'UPPER', 'Office', 'upper_id', 'Office', 'id');
DO $$
DECLARE r jsonb;
BEGIN
    FOR r IN SELECT to_jsonb(x) FROM src.office x LOOP PERFORM og_cypher('st', 'CREATE (n:Office) SET n += $p', jsonb_build_object('p', r)); END LOOP;
    FOR r IN SELECT to_jsonb(x) FROM src.equip x LOOP PERFORM og_cypher('st', 'CREATE (n:Equip) SET n += $p', jsonb_build_object('p', r)); END LOOP;
END $$;
SELECT og_cypher('st', 'MATCH (a:Equip), (b:Office) WHERE a.office_id = b.id CREATE (a)-[:AT]->(b)');
SELECT og_cypher('st', 'MATCH (a:Office), (b:Office) WHERE a.upper_id = b.id CREATE (a)-[:UPPER]->(b)');

-- `want`: the values of column x, in order, as a JSON list
CREATE FUNCTION pg_temp.expect(q text, want text, params jsonb DEFAULT '{}') RETURNS void LANGUAGE plpgsql AS $$
DECLARE g text; got jsonb;
BEGIN
    FOREACH g IN ARRAY ARRAY['st', 'vi'] LOOP
        SELECT coalesce(jsonb_agg(r -> 'x' ORDER BY r -> 'x'), '[]') INTO got FROM og_cypher(g, q, params) r;
        IF got <> want::jsonb THEN RAISE EXCEPTION '% in %: %, expected %', q, g, got, want; END IF;
    END LOOP;
END $$;

-- 1. without a direction: both ways, and a node's relationship to itself once
SELECT pg_temp.expect('MATCH (a:Office {id: 1})-[:UPPER]-(b:Office) RETURN b.id AS x', '[1, 2]');
SELECT pg_temp.expect('MATCH (a:Office {id: 2})-[:UPPER]-(b:Office) RETURN b.id AS x', '[1, 3, 4]');
SELECT pg_temp.expect('MATCH (a:Office {id: 7})-[:UPPER]-(b:Office) RETURN b.id AS x', '[8, 8]');
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]-(b:Office) RETURN count(*) AS x', '[11]');
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]-(b:Office) WHERE b.nm = "br" RETURN a.id AS x', '[1, 3, 4]');
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]-(b:Office {id: 2}) RETURN a.id AS x', '[1, 3, 4]');
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]-(a) RETURN a.id AS x', '[1]');
SELECT pg_temp.expect('MATCH (a:Office {id: 7}), (b:Office {id: 8}) MATCH (a)-[:UPPER]-(b) RETURN b.id AS x', '[8, 8]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3})-[:AT]-(e:Equip) RETURN e.id AS x', '[10, 11]');
-- each relationship once along a path, whichever way it was crossed
SELECT pg_temp.expect('MATCH (a:Office {id: 2})-[:UPPER]-(b:Office)-[:UPPER]-(c:Office) RETURN [b.id, c.id] AS x', '[[1, 1]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 7})-[:UPPER]-(b:Office)-[:UPPER]-(c:Office) RETURN c.id AS x', '[7, 7]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3})-[:UPPER]-(b:Office)<-[:UPPER]-(c:Office) RETURN [b.id, c.id] AS x', '[[2, 4]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 1}) OPTIONAL MATCH (a)-[:UPPER]-(b:Office) WHERE b.id > 1 RETURN [a.id, b.id] AS x', '[[1, 2]]');
SELECT pg_temp.expect('MATCH (a:Office), (b:Office) WHERE a.id IN [2, 7] AND b.id IN [1, 8] OPTIONAL MATCH (a)-[r:UPPER]-(b) RETURN [a.id, b.id, r IS NULL] AS x',
                      '[[2, 1, false], [2, 8, true], [7, 1, true], [7, 8, false], [7, 8, false]]');
SELECT pg_temp.expect('MATCH (a:Office) OPTIONAL MATCH (a)<-[r:AT]-(e:Equip) WITH a, count(r) AS n RETURN [a.id, n] AS x',
                      '[[1, 0], [2, 0], [3, 2], [4, 1], [7, 0], [8, 0]]');
-- the relationship is the same one from either end
SELECT pg_temp.expect('MATCH (a:Office {id: 2})-[r:UPPER]-(b:Office {id: 3}) MATCH (b)-[s:UPPER]->(a) RETURN id(r) = id(s) AS x', '[true]');
-- two joins the source can make, not one on an OR
DO $$
DECLARE s text := og_cypher_sql('vi', 'MATCH (a:Office {id: 2})-[:UPPER]-(b:Office) RETURN b.id AS x');
BEGIN
    IF s !~ 'UNION ALL' OR s ~ ' OR ' THEN RAISE EXCEPTION 'not read as two joins: %', s; END IF;
END $$;

-- the start node's own conditions are in both of them; one with a function call is not repeated
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]-(b:Office) WHERE a.id IN [2, 7] AND b.id < 5 RETURN [a.id, b.id] AS x', '[[2, 1], [2, 3], [2, 4]]');
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]-(b:Office) WHERE a.id = 2 OR b.id = 2 RETURN [a.id, b.id] AS x', '[[1, 2], [2, 1], [2, 3], [2, 4], [3, 2], [4, 2]]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE a.id IN [1, 7] OPTIONAL MATCH (a)-[:UPPER]-(b:Office) RETURN [a.id, b.id] AS x', '[[1, 1], [1, 2], [7, 8], [7, 8]]');
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]-(b:Office) WHERE toUpper(a.nm) = "D" RETURN [a.id, b.id] AS x', '[[8, 7], [8, 7]]');
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]-(b:Office) WHERE a.nm = $p RETURN b.id AS x', '[1, 3, 4]', '{"p": "br"}');
SELECT pg_temp.expect('MATCH (e:Equip {id: 10})-[:AT]->(a:Office)-[:UPPER]-(b:Office) RETURN b.id AS x', '[2]');
DO $$
DECLARE s text := og_cypher_sql('vi', 'MATCH (a:Office)-[:UPPER]-(b:Office) WHERE a.id IN [2, 7] AND toUpper(a.nm) = "D" RETURN b.id AS x');
BEGIN
    IF (SELECT count(*) FROM regexp_matches(s, 'vx\d+\.p_id IN \(2, 7\)', 'g')) <> 2 THEN RAISE EXCEPTION 'not limited in both: %', s; END IF;
    IF s ~ '/\*' OR s ~ 'upper\(\(?vx' THEN RAISE EXCEPTION 'unexpected: %', s; END IF;
END $$;

-- 2. exists(pattern) is whether it matches
SELECT pg_temp.expect('MATCH (a:Office) WHERE exists((a)<-[:AT]-(:Equip)) RETURN a.id AS x', '[3, 4]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE NOT exists((a)<-[:AT]-(:Equip)) RETURN a.id AS x', '[1, 2, 7, 8]');
SELECT pg_temp.expect('MATCH (a:Office) RETURN [a.id, exists((a)<-[:AT]-(:Equip))] AS x',
                      '[[1, false], [2, false], [3, true], [4, true], [7, false], [8, false]]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE exists((a)-[:UPPER]-(:Office {id: 2})) RETURN a.id AS x', '[1, 3, 4]');
-- of a property it is still whether there is one
SELECT pg_temp.expect('MATCH (a:Office) WHERE exists(a.nm) AND NOT exists(a.none) RETURN count(a) AS x', '[6]');
SELECT 'OG_TEST_END';
