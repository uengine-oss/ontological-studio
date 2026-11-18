#!/usr/bin/env bash
# Ontological portal (graph console + management API) into runtime/portal: Ontological's own
# portal as-is with its production node_modules, plus this app's additions —
#   overlay/portal/        new files (web/lite/: the app's mark, natural language → Cypher, ko/en)
#   patches/portal/        changes to existing files (index.html loads the additions)
# Seconds; build-ontological.sh calls it, or run it alone after changing the overlay.
set -euo pipefail
source "$(dirname "$0")/env.sh"
OG="$ROOT/vendor/ontological"; OUT="$ROOT/runtime/portal"
rm -rf "$OUT"; mkdir -p "$OUT"
cp -R "$OG/portal/server" "$OG/portal/web" "$OG/portal/package.json" "$OG/portal/package-lock.json" "$OUT/" 2>/dev/null || true
( cd "$OUT" && npm ci --omit=dev --no-audit --no-fund >/dev/null )
rsync -a "$ROOT/overlay/portal/" "$OUT/"
cp "$ROOT/src/renderer/brand-box.svg" "$OUT/web/lite/brand-box.svg"
# English mode (lite-i18n.js): the app's translator and dictionary, served by the portal itself
mkdir -p "$OUT/web/lite/i18n"
cp "$ROOT/src/renderer/i18n/translate.js" "$OUT/web/lite/i18n/translate.js"
{ printf 'window.__osDict='; cat "$ROOT/src/renderer/i18n/ko-en.json"; } > "$OUT/web/lite/i18n/dict.js"
for p in "$ROOT"/patches/portal/*.patch; do
  ( cd "$OUT" && patch -p1 --forward --quiet < "$p" ) || { echo "patch failed: $p" >&2; exit 1; }
done
du -sh "$OUT"
