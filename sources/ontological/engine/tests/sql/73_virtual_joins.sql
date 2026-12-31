-- REQUIRES_EXTENSION: og_fabric
-- A virtual relationship that one pair of properties does not say: several pairs, all equal
-- (a port is its equipment's and has a number); conditions on the rows of an end (one column has
-- the ids of offices and of closures, another says which); any of several joins (an alarm names
-- the equipment at either side). Declared with one pair such a relationship had wrong rows.
--
-- The answers are those of the same rows and relationships stored, for a source that is sent the
-- join and for one that is not.
\set ON_ERROR_STOP 1
CREATE SCHEMA src;
CREATE TABLE src.port (id int PRIMARY KEY, tid text, aid text, state text, slot int);
CREATE TABLE src.alarm (id int PRIMARY KEY, ne text, aid text, peer text, peer_aid text, sev int);
CREATE TABLE src.cable (id int PRIMARY KEY, end_id text, end_ty text, start_id text, start_ty text, len numeric, laid date);
CREATE TABLE src.office (id text PRIMARY KEY, nm text, live boolean);
CREATE TABLE src.closure (id text PRIMARY KEY, nm text);
CREATE TABLE src.part (id int PRIMARY KEY, up_a int, up_b int, kind text);
-- the same port numbers at every equipment, some numbers and some equipment missing
INSERT INTO src.port SELECT i, nullif('NE' || i % 7, 'NE6'), CASE WHEN i % 11 = 0 THEN NULL ELSE '1/' || i % 5 END, CASE i % 3 WHEN 0 THEN 'UP' WHEN 1 THEN 'DOWN' END, i % 4 FROM generate_series(1, 60) i;
INSERT INTO src.alarm SELECT i, nullif('NE' || i % 8, 'NE7'), CASE WHEN i % 13 = 0 THEN NULL ELSE '1/' || i % 6 END,
       CASE i % 4 WHEN 0 THEN NULL WHEN 1 THEN 'NE' || i % 8 ELSE 'NE' || (i + 3) % 8 END, '1/' || CASE WHEN i % 4 = 1 THEN i % 6 ELSE (i + 1) % 6 END, i % 5 FROM generate_series(1, 90) i;
-- an office and a closure can have the same id
INSERT INTO src.cable SELECT i, 'P' || i % 9, CASE i % 4 WHEN 0 THEN 'OFC' WHEN 1 THEN 'CLS' WHEN 2 THEN 'O''F"C\' END, 'P' || i % 5, CASE i % 2 WHEN 0 THEN 'OFC' ELSE 'CLS' END, i + 0.5, date '2026-01-01' + i FROM generate_series(1, 70) i;
INSERT INTO src.office SELECT 'P' || i, 'office ' || i, CASE i % 3 WHEN 0 THEN true WHEN 1 THEN false END FROM generate_series(0, 6) i;
INSERT INTO src.closure SELECT 'P' || i, 'closure ' || i FROM generate_series(3, 9) i;
-- up_a and up_b: often the same row, sometimes the row itself, each other's
INSERT INTO src.part SELECT i, CASE WHEN i % 5 = 0 THEN i ELSE i / 2 END, CASE i % 4 WHEN 0 THEN i / 2 WHEN 1 THEN i WHEN 2 THEN i + 1 END, 'k' || i % 2 FROM generate_series(1, 40) i;
DO $$ DECLARE t text; BEGIN FOREACH t IN ARRAY ARRAY['port', 'alarm', 'cable', 'office', 'closure', 'part'] LOOP EXECUTE 'ANALYZE src.' || t; END LOOP; END $$;

CREATE EXTENSION IF NOT EXISTS postgres_fdw;
CREATE SCHEMA loop; CREATE SCHEMA apart;
DO $$ DECLARE w text; BEGIN
    FOREACH w IN ARRAY ARRAY['loop', 'apart'] LOOP
        EXECUTE format('CREATE SERVER %I FOREIGN DATA WRAPPER postgres_fdw OPTIONS (host ''localhost'', port %L, dbname %L, fdw_tuple_cost ''1'')', w || '_srv', current_setting('port'), current_database());
        EXECUTE format('CREATE USER MAPPING FOR CURRENT_USER SERVER %I OPTIONS (user %L, password '''')', w || '_srv', current_user);
    END LOOP;
END $$;
IMPORT FOREIGN SCHEMA src FROM SERVER loop_srv INTO loop;
IMPORT FOREIGN SCHEMA src LIMIT TO (port, office, closure) FROM SERVER apart_srv INTO apart; -- the far ends elsewhere: joined here

SELECT og_create_graph('st') \gset
SELECT og_create_graph('vi') \gset
SELECT og_create_graph('ap') \gset
SELECT count(og_map_relation(g, t, CASE WHEN g = 'ap' AND r IN ('port', 'office', 'closure') THEN 'apart.' ELSE 'loop.' END || r, 'id')) AS a
  FROM (VALUES ('vi'), ('ap')) x(g), (VALUES ('Port', 'port'), ('Alarm', 'alarm'), ('Cable', 'cable'), ('Office', 'office'), ('Closure', 'closure'), ('Part', 'part')) y(t, r) \gset

CREATE TABLE stmt (n serial, body text);
INSERT INTO stmt (body) VALUES
    ('ON_PORT IN %s FROM Alarm(ne, aid) TO Port(tid, aid)'),
    ('ENDS_OFFICE IN %s FROM Cable(end_id) WHERE end_ty = ''OFC'' TO Office(id)'),
    ('ENDS_CLOSURE IN %s FROM Cable(end_id) WHERE end_ty = ''CLS'' TO Closure(id)'),
    ('ENDS_ODD IN %s FROM Cable(end_id) WHERE end_ty = ''O''''F"C\'' TO Office(id)'),
    ('LIVE IN %s FROM Cable(start_id) WHERE start_ty = ''OFC'' AND len >= 10.5 AND laid < ''2026-02-20'' AND end_ty IS NOT NULL TO Office(id) WHERE live <> false'),
    ('UPS IN %s FROM Alarm(ne, aid) WHERE sev IN (1, 2, 4) TO Port(tid, aid) WHERE state NOT IN (''DOWN'', ''x'') AND slot != 0'),
    ('EITHER IN %s FROM Alarm(ne, aid) TO Port(tid, aid) OR FROM Alarm(peer, peer_aid) TO Port(tid, aid)'),
    ('EITHER_IF IN %s FROM Alarm(ne, aid) WHERE sev > 1 TO Port(tid, aid) WHERE state = ''UP'' OR FROM Alarm(peer, peer_aid) TO Port(tid, aid) WHERE state IS NULL OR FROM Alarm(ne, aid) TO Port(tid, aid)'),
    ('UNDER IN %s FROM Part(up_a) TO Part(id) OR FROM Part(up_b) TO Part(id)'),
    ('KIN IN %s FROM Part(up_a) WHERE kind = ''k1'' TO Part(id)');
SET client_min_messages = warning;
SELECT count(r) AS a FROM (VALUES ('vi'), ('ap')) x(g), stmt, og_fabric('CREATE VIRTUAL RELATIONSHIP ' || format(body, g)) r \gset
RESET client_min_messages;

-- What they are shown as.
DO $$ DECLARE got jsonb; BEGIN
    SELECT jsonb_object_agg(r ->> 'relationship', r - 'relationship') INTO got FROM og_fabric('SHOW VIRTUAL RELATIONSHIPS IN vi') r;
    IF got -> 'ON_PORT' <> '{"from": "Alarm.(ne, aid)", "to": "Port.(tid, aid)"}'
       OR got -> 'ENDS_ODD' <> jsonb_build_object('from', 'Cable.end_id WHERE end_ty = ' || quote_literal('O''F"C\'), 'to', 'Office.id')
       OR got -> 'LIVE' <> '{"from": "Cable.start_id WHERE start_ty = ''OFC'' AND len >= ''10.5'' AND laid < ''2026-02-20'' AND end_ty IS NOT NULL", "to": "Office.id WHERE live <> ''false''"}'
       OR got -> 'UPS' ->> 'to' <> 'Port.(tid, aid) WHERE state NOT IN (''DOWN'', ''x'') AND slot <> ''0'''
       OR got -> 'UNDER' <> '{"from": "Part.up_a OR up_b", "to": "Part.id OR id"}' THEN
        RAISE EXCEPTION 'shown as %', got;
    END IF;
    IF (SELECT v -> 'from' FROM jsonb_array_elements(og_fabric_catalog('vi') -> 'virtual_rels') v WHERE v ->> 'rel' = 'ON_PORT') <> '"Alarm.(ne, aid)"' THEN
        RAISE EXCEPTION 'og_fabric_catalog: %', og_fabric_catalog('vi') -> 'virtual_rels';
    END IF;
    SELECT r INTO STRICT got FROM og_fabric('CREATE VIRTUAL RELATIONSHIP KIN IN vi FROM Part(up_a) WHERE kind = ''k1'' TO Part(id)') r;
    IF got ->> 'result' <> 'virtual relationship (:Part)-[:KIN]->(:Part) on Part.up_a WHERE kind = ''k1'' = Part.id' THEN RAISE EXCEPTION 'said %', got; END IF;
END $$;

-- The same rows stored, their relationships made in SQL.
DO $$
DECLARE t text; rows jsonb; r record;
BEGIN
    FOREACH t IN ARRAY ARRAY['Port', 'Alarm', 'Cable', 'Office', 'Closure', 'Part'] LOOP
        EXECUTE format('SELECT jsonb_agg(to_jsonb(x)) FROM src.%I x', lower(t)) INTO rows;
        PERFORM og_cypher('st', format('UNWIND $rows AS r CREATE (n:%s) SET n += r', t), jsonb_build_object('rows', rows));
    END LOOP;
    FOR r IN SELECT * FROM (VALUES
        ('ON_PORT', 'Alarm', 'Port', 'a.ne = b.tid AND a.aid = b.aid'),
        ('ENDS_OFFICE', 'Cable', 'Office', 'a.end_id = b.id AND a.end_ty = ''OFC'''),
        ('ENDS_CLOSURE', 'Cable', 'Closure', 'a.end_id = b.id AND a.end_ty = ''CLS'''),
        ('ENDS_ODD', 'Cable', 'Office', 'a.end_id = b.id AND a.end_ty = ''O''''F"C\'''),
        ('LIVE', 'Cable', 'Office', 'a.start_id = b.id AND a.start_ty = ''OFC'' AND a.len >= 10.5 AND a.laid < ''2026-02-20'' AND a.end_ty IS NOT NULL AND b.live <> false'),
        ('UPS', 'Alarm', 'Port', 'a.ne = b.tid AND a.aid = b.aid AND a.sev IN (1, 2, 4) AND b.state NOT IN (''DOWN'', ''x'') AND b.slot <> 0'),
        ('EITHER', 'Alarm', 'Port', '(a.ne = b.tid AND a.aid = b.aid) OR (a.peer = b.tid AND a.peer_aid = b.aid)'),
        ('EITHER_IF', 'Alarm', 'Port', '(a.ne = b.tid AND a.aid = b.aid AND a.sev > 1 AND b.state = ''UP'') OR (a.peer = b.tid AND a.peer_aid = b.aid AND b.state IS NULL) OR (a.ne = b.tid AND a.aid = b.aid)'),
        ('UNDER', 'Part', 'Part', 'a.up_a = b.id OR a.up_b = b.id'),
        ('KIN', 'Part', 'Part', 'a.up_a = b.id AND a.kind = ''k1''')) v(n, a, b, w) LOOP
        EXECUTE format('SELECT coalesce(jsonb_agg(jsonb_build_array(a.id, b.id)), ''[]'') FROM src.%I a JOIN src.%I b ON %s', lower(r.a), lower(r.b), r.w) INTO rows;
        IF jsonb_array_length(rows) < 5 THEN RAISE EXCEPTION '% has % rows: nothing is tested', r.n, jsonb_array_length(rows); END IF;
        PERFORM og_cypher('st', format('UNWIND $rows AS r MATCH (a:%s {id: r[0]}), (b:%s {id: r[1]}) CREATE (a)-[:%s]->(b)', r.a, r.b, r.n), jsonb_build_object('rows', rows));
    END LOOP;
END $$;

CREATE FUNCTION pg_temp.answer(g text, q text) RETURNS jsonb LANGUAGE sql AS
$$ SELECT coalesce(jsonb_agg(r ORDER BY r), '[]') FROM og_cypher(g, q) r $$;
CREATE TABLE q (n serial, body text);
INSERT INTO q (body)
SELECT format(f, a, r, b) FROM (VALUES ('ON_PORT', 'Alarm', 'Port'), ('ENDS_OFFICE', 'Cable', 'Office'), ('ENDS_CLOSURE', 'Cable', 'Closure'), ('ENDS_ODD', 'Cable', 'Office'), ('LIVE', 'Cable', 'Office'),
        ('UPS', 'Alarm', 'Port'), ('EITHER', 'Alarm', 'Port'), ('EITHER_IF', 'Alarm', 'Port'), ('UNDER', 'Part', 'Part'), ('KIN', 'Part', 'Part')) v(r, a, b),
    (VALUES ('MATCH (a:%1$s)-[:%2$s]->(b:%3$s) RETURN a.id AS a, b.id AS b'),
            ('MATCH (b:%3$s)<-[r:%2$s]-(a:%1$s) RETURN b.id AS b, count(r) AS n, collect(DISTINCT type(r)) AS t'),
            ('MATCH (a:%1$s)-[:%2$s]-(b:%3$s) RETURN a.id AS a, b.id AS b'),
            ('MATCH (a:%1$s)-[:%2$s]-(b) RETURN a.id AS a, b.id AS b'),
            ('MATCH (a:%1$s)-[r]->(b:%3$s) RETURN a.id AS a, type(r) AS t, b.id AS b'),
            ('MATCH (a:%1$s) OPTIONAL MATCH (a)-[r:%2$s]->(b:%3$s) RETURN a.id AS a, b.id AS b, type(r) AS t'),
            ('MATCH (a:%1$s), (b:%3$s) WHERE a.id = 8 OR a.id = 12 OR a.id = 33 OPTIONAL MATCH (a)-[r:%2$s]->(b) RETURN a.id AS a, b.id AS b, type(r) AS t'),
            ('MATCH (a:%1$s) WHERE NOT (a)-[:%2$s]->(:%3$s) RETURN a.id AS a'),
            ('MATCH (b:%3$s) WHERE EXISTS { MATCH (b)<-[:%2$s]-(a:%1$s) WHERE a.id > 20 } RETURN b.id AS b'),
            ('MATCH (a:%1$s)-[:%2$s]->(b:%3$s)<-[:%2$s]-(c:%1$s) RETURN b.id AS b, count(*) AS n, min(c.id) AS c'),
            ('MATCH (a:%1$s) WITH a ORDER BY a.id LIMIT 30 MATCH (a)-[:%2$s]->(b:%3$s) RETURN a.id AS a, b.id AS b'),
            ('MATCH (a:%1$s)-[:%2$s]->(b:%3$s) WITH b, count(a) AS n RETURN b.id AS b, n'),
            ('MATCH (a:%1$s)-[:%2$s]->(b:%3$s) RETURN count(DISTINCT b) AS b, count(DISTINCT a) AS a, count(*) AS n'),
            ('MATCH (b:%3$s {id: 5}) RETURN [(b)<-[:%2$s]-(a:%1$s) | a.id][0] IS NULL AS none')) t(f);
INSERT INTO q (body) VALUES
    ('MATCH (p:Port)<-[:ON_PORT]-(a:Alarm)-[:EITHER]->(o:Port) RETURN p.id AS p, a.id AS a, o.id AS o'),
    ('MATCH (a:Alarm)-[:ON_PORT|UPS|EITHER]->(p:Port) RETURN a.id AS a, count(*) AS n'),
    ('MATCH (a:Cable)-[r:ENDS_OFFICE|ENDS_CLOSURE]->(x) RETURN a.id AS a, type(r) AS t, x.nm AS x'),
    ('MATCH (a:Part)-[:UNDER*1..3]->(b:Part) RETURN a.id AS a, b.id AS b, count(*) AS n'),
    ('MATCH (a:Part {id: 21})-[:UNDER*0..2]-(b:Part) RETURN b.id AS b, count(*) AS n'),
    ('MATCH (a:Part)-[:UNDER]-(b:Part)-[:KIN]-(c:Part) RETURN a.id AS a, b.id AS b, c.id AS c'),
    ('MATCH (a:Part)-[:UNDER]->(a) RETURN a.id AS a'),
    ('MATCH p = (a:Part)-[:UNDER]->(b:Part) RETURN a.id AS a, length(p) AS l, count(*) AS n'),
    -- rows alone, of a pattern with several ways: a syntax error before
    ('MATCH (a:Part)-[:KIN]-(b:Part) RETURN 1 AS x'),
    ('MATCH (a:Alarm)-[:EITHER]->(p:Port) RETURN 1 AS x LIMIT 1'),
    ('MATCH (a:Part)-[:KIN]-(b:Part) WITH 1 AS x RETURN count(*) AS n'),
    ('MATCH (a:Part)-[:KIN]-(b:Part) RETURN DISTINCT 1 AS x');
DO $$
DECLARE r record; want jsonb; got jsonb; g text; asked int := 0;
BEGIN
    FOR r IN SELECT * FROM q ORDER BY n LOOP
        want := pg_temp.answer('st', r.body);
        FOREACH g IN ARRAY ARRAY['vi', 'ap'] LOOP
            got := pg_temp.answer(g, r.body);
            IF got IS DISTINCT FROM want THEN RAISE EXCEPTION E'%: %\nstored  %\nvirtual %', g, r.body, left(want::text, 600), left(got::text, 600); END IF;
            asked := asked + 1;
        END LOOP;
    END LOOP;
    RAISE NOTICE '% answers', asked;
END $$;

-- The source is sent the whole of it, each way a statement.
CREATE FUNCTION pg_temp.sent(q text) RETURNS text[] LANGUAGE plpgsql AS $$
DECLARE out text[] := '{}'; line text;
BEGIN
    SET LOCAL enable_hashjoin = off; SET LOCAL enable_mergejoin = off; SET LOCAL enable_nestloop = off;
    FOR line IN EXECUTE 'EXPLAIN (VERBOSE, COSTS OFF) ' || replace(og_cypher_sql('vi', q), '$1', '''{}''::jsonb') LOOP
        IF line ~ 'Remote SQL:' THEN out := out || line; END IF;
        IF line ~ '^\s*(->)?\s*(Hash|Merge|Nested)' OR line ~ 'Filter:|Hash Cond|Join Filter' THEN RAISE EXCEPTION '% — done here: %', q, line; END IF;
    END LOOP;
    RETURN out;
END $$;
DO $$ DECLARE s text[]; BEGIN
    s := pg_temp.sent('MATCH (a:Alarm)-[:ON_PORT]->(p:Port) RETURN a.id AS a, p.id AS p');
    IF array_length(s, 1) <> 1 OR s[1] !~ 'INNER JOIN' THEN RAISE EXCEPTION '%', s; END IF;
    s := pg_temp.sent('MATCH (c:Cable)-[:LIVE]->(o:Office) RETURN c.id AS a, o.id AS p');
    IF array_length(s, 1) <> 1 OR s[1] !~ 'end_ty IS NOT NULL' OR s[1] !~ '10.5' THEN RAISE EXCEPTION '%', s; END IF;
    s := pg_temp.sent('MATCH (a:Alarm)-[:EITHER]->(p:Port) RETURN p.id AS p, count(a) AS n');
    IF array_length(s, 1) <> 2 OR s[2] !~ 'IS NULL' THEN RAISE EXCEPTION '%', s; END IF;
END $$;

-- What cannot be said, and is said so.
CREATE FUNCTION pg_temp.refused(q text, why text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN PERFORM og_fabric(q);
    EXCEPTION WHEN OTHERS THEN
        IF SQLERRM !~ why THEN RAISE EXCEPTION '%: %', q, SQLERRM; END IF;
        RETURN;
    END;
    RAISE EXCEPTION 'accepted: %', q;
END $$;
SELECT pg_temp.refused('CREATE VIRTUAL RELATIONSHIP X IN vi FROM Alarm(ne, aid) TO Port(tid)', 'pairs of properties: 2 and 1');
SELECT pg_temp.refused('CREATE VIRTUAL RELATIONSHIP X IN vi FROM Alarm(ne, sev) TO Port(tid, aid)', 'Alarm.sev .*Port.aid .*cannot be compared');
SELECT pg_temp.refused('CREATE VIRTUAL RELATIONSHIP X IN vi FROM Alarm(ne) WHERE nope = 1 TO Port(tid)', 'no declared property ''nope'' to put a condition on');
SELECT pg_temp.refused('CREATE VIRTUAL RELATIONSHIP X IN vi FROM Alarm(ne) WHERE sev = ''high'' TO Port(tid)', 'condition on Alarm.sev cannot be read');
SELECT pg_temp.refused('CREATE VIRTUAL RELATIONSHIP X IN vi FROM Alarm(ne) WHERE sev LIKE ''1%'' TO Port(tid)', 'expected =, <>');
SELECT pg_temp.refused('CREATE VIRTUAL RELATIONSHIP X IN vi FROM Alarm(ne) WHERE sev = ne TO Port(tid)', 'expected a constant');
SELECT pg_temp.refused('CREATE VIRTUAL RELATIONSHIP X IN vi FROM Alarm(ne) TO Port(tid) OR FROM Part(up_a) TO Part(id)', 'one pair of node types');
DO $$ BEGIN
    BEGIN PERFORM og_create_virtual_join('vi', 'X', 'Alarm', 'Port', '[{"on": [["ne", "tid"]], "from": [{"prop": "sev", "op": "= 1 OR 1", "values": ["1"]}]}]');
    EXCEPTION WHEN OTHERS THEN IF SQLERRM !~ 'is not one of' THEN RAISE; END IF; RETURN; END;
    RAISE EXCEPTION 'an operator that is none was accepted';
END $$;
-- An engine from before `joins` reads the two columns alone. They name no property then, and it finds no
-- rows: with a copy of the first pair it had those of a part of the join.
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM og_catalog.virtual_rel v WHERE v.joins IS NOT NULL AND (v.src_prop ~ '^\w+$' AND v.dst_prop ~ '^\w+$')) THEN
        RAISE EXCEPTION 'a relationship of several joins looks like one pair of properties';
    END IF;
END $$;
-- One is redefined as the other, and dropped.
SET client_min_messages = warning;
SELECT count(*) AS a FROM og_fabric('CREATE VIRTUAL RELATIONSHIP UPS IN vi FROM Alarm(ne) TO Port(tid)') \gset
SELECT 1 / (count(*) = (SELECT count(*) FROM src.alarm a JOIN src.port p ON a.ne = p.tid))::int AS ok FROM og_cypher('vi', 'MATCH (a:Alarm)-[:UPS]->(p:Port) RETURN a.id AS a');
SELECT 1 / (joins IS NULL)::int AS ok FROM og_catalog.virtual_rel v JOIN og_catalog.type t USING (type_id) JOIN og_catalog.graph g USING (graph_id) WHERE t.name = 'UPS' AND g.name = 'vi';
SELECT count(*) AS a FROM og_fabric('DROP VIRTUAL RELATIONSHIP EITHER IN vi') \gset
-- A database from before the column: what one pair says works as it did.
ALTER EXTENSION ontological DROP FUNCTION og_create_virtual_join(text, text, text, text, jsonb);
DROP FUNCTION og_create_virtual_join(text, text, text, text, jsonb);
DELETE FROM og_catalog.virtual_rel WHERE joins IS NOT NULL;
ALTER TABLE og_catalog.virtual_rel DROP COLUMN joins;
SELECT count(*) AS a FROM og_fabric('CREATE VIRTUAL RELATIONSHIP PLAIN IN vi FROM Part(up_a) TO Part(id)') \gset
SELECT 1 / (count(*) = (SELECT count(*) FROM src.part a JOIN src.part b ON a.up_a = b.id))::int AS ok FROM og_cypher('vi', 'MATCH (a:Part)-[:PLAIN]->(b:Part) RETURN a.id AS a');
SELECT 1 / (count(*) = 1)::int AS ok FROM og_fabric('SHOW VIRTUAL RELATIONSHIPS IN vi') r WHERE r = '{"relationship": "PLAIN", "from": "Part.up_a", "to": "Part.id"}';
SELECT 'OG_TEST_END';
