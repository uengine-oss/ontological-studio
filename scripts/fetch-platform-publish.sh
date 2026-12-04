#!/usr/bin/env bash
# The Platform publisher that ships in the app: resources/platform-publish/ogp_* = Ontologic Platform's
# tools/ (ogp_publish and what it imports — the packaging, hash and chain rules Platform validates
# against), copied as they are, + patches/platform-publish. The checkout is only read.
# studio_publish.py, studio_pull.py and SOURCE.md in that folder are this package's own and stay.
#   bash scripts/fetch-platform-publish.sh    then update the table in resources/platform-publish/SOURCE.md
set -euo pipefail
source "$(dirname "$0")/env.sh"
SRC="${ONTOLOGIC_PLATFORM_SRC:-$HOME/ontologic-platform}/tools"
OUT="$ROOT/resources/platform-publish"
FILES="ogp_bundle/__init__.py ogp_export/__init__.py ogp_export/fabric.py ogp_export/graph_reader.py ogp_export/studio_source.py
       ogp_import/__init__.py ogp_import/chain.py ogp_import/validate.py ogp_publish/__init__.py ogp_publish/__main__.py ogp_publish/package.py"
for f in $FILES; do mkdir -p "$OUT/$(dirname "$f")"; cp "$SRC/$f" "$OUT/$f"; done
( cd "$SRC" && sha256sum $FILES ) | awk '{ printf "| `%s` | `%s` |\n", $2, $1 }'
for p in "$ROOT"/patches/platform-publish/*.patch; do
  ( cd "$OUT" && patch -p1 --forward --quiet < "$p" ) || { echo "patch failed: $p" >&2; exit 1; }
done
echo "resources/platform-publish <- $SRC + $(ls "$ROOT"/patches/platform-publish | wc -l | tr -d ' ') local patch(es)"
