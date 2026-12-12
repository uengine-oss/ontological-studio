#!/usr/bin/env bash
# Loads every data-fabric connector into the PostgreSQL a package ships: a throwaway cluster, then
# CREATE EXTENSION for each connector whose control file is there. Catches a module that does not load
# (a missing DLL/dylib next to it, an unresolved symbol) — the packaged-app E2E does not touch them.
# Then one behaviour that needs no server: og_connectors over a SQLite file (made with the package's own
# Python) with a restriction compared with an InitPlan's value — `col = (SELECT max(col) …)` gave no rows
# and no error before fdw/vendor/supabase-wrappers-0.2.4.patch `wants_late_begin` (2026-12-13).
#
#   bash scripts/check-connectors-load.sh <runtime/pg of the package>
#   CHECK_PG_PORT=<port>   the throwaway cluster's port (default 27599)
#     macOS:   "dist/mac-arm64/Ontological Studio.app/Contents/Resources/runtime/pg"
#     Windows: dist/win-unpacked/resources/runtime/pg
set -euo pipefail
PG="$1"; BIN="$PG/bin"; EXT="$PG/share/extension"
[ -d "$EXT" ] || EXT="$PG/share/postgresql/extension"
TMP="$(mktemp -d)"; DATA="$TMP/data"; PORT="${CHECK_PG_PORT:-27599}"
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) X=.exe; DATA_ARG="$(cygpath -m "$DATA")" ;; *) X=; DATA_ARG="$DATA" ;; esac
"$BIN/initdb$X" -D "$DATA_ARG" -U postgres -A trust -E UTF8 --no-locale >/dev/null
"$BIN/pg_ctl$X" -D "$DATA_ARG" -o "-p $PORT -c listen_addresses=127.0.0.1" -w -l "$DATA_ARG/../pg.log" start >/dev/null
trap '"$BIN/pg_ctl$X" -D "$DATA_ARG" -m fast stop >/dev/null || true' EXIT
fail=0; n=0
for c in postgres_fdw og_connectors databricks_fdw mysql_fdw oracle_fdw tds_fdw; do
  [ -f "$EXT/$c.control" ] || { echo "-  $c (not in this package)"; continue; }
  n=$((n+1))
  if out=$("$BIN/psql$X" -h 127.0.0.1 -p $PORT -U postgres -d postgres -v ON_ERROR_STOP=1 -qAt \
        -c "CREATE EXTENSION $c" -c "SELECT count(*) FROM pg_foreign_data_wrapper" 2>&1); then
    echo "ok $c"
  else
    echo "FAIL $c: $out"; fail=1
  fi
done
# og_connectors registers its wrappers by name — each has to be there
if [ -f "$EXT/og_connectors.control" ]; then
  "$BIN/psql$X" -h 127.0.0.1 -p $PORT -U postgres -d postgres -qAt -c "SELECT string_agg(fdwname, ' ' ORDER BY fdwname) FROM pg_foreign_data_wrapper" | sed 's/^/   wrappers: /'
fi
if [ -f "$EXT/og_connectors.control" ]; then
  PY=""
  for p in "$PG/../studio/python/bin/python3" "$PG/../studio/python/python.exe" "$(command -v python3 || true)"; do
    if [ -n "$p" ] && [ -x "$p" ]; then PY="$p"; break; fi
  done
  if [ -z "$PY" ]; then
    echo "-  og_connectors InitPlan check (no Python to make the SQLite file)"
  else
    DB="$TMP/initplan.db"; [ -n "$X" ] && DB="$(cygpath -m "$DB")"
    "$PY" -c "import sqlite3, sys; c = sqlite3.connect(sys.argv[1]); c.executescript(\"CREATE TABLE t (id INTEGER, d DATE); INSERT INTO t VALUES (1, '2024-01-15'), (2, '2023-11-02'), (3, '2022-05-20'), (4, NULL);\"); c.commit()" "$DB"
    if out=$("$BIN/psql$X" -h 127.0.0.1 -p $PORT -U postgres -d postgres -v ON_ERROR_STOP=1 -qAt -v db="$DB" -f - 2>&1 <<'SQL'
CREATE SERVER initplan FOREIGN DATA WRAPPER og_sqlite_fdw OPTIONS (database :'db');
CREATE USER MAPPING FOR PUBLIC SERVER initplan;
CREATE FOREIGN TABLE initplan_t (id int, d date) SERVER initplan OPTIONS (table 't');
SELECT 1 / (count(*) = 1)::int AS number_eq FROM initplan_t WHERE id = (SELECT max(id) FROM initplan_t);
SELECT 1 / (count(*) = 1)::int AS date_eq FROM initplan_t WHERE d = (SELECT max(d) FROM initplan_t);
SELECT 1 / (count(*) = 2)::int AS date_less FROM initplan_t WHERE d < (SELECT max(d) FROM initplan_t);
SQL
    ); then
      echo "ok og_connectors: a restriction with an InitPlan's value (col = (SELECT max(col) …))"
    else
      echo "FAIL og_connectors: a restriction with an InitPlan's value (col = (SELECT max(col) …)) — $out"; fail=1
    fi
  fi
fi
[ "$n" -gt 0 ] || { echo "no connectors found under $EXT"; exit 1; }
exit $fail
