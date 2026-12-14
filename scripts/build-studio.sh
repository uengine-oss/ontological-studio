#!/usr/bin/env bash
# Ontology Studio runtime: relocatable CPython 3.12 + locked deps + backend
# source (runtime/studio), and the SPA (runtime/frontend). The Studio checkout
# is only read: sources are copied out, the SPA is built in .cache/.
set -euo pipefail
source "$(dirname "$0")/env.sh"
SRC="${ONTOLOGY_STUDIO_SRC:-/Users/uengine/ontologic/ontology-studio}"
PYV="${PYTHON_VERSION:-3.12}"
OUT="$ROOT/runtime/studio"; PY="$OUT/python"; APP="$OUT/app"
rm -rf "$OUT"; mkdir -p "$PY" "$APP"

uv python install "$PYV" >/dev/null
MP="$(uv python find --managed-python "$PYV")"
cp -a "$(cd "$(dirname "$MP")/.." && pwd)"/. "$PY"/
# Trim what a server never imports (tests, idle, tkinter, headers, static libs).
rm -rf "$PY"/lib/python3.*/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3} "$PY"/include "$PY"/lib/libpython*.a \
       "$PY"/lib/python3.*/config-* "$PY"/lib/tcl* "$PY"/lib/tk* "$PY"/lib/itcl* "$PY"/share 2>/dev/null || true

# --frozen: the lock is Studio's own; the pinned cliagents (env.sh) differs from the one it records only in its dev extras
uv export --frozen --no-dev --no-emit-project --project "$SRC" -o "$OUT/req.raw.txt" >/dev/null
grep -v '^-e ' "$OUT/req.raw.txt" > "$OUT/requirements.txt"; rm "$OUT/req.raw.txt"
uv pip install --python "$PY/bin/python3" -r "$OUT/requirements.txt" --break-system-packages --link-mode copy --compile-bytecode >/dev/null
# this package's additions (patches/studio-backend): sqlglot translates a query whose tables are all
# on one Databricks warehouse so it runs there whole (0017, ontology/remote_sql.py)
uv pip install --python "$PY/bin/python3" "sqlglot==27.29.0" --break-system-packages --link-mode copy --compile-bytecode >/dev/null

# pip is only needed to build the runtime, not to run it.
rm -rf "$PY"/lib/python3.*/site-packages/pip "$PY"/lib/python3.*/site-packages/pip-*.dist-info
# console-script shims carry the build machine's absolute shebang; the app runs `python3 -m`.
( cd "$PY/bin" && ls | grep -v -E '^python3?(\.[0-9]+)?$' | xargs rm -f )

rsync -a --exclude __pycache__ --exclude '*.pyc' --exclude logs --exclude data --exclude tests "$SRC/backend" "$APP/"
rsync -a --exclude __pycache__ "$SRC/skills" "$APP/"
# this package's changes to Studio's backend (Ontological compatibility etc.), like patches/studio-frontend
for p in "$ROOT"/patches/studio-backend/*.patch; do ( cd "$APP" && patch -p1 --forward --quiet < "$p" ) || { echo "patch failed: $p" >&2; exit 1; }; done
# a *.orig is a patch that needed an offset or fuzz (and would ship in the bundle) — regenerate it
left=$(find "$APP" \( -name '*.orig' -o -name '*.rej' \)); [ -z "$left" ] || { echo "patches/studio-backend applied inexactly: $left" >&2; exit 1; }
# cliagents at the pinned commit (env.sh); without a clone that has it, the snapshot in sources/ — which
# must already be that version (snapshot-sources.sh), or the steering patch has nothing to run on.
if git -C "$CLIAGENTS_SRC" cat-file -e "$CLIAGENTS_REV^{commit}" 2>/dev/null; then
  ( cd "$CLIAGENTS_SRC" && git archive "$CLIAGENTS_REV" src/cliagents ) | tar -x -C "$APP" --strip-components=1
else
  grep -q '^def open_turn' "$SRC/cliagents/src/cliagents/turns.py" 2>/dev/null \
    || { echo "cliagents $CLIAGENTS_REV not found (CLIAGENTS_SRC=$CLIAGENTS_SRC) and $SRC/cliagents has no open_turn" >&2; exit 1; }
  rsync -a --exclude __pycache__ --exclude '*.pyc' "$SRC/cliagents/src/cliagents" "$APP/"
fi
# Bytecode that stays valid after the bundle is copied (mtimes change, the app runs
# with PYTHONDONTWRITEBYTECODE=1): unchecked-hash pycs are used without a stat check.
"$PY/bin/python3" -m compileall -q -j0 --invalidation-mode unchecked-hash "$PY/lib" "$APP" >/dev/null || true
( cd "$APP" && PYTHONPATH="$APP" "$PY/bin/python3" -c 'import backend.src.host.app, backend.src.modules.ontology_mcp.__main__' )

du -sh "$PY" "$APP"
# SPA (with this package's overlay and patches)
bash "$ROOT/scripts/build-frontend.sh"
