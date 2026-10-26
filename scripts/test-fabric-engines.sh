#!/usr/bin/env bash
# The data fabric against outside databases — MySQL 8, Oracle 23ai Free, SQL Server — as real servers
# in Docker on 127.0.0.1 (ports 33061 · 15210 · 14330), then scripts/fabric-engines.js through the app.
#
#   bash scripts/test-fabric-engines.sh              start/seed the servers, run the check (new data folder)
#   bash scripts/test-fabric-engines.sh --internet   also public servers (EBI MySQL · PostgreSQL)
#   bash scripts/test-fabric-engines.sh --down       remove the test containers
#
# SQL Server: Microsoft's SQL Server 2022 image is amd64-only and does not start under emulation on
# Apple Silicon unless Docker Desktop's Rosetta option is on. Without it, Azure SQL Edge (arm64, the
# SQL Server engine, same TDS protocol) stands in. Containers are named lite-test-*; nothing else is touched.
set -euo pipefail
source "$(dirname "$0")/env.sh"
T="$CACHE/fabric-engines"; F="$ROOT/scripts/fabric-engines"
mkdir -p "$T"
if [ "${1:-}" = "--down" ]; then docker rm -f lite-test-mysql lite-test-oracle lite-test-mssql >/dev/null 2>&1 || true; echo removed; exit 0; fi
[ -f "$T/pw.env" ] || { echo "MYSQL_PW=My$(openssl rand -hex 8)"; echo "ORA_PW=Or$(openssl rand -hex 8)"; echo "MSSQL_PW=Ms$(openssl rand -hex 8)Aa1!"; } > "$T/pw.env"
source "$T/pw.env"

up() { docker ps -a --format '{{.Names}}' | grep -qx "$1" && { docker start "$1" >/dev/null; return 0; }; return 1; }
up lite-test-mysql || docker run -d --name lite-test-mysql -p 127.0.0.1:33061:3306 -e MYSQL_ROOT_PASSWORD="$MYSQL_PW" \
  -e MYSQL_DATABASE=mes -e MYSQL_USER=fabric -e MYSQL_PASSWORD="$MYSQL_PW" mysql:8.0 >/dev/null
up lite-test-oracle || docker run -d --name lite-test-oracle -p 127.0.0.1:15210:1521 -e ORACLE_PASSWORD="$ORA_PW" \
  -e APP_USER=qms -e APP_USER_PASSWORD="$ORA_PW" gvenzl/oracle-free:23-slim >/dev/null
if ! up lite-test-mssql; then
  docker run -d --name lite-test-mssql --platform linux/amd64 -p 127.0.0.1:14330:1433 -e ACCEPT_EULA=Y -e MSSQL_SA_PASSWORD="$MSSQL_PW" \
    mcr.microsoft.com/mssql/server:2022-latest >/dev/null
  sleep 15
  if [ "$(docker inspect -f '{{.State.Running}}' lite-test-mssql)" != true ]; then
    echo "SQL Server 2022 did not start here (amd64 emulation) — using Azure SQL Edge"
    docker rm -f lite-test-mssql >/dev/null
    docker run -d --name lite-test-mssql -p 127.0.0.1:14330:1433 -e ACCEPT_EULA=1 -e MSSQL_SA_PASSWORD="$MSSQL_PW" \
      mcr.microsoft.com/azure-sql-edge:latest >/dev/null
  fi
fi

echo "waiting for the servers…"
for i in $(seq 1 90); do docker exec lite-test-mysql mysqladmin ping -uroot -p"$MYSQL_PW" --silent >/dev/null 2>&1 && break; sleep 2; done
docker exec -i lite-test-mysql mysql -uroot -p"$MYSQL_PW" --default-character-set=utf8mb4 mes < "$F/mysql.sql" 2>/dev/null
for i in $(seq 1 120); do docker logs lite-test-oracle 2>&1 | grep -q "DATABASE IS READY TO USE" && break; sleep 3; done
docker exec -i -e NLS_LANG=AMERICAN_AMERICA.AL32UTF8 lite-test-oracle sqlplus -s "qms/$ORA_PW@//localhost/FREEPDB1" < "$F/oracle.sql" >/dev/null
# no sqlcmd in Azure SQL Edge: Microsoft's tools image runs it against the published port
# PW goes in through the environment: sqlcmd -v rejects values with '!' (the generated passwords end in one)
for i in $(seq 1 120); do   # SQL Server takes minutes to come up on Intel Macs
  docker run --rm -e PW="$MSSQL_PW" -v "$F:/w" mcr.microsoft.com/mssql-tools /opt/mssql-tools/bin/sqlcmd -S host.docker.internal,14330 -U sa \
    -P "$MSSQL_PW" -i /w/sqlserver.sql >/dev/null 2>&1 && break
  sleep 3
done
echo "servers ready"

ONTOLOGY_LITE_USER_DATA="${ONTOLOGY_LITE_USER_DATA:-$T/userdata}" env -u ELECTRON_RUN_AS_NODE \
  node "$ROOT/scripts/fabric-engines.js" "$T/pw.env" "$@"
