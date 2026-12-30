-- The data fabric's statements against every connector engine (scripts/test-connectors.sh):
-- CREATE DATASOURCE … WITH ENGINE, SHOW TABLES, SHOW COLUMNS, a virtual node per source read
-- through Cypher, a virtual relationship across two sources, REFRESH and DROP.
-- psql variables: pw (test password), tsport (TimescaleDB's port), mspw (SQL Server's), sqlite (the SQLite file), sfkey (Snowflake PKCS#8 key).
\set ON_ERROR_STOP 1
\timing on
SET timezone = 'UTC';
SELECT og_create_graph('conn') WHERE NOT EXISTS (SELECT 1 FROM og_catalog.graph WHERE name = 'conn');

SELECT og_fabric('CREATE DATASOURCE t_lite WITH ENGINE = ''sqlite'', PARAMETERS = {"database": "' || :'sqlite' || '"}');
SELECT og_fabric('CREATE DATASOURCE t_ts WITH ENGINE = ''timescaledb'', PARAMETERS = {"host": "127.0.0.1", "port": ' || :'tsport' || ', "database": "telemetry", "schema": "metrics", "user": "postgres", "password": "' || :'pw' || '"}');
SELECT og_fabric('CREATE DATASOURCE t_mongo WITH ENGINE = ''mongodb'', PARAMETERS = {"host": "127.0.0.1", "port": 27018, "database": "plant", "user": "root", "password": "' || :'pw' || '"}');
SELECT og_fabric('CREATE DATASOURCE t_influx WITH ENGINE = ''influxdb'', PARAMETERS = {"host": "127.0.0.1", "port": 18087, "database": "telemetry", "user": "token", "password": "tok' || :'pw' || '"}');
SELECT og_fabric('CREATE DATASOURCE t_ch WITH ENGINE = ''clickhouse'', PARAMETERS = {"host": "127.0.0.1", "port": 18123, "database": "plant", "user": "fabric", "password": "' || :'pw' || '"}');
SELECT og_fabric('CREATE DATASOURCE t_es WITH ENGINE = ''elasticsearch'', PARAMETERS = {"host": "127.0.0.1", "port": 19200, "index": "*", "user": "elastic", "password": "' || :'pw' || '"}');
SELECT og_fabric('CREATE DATASOURCE t_os WITH ENGINE = ''opensearch'', PARAMETERS = {"host": "127.0.0.1", "port": 19201, "index": "equipment-*", "tls_verify": "false", "user": "admin", "password": "Os' || :'pw' || 'Aa1!"}');
SELECT og_fabric('CREATE DATASOURCE t_bq WITH ENGINE = ''bigquery'', PARAMETERS = {"host": "127.0.0.1", "port": 19050, "project": "testproj", "dataset": "plant"}');
SELECT og_fabric('CREATE DATASOURCE t_my WITH ENGINE = ''mysql'', PARAMETERS = {"host": "127.0.0.1", "port": 13306, "database": "plant", "user": "root", "password": "' || :'pw' || '"}');
SELECT og_fabric('CREATE DATASOURCE t_mdb WITH ENGINE = ''mariadb'', PARAMETERS = {"host": "127.0.0.1", "port": 13307, "database": "plant", "user": "root", "password": "' || :'pw' || '"}');
SELECT og_fabric('CREATE DATASOURCE t_ms WITH ENGINE = ''sqlserver'', PARAMETERS = {"host": "127.0.0.1", "port": 11433, "database": "plant", "schema": "dbo", "user": "sa", "password": "Ms' || :'pw' || 'Aa1!"}');
SELECT og_fabric('CREATE DATASOURCE t_sf WITH ENGINE = ''snowflake'', PARAMETERS = {"host": "http://127.0.0.1:19443", "account": "myorg-acct1", "warehouse": "compute_wh", "database": "plant", "schema": "public", "user": "svc_fabric", "password": ' || to_json(:'sfkey'::text)::text || '}');

SELECT * FROM og_fabric('SHOW DATASOURCES') r;
SELECT * FROM og_fabric('SHOW TABLES FROM t_ch') r;
SELECT * FROM og_fabric('SHOW COLUMNS FROM t_es.equipment_2024') r;

-- a virtual node per source, read through Cypher
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE LiteEquipment FROM t_lite.equipment KEY id PROPERTIES (id, name, site, capacity)');
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE TsPower FROM t_ts.power KEY time PROPERTIES (time, device, kw, status)');
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE MongoEquipment FROM t_mongo.equipment KEY _id PROPERTIES (_id AS id, name, site, capacity)');
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE InfluxPower FROM t_influx.power KEY time PROPERTIES (time, device, site, kw, status)');
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE ChEquipment FROM t_ch.equipment KEY id PROPERTIES (id, name, site, capacity, updated_at)');
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE ChReading FROM t_ch.reading KEY ts PROPERTIES (equipment_id, ts, value)');
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE EsEquipment FROM t_es.equipment_2024 KEY id PROPERTIES (id, name, site, host_name, memo)');
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE OsEquipment FROM t_os.equipment_2024 KEY id PROPERTIES (id, name, site)');
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE BqEquipment FROM t_bq.equipment KEY id PROPERTIES (id, name, site, installed)');
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE MyEquipment FROM t_my.equipment KEY id PROPERTIES (id, name, site, kind, capacity, updated_at)');
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE MdbReading FROM t_mdb.reading KEY ts PROPERTIES (equipment_id, ts, value, note)');
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE MsEquipment FROM t_ms.equipment KEY id PROPERTIES (id, name, site, capacity, updated_at, memo)');
SELECT og_cypher('conn', 'CREATE VIRTUAL NODE SfEquipment FROM t_sf.equipment KEY id PROPERTIES (id, name, site, capacity)');

SELECT * FROM og_cypher('conn', 'MATCH (e:LiteEquipment) WHERE e.site = ''서울'' RETURN e.name ORDER BY e.name') r;
SELECT * FROM og_cypher('conn', 'MATCH (p:TsPower) WHERE p.device = ''tr-a'' AND p.status = ''점검'' RETURN count(p) AS n') r;
SELECT * FROM og_cypher('conn', 'MATCH (e:MongoEquipment) WHERE e.capacity > 500 RETURN e.name ORDER BY e.name') r;
SELECT * FROM og_cypher('conn', 'MATCH (p:InfluxPower) WHERE p.device = ''sw-03'' AND p.kw > 14990 RETURN p.kw ORDER BY p.kw') r;
SELECT * FROM og_cypher('conn', 'MATCH (e:ChEquipment) WHERE e.name STARTS WITH ''변압'' RETURN e.name, e.capacity ORDER BY e.name') r;
SELECT * FROM og_cypher('conn', 'MATCH (e:EsEquipment) WHERE e.host_name = ''tr-b'' RETURN e.name, e.memo') r;
SELECT * FROM og_cypher('conn', 'MATCH (e:OsEquipment) RETURN count(e) AS n') r;
SELECT * FROM og_cypher('conn', 'MATCH (e:BqEquipment) WHERE e.installed < date(''2024-01-01'') RETURN e.name ORDER BY e.name') r;
SELECT * FROM og_cypher('conn', 'MATCH (e:SfEquipment) WHERE e.site = ''서울'' RETURN e.name ORDER BY e.name') r;

-- `_` in STARTS WITH / ENDS WITH is a character at every source: 'ups_04' is found, and 'Switch-03' does
-- not end with '_03' (LIKE escapes differ: SQLite, Snowflake and Elasticsearch have none by default)
DO $$
DECLARE l text; n text;
BEGIN
  FOREACH l IN ARRAY ARRAY['Lite', 'Mongo', 'Ch', 'Es', 'Os', 'Bq', 'My', 'Ms', 'Sf'] LOOP
    SELECT string_agg(r ->> 'n', ',') INTO n FROM og_cypher('conn', format('MATCH (e:%sEquipment) WHERE e.name STARTS WITH ''ups_'' RETURN e.name AS n', l)) r;
    IF n IS DISTINCT FROM 'ups_04' THEN RAISE EXCEPTION '%: STARTS WITH ups_ → %', l, n; END IF;
    SELECT string_agg(r ->> 'n', ',') INTO n FROM og_cypher('conn', format('MATCH (e:%sEquipment) WHERE e.name ENDS WITH ''_03'' RETURN e.name AS n', l)) r;
    IF n IS NOT NULL THEN RAISE EXCEPTION '%: ENDS WITH _03 → %', l, n; END IF;
  END LOOP;
  SELECT string_agg(name, ',') INTO n FROM t_mdb.equipment WHERE name LIKE 'ups\_%' OR name LIKE '%\_03';
  IF n IS DISTINCT FROM 'ups_04' THEN RAISE EXCEPTION 'mariadb: %', n; END IF;
END $$;

-- MySQL types PostgreSQL has no name for (YEAR, SET, TINYBLOB) and SQL Server's legacy DATETIME
SELECT made, tags, thumb, big FROM t_my.equipment WHERE id = 1;
SELECT made, tags, thumb FROM t_mdb.equipment WHERE id = 1;
SELECT legacy_at, small_at, shift, guid FROM t_ms.equipment WHERE id = 1;

-- MySQL's and SQL Server's collations ignore case and trailing spaces; the fabric's answers do not
SELECT * FROM og_cypher('conn', 'MATCH (e:MyEquipment) WHERE e.name = ''Switch-03'' RETURN e.name, e.kind') r;
SELECT * FROM og_cypher('conn', 'MATCH (e:MsEquipment) WHERE e.site = ''서울'' RETURN e.name, e.updated_at ORDER BY e.name') r;
SELECT * FROM og_cypher('conn', 'MATCH (r:MdbReading) WHERE r.note = ''점검'' RETURN r.equipment_id AS id, count(r) AS n ORDER BY id') r;

-- sorted and grouped by a numeric(10,2) column read as numeric: such a key has no collation, and
-- reading the name of none ended the server process (fdw/vendor/supabase-wrappers-0.2.4.patch, sort.rs)
DO $$
DECLARE got text;
BEGIN
  EXECUTE (SELECT format('CREATE FOREIGN TABLE decimals (id bigint, capacity numeric(10,2)) SERVER %I OPTIONS (table ''equipment'')', foreign_server_name)
             FROM information_schema.foreign_tables WHERE (foreign_table_schema, foreign_table_name) = ('t_lite', 'equipment'));
  SELECT string_agg(i::text, ' ') INTO got FROM (SELECT id AS i FROM decimals ORDER BY capacity::numeric DESC NULLS LAST LIMIT 2) x;
  IF got <> '1 2' THEN RAISE EXCEPTION 'sorted by a decimal: %', got; END IF;
  SELECT string_agg(round(c, 2) || ':' || n, ' ' ORDER BY c) INTO got FROM (SELECT capacity::numeric AS c, count(*) AS n FROM decimals WHERE id < 4 GROUP BY 1) x;
  IF got <> '120.25:1 900.00:1 1500.50:1' THEN RAISE EXCEPTION 'grouped by a decimal: %', got; END IF;
END $$;
DROP FOREIGN TABLE decimals;
-- across sources: ClickHouse readings → SQLite equipment
SELECT og_cypher('conn', 'CREATE VIRTUAL RELATIONSHIP READING_OF FROM ChReading(equipment_id) TO LiteEquipment(id)');
SELECT * FROM og_cypher('conn', 'MATCH (r:ChReading)-[:READING_OF]->(e:LiteEquipment) WHERE r.ts < datetime(''2024-06-01T00:10:00Z'') RETURN e.name, count(r) AS n ORDER BY e.name') r;

SELECT og_fabric('REFRESH DATASOURCE t_ch');
SELECT og_cypher('conn', 'DROP VIRTUAL RELATIONSHIP READING_OF');
SELECT og_cypher('conn', 'DROP VIRTUAL NODE ' || l) FROM unnest(ARRAY['LiteEquipment', 'TsPower', 'MongoEquipment', 'InfluxPower', 'ChEquipment', 'ChReading', 'EsEquipment', 'OsEquipment', 'BqEquipment', 'SfEquipment', 'MyEquipment', 'MdbReading', 'MsEquipment']) l;
SELECT og_fabric('DROP DATASOURCE ' || d) FROM unnest(ARRAY['t_lite', 't_ts', 't_mongo', 't_influx', 't_ch', 't_es', 't_os', 't_bq', 't_sf', 't_my', 't_mdb', 't_ms']) d;

-- og_connectors' MySQL and SQL Server wrappers (the engine's choice on every OS) directly
CREATE SERVER og_my FOREIGN DATA WRAPPER og_mysql_fdw OPTIONS (host '127.0.0.1', port '13306');
CREATE USER MAPPING FOR PUBLIC SERVER og_my OPTIONS (username 'root', password :'pw');
CREATE SERVER og_ms FOREIGN DATA WRAPPER og_sqlserver_fdw OPTIONS (servername '127.0.0.1', port '11433', database 'plant');
CREATE USER MAPPING FOR PUBLIC SERVER og_ms OPTIONS (username 'sa', password :'mspw');
CREATE SCHEMA og_my; CREATE SCHEMA og_ms;
IMPORT FOREIGN SCHEMA plant FROM SERVER og_my INTO og_my;
IMPORT FOREIGN SCHEMA dbo FROM SERVER og_ms INTO og_ms;
SELECT 1 / (count(*) = 1)::int AS my_exact_text FROM og_my.equipment WHERE name = 'Switch-03';
SELECT 1 / (count(*) = 2)::int AS ms_exact_text FROM og_ms.equipment WHERE site = '서울';
SELECT count(*), sum(value), avg(value) FROM og_my.reading;
SELECT count(*), sum(value), avg(value) FROM og_ms.reading;
SELECT e.name, count(*) FROM og_ms.equipment e JOIN og_my.reading r ON r.equipment_id = e.id WHERE r.ts < '2024-06-01 01:00' GROUP BY 1 ORDER BY 1;
-- joins of one source go to it as one statement (og_connectors.pushdown): the same rows as joining here
CREATE FUNCTION pg_temp.same(q text) RETURNS text LANGUAGE plpgsql AS $$
DECLARE d bigint; plan text := ''; l text;
BEGIN
  SET LOCAL og_connectors.pushdown = on;
  FOR l IN EXECUTE 'EXPLAIN (VERBOSE, COSTS OFF) ' || q LOOP plan := plan || l; END LOOP;
  EXECUTE 'CREATE TEMP TABLE r_on AS ' || q;
  SET LOCAL og_connectors.pushdown = off;
  EXECUTE 'CREATE TEMP TABLE r_off AS ' || q;
  SELECT count(*) INTO d FROM ((TABLE r_on EXCEPT ALL TABLE r_off) UNION ALL (TABLE r_off EXCEPT ALL TABLE r_on)) x;
  DROP TABLE r_on; DROP TABLE r_off;
  IF d <> 0 THEN RAISE EXCEPTION 'pushed join differs: %', q; END IF;
  RETURN CASE WHEN plan LIKE '%Remote SQL%' THEN 'pushed, same rows' ELSE 'not pushed' END;
END $$;
SELECT left(q, 70) AS query, pg_temp.same(q) FROM (VALUES
 ($q$SELECT e.name, count(*), sum(r.value) FROM og_my.equipment e JOIN og_my.reading r ON r.equipment_id = e.id GROUP BY e.name$q$),
 ($q$SELECT e.name, r.ts FROM og_my.equipment e JOIN og_my.reading r ON r.equipment_id = e.id WHERE e.site = '서울' AND r.ts < '2024-06-01 01:00'$q$),
 ($q$SELECT e.name, r.note FROM og_my.equipment e LEFT JOIN og_my.reading r ON r.equipment_id = e.id AND r.note = '점검' AND r.ts < '2024-06-02'$q$),
 ($q$SELECT e.name FROM og_my.equipment e WHERE NOT EXISTS (SELECT 1 FROM og_my.reading r WHERE r.equipment_id = e.id AND r.value > 49990)$q$),
 ($q$SELECT e.name, r.ts FROM og_my.equipment e JOIN og_my.reading r ON r.equipment_id = e.id ORDER BY r.ts DESC LIMIT 7$q$),
 ($q$SELECT e.site, count(*), sum(r.value) FROM og_ms.equipment e JOIN og_ms.reading r ON r.equipment_id = e.id GROUP BY e.site$q$),
 ($q$SELECT a.name AS an, b.name AS bn FROM og_ms.equipment a FULL JOIN og_ms.equipment b ON a.name = b.name$q$),
 ($q$SELECT e.name, r.ts, r.value FROM og_ms.equipment e JOIN og_ms.reading r ON r.equipment_id = e.id ORDER BY r.ts DESC NULLS LAST LIMIT 5$q$)
) v(q);
DROP SCHEMA og_my CASCADE; DROP SCHEMA og_ms CASCADE; DROP SERVER og_my CASCADE; DROP SERVER og_ms CASCADE;
SELECT 'connectors: all statements passed' AS result;
