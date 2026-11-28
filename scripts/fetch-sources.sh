#!/usr/bin/env bash
# Ontological source = the virtual-fabric worktree (data fabric) + the Neo4j
# compatibility fix Ontology Studio relies on (ontology-studio/ontological-db
# 9b88b3a). Exported with `git archive`, so neither checkout is modified.
set -euo pipefail
source "$(dirname "$0")/env.sh"
FABRIC="${ONTOLOGICAL_FABRIC_SRC:-/Users/uengine/ontological-fabric}"
STUDIO_OG="${ONTOLOGICAL_COMPAT_SRC:-/Users/uengine/ontologic/ontology-studio/ontological-db}"
rm -rf "$ROOT/vendor/ontological"; mkdir -p "$ROOT/vendor/ontological"
if [ ! -d "$FABRIC" ] && [ -d "$ROOT/sources/ontological/engine" ]; then
  # no access to the original checkouts: sources/ is the same tree, compat fix and patches included
  cp -R "$ROOT/sources/ontological/." "$ROOT/vendor/ontological/"
  echo "vendor/ontological <- sources/ontological (snapshot)"; exit 0
fi
( cd "$FABRIC" && git archive HEAD ) | tar -x -C "$ROOT/vendor/ontological"
( cd "$STUDIO_OG" && git format-patch -1 9b88b3a --stdout ) > "$ROOT/vendor/neo4j-compat-fixes.patch"
# patch, not git apply: vendor/ is inside this repository, where git apply takes the paths as
# relative to the repository root and silently skips them (no compat fix, later patches fail)
( cd "$ROOT/vendor/ontological" && patch -p1 --forward --quiet < ../neo4j-compat-fixes.patch )
# That commit comes from another branch and lands with offsets; BSD patch then keeps *.orig copies,
# which are not part of the tree (snapshot-sources.sh would carry them into sources/).
find "$ROOT/vendor/ontological" \( -name '*.orig' -o -name '*.rej' \) -delete
# This package's own additions to Ontological (e.g. SHOW COLUMNS for the datasource tab).
for p in "$ROOT"/patches/ontological/*.patch; do
  ( cd "$ROOT/vendor/ontological" && patch -p1 --forward --quiet < "$p" )
done
# They are kept applying exactly: a *.orig means one needed an offset or fuzz — regenerate it.
left=$(find "$ROOT/vendor/ontological" \( -name '*.orig' -o -name '*.rej' \) | sed "s|$ROOT/||")
[ -z "$left" ] || { echo "patches/ontological applied inexactly:" >&2; echo "$left" >&2; exit 1; }
echo "vendor/ontological <- $(cd "$FABRIC" && git rev-parse --short HEAD) + 9b88b3a + $(ls "$ROOT"/patches/ontological | wc -l | tr -d ' ') local patch(es)"
