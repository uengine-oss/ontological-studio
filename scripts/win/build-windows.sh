#!/usr/bin/env bash
# Windows (x64) runtime + installer. Runs in Git Bash on a Windows machine with MSVC on PATH
# (cl, nmake — e.g. a "Developer" shell, or ilammy/msvc-dev-cmd in CI), Rust, Node 20 and uv.
# Builds from sources/ (scripts/snapshot-sources.sh), not from the developer's checkouts:
#
#   runtime/pg         PostgreSQL 16 (EDB binaries) + pgvector (nmake) + Ontological extension (pgrx)
#   runtime/bin        ontological-bolt.exe, bash.exe (busybox-w32 — Studio's local sandbox runs `bash -lc`)
#   runtime/portal     Ontological portal + this app's additions (overlay/portal, patches/portal)
#   runtime/studio     CPython 3.12 (uv-managed, python-build-standalone) + Studio backend · skills · cliagents
#   runtime/kinetic    kinetic-action + its site folder (the sample systems use it too)
#   runtime/frontend   Studio SPA with overlay/studio-frontend + patches/studio-frontend
# then electron-builder → dist/Ontological Studio Setup <version>.exe (NSIS) and dist/win-unpacked/.
#
# Data fabric connectors: og_connectors and databricks_fdw from source (scripts/build-connectors.sh — pure
# Rust, the same as on macOS and Linux; on Windows og_connectors also stands in for mysql_fdw and tds_fdw,
# which do not build with MSVC), and oracle_fdw from its own Windows release with Oracle Instant Client
# Basic Light. The app offers only the engines whose extension is installed (runtime.js fabricEngines).
set -euo pipefail
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'   # keep "/F", "-o …" etc. as written for Windows tools
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
W() { cygpath -m "$1"; }                               # C:/… form, which every tool here accepts
CACHE="$ROOT/.cache"; DL="$CACHE/dl"; SRC="$ROOT/sources"; RT="$ROOT/runtime"
PG_VERSION="${PG_VERSION:-16.15}"; PGVECTOR_VERSION="${PGVECTOR_VERSION:-0.8.7}"; PGRX_VERSION="${PGRX_VERSION:-0.19.2}"
mkdir -p "$DL" "$RT/bin"
# Git Bash's /usr/bin/link (coreutils) would shadow MSVC's link.exe for cargo: MSVC's tools first
if [ -n "${VCToolsInstallDir:-}" ]; then export PATH="$(cygpath -u "$VCToolsInstallDir")bin/HostX64/x64:$PATH"; fi
command -v link | grep -qi msvc || { echo "MSVC link.exe is not first on PATH ($(command -v link))" >&2; exit 1; }
step() { echo; echo "── $* ──"; }
# curl may be Windows' own curl.exe, which needs a Windows path
# names the URL when it fails (curl alone prints only "(22) … 403"); 403/5xx are retried too — CDNs in front
# of EDB and Oracle sometimes refuse a runner's address for a while
get() {
  [ -s "$DL/$2" ] && return 0
  if curl -sSfL --retry 4 --retry-all-errors --retry-delay 10 -o "$(W "$DL/$2.part")" "$1"; then mv -f "$DL/$2.part" "$DL/$2"; return 0; fi
  rm -f "$DL/$2.part"; echo "::error::download failed: $1" >&2; return 1
}
unz() { if command -v unzip >/dev/null; then unzip -q "$1" -d "$2"; else 7z x -y -o"$(W "$2")" "$(W "$1")" >/dev/null; fi; }

step "PostgreSQL $PG_VERSION (EDB binaries)"
if [ ! -x "$RT/pg/bin/postgres.exe" ]; then
  get "https://get.enterprisedb.com/postgresql/postgresql-$PG_VERSION-1-windows-x64-binaries.zip" "pg-$PG_VERSION-win.zip"
  rm -rf "$CACHE/pgsql" "$RT/pg"
  if command -v unzip >/dev/null; then unzip -q "$DL/pg-$PG_VERSION-win.zip" -d "$CACHE"
  else 7z x -y -o"$(W "$CACHE")" "$(W "$DL/pg-$PG_VERSION-win.zip")" >/dev/null; fi
  mv "$CACHE/pgsql" "$RT/pg"
  rm -rf "$RT/pg/pgAdmin 4" "$RT/pg/StackBuilder" "$RT/pg/doc" "$RT/pg/symbols"
fi
PGW="$(W "$RT/pg")"; PGC="$PGW/bin/pg_config.exe"

step "pgvector $PGVECTOR_VERSION"
if [ ! -f "$RT/pg/share/extension/vector.control" ]; then
  get "https://github.com/pgvector/pgvector/archive/refs/tags/v$PGVECTOR_VERSION.tar.gz" "pgvector-$PGVECTOR_VERSION.tar.gz"
  rm -rf "$CACHE/pgvector-$PGVECTOR_VERSION"; tar -xzf "$DL/pgvector-$PGVECTOR_VERSION.tar.gz" -C "$CACHE"
  ( cd "$CACHE/pgvector-$PGVECTOR_VERSION" && nmake /NOLOGO /F Makefile.win PGROOT="$PGW" && nmake /NOLOGO /F Makefile.win install PGROOT="$PGW" )
fi

step "Ontological extension (pgrx $PGRX_VERSION)"
command -v cargo-pgrx >/dev/null || cargo install cargo-pgrx --version "$PGRX_VERSION" --locked
cargo pgrx init --pg16 "$PGC"
( cd "$SRC/ontological/engine" && cargo pgrx install --release --no-default-features --features pg16 --pg-config "$PGC" )
ls "$RT/pg/lib" | grep -i ontological

step "Data fabric connectors (Rust: og_connectors, databricks_fdw)"
PG_CONFIG="$PGC" bash "$ROOT/scripts/build-connectors.sh"

step "Oracle: oracle_fdw (Windows release) + Instant Client Basic Light"
# Optional: without it the app greys out the Oracle engine (runtime.js fabricEngines), so a refused download
# leaves a warning on the run instead of failing the whole installer.
if [ -f "$RT/pg/share/extension/oracle_fdw.control" ]; then :
elif ! { get https://github.com/laurenz/oracle_fdw/releases/download/ORACLE_FDW_2_9_0/oracle_fdw-2.9.0-pg16-win64.zip oracle_fdw-2.9.0-pg16-win64.zip \
      && get https://download.oracle.com/otn_software/nt/instantclient/instantclient-basiclite-windows.zip instantclient-basiclite-windows.zip; }; then
  echo "::warning::Oracle downloads failed — this installer has no Oracle connector"
else
  rm -rf "$CACHE/oracle"; mkdir -p "$CACHE/oracle"
  unz "$DL/oracle_fdw-2.9.0-pg16-win64.zip" "$CACHE/oracle/fdw"; unz "$DL/instantclient-basiclite-windows.zip" "$CACHE/oracle/ic"
  cp "$CACHE/oracle/fdw/lib/oracle_fdw.dll" "$RT/pg/lib/"
  cp "$CACHE/oracle/fdw/share/extension/"oracle_fdw* "$RT/pg/share/extension/"
  # oci.dll is found the way Windows finds a DLL's dependencies: next to postgres.exe first. Oracle's
  # license and readme go with the libraries (a condition of its terms).
  IC="$(ls -d "$CACHE/oracle/ic"/instantclient_* | head -1)"
  cp "$IC"/*.dll "$RT/pg/bin/"
  mkdir -p "$RT/pg/share/oracle-instantclient"; cp "$IC"/BASIC_*LICENSE* "$IC"/BASIC_*README* "$RT/pg/share/oracle-instantclient/" 2>/dev/null || true
  cp "$CACHE/oracle/fdw/LICENSE.txt" "$RT/pg/share/oracle-instantclient/oracle_fdw-LICENSE.txt"
fi
ls "$RT/pg/lib" | grep -i -E "og_connectors|databricks_fdw|oracle_fdw"

step "Bolt gateway"
( cd "$SRC/ontological/bolt" && cargo build --release )
cp "$SRC/ontological/bolt/target/release/ontological-bolt.exe" "$RT/bin/"

step "bash for Studio's local sandbox (busybox-w32)"
# A pinned build, from this repository's `build-deps` release first: frippery.org refuses GitHub runners
# (403, 2026-12-04). Outside CI (no GITHUB_REPOSITORY / gh) it comes from frippery.org as before.
BUSYBOX=busybox-w64-FRP-6354-g5f09fb446.exe
BUSYBOX_SHA256=95343c871869cc0ab57ecec26b2f9af0370eb9c954f7e5ddd017163e4e0d09a0
if [ ! -s "$DL/$BUSYBOX" ] && [ -n "${GITHUB_REPOSITORY:-}" ] && command -v gh >/dev/null; then
  gh release download build-deps -R "$GITHUB_REPOSITORY" -p "$BUSYBOX" -D "$(W "$DL")" --clobber \
    || echo "::warning::build-deps release: $BUSYBOX not downloaded, trying frippery.org"
fi
get "https://frippery.org/files/busybox/$BUSYBOX" "$BUSYBOX"
[ "$(sha256sum "$DL/$BUSYBOX" | cut -d' ' -f1)" = "$BUSYBOX_SHA256" ] || { echo "::error::$BUSYBOX: sha256 mismatch" >&2; rm -f "$DL/$BUSYBOX"; exit 1; }
cp "$DL/$BUSYBOX" "$RT/bin/bash.exe"
"$RT/bin/bash.exe" -lc "printf 'sandbox bash ok\n'"

step "Ontological portal"
rm -rf "$RT/portal"; mkdir -p "$RT/portal"
cp -R "$SRC/ontological/portal/server" "$SRC/ontological/portal/web" "$SRC/ontological/portal/package.json" "$SRC/ontological/portal/package-lock.json" "$RT/portal/"
( cd "$RT/portal" && npm ci --omit=dev --no-audit --no-fund )
cp -R "$ROOT/overlay/portal/." "$RT/portal/"
cp "$ROOT/src/renderer/brand-box.svg" "$RT/portal/web/lite/brand-box.svg"
for p in "$ROOT"/patches/portal/*.patch; do ( cd "$RT/portal" && patch -p1 --forward --quiet < "$p" ); done

step "Python 3.12 + Studio"
uv python install 3.12
PYHOME="$(dirname "$(cygpath -u "$(uv python find --managed-python 3.12)")")"
rm -rf "$RT/studio"; mkdir -p "$RT/studio/app"
cp -R "$PYHOME" "$RT/studio/python"
PY="$(W "$RT/studio/python/python.exe")"
uv export --locked --no-dev --no-emit-project --project "$(W "$SRC/ontology-studio")" -o "$(W "$CACHE/studio-req.txt")" >/dev/null
grep -v '^-e ' "$CACHE/studio-req.txt" > "$CACHE/studio-req2.txt"
uv pip install --python "$PY" -r "$(W "$CACHE/studio-req2.txt")" --break-system-packages --link-mode copy
cp -R "$SRC/ontology-studio/backend" "$SRC/ontology-studio/skills" "$RT/studio/app/"
cp -R "$SRC/ontology-studio/cliagents/src/cliagents" "$RT/studio/app/"
for p in "$ROOT"/patches/studio-backend/*.patch; do ( cd "$RT/studio/app" && patch -p1 --forward --quiet < "$p" ); done
# Bytecode that stays valid once installed (as scripts/build-studio.sh does on macOS): the installer
# gives every file a new mtime and the app runs with PYTHONDONTWRITEBYTECODE=1, so timestamp pycs
# would be stale and each start would compile the whole of site-packages again. unchecked-hash pycs
# are used without looking at the source.
"$PY" -m compileall -q -j0 --invalidation-mode unchecked-hash "$(W "$RT/studio/python/Lib")" "$(W "$RT/studio/app")" >/dev/null || true
( cd "$RT/studio/app" && PYTHONPATH="$(W "$RT/studio/app")" "$PY" -c 'import backend.src.host.app, backend.src.modules.ontology_mcp.__main__' )
# Studio's sandbox runs subprocess(["bash", …]): Windows looks in python.exe's own folder before
# System32 (where WSL's bash.exe launcher sits) and before PATH — so bash goes next to python.exe too
cp "$RT/bin/bash.exe" "$RT/studio/python/bash.exe"
( cd "$RT/studio/app" && "$PY" -c "import subprocess; r = subprocess.run(['bash', '-lc', \"printf '__sandbox_ready__'\"], capture_output=True, text=True); print(r.returncode, repr(r.stdout), r.stderr[:200]); assert r.stdout == '__sandbox_ready__'" )

step "kinetic-action + the sample systems' packages"
rm -rf "$RT/kinetic"; mkdir -p "$RT/kinetic/app"
uv export --locked --no-dev --no-emit-project --project "$(W "$SRC/kinetic-action")" -o "$(W "$CACHE/kinetic-req.txt")" >/dev/null
grep -v '^-e ' "$CACHE/kinetic-req.txt" > "$CACHE/kinetic-req2.txt"
uv pip install --python "$PY" --target "$(W "$RT/kinetic/site")" -r "$(W "$CACHE/kinetic-req2.txt")" --link-mode copy
cp -R "$SRC/kinetic-action/app" "$RT/kinetic/app/"
for p in "$ROOT"/patches/kinetic-action/*.patch; do
  [ -e "$p" ] || continue
  ( cd "$RT/kinetic/app" && patch -p1 --forward --quiet < "$p" ) || { echo "patch failed: $p" >&2; exit 1; }
done
"$PY" -m compileall -q -j0 --invalidation-mode unchecked-hash "$(W "$RT/kinetic/site")" "$(W "$RT/kinetic/app")" >/dev/null || true
( cd "$RT/kinetic/app" && PYTHONPATH="$(W "$RT/kinetic/site");$(W "$RT/kinetic/app")" "$PY" -c 'import app.main, fastapi, uvicorn, psycopg' )

step "Studio SPA"
FB="$CACHE/build/frontend"; rm -rf "$FB"; mkdir -p "$FB"
cp -R "$SRC/ontology-studio/frontend/." "$FB/"
cp -R "$ROOT/overlay/studio-frontend/." "$FB/"
for f in brand-box.svg brand-box-small.svg brand-lockup.svg; do cp "$ROOT/src/renderer/$f" "$FB/public/$f"; done
cp "$ROOT/src/renderer/brand-box.svg" "$FB/public/favicon.svg"
for p in "$ROOT"/patches/studio-frontend/*.patch; do ( cd "$FB" && patch -p1 --forward --quiet < "$p" ); done
# npm install, not ci: Studio's lock file lacks the Windows-only optional packages (@emnapi/*); this is a build copy
( cd "$FB" && npm install --no-audit --no-fund && VITE_API_BASE= VITE_GRAPH_CONSOLE=ontological VITE_PORTAL_GRAPH=ontology \
    npx vite build --outDir "$(W "$RT/frontend")" --emptyOutDir )

step "Microsoft Visual C++ runtime (next to every MSVC-built exe)"
# EDB's zip, pgrx's ontological.dll, the Rust connectors and ontological-bolt.exe are all linked against
# the dynamic VC++ runtime. The runner has it system-wide, a clean PC (an Azure VM, a new laptop) does
# not: initdb.exe then exits 0xC0000135 (STATUS_DLL_NOT_FOUND) before printing anything. Windows looks
# next to the exe first, so a copy in each bin folder is enough (the redistributable terms allow it).
CRT=""
if [ -n "${VCToolsRedistDir:-}" ]; then
  CRT="$(ls -d "$(cygpath -u "$VCToolsRedistDir")"x64/Microsoft.VC*.CRT 2>/dev/null | sort | tail -1)"
fi
[ -n "$CRT" ] || CRT="$(cygpath -u "${SYSTEMROOT:-C:\Windows}")/System32"
for d in "$RT/pg/bin" "$RT/bin"; do
  for f in vcruntime140.dll vcruntime140_1.dll msvcp140.dll msvcp140_1.dll msvcp140_2.dll concrt140.dll; do
    if [ -f "$CRT/$f" ]; then cp -f "$CRT/$f" "$d/"; fi
  done
  [ -f "$d/vcruntime140.dll" ] && [ -f "$d/vcruntime140_1.dll" ] || { echo "VC++ runtime not found in $CRT" >&2; exit 1; }
done
echo "from $CRT"

step "installer"
( cd "$ROOT" && npm ci --no-audit --no-fund && npx electron-builder --win --x64 --config electron-builder.yml --publish never )
ls -la "$ROOT/dist" | grep -i -E "\.exe$" || true
