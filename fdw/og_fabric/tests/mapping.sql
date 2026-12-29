-- Mappings: put, read back, replace, drop; names spelled as the source has them; what does not fit is
-- reported and comes right by itself. Tables of this database stand in for a datasource's: a mapping is
-- by name and does not ask whether a table is a foreign one. Run by scripts/test-og-fabric.sh, on a new
-- installation and on one upgraded from 0.1.0. psql variable `create`: the statement that makes the extension.
\set ON_ERROR_STOP on
\set QUIET on
SET client_min_messages = error;
\o /dev/null
:create

CREATE FUNCTION pg_temp.refused(stmt text, part text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN
        EXECUTE stmt;
    EXCEPTION WHEN OTHERS THEN
        IF position(part IN SQLERRM) = 0 THEN
            RAISE EXCEPTION 'refused, but not as expected: % — wanted «%» in «%»', stmt, part, SQLERRM;
        END IF;
        RETURN;
    END;
    RAISE EXCEPTION 'should have been refused: %', stmt;
END $$;
CREATE FUNCTION pg_temp.eq(what text, got anyelement, want anyelement) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF got IS DISTINCT FROM want THEN RAISE EXCEPTION '%: got %, expected %', what, got, want; END IF;
END $$;
CREATE FUNCTION pg_temp.issues(id text) RETURNS text LANGUAGE sql AS $$
    SELECT coalesce(string_agg(concat_ws(' ', name, problem, nullif(detail, '')), '; ' ORDER BY name COLLATE "C", problem, detail), '')
      FROM fabric.mapping_issue WHERE mapping = id
$$;

SELECT pg_temp.eq('version', (SELECT extversion FROM pg_extension WHERE extname = 'og_fabric'), '0.2.0');

CREATE SCHEMA net;
CREATE TABLE net.tb_port ("EQP_ID" int, "SLOT_NO" int, "PORT_NO" int, owner_nm text, use_yn text);
CREATE TABLE net.tb_slot ("EQP_ID" int, "SLOT_NO" int);
CREATE TABLE net."TB_NODE" (id int, "Name" text, name text);     -- mixed case; two columns that differ by case only
CREATE TABLE net.dup (a int); CREATE TABLE net."Dup" (a int);     -- two tables that do
CREATE SCHEMA og_ext_net__gis; CREATE TABLE og_ext_net__gis.tb_node (gid int);  -- a single import from another schema
CREATE VIEW net.v_port AS SELECT "EQP_ID", "PORT_NO" FROM net.tb_port;

CREATE TEMP TABLE doc AS SELECT $j${"format": 1, "mapping": "m1", "name": "선로", "revision": "100.5",
 "classes": [
  {"class": "Port", "datasource": "net", "schema": "net", "table": "TB_PORT", "keys": ["eqp_id", "slot_no", "port_no"], "label_property": "portNo",
   "conditions": [{"column": "USE_YN", "op": "=", "value": "Y", "value_type": "string"}],
   "properties": [{"property": "portNo", "column": "port_no", "type": "integer"}, {"property": "담당자", "column": "OWNER_NM", "type": "string", "pii": true}]},
  {"class": "Slot", "datasource": "net", "schema": "net", "table": "tb_slot", "keys": ["EQP_ID", "SLOT_NO"], "properties": [{"property": "slotNo", "column": "SLOT_NO", "type": "integer"}]},
  {"class": "Node", "datasource": "net", "schema": "", "table": "tb_node", "keys": ["ID"], "properties": [{"property": "a", "column": "Name"}, {"property": "b", "column": "NAME"}]}],
 "relations": [
  {"relation": "IN_SLOT", "from": "Port", "to": "Slot", "joins": [{"on": [["eqp_id", "eqp_id"], ["slot_no", "slot_no"]]}]},
  {"relation": "ENDS_AT", "from": "Port", "to": "Node", "joins": [{"on": [["eqp_id", "id"]], "condition": "use_yn = 'Y'"}, {"on": [["slot_no", "id"]], "remark": "값을 변환해야 함"}]},
  {"relation": "NEAR", "from": "Node", "to": "Node", "joins": []},
  {"relation": "SOMEHOW", "from": "Slot", "to": "Node", "joins": [{"on": [], "remark": "짝을 정할 수 없음"}]}]}$j$::jsonb AS d;

-- stored: counts, the source's spelling, what does not fit
CREATE TEMP TABLE said AS SELECT fabric.put_mapping(d) AS r FROM doc;
SELECT pg_temp.eq('counts', (SELECT concat_ws(' ', r->>'classes', r->>'properties', r->>'relations') FROM said), '3 5 4');
SELECT pg_temp.eq('table spelled', (SELECT string_agg(source_table, ' ' ORDER BY class) FROM fabric.mapped_class), 'TB_NODE tb_port tb_slot');
SELECT pg_temp.eq('keys spelled, in order', (SELECT key_columns::text FROM fabric.mapped_class WHERE class = 'Port'), '{EQP_ID,SLOT_NO,PORT_NO}');
SELECT pg_temp.eq('condition spelled', (SELECT conditions->0->>'column' FROM fabric.mapped_class WHERE class = 'Port'), 'use_yn');
SELECT pg_temp.eq('pii kept', (SELECT string_agg(property, ',') FROM fabric.mapped_property WHERE pii), '담당자');
SELECT pg_temp.eq('composite join', (SELECT from_columns::text || to_columns::text FROM fabric.mapped_relation WHERE relation = 'IN_SLOT'), '{EQP_ID,SLOT_NO}{EQP_ID,SLOT_NO}');
SELECT pg_temp.eq('either-or join', (SELECT string_agg(alternative || from_columns[1] || to_columns[1], ' ' ORDER BY alternative) FROM fabric.mapped_relation WHERE relation = 'ENDS_AT'), '1EQP_IDid 2SLOT_NOid');
SELECT pg_temp.eq('issues', pg_temp.issues('m1'), 'ENDS_AT (Port → Node) join_unclear 값을 변환해야 함; NEAR (Node → Node) no_join; Node column_missing NAME; SOMEHOW (Slot → Node) join_unclear 짝을 정할 수 없음');
SELECT pg_temp.eq('issues reported', (SELECT jsonb_array_length(r->'issues') FROM said), 4);

-- read back, and put again as read: nothing changes
SELECT pg_temp.eq('document', (SELECT concat_ws(' ', x->>'revision', x->>'name', jsonb_array_length(x->'classes'), x->'relations'->0->'joins') FROM fabric.mapping_document('m1') x),
    '100.5 선로 3 [{"on": [["EQP_ID", "id"]], "remark": "", "condition": "use_yn = ''Y''"}, {"on": [["SLOT_NO", "id"]], "remark": "값을 변환해야 함", "condition": ""}]');
CREATE TEMP TABLE before AS SELECT fabric.mapping_document('m1') AS d;
SELECT fabric.put_mapping(d) FROM before;
SELECT pg_temp.eq('round trip', fabric.mapping_document('m1'), (SELECT d FROM before));
SELECT pg_temp.eq('no such document', fabric.mapping_document('none'), NULL::jsonb);

-- a table goes and comes back; the mapping is untouched
ALTER TABLE net.tb_slot RENAME TO away;
SELECT pg_temp.eq('table gone', pg_temp.issues('m1'), 'ENDS_AT (Port → Node) join_unclear 값을 변환해야 함; NEAR (Node → Node) no_join; Node column_missing NAME; SOMEHOW (Slot → Node) join_unclear 짝을 정할 수 없음; Slot table_missing net.tb_slot');
ALTER TABLE net.away RENAME TO tb_slot;
ALTER TABLE net.tb_slot RENAME "SLOT_NO" TO slot2;
SELECT pg_temp.eq('column gone', pg_temp.issues('m1'),
    'ENDS_AT (Port → Node) join_unclear 값을 변환해야 함; IN_SLOT (Port → Slot) column_missing Slot.SLOT_NO; NEAR (Node → Node) no_join; Node column_missing NAME; SOMEHOW (Slot → Node) join_unclear 짝을 정할 수 없음; Slot column_missing SLOT_NO; Slot key_missing SLOT_NO');
ALTER TABLE net.tb_slot RENAME slot2 TO "SLOT_NO";

-- which table: the datasource's own, a single import by its schema, a view; not one of two
SELECT pg_temp.eq('own', fabric.find_table('net', 'net', 'tb_node')::text, 'net."TB_NODE"');
SELECT pg_temp.eq('imported', fabric.find_table('net', 'gis', 'tb_node')::text, 'og_ext_net__gis.tb_node');
SELECT pg_temp.eq('view', fabric.find_table('net', '', 'v_port')::text, 'net.v_port');
SELECT pg_temp.eq('exact of two', fabric.find_table('net', '', 'Dup')::text, 'net."Dup"');
SELECT pg_temp.eq('either of two', fabric.find_table('net', '', 'DUP')::text, NULL::text);
SELECT pg_temp.eq('no such datasource', fabric.find_table('nets', '', 'dup')::text, NULL::text);

-- replaced whole; another mapping is left alone; dropped
SELECT fabric.put_mapping('{"format": 1, "mapping": "m2", "revision": "1", "classes": [{"class": "Slot", "datasource": "gone", "table": "t", "keys": []}]}');
SELECT pg_temp.eq('nothing of it is here', pg_temp.issues('m2'), 'Slot no_key; Slot table_missing gone.t');
SELECT fabric.put_mapping(jsonb_set(jsonb_set(d, '{classes}', jsonb_build_array(d->'classes'->1)), '{relations}', '[]') || '{"revision": "101"}') FROM doc;
SELECT pg_temp.eq('replaced', (SELECT string_agg(concat_ws(' ', m.mapping, m.revision, c.class), '; ' ORDER BY m.mapping) FROM fabric.mapping m JOIN fabric.mapped_class c USING (mapping)), 'm1 101 Slot; m2 1 Slot');
SELECT pg_temp.eq('relations replaced', (SELECT count(*) FROM fabric.mapped_relation), 0::bigint);
SELECT pg_temp.eq('dropped', fabric.drop_mapping('m2'), true);
SELECT pg_temp.eq('dropped once', fabric.drop_mapping('m2'), false);
SELECT pg_temp.eq('left', (SELECT string_agg(DISTINCT mapping, ',') FROM fabric.mapped_class), 'm1');

-- not a mapping: refused, and what was there stays
SELECT pg_temp.refused($$SELECT fabric.put_mapping('[]')$$, 'not a mapping');
SELECT pg_temp.refused($$SELECT fabric.put_mapping(NULL)$$, 'not a mapping');
SELECT pg_temp.refused($$SELECT fabric.put_mapping('{"format": 1, "mapping": "m1"}')$$, 'not a mapping');
SELECT pg_temp.refused($$SELECT fabric.put_mapping('{"format": 2, "mapping": "m1", "revision": "9"}')$$, 'format 2 is not known');
SELECT pg_temp.refused($$SELECT fabric.put_mapping('{"format": 1, "mapping": "m1", "revision": "9", "classes": [{"class": "X", "table": "t"}]}')$$, 'lacks its class, datasource or table');
SELECT pg_temp.refused($$SELECT fabric.put_mapping('{"format": 1, "mapping": "m1", "revision": "9", "classes": [
    {"class": "X", "datasource": "net", "table": "dup", "properties": [{"property": "p", "column": "a"}, {"property": "p", "column": "a"}]}]}')$$, 'duplicate key');
SELECT pg_temp.eq('unchanged', (SELECT revision FROM fabric.mapping WHERE mapping = 'm1'), '101');

-- what changed is recorded; another role neither reads nor writes
SELECT pg_temp.eq('audit', (SELECT string_agg(statement, '; ' ORDER BY audit_id) FROM fabric.audit),
    $$PUT MAPPING m1 REVISION '100.5'; PUT MAPPING m1 REVISION '100.5'; PUT MAPPING m2 REVISION '1'; PUT MAPPING m1 REVISION '101'; DROP MAPPING m2$$);
BEGIN;
CREATE ROLE onlooker_mapping; GRANT USAGE ON SCHEMA fabric TO onlooker_mapping; SET LOCAL ROLE onlooker_mapping;
SELECT pg_temp.refused($$SELECT fabric.put_mapping('{}')$$, 'permission denied');
SELECT pg_temp.refused($$SELECT fabric.drop_mapping('m1')$$, 'permission denied');
SELECT pg_temp.refused($$SELECT * FROM fabric.mapped_class$$, 'permission denied');
ROLLBACK;
SELECT fabric.put_mapping(d) FROM doc;
\echo mapping: ok
