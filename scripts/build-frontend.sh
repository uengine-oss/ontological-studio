#!/usr/bin/env bash
# Studio SPA for this package: the Studio checkout's frontend, plus this
# package's overlay (new files) and patches (changes to existing files), built
# into runtime/frontend. The checkout is only read; the build happens in .cache/.
#   overlay/studio-frontend/   copied over the source tree (src/lite/*: datasource tab, theme, icons)
#   patches/studio-frontend/   applied in order; a patch that no longer applies stops the build
# FRONTEND_OUT=<dir> builds somewhere else than runtime/frontend — to look at a change without replacing the
# files a running Studio serves (start that Studio with ONTOLOGICAL_STUDIO_FRONTEND=<dir>, src/main/runtime.js).
set -euo pipefail
source "$(dirname "$0")/env.sh"
SRC="${ONTOLOGY_STUDIO_SRC:-/Users/uengine/ontologic/ontology-studio}"
FB="$CACHE/build/frontend"; mkdir -p "$FB"
OUT="${FRONTEND_OUT:-$ROOT/runtime/frontend}"
rsync -a --delete --exclude node_modules --exclude 'dist*' "$SRC/frontend/" "$FB/"
# public/icons.svg is the Vite template's sprite (Bluesky, Discord, GitHub, X logos — others' marks), unused
rm -f "$FB/public/icons.svg"
rsync -a "$ROOT/overlay/studio-frontend/" "$FB/"
# brand artwork (scripts/make-brand.py): boxed mark for the rail and favicon, lockup for the home
for f in brand-box.svg brand-box-small.svg brand-lockup.svg; do cp "$ROOT/src/renderer/$f" "$FB/public/$f"; done
cp "$ROOT/src/renderer/brand-box.svg" "$FB/public/favicon.svg"
for p in "$ROOT"/patches/studio-frontend/*.patch; do
  ( cd "$FB" && patch -p1 --forward --quiet < "$p" ) || { echo "patch failed: $p" >&2; exit 1; }
done
# a *.orig is a patch that needed an offset or fuzz — regenerate it
left=$(find "$FB/src" \( -name '*.orig' -o -name '*.rej' \)); [ -z "$left" ] || { echo "patches/studio-frontend applied inexactly: $left" >&2; exit 1; }
# Same-origin (/api proxied by the shell), graph console = Ontological portal.
# npm 10 rejects the lock file (written by npm 11, which leaves out the optional peers of
# @napi-rs/wasm-runtime) — then resolve it in the build copy; the next rsync restores the original.
( cd "$FB" && { [ -d node_modules/vite ] || npm ci --no-audit --no-fund >/dev/null 2>&1 || npm install --no-audit --no-fund >/dev/null; } \
   && VITE_API_BASE= VITE_GRAPH_CONSOLE=ontological VITE_PORTAL_GRAPH=ontology npx vite build --outDir "$OUT" --emptyOutDir >/dev/null )
du -sh "$OUT"
