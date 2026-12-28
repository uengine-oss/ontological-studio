-- og_fabric without any graph engine: datasources, statements, protection, refresh, removal.
-- The "external" database is this one, reached back through postgres_fdw, so nothing else is needed.
-- psql variable `pw`: the password of the current user (any value where the server trusts).
-- Run by scripts/test-og-fabric.sh. An assertion that fails stops the file.
\set ON_ERROR_STOP on
\set QUIET on
SET client_min_messages = error;
SELECT set_config('t.pw', :'pw', false) \g /dev/null

CREATE EXTENSION og_fabric;

-- `stmt` has to fail with a message containing `part`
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
-- CREATE DATASOURCE over the loopback; the password travels as a parameter
CREATE FUNCTION pg_temp.connect(ds text, schema text, host text DEFAULT 'localhost') RETURNS text LANGUAGE sql AS $$
    SELECT r->>'result' FROM fabric.run(format(
        'CREATE DATASOURCE %I WITH ENGINE = ''postgres'', PARAMETERS = {host: %L, port: %s, database: %L, %s user: %L, password: $pw}',
        ds, host, current_setting('port'), current_database(),
        CASE WHEN schema <> '' THEN format('schema: %L,', schema) ELSE '' END, current_user),
        jsonb_build_object('pw', current_setting('t.pw'))) r
$$;

CREATE SCHEMA src; CREATE SCHEMA other;
CREATE TYPE src.grade AS ENUM ('low', 'high');
CREATE TABLE src.supplier (code text PRIMARY KEY, name text, grade src.grade, tags text[]);
CREATE TABLE src.purchase (po_no text PRIMARY KEY, supplier_code text, amount numeric, note text);
CREATE TABLE src.item (id integer PRIMARY KEY, name text);
CREATE TABLE other.memo (memo_id text PRIMARY KEY, body text);
INSERT INTO src.supplier VALUES ('S1','에이스','high','{a,b}'), ('S2','Bolt','low',NULL);
INSERT INTO src.purchase VALUES ('P1','S1',100,'x'), ('P2','S1',300,'y'), ('P3','S2',50,'z');
INSERT INTO src.item VALUES (1,'bolt');
INSERT INTO other.memo VALUES ('M1','hello');

\echo 1. register, read, SHOW
SELECT pg_temp.eq('no graph engine here', (SELECT count(*) FROM pg_extension WHERE extname = 'ontological'), 0::bigint),
       pg_temp.eq('create', pg_temp.connect('loop', 'src'), 'datasource loop (postgres): 3 tables as loop.*') \g /dev/null
SELECT pg_temp.eq('rows', (SELECT count(*) FROM loop.supplier), 2::bigint),
       pg_temp.eq('enum column', (SELECT string_agg(code, ',') FROM loop.supplier WHERE grade = 'high'), 'S1'),
       pg_temp.eq('array column', (SELECT tags[2] FROM loop.supplier WHERE code = 'S1'), 'b'),
       pg_temp.eq('join', (SELECT sum(amount) FROM loop.purchase p JOIN loop.supplier s ON s.code = p.supplier_code WHERE s.name = '에이스'), 400::numeric) \g /dev/null
BEGIN READ ONLY;   -- SHOW writes nothing, so it runs where nothing may be written
SELECT pg_temp.eq('SHOW DATASOURCES', (SELECT jsonb_agg(r) FROM fabric.run(E'-- which?\n SHOW DATASOURCES ;') r),
                  '[{"name": "loop", "engine": "postgres", "host": "localhost", "tables": 3}]'::jsonb),
       pg_temp.eq('SHOW TABLES', (SELECT string_agg(r->>'table' || ':' || (r->>'columns'), ' ') FROM fabric.run('show tables from loop') r),
                  'loop.item:2 loop.purchase:4 loop.supplier:4'),
       pg_temp.eq('SHOW COLUMNS', (SELECT string_agg(concat_ws(' ', r->>'column', r->>'type', r->>'nullable'), ', ') FROM fabric.run('SHOW COLUMNS FROM loop.purchase') r),
                  'po_no text false, supplier_code text true, amount numeric true, note text true'),
       pg_temp.eq('SHOW ROWS', (SELECT count(*) FROM fabric.run('SHOW ROWS FROM loop.purchase LIMIT 2') r WHERE r->'row' ? 'po_no'), 2::bigint) \g /dev/null
COMMIT;

\echo 2. the source is not written to
SELECT pg_temp.refused('INSERT INTO loop.item VALUES (9, ''x'')', 'read-only'),
       pg_temp.refused('UPDATE loop.item SET name = ''x''', 'read-only'),
       pg_temp.refused('DELETE FROM loop.item', 'read-only'),
       pg_temp.refused('TRUNCATE loop.item', 'read-only') \g /dev/null

\echo 3. the password is nowhere a reader looks
SELECT pg_temp.eq('audited, blanked', (SELECT count(*) FROM fabric.audit WHERE statement LIKE 'CREATE DATASOURCE loop WITH%{…}'), 1::bigint),
       pg_temp.eq('reads not audited', (SELECT count(*) FROM fabric.audit WHERE statement ILIKE '%show%'), 0::bigint),
       pg_temp.eq('not in the catalog', (SELECT count(*) FROM fabric.datasource WHERE options ? 'password'), 0::bigint),
       pg_temp.eq('nor in the translation', position('sekret' IN fabric.translate(
           'CREATE DATASOURCE z WITH ENGINE = ''mysql'', PARAMETERS = {host: ''h'', user: ''u'', password: ''sekret''}')), 0),
       pg_temp.refused('SELECT fabric.run(''CREATE DATASOURCE z WITH ENGINE = ''''postgres'''', PARAMETERS = {password: $nope}'')', '$nope was not supplied') \g /dev/null

\echo 4. one server per connection, dropped with its last datasource only
CREATE SERVER og_src_not_ours FOREIGN DATA WRAPPER postgres_fdw;
SELECT pg_temp.connect('loop_b', 'src'), pg_temp.connect('loop_c', '') \g /dev/null
SELECT pg_temp.eq('shared server', (SELECT count(DISTINCT server_name) FROM fabric.datasource), 1::bigint),
       pg_temp.eq('single import', fabric.import_table('loop_c', 'other.memo'), 'og_ext_loop_c__other.memo') \g /dev/null
SELECT pg_temp.eq('listed under its datasource', (SELECT string_agg(r->>'table', ' ') FROM fabric.run('SHOW TABLES FROM loop_c') r), 'og_ext_loop_c__other.memo'),
       pg_temp.eq('not under another', (SELECT count(*) FROM fabric.run('SHOW TABLES FROM loop')), 3::bigint),
       pg_temp.eq('read by its short name', (SELECT r->'row'->>'body' FROM fabric.run('SHOW ROWS FROM loop_c.memo') r), 'hello'),
       pg_temp.refused('DELETE FROM og_ext_loop_c__other.memo', 'read-only'),
       pg_temp.eq('fabric.source_table says the same as SHOW TABLES', (SELECT string_agg(datasource || ' ' || relation, ',' ORDER BY datasource, relation::text) FROM fabric.source_table),
                  (SELECT string_agg(d.name || ' ' || (r->>'table'), ',' ORDER BY d.name, r->>'table') FROM fabric.datasource d, fabric.run('SHOW TABLES FROM ' || d.name) r)) \g /dev/null
SELECT fabric.run('DROP DATASOURCE loop_b'), fabric.run('DROP DATASOURCE loop_c') \g /dev/null
SELECT pg_temp.eq('others keep their server', (SELECT count(*) FROM loop.supplier), 2::bigint),
       pg_temp.eq('import schema gone', to_regnamespace('og_ext_loop_c__other')::text, NULL),
       pg_temp.eq('a server made elsewhere stays', (SELECT count(*) FROM pg_foreign_server WHERE srvname = 'og_src_not_ours'), 1::bigint) \g /dev/null

\echo 5. a datasource something reads is neither dropped nor replaced
CREATE VIEW spend AS SELECT supplier_code, sum(amount) AS total FROM loop.purchase GROUP BY 1;
CREATE VIEW top_spend AS SELECT * FROM spend WHERE total > 100;
CREATE MATERIALIZED VIEW items AS SELECT * FROM loop.item;
COMMENT ON VIEW spend IS E'node type scm.Spend\nsecond line';
SELECT pg_temp.refused('SELECT fabric.run(''DROP DATASOURCE loop'')', 'still read by public.items, public.spend (node type scm.Spend) and 1 view built on them; drop'),
       pg_temp.refused('SELECT pg_temp.connect(''loop'', ''src'')', 'replacing it would drop them'),
       pg_temp.eq('still there', (SELECT count(*) FROM top_spend), 1::bigint) \g /dev/null

\echo 6. refresh: new tables come in, lost ones are reported and nothing is removed
ALTER TABLE src.purchase DROP COLUMN amount;
DROP TABLE src.item;
CREATE TABLE src.region (code text PRIMARY KEY);
SELECT pg_temp.eq('refresh', (SELECT r->>'result' FROM fabric.run('REFRESH DATASOURCE loop') r), 'datasource loop: 1 new tables, 4 in all') \g /dev/null
SELECT pg_temp.refused('INSERT INTO loop.region VALUES (''KR'')', 'read-only'),
       pg_temp.eq('views left alone', (SELECT count(*) FROM pg_class WHERE relname IN ('spend', 'top_spend', 'items')), 3::bigint),
       pg_temp.eq('no scratch schema left', (SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'og\_refresh\_%' OR nspname = 'og_fabric_scan'), 0::bigint) \g /dev/null

\echo 7. statements that are not ours, and names that cannot be
SELECT pg_temp.refused(format('SELECT fabric.run(%L)', s), part) FROM (VALUES
    ('MATCH (n) RETURN n', 'not a datasource statement'), ('CREATE VIRTUAL NODE X FROM loop.item KEY id', 'not a datasource statement'),
    ('SHOW GRAPHS', 'not a datasource statement'), ('', 'empty statement'), ('DROP DATASOURCE', 'expected a datasource name'),
    ('DROP DATASOURCE nosuch', 'not registered'), ('SHOW TABLES FROM nosuch', 'not registered'), ('SHOW ROWS FROM loop.nosuch', 'not a table of that datasource'),
    ('SHOW ROWS FROM pg_catalog.pg_authid', 'not registered'), ('DROP DATASOURCE loop; DROP TABLE x', 'unexpected text'),
    ('DROP DATASOURCE "x'') ; DROP SCHEMA src CASCADE --"', 'not registered'),
    ('CREATE DATASOURCE fabric WITH ENGINE = ''mysql'', PARAMETERS = {"host":"h","user":"u"}', 'cannot name a datasource'),
    ('CREATE DATASOURCE z WITH ENGINE = ''cassandra'', PARAMETERS = {"host":"h"}', 'unsupported datasource engine'),
    ('CREATE DATASOURCE z WITH ENGINE = ''postgres'', PARAMETERS = {"host":"h"}', '''user'' is required'),
    ('CREATE DATASOURCE src WITH ENGINE = ''postgres'', PARAMETERS = {host: ''localhost'', port: ' || current_setting('port') || ', database: ''' ||
      current_database() || ''', schema: ''src'', user: ''' || current_user || ''', password: ''' || current_setting('t.pw') || '''}', 'already holds local tables')
) v(s, part) \g /dev/null

\echo 8. removal leaves nothing behind
DROP VIEW top_spend, spend; DROP MATERIALIZED VIEW items;
SELECT pg_temp.eq('drop', (SELECT r->>'result' FROM fabric.run('DROP DATASOURCE loop') r), 'datasource loop dropped') \g /dev/null
SELECT pg_temp.eq('schema', to_regnamespace('loop')::text, NULL),
       pg_temp.eq('foreign tables', (SELECT count(*) FROM pg_foreign_table), 0::bigint),
       pg_temp.eq('servers', (SELECT string_agg(srvname, ' ') FROM pg_foreign_server), 'og_src_not_ours'),
       pg_temp.eq('source untouched', (SELECT count(*) FROM src.supplier), 2::bigint) \g /dev/null

\echo 9. a role let in to look can look, and change nothing
SELECT pg_temp.connect('kept', 'src') \g /dev/null
CREATE ROLE og_fabric_test_reader;
SET ROLE og_fabric_test_reader;
SELECT pg_temp.refused('SELECT fabric.run(''SHOW DATASOURCES'')', 'permission denied for schema fabric') \g /dev/null
RESET ROLE;
GRANT USAGE ON SCHEMA fabric TO og_fabric_test_reader; GRANT SELECT ON fabric.datasource, fabric.source_table TO og_fabric_test_reader;
SET ROLE og_fabric_test_reader;
SELECT pg_temp.eq('sees them', (SELECT r->>'name' FROM fabric.run('SHOW DATASOURCES') r), 'kept'),
       pg_temp.eq('and their tables', (SELECT count(*) FROM fabric.source_table WHERE datasource = 'kept'), 3::bigint),
       pg_temp.refused('SELECT fabric.run(''DROP DATASOURCE kept'')', 'permission denied for function drop_datasource'),
       pg_temp.refused('SELECT fabric.run(''CREATE DATASOURCE z WITH ENGINE = ''''mysql'''', PARAMETERS = {host: ''''h'''', user: ''''u''''}'')', 'permission denied for function create_datasource'),
       pg_temp.refused('SELECT fabric.refresh_datasource(''kept'')', 'permission denied for function'),
       pg_temp.refused('SELECT count(*) FROM fabric.audit', 'permission denied for table audit') \g /dev/null
RESET ROLE;
DROP OWNED BY og_fabric_test_reader; DROP ROLE og_fabric_test_reader;

\echo 10. a dump carries the registration
\echo og_fabric: all checks passed
