#!/usr/bin/env bash
# The data fabric's connectors against real servers in Docker (127.0.0.1 only), through the engine's own
# statements (scripts/connectors/fabric-engines.sql): CREATE DATASOURCE per engine, SHOW, a virtual node per
# source read with Cypher, a relationship across two sources, REFRESH, DROP.
#
#   bash scripts/test-connectors.sh          start/seed the servers (once), then run the check
#   bash scripts/test-connectors.sh --fabric the same servers and Oracle through og_fabric alone, on a PostgreSQL without
#                                            the graph engine (scripts/test-og-fabric.sh, connectors/og-fabric-engines.sql)
#   bash scripts/test-connectors.sh --down   remove the test containers
#
# Sources: SQLite (a file), TimescaleDB, MongoDB 7, InfluxDB 2.7, ClickHouse 24.8, Elasticsearch 8,
# OpenSearch 2 (HTTPS, self-signed), BigQuery (goccy/bigquery-emulator), Snowflake (scripts/connectors/
# snowflake-mock.py: the SQL API's shape, key-pair JWT checked), MySQL 8.4, MariaDB 11.4 and SQL Server 2022
# (through og_connectors' pure-Rust wrappers when mysql_fdw/tds_fdw are absent; with them, through those).
# The check runs on a scratch PostgreSQL (port 27499, data in .cache/connectors-test) made from runtime/pg —
# the app's own database is not touched. Containers are named lite-conn-*.
# TS_PORT=<port>: TimescaleDB's port when 15433 is taken on this machine.
# TEST_PG=<prefix>: another PostgreSQL than runtime/pg for the check through the graph engine; og_fabric is
# created when it has it (an engine that leaves datasources to og_fabric needs it).
set -euo pipefail
source "$(dirname "$0")/env.sh"
TS_PORT="${TS_PORT:-15433}"
T="$CACHE/connectors-test"; C="$ROOT/scripts/connectors"; PORT=27499
NAMES="timescale mongo influx clickhouse elastic opensearch bigquery mysql mariadb mssql oracle"
FABRIC=""; [ "${1:-}" = "--fabric" ] && FABRIC=1
if [ "${1:-}" = "--down" ]; then
  for n in $NAMES; do docker rm -f "lite-conn-$n" >/dev/null 2>&1 || true; done
  [ -f "$T/pg/postmaster.pid" ] && "$PG_PREFIX/bin/pg_ctl" -D "$T/pg" stop -m fast >/dev/null 2>&1 || true
  pkill -f "snowflake-mock.py 19443" 2>/dev/null || true
  echo removed; exit 0
fi
mkdir -p "$T"
[ -f "$T/pw.env" ] || echo "PW=Cn$(openssl rand -hex 6)" > "$T/pw.env"
source "$T/pw.env"
OSPW="Os${PW}Aa1!"; MSPW="Ms${PW}Aa1!"

up() { docker ps -a --format '{{.Names}}' | grep -qx "lite-conn-$1" && { docker start "lite-conn-$1" >/dev/null; return 0; }; return 1; }
fresh=""
run() { local n=$1; shift; up "$n" || { docker run -d --name "lite-conn-$n" "$@" >/dev/null; fresh="$fresh $n"; }; }
run timescale -p "127.0.0.1:$TS_PORT:5432" -e POSTGRES_PASSWORD="$PW" -e POSTGRES_DB=telemetry timescale/timescaledb:latest-pg16
run mongo -p 127.0.0.1:27018:27017 -e MONGO_INITDB_ROOT_USERNAME=root -e MONGO_INITDB_ROOT_PASSWORD="$PW" mongo:7
run influx -p 127.0.0.1:18087:8086 -e DOCKER_INFLUXDB_INIT_MODE=setup -e DOCKER_INFLUXDB_INIT_USERNAME=admin -e DOCKER_INFLUXDB_INIT_PASSWORD="$PW" \
  -e DOCKER_INFLUXDB_INIT_ORG=og -e DOCKER_INFLUXDB_INIT_BUCKET=telemetry -e DOCKER_INFLUXDB_INIT_ADMIN_TOKEN="tok$PW" influxdb:2.7
run clickhouse -p 127.0.0.1:18123:8123 -e CLICKHOUSE_USER=fabric -e CLICKHOUSE_PASSWORD="$PW" -e CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT=1 \
  --ulimit nofile=262144:262144 clickhouse/clickhouse-server:24.8
run elastic -p 127.0.0.1:19200:9200 -e discovery.type=single-node -e ELASTIC_PASSWORD="$PW" -e xpack.security.http.ssl.enabled=false \
  -e ES_JAVA_OPTS="-Xms512m -Xmx512m" docker.elastic.co/elasticsearch/elasticsearch:8.15.3
run opensearch -p 127.0.0.1:19201:9200 -e discovery.type=single-node -e OPENSEARCH_INITIAL_ADMIN_PASSWORD="$OSPW" \
  -e OPENSEARCH_JAVA_OPTS="-Xms512m -Xmx512m" opensearchproject/opensearch:2.17.1
mkdir -p "$T/bq"; python3 "$C/seed.py" bigquery > "$T/bq/data.yaml"
run bigquery -p 127.0.0.1:19050:9050 -v "$T/bq:/work" ghcr.io/goccy/bigquery-emulator:latest --project=testproj --data-from-yaml=/work/data.yaml
run mysql -p 127.0.0.1:13306:3306 -e MYSQL_ROOT_PASSWORD="$PW" -e MYSQL_DATABASE=plant mysql:8.4
run mariadb -p 127.0.0.1:13307:3306 -e MARIADB_ROOT_PASSWORD="$PW" -e MARIADB_DATABASE=plant mariadb:11.4
run mssql -p 127.0.0.1:11433:1433 -e ACCEPT_EULA=Y -e MSSQL_SA_PASSWORD="$MSPW" mcr.microsoft.com/mssql/server:2022-latest

[ -z "$FABRIC" ] || run oracle -p 127.0.0.1:15210:1521 -e ORACLE_PASSWORD="$PW" -e APP_USER=qms -e APP_USER_PASSWORD="$PW" gvenzl/oracle-free:23-slim

wait_for() { local what=$1; shift; for _ in $(seq 1 90); do "$@" >/dev/null 2>&1 && return 0; sleep 2; done; echo "$what did not come up" >&2; exit 1; }
echo "waiting for the servers…"
wait_for timescale docker exec lite-conn-timescale pg_isready -U postgres
wait_for mongo docker exec lite-conn-mongo mongosh -u root -p "$PW" --quiet --eval 1
wait_for influx curl -sf http://127.0.0.1:18087/health
wait_for clickhouse curl -sf -u "fabric:$PW" http://127.0.0.1:18123/ --data-binary 'SELECT 1'
wait_for elastic curl -sf -u "elastic:$PW" http://127.0.0.1:19200/
wait_for opensearch curl -skf -u "admin:$OSPW" https://127.0.0.1:19201/
wait_for bigquery curl -sf http://127.0.0.1:19050/bigquery/v2/projects/testproj/datasets
wait_for mysql docker exec lite-conn-mysql mysql -uroot -p"$PW" -e 'SELECT 1' plant
wait_for mariadb docker exec lite-conn-mariadb mariadb -uroot -p"$PW" -e 'SELECT 1' plant
wait_for mssql docker exec lite-conn-mssql /opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSPW" -Q 'SELECT 1'

[ -z "$FABRIC" ] || wait_for oracle sh -c 'docker logs lite-conn-oracle 2>&1 | grep -q "DATABASE IS READY TO USE"'

# seed only what was just created (a container that already ran keeps its data)
for n in $fresh; do
  echo "seeding $n"
  case $n in
    timescale) docker exec -i lite-conn-timescale psql -q -U postgres -d telemetry -v ON_ERROR_STOP=1 < "$C/seed-timescale.sql" ;;
    mongo) docker exec -i lite-conn-mongo mongosh -u root -p "$PW" --quiet < "$C/seed-mongo.js" ;;
    influx)
      python3 "$C/seed.py" influx > "$T/lp.txt"
      curl -sf -H "Authorization: Token tok$PW" -XPOST 'http://127.0.0.1:18087/api/v2/write?org=og&bucket=telemetry&precision=ns' --data-binary @"$T/lp.txt"
      # InfluxQL (/query) reads a bucket through a database/retention-policy mapping
      BID=$(curl -sf -H "Authorization: Token tok$PW" 'http://127.0.0.1:18087/api/v2/buckets?name=telemetry' | python3 -c "import json,sys;print(json.load(sys.stdin)['buckets'][0]['id'])")
      curl -sf -H "Authorization: Token tok$PW" -XPOST http://127.0.0.1:18087/api/v2/dbrps -H 'Content-Type: application/json' \
        -d "{\"bucketID\":\"$BID\",\"database\":\"telemetry\",\"retention_policy\":\"autogen\",\"default\":true,\"org\":\"og\"}" >/dev/null ;;
    clickhouse)
      while IFS= read -r q; do [ -n "$q" ] && curl -sf -u "fabric:$PW" http://127.0.0.1:18123/ --data-binary "$q"; done < "$C/seed-clickhouse.sql" ;;
    elastic|opensearch)
      python3 "$C/seed.py" search > "$T/bulk.ndjson"
      if [ $n = elastic ]; then B=(http://127.0.0.1:19200 -u "elastic:$PW"); else B=(https://127.0.0.1:19201 -u "admin:$OSPW"); fi
      U=${B[0]}; A=("${B[@]:1}")
      curl -skf "${A[@]}" -XPUT "$U/equipment-2024" -H 'Content-Type: application/json' -d @"$C/search-equipment.json" >/dev/null
      curl -skf "${A[@]}" -XPUT "$U/reading" -H 'Content-Type: application/json' -d '{"mappings":{"properties":{"equipment_id":{"type":"integer"},"ts":{"type":"date"},"value":{"type":"double"}}}}' >/dev/null
      curl -skf "${A[@]}" -XPOST "$U/_bulk?refresh=true" -H 'Content-Type: application/x-ndjson' --data-binary @"$T/bulk.ndjson" >/dev/null ;;
    mysql) docker exec -i lite-conn-mysql mysql -uroot -p"$PW" --default-character-set=utf8mb4 plant < "$C/seed-mysql.sql" 2>/dev/null ;;
    # MariaDB's recursion limit has another name
    mariadb) sed 's/cte_max_recursion_depth/max_recursive_iterations/' "$C/seed-mysql.sql" | docker exec -i lite-conn-mariadb mariadb -uroot -p"$PW" --default-character-set=utf8mb4 plant ;;
    mssql) docker exec -i lite-conn-mssql /opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSPW" -b < "$C/seed-sqlserver.sql" >/dev/null ;;
    oracle) docker exec -i -e NLS_LANG=AMERICAN_AMERICA.AL32UTF8 lite-conn-oracle sqlplus -s "qms/$PW@//localhost/FREEPDB1" < "$ROOT/scripts/fabric-engines/oracle.sql" >/dev/null ;;
  esac
done
[ -f "$T/plant.db" ] || python3 "$C/seed.py" sqlite "$T/plant.db"

# Snowflake stand-in (key pair made once)
[ -f "$T/sf_key.pem" ] || { openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$T/sf_key.pem" 2>/dev/null; openssl pkey -in "$T/sf_key.pem" -pubout -out "$T/sf_pub.pem"; }
pkill -f "snowflake-mock.py 19443" 2>/dev/null || true
python3 "$C/snowflake-mock.py" 19443 "pat$PW" "$T/sf_pub.pem" > "$T/snowflake-mock.log" 2>&1 &
trap 'kill %1 2>/dev/null || true' EXIT

if [ -n "$FABRIC" ]; then
  OG_FABRIC_KEEP=1 bash "$ROOT/scripts/test-og-fabric.sh"
  F="$CACHE/og-fabric-test"; P=("$F/pg/bin/psql" -X -q -h 127.0.0.1 -p 27498 -U postgres)
  trap 'kill %1 2>/dev/null || true; "$F/pg/bin/pg_ctl" -D "$F/data" stop -m fast >/dev/null 2>&1 || true' EXIT
  "${P[@]}" -c "CREATE DATABASE conn"
  "${P[@]}" -d conn -v pw="$PW" -v tsport="$TS_PORT" -v mspw="$MSPW" -v sqlite="$T/plant.db" -v sfkey="$(cat "$T/sf_key.pem")" -f "$C/og-fabric-engines.sql"
  exit
fi

TP="${TEST_PG:-$PG_PREFIX}"
# scratch PostgreSQL from runtime/pg (TCP only: a Unix socket path under this folder can be too long)
if [ ! -d "$T/pg" ]; then
  "$TP/bin/initdb" -D "$T/pg" -U postgres -A trust -E UTF8 --no-locale >/dev/null
fi
"$TP/bin/pg_ctl" -D "$T/pg" status >/dev/null 2>&1 || \
  "$TP/bin/pg_ctl" -D "$T/pg" -o "-p $PORT -c listen_addresses=127.0.0.1 -c unix_socket_directories=''" -l "$T/pg.log" -w start >/dev/null
P=("$TP/bin/psql" -X -q -h 127.0.0.1 -p $PORT -U postgres)
"${P[@]}" -c "DROP DATABASE IF EXISTS conn" -c "CREATE DATABASE conn"
"${P[@]}" -d conn -c "CREATE EXTENSION ontological CASCADE"
"${P[@]}" -d conn -Atc "SELECT 'CREATE EXTENSION og_fabric' FROM pg_available_extensions WHERE name = 'og_fabric'" | "${P[@]}" -d conn
"${P[@]}" -d conn -v pw="$PW" -v tsport="$TS_PORT" -v mspw="$MSPW" -v sqlite="$T/plant.db" -v sfkey="$(cat "$T/sf_key.pem")" -f "$C/fabric-engines.sql"
