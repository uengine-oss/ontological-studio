#!/usr/bin/env bash
# Ontological DB for macOS (arm64 or x86_64, the build machine's): the pgrx extension (installed into runtime/pg)
# and the Bolt gateway (runtime/bin/ontological-bolt). Portal (management API)
# is copied as-is with its production node_modules.
set -euo pipefail
source "$(dirname "$0")/env.sh"
OG="$ROOT/vendor/ontological"
[ -d "$OG/engine" ] || bash "$ROOT/scripts/fetch-sources.sh"
export CARGO_TARGET_DIR="$CACHE/target"

[ -f "$PGRX_HOME/config.toml" ] || cargo pgrx init --pg16 "$PG_PREFIX/bin/pg_config"
( cd "$OG/engine" && cargo pgrx install --release --no-default-features --features pg16 \
      --pg-config "$PG_PREFIX/bin/pg_config" )
( cd "$OG/bolt" && cargo build --release )
mkdir -p "$ROOT/runtime/bin"
cp "$CARGO_TARGET_DIR/release/ontological-bolt" "$ROOT/runtime/bin/"
strip -x "$ROOT/runtime/bin/ontological-bolt" || true

# portal = Ontological's own console + management API (/api/cypher, /api/schema-change ...)
bash "$ROOT/scripts/build-portal.sh"
ls -la "$PG_PREFIX/lib/postgresql/ontological"* "$ROOT/runtime/bin/"
