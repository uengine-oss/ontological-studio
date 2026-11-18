#!/usr/bin/env bash
# Linux (server mode) data-fabric connector for MySQL/MariaDB: mysql_fdw + MariaDB Connector/C,
# built against runtime/pg. The macOS build (build-fdw.sh) relies on hdiutil and .dylib install
# names; on Linux the runtime stays where it was built, so absolute paths are fine.
#
#   bash scripts/build-fdw-linux.sh           build into .cache/fdw-linux, then install into runtime/pg
#   bash scripts/build-fdw-linux.sh stage     build only
#   bash scripts/build-fdw-linux.sh install   install what was built
#
# Client library: MariaDB Connector/C 3.4 (LGPL-2.1) with the system OpenSSL (TLS and MySQL 8's
# caching_sha2_password). Downloads go to .cache/dl — nothing is installed system-wide.
# Oracle (oracle_fdw) and SQL Server (tds_fdw) are not built here yet.
set -euo pipefail
source "$(dirname "$0")/env.sh"
MODE="${1:-all}"
DL="$CACHE/dl"; W="$CACHE/fdw-linux"; P="$W/prefix"; S="$W/src"
PGC="$PG_PREFIX/bin/pg_config"
MDB=mariadb-connector-c-3.4.11
mkdir -p "$DL" "$P" "$S"
cmake() { uv tool run --from cmake cmake "$@"; }
get() { [ -s "$DL/$2" ] || curl -sSfL --retry 3 -o "$DL/$2" "$1"; }

stage() {
  get https://github.com/mariadb-corporation/mariadb-connector-c/archive/refs/tags/v${MDB##*-}.tar.gz $MDB.tar.gz
  get https://github.com/EnterpriseDB/mysql_fdw/archive/refs/tags/REL-2_9_3.tar.gz mysql_fdw-2.9.3.tar.gz
  # MariaDB Connector/C — client auth plugins compiled in, so nothing is looked up in a plugin directory
  if [ ! -f "$P/mariadb/lib/mariadb/libmariadb.so.3" ]; then
    rm -rf "$S/$MDB"; tar xzf "$DL/$MDB.tar.gz" -C "$S"
    ( cd "$S/$MDB" && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$P/mariadb" \
        -DWITH_SSL=OPENSSL -DWITH_UNIT_TESTS=OFF -DWITH_CURL=OFF -DCLIENT_PLUGIN_CACHING_SHA2_PASSWORD=STATIC \
        -DCLIENT_PLUGIN_SHA256_PASSWORD=STATIC -DCLIENT_PLUGIN_CLIENT_ED25519=STATIC -DCLIENT_PLUGIN_DIALOG=STATIC \
        -DCLIENT_PLUGIN_MYSQL_CLEAR_PASSWORD=STATIC >/dev/null && cmake --build build -j"$NPROC" >/dev/null && cmake --install build >/dev/null )
  fi
  rm -rf "$W/b"; mkdir -p "$W/b"
  tar xzf "$DL/mysql_fdw-2.9.3.tar.gz" -C "$W/b"
  # this package's fixes to mysql_fdw (patches/mysql_fdw) — a patch that no longer fits stops the build
  for p in "$ROOT"/patches/mysql_fdw/*.patch; do
    ( cd "$W/b"/mysql_fdw-* && patch -p1 --forward --quiet < "$p" ) || { echo "patch failed: $p" >&2; exit 1; }
  done
  # mysql_fdw dlopen()s the client library by name: point it at the copy installed next to PostgreSQL
  ( cd "$W/b"/mysql_fdw-* && sed -i "s|^PG_CPPFLAGS += -D _MYSQL_LIBNAME=.*|PG_CPPFLAGS += -D _MYSQL_LIBNAME=\\\\\"$PG_PREFIX/lib/libmariadb.so.3\\\\\"|" Makefile )
  fdw_make >/dev/null
  ls -la "$W/b"/mysql_fdw-*/mysql_fdw.so | awk '{print $5, $NF}'
}

fdw_make() {
  ( cd "$W/b"/mysql_fdw-* && make -s USE_PGXS=1 PG_CONFIG="$PGC" MYSQL_CONFIG="$P/mariadb/bin/mariadb_config" "$@" )
}

install() {
  fdw_make install >/dev/null   # module + control + SQL, where pg_config says
  cp -fL "$P/mariadb/lib/mariadb/libmariadb.so.3" "$PG_PREFIX/lib/"
  echo "== mysql_fdw"; ldd "$PG_PREFIX/lib/postgresql/mysql_fdw.so" | awk '{print "  " $1, $3}'
}

case "$MODE" in
  stage) stage ;;
  install) install ;;
  *) stage; install ;;
esac
