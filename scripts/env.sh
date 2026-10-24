# Build-time environment. Everything lives under .cache/ inside this project,
# so building never touches ~/.cargo, ~/.rustup, ~/.pgrx or Homebrew.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ROOT
export CACHE="$ROOT/.cache"
export RUSTUP_HOME="$CACHE/rustup"
export CARGO_HOME="$CACHE/cargo"
export PGRX_HOME="$CACHE/pgrx"
export PG_PREFIX="$ROOT/runtime/pg"          # the PostgreSQL tree that ships in the app
export PATH="$CARGO_HOME/bin:$PG_PREFIX/bin:$PATH"
export PG_VERSION="${PG_VERSION:-16.15}"
export PGVECTOR_VERSION="${PGVECTOR_VERSION:-0.8.7}"
export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-13.0}"
