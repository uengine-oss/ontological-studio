#!/usr/bin/env bash
# PostgreSQL 16 (server + postgres_fdw) + pgvector, built from source into
# runtime/pg. This tree is what the app ships; nothing is taken from Homebrew,
# so the bundle has no dependency outside macOS itself.
set -euo pipefail
source "$(dirname "$0")/env.sh"
SRC="$CACHE/src"; mkdir -p "$SRC" "$CACHE/dl"
cd "$CACHE/dl"
[ -f postgresql-$PG_VERSION.tar.bz2 ] || curl -sSfLO https://ftp.postgresql.org/pub/source/v$PG_VERSION/postgresql-$PG_VERSION.tar.bz2
[ -f pgvector-$PGVECTOR_VERSION.tar.gz ] || curl -sSfL -o pgvector-$PGVECTOR_VERSION.tar.gz https://github.com/pgvector/pgvector/archive/refs/tags/v$PGVECTOR_VERSION.tar.gz

if [ ! -x "$PG_PREFIX/bin/postgres" ]; then
  rm -rf "$SRC/postgresql-$PG_VERSION"; tar -xjf postgresql-$PG_VERSION.tar.bz2 -C "$SRC"
  cd "$SRC/postgresql-$PG_VERSION"
  # Local-only server: no TLS, no ICU, no readline -> no third-party dylibs.
  ./configure --prefix="$PG_PREFIX" --without-icu --without-readline \
      --without-openssl --without-zstd --without-lz4 --with-zlib >/dev/null
  make -j"$(sysctl -n hw.ncpu)" -s
  make -s install
  make -s -C contrib/postgres_fdw install
fi

if [ ! -f "$PG_PREFIX/share/postgresql/extension/vector.control" ]; then
  rm -rf "$SRC/pgvector-$PGVECTOR_VERSION"; tar -xzf "$CACHE/dl/pgvector-$PGVECTOR_VERSION.tar.gz" -C "$SRC"
  cd "$SRC/pgvector-$PGVECTOR_VERSION"
  # OPTFLAGS="" : no -march=native, so the binary runs on any Mac of that architecture.
  make -s PG_CONFIG="$PG_PREFIX/bin/pg_config" OPTFLAGS=""
  make -s PG_CONFIG="$PG_PREFIX/bin/pg_config" install
fi
"$PG_PREFIX/bin/postgres" --version
