#!/usr/bin/env bash
# resources/relinfer <- robo-data-catalog relinfer/ at one commit. Relationship inference lives in
# robo-data-catalog (the legacy modernizer's catalog service, which also serves it to Robo Architect);
# this app carries a copy pinned to a commit and never edits it.
#   bash scripts/sync-relinfer.sh <commit>     # take that commit and pin it
#   bash scripts/sync-relinfer.sh              # re-copy the pinned commit
# Reads committed state only (git show), so the checkout's branch and working tree do not matter.
# Source: RELINFER_SRC (default /Users/uengine/ontologic/robo-data-catalog). Writes the files and
# resources/relinfer/UPSTREAM.json (repository, commit, sha256 per file); scripts/check-relinfer.js —
# run by the build and by `node --test test/relinfer-vendored.test.js` — fails when the copy drifts.
# Not copied: the SQL adapter (sql.py, test_sql.py) and dev/ (score script, fixtures) — this app
# measures through the fabric only; test/relinfer-score.py scores the copy with test/fixtures/relinfer-dev.
set -euo pipefail
source "$(dirname "$0")/env.sh"
SRC="${RELINFER_SRC:-/Users/uengine/ontologic/robo-data-catalog}"
DEST="$ROOT/resources/relinfer"
FILES=(__init__.py relinfer.py fabric.py suggest.py test_relinfer.py README.md)
if [ $# -ge 1 ]; then
  COMMIT="$1"
else
  COMMIT="$(node -e 'console.log(require(process.argv[1]).commit)' "$DEST/UPSTREAM.json")"
fi
COMMIT="$(git -C "$SRC" rev-parse --verify "$COMMIT^{commit}")"
REPO="$(git -C "$SRC" remote get-url origin 2>/dev/null || echo robo-data-catalog)"
for f in "${FILES[@]}"; do
  git -C "$SRC" show "$COMMIT:relinfer/$f" > "$DEST/$f.tmp" && mv "$DEST/$f.tmp" "$DEST/$f"
done
rm -rf "$DEST/__pycache__"
node "$ROOT/scripts/check-relinfer.js" --write "$COMMIT" "$REPO" "${FILES[@]}"
node "$ROOT/scripts/check-relinfer.js"
