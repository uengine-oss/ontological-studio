#!/usr/bin/env bash
# The Rust data-fabric connectors, on Linux, macOS and Windows alike:
#   og_connectors    SQLite, MongoDB, InfluxDB, ClickHouse, Snowflake, BigQuery, Elasticsearch, OpenSearch
#   databricks_fdw   Databricks SQL warehouses
#   og_fabric        the fabric itself: datasources, their tables and the statements that manage them (needs no graph engine)
# The first two are pgrx extensions on the patched supabase-wrappers 0.2.4 (fdw/vendor/supabase-wrappers-0.2.4.patch).
# Pure Rust apart from SQLite (bundled C, compiled by cc) — TLS is rustls, so no OpenSSL or client
# library goes with them, and nothing is looked up at run time.
#
#   bash scripts/build-connectors.sh           build, then install into runtime/pg
#   bash scripts/build-connectors.sh stage     build only (runtime/pg untouched — e.g. while the app runs from it)
#   bash scripts/build-connectors.sh install   install what was built
#
# Windows (Git Bash, MSVC on PATH; scripts/win/build-windows.sh): PG_CONFIG=<runtime/pg/bin/pg_config.exe>
# and the toolchain of the caller — env.sh is not used there.
set -euo pipefail
MODE="${1:-all}"
if [ -n "${PG_CONFIG:-}" ]; then
  ROOT="$(cd "$(dirname "$0")/.." && pwd)"; CACHE="$ROOT/.cache"; PGC="$PG_CONFIG"
else
  source "$(dirname "$0")/env.sh"; PGC="$PG_PREFIX/bin/pg_config"
fi
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) WIN=1 ;; *) WIN= ;; esac
# paths handed to Windows programs (curl.exe, cargo): C:/… form there — build-windows.sh sets MSYS_NO_PATHCONV,
# so Git Bash no longer rewrites /d/a/… for them
P() { if [ -n "$WIN" ]; then cygpath -m "$1"; else printf '%s\n' "$1"; fi; }
CRATES="${CRATES:-og_connectors databricks_fdw og_fabric}"   # CRATES=og_fabric … stage: only that one
OUT="$CACHE/connectors"                     # staged: <crate>/<files as pgrx package lays them out>
VENDOR="$ROOT/fdw/vendor/supabase-wrappers-0.2.4"
mkdir -p "$CACHE/dl" "$OUT"

# supabase-wrappers 0.2.4 from crates.io with this package's patch; rebuilt when the patch changes
vendor() {
  local patch="$ROOT/fdw/vendor/supabase-wrappers-0.2.4.patch" crate="$CACHE/dl/supabase-wrappers-0.2.4.crate"
  local stamp; stamp=$(cksum < "$patch" | cut -d' ' -f1)
  [ -f "$VENDOR/.og-patch" ] && [ "$(cat "$VENDOR/.og-patch")" = "$stamp" ] && return
  [ -s "$crate" ] || curl -sSfL --retry 3 -o "$(P "$crate")" https://static.crates.io/crates/supabase-wrappers/supabase-wrappers-0.2.4.crate
  rm -rf "$VENDOR"; tar xzf "$crate" -C "$ROOT/fdw/vendor"
  ( cd "$VENDOR" && patch -p1 --forward --quiet < "$patch" ) || { echo "patch failed: $patch" >&2; exit 1; }
  echo "$stamp" > "$VENDOR/.og-patch"
}

stage() {
  vendor
  command -v cargo-pgrx >/dev/null || cargo install cargo-pgrx --version 0.19.2 --locked
  for c in $CRATES; do
    echo "── $c"
    # one target directory per crate: their dependency sets differ
    # `cargo pgrx package` links with --no-gc-sections (it reads the SQL entities out of the module),
    # which keeps every unused function: twice the size. Its control and SQL files are kept; the module
    # comes from an ordinary build of the same crate (same exports, unused code dropped).
    local tgt="$CACHE/target-$c" m b=""
    ( cd "$ROOT/fdw/$c" && export CARGO_TARGET_DIR="$(P "$tgt")" && rm -rf "$OUT/$c" \
        && cargo pgrx package --no-default-features --features pg16 --pg-config "$PGC" --out-dir "$(P "$OUT/$c")" >/dev/null \
        && cargo build --lib --release --no-default-features --features pg16 --quiet )
    m=$(find "$OUT/$c" -type f \( -name "$c.so" -o -name "$c.dylib" -o -name "$c.dll" \) | head -1)
    for f in "$tgt/release/lib$c.so" "$tgt/release/lib$c.dylib" "$tgt/release/$c.dll"; do
      if [ -f "$f" ]; then b="$f"; fi
    done
    if [ -z "$m" ] || [ -z "$b" ]; then echo "$c: no module built" >&2; exit 1; fi
    cp -f "$b" "$m"
    find "$OUT/$c" -type f \( -name "$c.so" -o -name "$c.dylib" -o -name "$c.dll" \) -exec ls -la {} \; | awk '{print "  " $5, $NF}'
  done
}

install() {
  local lib ext
  lib="$("$PGC" --pkglibdir | tr -d '\r')"; ext="$("$PGC" --sharedir | tr -d '\r')/extension"
  [ -n "$WIN" ] && { lib="$(cygpath -u "$lib")"; ext="$(cygpath -u "$ext")"; }
  for c in $CRATES; do
    local m; m=$(find "$OUT/$c" -type f \( -name "$c.so" -o -name "$c.dylib" -o -name "$c.dll" \) | head -1)
    [ -n "$m" ] || { echo "$c is not built: bash scripts/build-connectors.sh stage" >&2; exit 1; }
    local dst="$lib/$(basename "$m")"
    # strip the symbol table (debug info is most of it); a copy, then a rename over the old file: a
    # running server keeps the module it loaded, new connections load the new one
    case "$(uname -s)" in
      Linux) strip -s -o "$dst.new" "$m" ;;
      Darwin) cp -f "$m" "$dst.new" && strip -x "$dst.new" && codesign -f -s - "$dst.new" 2>/dev/null || true ;;
      *) cp -f "$m" "$dst.new" ;;
    esac
    mv -f "$dst.new" "$dst"
    find "$OUT/$c" -type f \( -name "$c.control" -o -name "$c--*.sql" \) -exec cp -f {} "$ext/" \;
    # upgrade scripts that live in the crate (ALTER EXTENSION … UPDATE)
    [ -d "$ROOT/fdw/$c/sql" ] && find "$ROOT/fdw/$c/sql" -name "$c--*--*.sql" -exec cp -f {} "$ext/" \;
    echo "== $c  $(ls -la "$dst" | awk '{print $5}') bytes"
  done
  ls "$ext" | grep -E "^(og_connectors|databricks_fdw|og_fabric)" | sed 's/^/  /'
}

case "$MODE" in
  stage) stage ;;
  install) install ;;
  all) stage; install ;;
  *) echo "usage: $0 [stage|install]"; exit 2 ;;
esac
