-- Two answers that held rows they should not:
--
--  1. One MATCH crosses a relationship once. Two hops of one virtual relationship did not check it
--     (`(a)-[:AT]->(o)<-[:AT]-(b)` gave `a` as its own neighbour), nor did two hops of an OPTIONAL
--     MATCH, stored or virtual.
--  2. `STARTS WITH` / `ENDS WITH` compare text, and `_`, `%` and `\` in it are characters: compiled
--     to a LIKE, they were wildcards.
--
-- Every query runs over the same rows stored here and read through virtual nodes.
\set ON_ERROR_STOP 1
CREATE SCHEMA src;
CREATE TABLE src.office (id bigint PRIMARY KEY, upper_id bigint);
CREATE TABLE src.equip (id bigint PRIMARY KEY, tid text, office_id bigint, pre text);
INSERT INTO src.office VALUES (1, 1), (2, 1), (3, 2), (4, 2);
INSERT INTO src.equip VALUES (10, 'ICN_01', 3, 'ICN_'), (11, 'ICNX02', 3, 'ICN_'), (12, 'ICN_03', 3, 'ICNX'),
                             (13, 'SEL%01', 4, 'SEL%'), (14, 'SELX%1', 4, 'SEL%'), (15, 'A\B', 4, 'A\');

SELECT og_create_graph('st'); SELECT og_create_graph('vi');
SELECT og_map_relation('vi', 'Office', 'src.office', 'id');
SELECT og_map_relation('vi', 'Equip', 'src.equip', 'id');
-- the same rows without their key among the properties
SELECT og_map_relation('vi', 'Nameless', 'src.equip', 'id', '{"tid": "tid", "office_id": "office_id"}');
SELECT og_create_virtual_rel('vi', 'AT', 'Equip', 'office_id', 'Office', 'id');
SELECT og_create_virtual_rel('vi', 'NAT', 'Nameless', 'office_id', 'Office', 'id');
SELECT og_create_virtual_rel('vi', 'UPPER', 'Office', 'upper_id', 'Office', 'id');

DO $$
DECLARE r jsonb;
BEGIN
    FOR r IN SELECT to_jsonb(x) FROM src.office x LOOP PERFORM og_cypher('st', 'CREATE (n:Office) SET n += $p', jsonb_build_object('p', r)); END LOOP;
    FOR r IN SELECT to_jsonb(x) FROM src.equip x LOOP
        PERFORM og_cypher('st', 'CREATE (n:Equip) SET n += $p', jsonb_build_object('p', r));
        PERFORM og_cypher('st', 'CREATE (n:Nameless {tid: $p.tid, office_id: $p.office_id})', jsonb_build_object('p', r));
    END LOOP;
END $$;
SELECT og_cypher('st', 'MATCH (a:Equip), (b:Office) WHERE a.office_id = b.id CREATE (a)-[:AT]->(b)');
SELECT og_cypher('st', 'MATCH (a:Nameless), (b:Office) WHERE a.office_id = b.id CREATE (a)-[:NAT]->(b)');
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

-- 1. one relationship, once
SELECT pg_temp.expect('MATCH (a:Equip {id: 10})-[:AT]->(o:Office)<-[:AT]-(b:Equip) RETURN b.id AS x', '[11, 12]');
SELECT pg_temp.expect('MATCH (a:Equip {id: 10})-[:AT]->(o:Office), (b:Equip)-[:AT]->(o) RETURN b.id AS x', '[11, 12]');
SELECT pg_temp.expect('MATCH (a:Nameless {tid: "ICN_01"})-[:NAT]->(o:Office)<-[:NAT]-(b:Nameless) RETURN b.tid AS x', '["ICNX02", "ICN_03"]');
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]->(b:Office)-[:UPPER]->(c:Office) RETURN a.id AS x', '[2, 3, 4]');
SELECT pg_temp.expect('MATCH (a:Office)-[:UPPER]->(b:Office) RETURN a.id AS x', '[1, 2, 3, 4]');
SELECT pg_temp.expect('MATCH (a:Equip)-[:AT]->(o:Office)<-[:AT]-(b:Equip) RETURN count(*) AS x', '[12]');
SELECT pg_temp.expect('MATCH (o:Office)<-[:AT]-(a:Equip), (o)<-[:AT]-(b:Equip), (o)<-[:AT]-(c:Equip) RETURN count(*) AS x', '[12]');
-- the rule is the clause's: a second MATCH may cross it again
SELECT pg_temp.expect('MATCH (a:Equip {id: 10})-[:AT]->(o:Office) MATCH (b:Equip)-[:AT]->(o) RETURN b.id AS x', '[10, 11, 12]');
SELECT pg_temp.expect('MATCH (a:Office) WHERE (a)-[:UPPER]->(:Office)-[:UPPER]->(:Office) RETURN a.id AS x', '[2, 3, 4]');
-- optional: the self pair goes, and a row left with no match keeps its nulls
SELECT pg_temp.expect('MATCH (a:Equip) WHERE a.id IN [10, 13] OPTIONAL MATCH (a)-[:AT]->(o:Office)<-[:AT]-(b:Equip) RETURN [a.id, b.id] AS x',
                      '[[10, 11], [10, 12], [13, 14], [13, 15]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 1}) OPTIONAL MATCH (a)-[:UPPER]->(b:Office)-[:UPPER]->(c:Office) RETURN [a.id, c.id] AS x', '[[1, null]]');
SELECT pg_temp.expect('MATCH (a:Office {id: 3}) OPTIONAL MATCH (a)-[:UPPER]->(b:Office) OPTIONAL MATCH (c:Office)-[:UPPER]->(b) RETURN c.id AS x', '[3, 4]');

-- told apart by the source's key column, so the condition goes to the source with the join
DO $$
DECLARE s text := og_cypher_sql('vi', 'MATCH (a:Equip {id: 10})-[:AT]->(o:Office)<-[:AT]-(b:Equip) RETURN b.id AS x');
BEGIN
    IF s !~ 'n\d+\.p_id <> n\d+\.p_id' THEN RAISE EXCEPTION 'not compared by the key column: %', s; END IF;
END $$;

-- 2. `_`, `%` and `\` are characters
SELECT pg_temp.expect('MATCH (e:Equip) WHERE e.tid STARTS WITH "ICN_" RETURN e.id AS x', '[10, 12]');
SELECT pg_temp.expect('MATCH (e:Equip) WHERE NOT e.tid STARTS WITH "ICN_" RETURN e.id AS x', '[11, 13, 14, 15]');
SELECT pg_temp.expect('MATCH (e:Equip) WHERE e.tid STARTS WITH "SEL%" RETURN e.id AS x', '[13]');
SELECT pg_temp.expect('MATCH (e:Equip) WHERE e.tid STARTS WITH "A\\" RETURN e.id AS x', '[15]');
SELECT pg_temp.expect('MATCH (e:Equip) WHERE e.tid STARTS WITH "" RETURN count(e) AS x', '[6]');
SELECT pg_temp.expect('MATCH (e:Equip) WHERE e.tid ENDS WITH "_02" RETURN e.id AS x', '[]');
SELECT pg_temp.expect('MATCH (e:Equip) WHERE e.tid ENDS WITH "%1" RETURN e.id AS x', '[14]');
SELECT pg_temp.expect('MATCH (e:Equip) WHERE e.tid STARTS WITH $p RETURN e.id AS x', '[10, 12]', '{"p": "ICN_"}');
SELECT pg_temp.expect('MATCH (e:Equip) WHERE e.tid ENDS WITH $p RETURN e.id AS x', '[]', '{"p": "_02"}');
SELECT pg_temp.expect('MATCH (e:Equip) WHERE e.tid STARTS WITH e.pre RETURN e.id AS x', '[10, 13, 15]');
SELECT pg_temp.expect('UNWIND ["ICN_", "SEL%"] AS p MATCH (e:Equip) WHERE e.tid STARTS WITH p RETURN e.id AS x', '[10, 12, 13]');
SELECT 'OG_TEST_END';
