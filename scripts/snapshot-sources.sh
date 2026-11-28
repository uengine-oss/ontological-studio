#!/usr/bin/env bash
# The exact sources this package is built from, copied into sources/ — so a build machine that cannot
# reach the original (private) repositories, such as the Windows CI runner, builds the same thing.
#   sources/ontological/      vendor/ontological as fetch-sources.sh made it (fabric worktree + compat fix
#                             + patches/ontological), without its docs site
#   sources/ontology-studio/  backend · skills · cliagents · frontend (no analyzer bundle) · pyproject/uv.lock
#   sources/kinetic-action/   app · pyproject/uv.lock
#   sources/SOURCES.md        where each came from (repository, branch, commit)
# The originals are only read (git archive of HEAD — committed state only).
set -euo pipefail
source "$(dirname "$0")/env.sh"
STUDIO="${ONTOLOGY_STUDIO_SRC:-/Users/uengine/ontologic/ontology-studio}"
ONTOLOGIC="${ONTOLOGIC_SRC:-/Users/uengine/ontologic}"
FABRIC="${ONTOLOGICAL_FABRIC_SRC:-/Users/uengine/ontological-fabric}"
OUT="$ROOT/sources"
[ -d "$ROOT/vendor/ontological/engine" ] || bash "$ROOT/scripts/fetch-sources.sh"
rm -rf "$OUT"; mkdir -p "$OUT/ontological" "$OUT/ontology-studio" "$OUT/kinetic-action"

# only what the build reads: the extension, the Bolt gateway, the portal
( cd "$ROOT/vendor/ontological" && tar --exclude target -cf - engine bolt portal README.md ) | tar -xf - -C "$OUT/ontological"
( cd "$STUDIO" && git archive HEAD backend skills frontend pyproject.toml uv.lock ) | tar -xf - -C "$OUT/ontology-studio"
# cliagents: the commit the build pins (env.sh CLIAGENTS_REV), not the Studio submodule's HEAD
( cd "$CLIAGENTS_SRC" && git archive --prefix=cliagents/ "$CLIAGENTS_REV" ) | tar -xf - -C "$OUT/ontology-studio"
# public/icons.svg: the Vite template's unused sprite of other companies' logos (also dropped by build-frontend.sh)
rm -rf "$OUT/ontology-studio/frontend/public/analyzer" "$OUT/ontology-studio/frontend/public/icons.svg" \
       "$OUT/ontology-studio/backend/tests" "$OUT/ontology-studio/frontend/tests"
( cd "$ONTOLOGIC" && git archive HEAD:kinetic-action app pyproject.toml uv.lock .python-version ) | tar -xf - -C "$OUT/kinetic-action"

rev() { git -C "$1" rev-parse --short HEAD; }
branch() { git -C "$1" rev-parse --abbrev-ref HEAD; }
remote() { git -C "$1" remote get-url origin; }
cat > "$OUT/SOURCES.md" <<EOF
# Build sources (snapshot)

Made by \`scripts/snapshot-sources.sh\` on $(date -u +%Y-%m-%dT%H:%MZ). Only committed state is copied.

| directory | repository | branch | commit |
|---|---|---|---|
| ontological | $(remote "$FABRIC") | $(branch "$FABRIC") | $(rev "$FABRIC") + ontology-studio/ontological-db 9b88b3a + patches/ontological |
| ontology-studio | $(remote "$STUDIO") | $(branch "$STUDIO") | $(rev "$STUDIO") (cliagents ${CLIAGENTS_REV:0:7}, $(remote "$CLIAGENTS_SRC")) |
| kinetic-action | $(remote "$ONTOLOGIC") (kinetic-action/) | $(branch "$ONTOLOGIC") | $(rev "$ONTOLOGIC") |
| resources/relinfer (copy, not in sources/) | $(node -p "require('$ROOT/resources/relinfer/UPSTREAM.json').repository") (relinfer/) | — | $(node -p "require('$ROOT/resources/relinfer/UPSTREAM.json').commit.slice(0, 7)") (scripts/sync-relinfer.sh) |
EOF
du -sh "$OUT"/*
