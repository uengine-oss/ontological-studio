-- og_fabric against every connector engine, without the graph engine (scripts/test-connectors.sh --fabric):
-- register, SHOW, read with a filter, refuse a write, join across sources, refresh, drop. Every answer is
-- compared with what the seed data says. psql variables: pw, tsport, mspw, sqlite, sfkey (as in fabric-engines.sql).
\set ON_ERROR_STOP on
\set QUIET on
SET timezone = 'UTC'; SET client_min_messages = error;
CREATE EXTENSION og_fabric;
SELECT jsonb_build_object('pw', :'pw', 'tsport', :'tsport', 'mspw', :'mspw', 'ospw', 'Os' || :'pw' || 'Aa1!', 'token', 'tok' || :'pw', 'file', :'sqlite', 'sfkey', :'sfkey') AS params \gset
CREATE TEMP TABLE want (ds text PRIMARY KEY, engine text, settings text, probe text, sql text, answer text, create_ms int, read_ms int, refusals text);
INSERT INTO want VALUES
 ('t_lite', 'sqlite', 'database: $file', 'equipment', 'SELECT string_agg(name, '','' ORDER BY id) FROM t_lite.equipment WHERE site = ''서울''', '변압기 A,Switch-03'),
 ('t_ts', 'timescaledb', 'host: "127.0.0.1", port: $tsport, database: "telemetry", schema: "metrics", user: "postgres", password: $pw', 'power', 'SELECT count(*) FROM t_ts.power WHERE device = ''tr-a'' AND status = ''점검''', '6667'),
 ('t_mongo', 'mongodb', 'host: "127.0.0.1", port: 27018, database: "plant", user: "root", password: $pw', 'equipment', 'SELECT string_agg(name, '','' ORDER BY name) FROM t_mongo.equipment WHERE capacity > 500', '변압기 A,변압기 B'),
 ('t_influx', 'influxdb', 'host: "127.0.0.1", port: 18087, database: "telemetry", user: "token", password: $token', 'power', 'SELECT count(*) FROM t_influx.power WHERE device = ''sw-03'' AND kw > 14990', '7'),
 ('t_ch', 'clickhouse', 'host: "127.0.0.1", port: 18123, database: "plant", user: "fabric", password: $pw', 'reading', 'SELECT count(*) FROM t_ch.reading', '1000000'),
 ('t_es', 'elasticsearch', 'host: "127.0.0.1", port: 19200, index: "*", user: "elastic", password: $pw', 'equipment_2024', 'SELECT name FROM t_es.equipment_2024 WHERE host_name = ''tr-b''', '변압기 B'),
 ('t_os', 'opensearch', 'host: "127.0.0.1", port: 19201, index: "equipment-*", tls_verify: "false", user: "admin", password: $ospw', 'equipment_2024', 'SELECT count(*) FROM t_os.equipment_2024', '4'),
 ('t_bq', 'bigquery', 'host: "127.0.0.1", port: 19050, project: "testproj", dataset: "plant"', 'equipment', 'SELECT string_agg(name, '','' ORDER BY id) FROM t_bq.equipment WHERE installed < ''2024-01-01''', '변압기 B,Switch-03'),
 ('t_my', 'mysql', 'host: "127.0.0.1", port: 13306, database: "plant", user: "root", password: $pw', 'equipment', 'SELECT string_agg(id::text, '','') FROM t_my.equipment WHERE name = ''Switch-03''', '3'),
 ('t_mdb', 'mariadb', 'host: "127.0.0.1", port: 13307, database: "plant", user: "root", password: $pw', 'reading', 'SELECT count(*) FROM t_mdb.reading WHERE note = ''점검''', '14286'),
 ('t_ms', 'sqlserver', 'host: "127.0.0.1", port: 11433, database: "plant", schema: "dbo", user: "sa", password: $mspw', 'equipment', 'SELECT string_agg(name, '','' ORDER BY id) FROM t_ms.equipment WHERE site = ''서울''', '변압기 A,Switch-03'),
 ('t_sf', 'snowflake', 'host: "http://127.0.0.1:19443", account: "myorg-acct1", warehouse: "compute_wh", database: "plant", schema: "public", user: "svc_fabric", password: $sfkey', 'equipment', 'SELECT string_agg(name, '','' ORDER BY name) FROM t_sf.equipment WHERE site = ''서울''', 'Switch-03,변압기 A'),
 ('t_ora', 'oracle', 'host: "127.0.0.1", port: 15210, service: "FREEPDB1", schema: "QMS", user: "qms", password: $pw', 'inspection', 'SELECT insp_id || '' '' || note FROM t_ora.inspection WHERE result = ''FAIL''', 'IQ-0903 납땜 불량');

CREATE PROCEDURE pg_temp.check_source(w want, params jsonb) LANGUAGE plpgsql AS $$
DECLARE t0 timestamptz := clock_timestamp(); t1 timestamptz; got text; n int; op text; col text; done bool;
BEGIN
    PERFORM fabric.run(format('CREATE DATASOURCE %s WITH ENGINE = %L, PARAMETERS = {%s}', w.ds, w.engine, w.settings), params);
    t1 := clock_timestamp();
    EXECUTE w.sql INTO got;
    IF got IS DISTINCT FROM w.answer THEN RAISE EXCEPTION '% (%): got «%», expected «%»', w.ds, w.engine, got, w.answer; END IF;
    UPDATE want SET create_ms = extract(epoch FROM t1 - t0) * 1000, read_ms = extract(epoch FROM clock_timestamp() - t1) * 1000 WHERE ds = w.ds;
    SELECT count(*) INTO n FROM fabric.run(format('SHOW TABLES FROM %s', w.ds)) r WHERE r->>'table' = w.ds || '.' || w.probe;
    IF n <> 1 THEN RAISE EXCEPTION '%: SHOW TABLES does not list %', w.ds, w.probe; END IF;
    SELECT count(*) INTO n FROM fabric.run(format('SHOW COLUMNS FROM %s.%s', w.ds, w.probe));
    IF n < 3 THEN RAISE EXCEPTION '%: SHOW COLUMNS gives % columns', w.ds, n; END IF;
    SELECT quote_ident(r->>'column') INTO col FROM fabric.run(format('SHOW COLUMNS FROM %s.%s', w.ds, w.probe)) r LIMIT 1;
    SELECT count(*) INTO n FROM fabric.run(format('SHOW ROWS FROM %s.%s LIMIT 2', w.ds, w.probe));
    IF n <> 2 THEN RAISE EXCEPTION '%: SHOW ROWS gives % rows', w.ds, n; END IF;
    -- every kind of write is refused — by the fabric's trigger, or by a wrapper that cannot write and says so first —
    -- and the source answers as before
    FOREACH op IN ARRAY ARRAY['INSERT INTO %s.%s DEFAULT VALUES', 'UPDATE %s.%s SET ' || col || ' = NULL', 'DELETE FROM %s.%s', 'TRUNCATE %s.%s'] LOOP
        done := false;
        BEGIN
            EXECUTE format(op, w.ds, w.probe);
            done := true;
        EXCEPTION WHEN OTHERS THEN
            UPDATE want SET refusals = concat_ws(' | ', refusals, split_part(op, ' ', 1) || ': ' ||
                CASE WHEN SQLERRM LIKE '%read-only: the fabric does not write%' THEN 'fabric' ELSE SQLERRM END) WHERE ds = w.ds;
        END;
        IF done THEN RAISE EXCEPTION '%: a write was not refused: %', w.ds, op; END IF;
    END LOOP;
    EXECUTE w.sql INTO got;
    IF got IS DISTINCT FROM w.answer THEN RAISE EXCEPTION '%: the source changed: got «%»', w.ds, got; END IF;
END $$;
SELECT set_config('t.params', :'params', false) \g /dev/null
DO $$ DECLARE w want; BEGIN FOR w IN TABLE want LOOP CALL pg_temp.check_source(w, current_setting('t.params')::jsonb); END LOOP; END $$;
SELECT engine, answer, create_ms, read_ms, refusals FROM want ORDER BY engine;

\timing on
-- ClickHouse × SQLite × SQL Server × MySQL in one statement: ten readings of three machines
SELECT 1 / (string_agg(x, ' ' ORDER BY x) = 'Switch-03:3 변압기 A:4 변압기 B:3')::int AS four_sources_joined FROM (
  SELECT l.name || ':' || count(*) AS x FROM t_ch.reading r JOIN t_lite.equipment l ON l.id = r.equipment_id
    JOIN t_ms.equipment m ON m.id = l.id JOIN t_my.equipment y ON y.id = l.id
   WHERE r.ts < '2024-06-01 00:10:00+00' GROUP BY l.name) q;
\timing off
SELECT 1 / (count(*) = 13)::int AS all_listed FROM fabric.run('SHOW DATASOURCES') r WHERE (r->>'tables')::int > 0;
SELECT 1 / (count(*) = 0)::int AS no_secret_kept FROM fabric.audit a, jsonb_each_text(:'params') s
 WHERE s.key IN ('pw', 'mspw', 'ospw', 'token', 'sfkey') AND a.statement LIKE '%' || left(s.value, 60) || '%';
SELECT 1 / (r->>'result' = format('datasource t_ch: 0 new tables, %s in all', (SELECT count(*) FROM pg_foreign_table ft JOIN pg_class c ON c.oid = ft.ftrelid WHERE c.relnamespace = 't_ch'::regnamespace)))::int AS refreshed FROM fabric.run('REFRESH DATASOURCE t_ch') r;
SELECT fabric.run('DROP DATASOURCE ' || ds) FROM want \g /dev/null
SELECT 1 / ((SELECT count(*) FROM pg_foreign_table) + (SELECT count(*) FROM pg_foreign_server) + (SELECT count(*) FROM fabric.datasource) = 0)::int AS nothing_left;
SELECT 'og_fabric: ' || count(*) || ' engines, all answers right' AS result FROM want;
