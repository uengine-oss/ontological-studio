#!/usr/bin/env bash
# Data-fabric connectors beyond PostgreSQL: MySQL/MariaDB (mysql_fdw), Oracle (oracle_fdw),
# SQL Server (tds_fdw) — built against runtime/pg, with the client libraries they need.
#
#   bash scripts/build-fdw.sh           build into .cache/fdw, then install into runtime/pg
#   bash scripts/build-fdw.sh stage     build only (runtime/pg untouched — e.g. while the app runs from it)
#   bash scripts/build-fdw.sh install   install what was built
#
# Client libraries:
#   OpenSSL 3.5 (Apache-2.0)               TLS and MySQL 8's caching_sha2_password key exchange
#   MariaDB Connector/C 3.4 (LGPL-2.1)     speaks the MySQL protocol; auth plugins built in (no plugin dir)
#   FreeTDS (LGPL-2.0)                     TDS for SQL Server (DB-Library, libsybdb)
#   Oracle Instant Client Basic Light 23   proprietary, redistributable under Oracle's Instant Client terms;
#                                          Basic Light = English messages, UTF-8/Latin character sets only
# Everything is downloaded into .cache/dl and built in .cache/fdw — nothing goes to Homebrew or ~.
set -euo pipefail
source "$(dirname "$0")/env.sh"
MODE="${1:-all}"
DL="$CACHE/dl"; W="$CACHE/fdw"; P="$W/prefix"; S="$W/src"
PGC="$PG_PREFIX/bin/pg_config"
OSSL=openssl-3.5.9; MDB=mariadb-connector-c-3.4.11
JOBS=$(sysctl -n hw.ncpu)
mkdir -p "$P" "$S"
cmake() { uv tool run --from cmake cmake "$@"; }

stage() {
  # OpenSSL
  if [ ! -f "$P/openssl/lib/libssl.3.dylib" ]; then
    rm -rf "$S/$OSSL"; tar xzf "$DL/$OSSL.tar.gz" -C "$S"
    ( cd "$S/$OSSL" && ./Configure darwin64-arm64-cc shared no-tests no-docs --prefix="$P/openssl" --libdir=lib \
        -mmacosx-version-min="$MACOSX_DEPLOYMENT_TARGET" >/dev/null && make -j"$JOBS" >/dev/null && make install_sw >/dev/null )
  fi
  # MariaDB Connector/C — the client plugins MySQL 8 servers ask for are compiled in, so nothing is
  # looked up in a plugin directory at run time
  if [ ! -f "$P/mariadb/lib/mariadb/libmariadb.3.dylib" ]; then
    rm -rf "$S/$MDB"; tar xzf "$DL/$MDB.tar.gz" -C "$S"
    ( cd "$S/$MDB" && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$P/mariadb" \
        -DCMAKE_OSX_DEPLOYMENT_TARGET="$MACOSX_DEPLOYMENT_TARGET" -DWITH_SSL=OPENSSL -DOPENSSL_ROOT_DIR="$P/openssl" \
        -DWITH_UNIT_TESTS=OFF -DWITH_CURL=OFF -DCLIENT_PLUGIN_CACHING_SHA2_PASSWORD=STATIC \
        -DCLIENT_PLUGIN_SHA256_PASSWORD=STATIC -DCLIENT_PLUGIN_CLIENT_ED25519=STATIC -DCLIENT_PLUGIN_DIALOG=STATIC \
        -DCLIENT_PLUGIN_MYSQL_CLEAR_PASSWORD=STATIC >/dev/null && cmake --build build -j"$JOBS" >/dev/null && cmake --install build >/dev/null )
  fi
  # FreeTDS (DB-Library only)
  if [ ! -f "$P/freetds/lib/libsybdb.5.dylib" ]; then
    rm -rf "$S"/freetds-*; tar xzf "$DL/freetds-patched.tar.gz" -C "$S"
    ( cd "$S"/freetds-* && ./configure --prefix="$P/freetds" --with-openssl="$P/openssl" --disable-odbc --disable-apps \
        --disable-server --disable-pool --enable-msdblib CFLAGS="-O2 -mmacosx-version-min=$MACOSX_DEPLOYMENT_TARGET" >/dev/null \
        && make -j"$JOBS" >/dev/null && make install >/dev/null )
  fi
  # Oracle Instant Client (Basic Light + SDK headers), from Oracle's DMGs
  if [ ! -f "$P/instantclient/sdk/include/oci.h" ]; then
    rm -rf "$P/instantclient"; mkdir -p "$P/instantclient"
    for dmg in basiclite sdk; do
      mnt=$(mktemp -d); hdiutil attach -quiet -nobrowse -readonly -mountpoint "$mnt" "$DL/instantclient-$dmg-macos-arm64.dmg"
      src=$(find "$mnt" -maxdepth 1 -type d -name 'instantclient*' | head -1); [ -n "$src" ] || src="$mnt"
      rsync -a --exclude '*.sh' "$src/" "$P/instantclient/"
      hdiutil detach -quiet "$mnt"
    done
    ( cd "$P/instantclient" && [ -e libclntsh.dylib ] || ln -s "$(ls libclntsh.dylib.* | head -1)" libclntsh.dylib )
  fi
  # the three FDWs, each from a clean copy of its source
  rm -rf "$W/b"; mkdir -p "$W/b"
  tar xzf "$DL/mysql_fdw-2.9.3.tar.gz" -C "$W/b"; tar xzf "$DL/oracle_fdw-2.9.0.tar.gz" -C "$W/b"; tar xzf "$DL/tds_fdw-2.0.5.tar.gz" -C "$W/b"
  # mysql_fdw dlopen()s the client library by name. Point it next to itself instead of the
  # system search path: @loader_path is mysql_fdw.dylib's directory (lib/postgresql).
  ( cd "$W/b"/mysql_fdw-* && sed -i '' 's|^PG_CPPFLAGS += -D _MYSQL_LIBNAME=.*|PG_CPPFLAGS += -D _MYSQL_LIBNAME=\\"@loader_path/../libmariadb.3.dylib\\"|' Makefile )
  for f in mysql oracle tds; do fdw_make $f >/dev/null; done
  ls -la "$W/b"/*/*.dylib | awk '{print $5, $NF}'
}

# one FDW's make, with the variables that point it at our client libraries
fdw_make() {
  local name=$1; shift
  ( cd "$W/b/${name}_fdw-"* && case $name in
      mysql)  make -s USE_PGXS=1 PG_CONFIG="$PGC" MYSQL_CONFIG="$P/mariadb/bin/mariadb_config" "$@" ;;
      # Instant Client is installed in lib/oracle with its own @rpath install names: link that run path in
      oracle) make -s USE_PGXS=1 PG_CONFIG="$PGC" ORACLE_HOME="$P/instantclient" PG_LDFLAGS="-Wl,-rpath,@loader_path/../oracle" "$@" ;;
      tds)    make -s USE_PGXS=1 PG_CONFIG="$PGC" TDS_INCLUDE="-I$P/freetds/include" PG_LDFLAGS="-L$P/freetds/lib" "$@" ;;
    esac )
}

install() {
  local L="$PG_PREFIX/lib" X="$PG_PREFIX/share/postgresql/extension"
  for f in mysql oracle tds; do fdw_make $f install >/dev/null; done   # module + control + SQL, where pg_config says
  cp -f "$P"/openssl/lib/libssl.3.dylib "$P"/openssl/lib/libcrypto.3.dylib "$L/"
  cp -f "$P"/mariadb/lib/mariadb/libmariadb.3.dylib "$L/"
  cp -f "$P"/freetds/lib/libsybdb.5.dylib "$L/"
  # Instant Client keeps its own directory and its own (Oracle-signed) install names
  rm -rf "$L/oracle"; mkdir -p "$L/oracle"
  rsync -a --exclude sdk --exclude '*.jar' --exclude '*.txt' --exclude 'BASIC_*' --exclude 'SDK_*' "$P/instantclient/" "$L/oracle/"
  chmod u+w "$L"/libssl.3.dylib "$L"/libcrypto.3.dylib "$L"/libmariadb.3.dylib "$L"/libsybdb.5.dylib
  bash "$ROOT/scripts/fix-dylibs.sh" >/dev/null
  for f in mysql_fdw oracle_fdw tds_fdw; do echo "== $f"; otool -L "$L/postgresql/$f.dylib" | tail -n +2 | awk '{print "  " $1}'; done
  ls "$X" | grep -E "^(mysql|oracle|tds)_fdw"
}

case "$MODE" in
  stage) stage ;;
  install) install ;;
  all) stage; install ;;
  *) echo "usage: $0 [stage|install]"; exit 2 ;;
esac
