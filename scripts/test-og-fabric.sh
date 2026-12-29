#!/usr/bin/env bash
# og_fabric on its own: a PostgreSQL with the fabric and the connectors but without the graph engine.
#
#   bash scripts/build-connectors.sh stage      (or CRATES=og_fabric …) — what is tested is .cache/connectors/og_fabric
#   bash scripts/test-og-fabric.sh              datasources over a loopback connection (no other server needed), mappings, the upgrade from 0.1.0, dumps and restores
#   bash scripts/test-connectors.sh --fabric    the same extension against every connector's real server in Docker
#
# It runs on a copy of runtime/pg in .cache/og-fabric-test (port 27498), from which `ontological` is removed;
# runtime/pg and the app's databases are not touched.
#   OG_FABRIC_KEEP=1  leave that server running (for test-connectors.sh --fabric, and to look around)
set -euo pipefail
source "$(dirname "$0")/env.sh"
mkdir -p "$CACHE"; T="$(cd "$CACHE" && pwd -P)/og-fabric-test"; PORT=27498; STAGE="$CACHE/connectors/og_fabric"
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
find "$ROOT/fdw/og_fabric/sql" -name 'og_fabric--*--*.sql' -exec cp -f {} "$EXT/" \;
OLD="$(ls "$EXT" | grep -xE 'og_fabric--0\.1\.0\.sql' || true)"   # what runtime/pg had installed, to upgrade from
"${P[@]}" -d postgres -c "CREATE DATABASE fabric_test" -c "CREATE DATABASE fabric_restored" -c "CREATE DATABASE mapping_test" \
  -c "CREATE DATABASE mapping_upgraded" -c "CREATE DATABASE mapping_restored"

# Three that share nothing but the server run at the same time; each writes a log, shown in order.
datasources() {
  "${P[@]}" -d fabric_test -v pw=unused -f "$ROOT/fdw/og_fabric/tests/datasource.sql"
  "$T/pg/bin/pg_dump" -d fabric_test -f "$T/dump.sql"
  "${P[@]}" -d fabric_restored -f "$T/dump.sql" >/dev/null
  got=$("${P[@]}" -d fabric_restored -At -c "SELECT (SELECT string_agg(name, ',') FROM fabric.datasource) || ' ' || (SELECT count(*) FROM kept.supplier)")
  [ "$got" = "kept 2" ] || { echo "restored database: got '$got', expected 'kept 2'" >&2; return 1; }
  echo "dump and restore: datasource registered, its tables answer"
}
mappings() {
  "${P[@]}" -d mapping_test -v create='CREATE EXTENSION og_fabric;' -f "$ROOT/fdw/og_fabric/tests/mapping.sql"
  "$T/pg/bin/pg_dump" -d mapping_test -f "$T/dump-mapping.sql"
  "${P[@]}" -d mapping_restored -f "$T/dump-mapping.sql" >/dev/null
  local q="SELECT md5(fabric.mapping_document('m1')::text) || ' ' || (SELECT count(*) FROM fabric.mapping_issue)" a b
  a=$("${P[@]}" -d mapping_test -At -c "$q"); b=$("${P[@]}" -d mapping_restored -At -c "$q")
  [ -n "$a" ] && [ "$a" = "$b" ] || { echo "restored mapping: got '$b', expected '$a'" >&2; return 1; }
  echo "dump and restore: the mapping is the same"
}
upgrade() {
  [ -n "$OLD" ] || { echo "upgrade from 0.1.0: NOT RUN — runtime/pg has no og_fabric--0.1.0.sql" >&2; return 1; }
  "${P[@]}" -d mapping_upgraded -v create="CREATE EXTENSION og_fabric VERSION '0.1.0'; ALTER EXTENSION og_fabric UPDATE;" -f "$ROOT/fdw/og_fabric/tests/mapping.sql"
  # the same objects as a new installation has
  local q="SELECT md5(string_agg(o, E'\n' ORDER BY o COLLATE \"C\")) || ' ' || count(*)
             FROM (SELECT pg_describe_object(classid, objid, objsubid) AS o FROM pg_depend d JOIN pg_extension e ON e.oid = d.refobjid
                    WHERE d.refclassid = 'pg_extension'::regclass AND e.extname = 'og_fabric' AND d.deptype = 'e') x" a b
  a=$("${P[@]}" -d mapping_test -At -c "$q"); b=$("${P[@]}" -d mapping_upgraded -At -c "$q")
  [ "$a" = "$b" ] || { echo "upgraded installation: objects '$b', a new one '$a'" >&2; return 1; }
  echo "upgrade from 0.1.0: the same ${a#* } objects as a new installation"
}
declare -A run
datasources >"$T/1.log" 2>&1 & run[1]=$!
( mappings; upgrade ) >"$T/2.log" 2>&1 & run[2]=$!   # not `a && b`: set -e would not stop inside a
fail=0
for i in 1 2; do wait "${run[$i]}" || fail=1; cat "$T/$i.log"; done
exit $fail
