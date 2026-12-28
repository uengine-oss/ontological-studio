#!/usr/bin/env bash
# og_fabric on its own: a PostgreSQL with the fabric and the connectors but without the graph engine.
#
#   bash scripts/build-connectors.sh stage      (or CRATES=og_fabric …) — what is tested is .cache/connectors/og_fabric
#   bash scripts/test-og-fabric.sh              datasources over a loopback connection (no other server needed), a dump and restore
#   bash scripts/test-connectors.sh --fabric    the same extension against every connector's real server in Docker
#
# It runs on a copy of runtime/pg in .cache/og-fabric-test (port 27498), from which `ontological` is removed;
# runtime/pg and the app's databases are not touched.
#   OG_FABRIC_KEEP=1  leave that server running (for test-connectors.sh --fabric, and to look around)
set -euo pipefail
source "$(dirname "$0")/env.sh"
T="$CACHE/og-fabric-test"; PORT=27498; STAGE="$CACHE/connectors/og_fabric"
[ -d "$STAGE" ] || { echo "og_fabric is not built: CRATES=og_fabric bash scripts/build-connectors.sh stage" >&2; exit 1; }
mkdir -p "$T"
[ -x "$T/pg/bin/postgres" ] && "$T/pg/bin/pg_ctl" -D "$T/data" stop -m immediate >/dev/null 2>&1 || true
rm -rf "$T/pg" "$T/data"
cp -a "$ROOT/runtime/pg" "$T/pg"
LIB="$("$T/pg/bin/pg_config" --pkglibdir)"; EXT="$("$T/pg/bin/pg_config" --sharedir)/extension"
case "$LIB" in "$T"/*) ;; *) echo "pg_config of the copy points outside it: $LIB" >&2; exit 1 ;; esac
rm -f "$LIB"/ontological.* "$EXT"/ontological*
find "$STAGE" -type f \( -name 'og_fabric.so' -o -name 'og_fabric.dylib' \) -exec cp -f {} "$LIB/" \;
find "$STAGE" -type f \( -name 'og_fabric.control' -o -name 'og_fabric--*.sql' \) -exec cp -f {} "$EXT/" \;

"$T/pg/bin/initdb" -D "$T/data" -U postgres -A trust -E UTF8 --no-locale >/dev/null
"$T/pg/bin/pg_ctl" -D "$T/data" -o "-p $PORT -c listen_addresses=127.0.0.1 -c unix_socket_directories='' -c fsync=off" -l "$T/pg.log" -w start >/dev/null
[ -n "${OG_FABRIC_KEEP:-}" ] || trap '"$T/pg/bin/pg_ctl" -D "$T/data" stop -m fast >/dev/null' EXIT
export PGHOST=127.0.0.1 PGPORT=$PORT PGUSER=postgres
P=("$T/pg/bin/psql" -X -q -v ON_ERROR_STOP=1)
"${P[@]}" -d postgres -c "CREATE DATABASE fabric_test" -c "CREATE DATABASE fabric_restored"
"${P[@]}" -d fabric_test -v pw=unused -f "$ROOT/fdw/og_fabric/tests/datasource.sql"
"$T/pg/bin/pg_dump" -d fabric_test -f "$T/dump.sql"
"${P[@]}" -d fabric_restored -f "$T/dump.sql" >/dev/null
got=$("${P[@]}" -d fabric_restored -At -c "SELECT (SELECT string_agg(name, ',') FROM fabric.datasource) || ' ' || (SELECT count(*) FROM kept.supplier)")
[ "$got" = "kept 2" ] || { echo "restored database: got '$got', expected 'kept 2'" >&2; exit 1; }
echo "dump and restore: datasource registered, its tables answer"
