#!/usr/bin/env bash
# Ontological source = uengine-oss/ontological-db main (virtual fabric and the Neo4j compatibility
# fixes Ontology Studio relies on are both upstream there since 2026-10) + patches/ontological.
# Exported with `git archive`, so the checkout is not modified.
set -euo pipefail
source "$(dirname "$0")/env.sh"
FABRIC="${ONTOLOGICAL_DB_SRC:-${ONTOLOGICAL_FABRIC_SRC:-/Users/uengine/ontological-db}}"
rm -rf "$ROOT/vendor/ontological"; mkdir -p "$ROOT/vendor/ontological"
if [ ! -d "$FABRIC" ] && [ -d "$ROOT/sources/ontological/engine" ]; then
  # no access to the original checkouts: sources/ is the same tree, compat fix and patches included
  cp -R "$ROOT/sources/ontological/." "$ROOT/vendor/ontological/"
  echo "vendor/ontological <- sources/ontological (snapshot)"; exit 0
fi
( cd "$FABRIC" && git archive HEAD ) | tar -x -C "$ROOT/vendor/ontological"
# patch, not git apply: vendor/ is inside this repository, where git apply takes the paths as
# relative to the repository root and silently skips them (later patches fail)
# This package's own additions to Ontological (e.g. SHOW COLUMNS for the datasource tab).
for p in "$ROOT"/patches/ontological/*.patch; do
  ( cd "$ROOT/vendor/ontological" && patch -p1 --forward --quiet < "$p" )
done
# They are kept applying exactly: a *.orig means one needed an offset or fuzz — regenerate it.
left=$(find "$ROOT/vendor/ontological" \( -name '*.orig' -o -name '*.rej' \) | sed "s|$ROOT/||")
[ -z "$left" ] || { echo "patches/ontological applied inexactly:" >&2; echo "$left" >&2; exit 1; }
echo "vendor/ontological <- $(cd "$FABRIC" && git rev-parse --short HEAD) + $(ls "$ROOT"/patches/ontological | wc -l | tr -d ' ') local patch(es)"
