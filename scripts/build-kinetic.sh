#!/usr/bin/env bash
# kinetic-action (ontology action layer) + the sample microservices' dependencies.
# Runs on the Studio runtime's CPython 3.12 with its own site folder (runtime/kinetic/site),
# so its locked versions never mix with Studio's. The kinetic-action checkout is only read;
# patches/kinetic-action/ is applied to the copy.
set -euo pipefail
source "$(dirname "$0")/env.sh"
SRC="${KINETIC_ACTION_SRC:-/Users/uengine/ontologic/kinetic-action}"
PY="$ROOT/runtime/studio/python/bin/python3"
OUT="$ROOT/runtime/kinetic"; SITE="$OUT/site"; APP="$OUT/app"
[ -x "$PY" ] || { echo "runtime/studio first (scripts/build-studio.sh)"; exit 1; }
rm -rf "$OUT"; mkdir -p "$SITE" "$APP"

uv export --locked --no-dev --no-emit-project --project "$SRC" -o "$OUT/req.raw.txt" >/dev/null
grep -v '^-e ' "$OUT/req.raw.txt" > "$OUT/requirements.txt"; rm "$OUT/req.raw.txt"
uv pip install --python "$PY" --target "$SITE" -r "$OUT/requirements.txt" --link-mode copy --compile-bytecode >/dev/null
rm -rf "$SITE/bin" "$OUT/requirements.txt"

rsync -a --exclude __pycache__ --exclude '*.pyc' "$SRC/app" "$APP/"
# this package's changes to kinetic-action (like patches/studio-backend)
for p in "$ROOT"/patches/kinetic-action/*.patch; do
  [ -e "$p" ] || continue
  ( cd "$APP" && patch -p1 --forward --quiet < "$p" ) || { echo "patch failed: $p" >&2; exit 1; }
done
"$PY" -m compileall -q -j0 --invalidation-mode unchecked-hash "$APP" >/dev/null || true
# the service and the sample microservices import from here
( cd "$APP" && PYTHONPATH="$SITE:$APP" "$PY" -c 'import app.main, fastapi, uvicorn, psycopg' )
( cd "$ROOT/resources/sample/services" && PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$SITE" "$PY" -c 'import erp, wms, crm' )
du -sh "$SITE" "$APP"
