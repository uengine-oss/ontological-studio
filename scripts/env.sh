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
# Build for the machine's own architecture: arm64 (Apple Silicon) or x86_64 (Intel).
export HOST_ARCH="$(uname -m)"
# cliagents in the Studio backend: a pinned commit, not whatever the Studio checkout's submodule holds —
# uengine-oss/cliagents feat/steerable-turns (open_turn: steering for Claude Code and Codex) merged with
# the process management (ManagedProcess) the Studio runners also import. patches/studio-backend/0014
# needs it. CLIAGENTS_SRC: any clone of that repository that has the commit.
export CLIAGENTS_SRC="${CLIAGENTS_SRC:-/Users/uengine/worktrees/cliagents-steer}"
export CLIAGENTS_REV="${CLIAGENTS_REV:-9adb52b26c83d9bd4c1bd2ee8da52125aa6b5be9}"
# Sources: the developer checkouts when they exist, otherwise the committed snapshot (sources/).
[ -d /Users/uengine/ontologic/ontology-studio ] || export ONTOLOGY_STUDIO_SRC="${ONTOLOGY_STUDIO_SRC:-$ROOT/sources/ontology-studio}"
[ -d /Users/uengine/ontologic/kinetic-action ] || export KINETIC_ACTION_SRC="${KINETIC_ACTION_SRC:-$ROOT/sources/kinetic-action}"
