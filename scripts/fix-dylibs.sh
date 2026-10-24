#!/usr/bin/env bash
# Make runtime/pg relocatable: no absolute build paths in any Mach-O, so the
# tree works from inside the .app bundle. Re-signs ad hoc afterwards (arm64
# refuses to load a binary whose signature install_name_tool invalidated).
set -euo pipefail
source "$(dirname "$0")/env.sh"
cd "$PG_PREFIX"
for f in $(find bin lib -type f \( -perm -u+x -o -name '*.dylib' -o -name '*.so' \)); do
  file "$f" | grep -q Mach-O || continue
  changed=0
  id=$(otool -D "$f" | sed -n 2p)
  if [ -n "$id" ] && [[ "$id" == /Users/* ]]; then
    install_name_tool -id "@rpath/$(basename "$f")" "$f" 2>/dev/null; changed=1
  fi
  dir=$(dirname "$f")
  for dep in $(otool -L "$f" | tail -n +2 | awk '{print $1}' | grep -E "^($PG_PREFIX|$ROOT)" || true); do
    base=$(basename "$dep")
    if [ "$base" = "$(basename "$f")" ]; then continue; fi
    rel=$(python3 -c "import os,sys;print(os.path.relpath(sys.argv[1],sys.argv[2]))" "$PG_PREFIX/lib" "$PG_PREFIX/$dir")
    install_name_tool -change "$dep" "@loader_path/$rel/$base" "$f"; changed=1
  done
  [ $changed = 1 ] && codesign -f -s - "$f" 2>/dev/null || true
done
for f in lib/postgresql/ontological.dylib lib/postgresql/postgres_fdw.dylib bin/psql; do echo "== $f"; otool -L "$f" | tail -n +2; done
