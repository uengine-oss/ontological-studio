#!/usr/bin/env bash
# The tutorial the videos follow, from the homepage repository (origin/main, read with git archive
# so no checkout is touched): chapter sources, their screenshots and the homepage concept images.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SITE="${HOMEPAGE_REPO:-/Users/uengine/uengine-new.github.io}"
REF="${HOMEPAGE_REF:-origin/main}"
git -C "$SITE" fetch -q origin
rm -rf "$HERE/capture/site"; mkdir -p "$HERE/capture/site"
git -C "$SITE" archive "$REF" tools/os-docs docs/ontological-studio/img images/ontological-studio images/ontological-db \
  | tar -x -C "$HERE/capture/site"
echo "capture/site <- $SITE $(git -C "$SITE" rev-parse --short "$REF")"
