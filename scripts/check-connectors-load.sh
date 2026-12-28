#!/usr/bin/env bash
# Loads every data-fabric connector into the PostgreSQL a package ships: a throwaway cluster, then
# CREATE EXTENSION for each connector whose control file is there. Catches a module that does not load
# (a missing DLL/dylib next to it, an unresolved symbol) — the packaged-app E2E does not touch them.
#
#   bash scripts/check-connectors-load.sh <runtime/pg of the package>
#     macOS:   "dist/mac-arm64/Ontological Studio.app/Contents/Resources/runtime/pg"
#     Windows: dist/win-unpacked/resources/runtime/pg
set -euo pipefail
PG="$1"; BIN="$PG/bin"; EXT="$PG/share/extension"
[ -d "$EXT" ] || EXT="$PG/share/postgresql/extension"
TMP="$(mktemp -d)"; DATA="$TMP/data"; PORT=27599
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) X=.exe; DATA_ARG="$(cygpath -m "$DATA")" ;; *) X=; DATA_ARG="$DATA" ;; esac
"$BIN/initdb$X" -D "$DATA_ARG" -U postgres -A trust -E UTF8 --no-locale >/dev/null
"$BIN/pg_ctl$X" -D "$DATA_ARG" -o "-p $PORT -c listen_addresses=127.0.0.1" -w -l "$DATA_ARG/../pg.log" start >/dev/null
trap '"$BIN/pg_ctl$X" -D "$DATA_ARG" -m fast stop >/dev/null || true' EXIT
fail=0; n=0
for c in postgres_fdw og_connectors databricks_fdw og_fabric mysql_fdw oracle_fdw tds_fdw; do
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
[ "$n" -gt 0 ] || { echo "no connectors found under $EXT"; exit 1; }
exit $fail
