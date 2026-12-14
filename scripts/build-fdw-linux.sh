#!/usr/bin/env bash
# Linux (server mode) data-fabric connectors in C, built against runtime/pg, with their client libraries:
#   mysql_fdw  + MariaDB Connector/C   MySQL / MariaDB
#   oracle_fdw + Oracle Instant Client Oracle
#   tds_fdw    + FreeTDS               SQL Server / Azure SQL
# (The Rust connectors — og_connectors, databricks_fdw — are scripts/build-connectors.sh, the same on
# every OS.) The macOS build (build-fdw.sh) relies on hdiutil and .dylib install names; on Linux the
# runtime stays where it was built, so absolute paths (run paths into runtime/pg/lib) are fine.
#
#   bash scripts/build-fdw-linux.sh           build into .cache/fdw-linux, then install into runtime/pg
#   bash scripts/build-fdw-linux.sh stage     build only
#   bash scripts/build-fdw-linux.sh install   install what was built
#
# Client libraries (downloads go to .cache/dl — nothing is installed system-wide):
#   MariaDB Connector/C 3.4 (LGPL-2.1)    with the system OpenSSL (TLS, MySQL 8's caching_sha2_password)
#   FreeTDS (LGPL-2.0)                    DB-Library (libsybdb), system OpenSSL
#   Oracle Instant Client Basic Light 23  proprietary, redistributable unmodified under Oracle's terms (the
#                                         license goes with it into lib/oracle); it needs libaio, built here
#                                         from source (LGPL-2.1) and put next to it — not every distribution
#                                         has libaio.so.1 (Ubuntu 24.04+ renamed it libaio.so.1t64)
set -euo pipefail
source "$(dirname "$0")/env.sh"
MODE="${1:-all}"
DL="$CACHE/dl"; W="$CACHE/fdw-linux"; P="$W/prefix"; S="$W/src"
PGC="$PG_PREFIX/bin/pg_config"
MDB=mariadb-connector-c-3.4.11; AIO=libaio-0.3.113
case "$(uname -m)" in aarch64|arm64) IC_ARCH=linux-arm64 ;; *) IC_ARCH=linuxx64 ;; esac
IC_URL=https://download.oracle.com/otn_software/linux/instantclient
mkdir -p "$DL" "$P" "$S"
cmake() { uv tool run --from cmake cmake "$@"; }
get() { [ -s "$DL/$2" ] || curl -sSfL --retry 3 -o "$DL/$2" "$1"; }

stage() {
  get https://github.com/mariadb-corporation/mariadb-connector-c/archive/refs/tags/v${MDB##*-}.tar.gz $MDB.tar.gz
  get https://github.com/EnterpriseDB/mysql_fdw/archive/refs/tags/REL-2_9_3.tar.gz mysql_fdw-2.9.3.tar.gz
  get https://github.com/laurenz/oracle_fdw/archive/refs/tags/ORACLE_FDW_2_9_0.tar.gz oracle_fdw-2.9.0.tar.gz
  get https://github.com/tds-fdw/tds_fdw/archive/refs/tags/v2.0.5.tar.gz tds_fdw-2.0.5.tar.gz
  get https://www.freetds.org/files/stable/freetds-patched.tar.gz freetds-patched.tar.gz
  get https://deb.debian.org/debian/pool/main/liba/libaio/libaio_${AIO#libaio-}.orig.tar.gz $AIO.tar.gz
  for z in basiclite sdk; do get "$IC_URL/instantclient-$z-$IC_ARCH.zip" "instantclient-$z-$IC_ARCH.zip"; done
  # MariaDB Connector/C — client auth plugins compiled in, so nothing is looked up in a plugin directory
  if [ ! -f "$P/mariadb/lib/mariadb/libmariadb.so.3" ]; then
    rm -rf "$S/$MDB"; tar xzf "$DL/$MDB.tar.gz" -C "$S"
    ( cd "$S/$MDB" && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$P/mariadb" \
        -DWITH_SSL=OPENSSL -DWITH_UNIT_TESTS=OFF -DWITH_CURL=OFF -DCLIENT_PLUGIN_CACHING_SHA2_PASSWORD=STATIC \
        -DCLIENT_PLUGIN_SHA256_PASSWORD=STATIC -DCLIENT_PLUGIN_CLIENT_ED25519=STATIC -DCLIENT_PLUGIN_DIALOG=STATIC \
        -DCLIENT_PLUGIN_MYSQL_CLEAR_PASSWORD=STATIC >/dev/null && cmake --build build -j"$NPROC" >/dev/null && cmake --install build >/dev/null )
  fi
  # FreeTDS (DB-Library only)
  if [ ! -f "$P/freetds/lib/libsybdb.so.5" ]; then
    rm -rf "$S"/freetds-*; tar xzf "$DL/freetds-patched.tar.gz" -C "$S"
    # sysconfdir: where it reads locales.conf (install() writes one with an ISO date format)
    ( cd "$S"/freetds-* && ./configure --prefix="$P/freetds" --sysconfdir="$PG_PREFIX/share/freetds" --with-openssl --disable-odbc --disable-apps \
        --disable-server --disable-pool --enable-msdblib CFLAGS=-O2 >/dev/null && make -j"$NPROC" >/dev/null && make install >/dev/null )
  fi
  # libaio for Instant Client
  if [ ! -f "$P/libaio/lib/libaio.so.1" ]; then
    rm -rf "$S/$AIO"; tar xzf "$DL/$AIO.tar.gz" -C "$S"
    ( cd "$S/$AIO" && make -s prefix="$P/libaio" >/dev/null && make -s prefix="$P/libaio" install >/dev/null )
    ( cd "$P/libaio/lib" && [ -e libaio.so.1 ] || ln -sf "$(ls libaio.so.1.* | head -1)" libaio.so.1 )
  fi
  # Oracle Instant Client (Basic Light + SDK headers)
  if [ ! -f "$P/instantclient/sdk/include/oci.h" ]; then
    rm -rf "$P/instantclient" "$S/ic"; mkdir -p "$S/ic"
    for z in basiclite sdk; do ( cd "$S/ic" && python3 -m zipfile -e "$DL/instantclient-$z-$IC_ARCH.zip" . ); done
    mv "$S/ic"/instantclient_* "$P/instantclient"
    # the archives hold symbolic links (libclntsh.so → libclntsh.so.23.1), which python's zipfile
    # writes out as small files holding the target's name: make them links again
    ( cd "$P/instantclient" && for f in *.so*; do
        [ "$(stat -c %s "$f")" -lt 64 ] && t=$(cat "$f") && [ -f "$t" ] && ln -sf "$t" "$f"
      done; true )
  fi
  rm -rf "$W/b"; mkdir -p "$W/b"
  tar xzf "$DL/mysql_fdw-2.9.3.tar.gz" -C "$W/b"; tar xzf "$DL/oracle_fdw-2.9.0.tar.gz" -C "$W/b"; tar xzf "$DL/tds_fdw-2.0.5.tar.gz" -C "$W/b"
  # this package's fixes to mysql_fdw (patches/mysql_fdw) — a patch that no longer fits stops the build
  for p in "$ROOT"/patches/mysql_fdw/*.patch; do
    ( cd "$W/b"/mysql_fdw-* && patch -p1 --forward --quiet < "$p" ) || { echo "patch failed: $p" >&2; exit 1; }
  done
  # mysql_fdw dlopen()s the client library by name: point it at the copy installed next to PostgreSQL
  ( cd "$W/b"/mysql_fdw-* && sed -i "s|^PG_CPPFLAGS += -D _MYSQL_LIBNAME=.*|PG_CPPFLAGS += -D _MYSQL_LIBNAME=\\\\\"$PG_PREFIX/lib/libmariadb.so.3\\\\\"|" Makefile )
  # as on macOS (build-fdw.sh): a password_file user mapping option, no password in tds_fdw's logs
  for p in "$ROOT"/patches/fdw/*.patch; do ( cd "$W/b" && patch -p1 --forward --quiet < "$p" ); done
  for f in mysql oracle tds; do fdw_make $f >/dev/null; done
  ls -la "$W/b"/*/*_fdw.so | awk '{print $5, $NF}'
}

# one FDW's make, with the variables that point it at our client libraries; oracle_fdw and tds_fdw
# find theirs through a run path into runtime/pg/lib (mysql_fdw dlopen()s an absolute path)
fdw_make() {
  local name=$1; shift
  ( cd "$W/b/${name}_fdw-"* && case $name in
      mysql)  make -s USE_PGXS=1 PG_CONFIG="$PGC" MYSQL_CONFIG="$P/mariadb/bin/mariadb_config" "$@" ;;
      # DT_RPATH (not RUNPATH): it also finds libclntsh's own dependencies (libnnz, libaio …), whose
      # Oracle-built libraries carry no run path of their own
      oracle) make -s USE_PGXS=1 PG_CONFIG="$PGC" ORACLE_HOME="$P/instantclient" enable_rpath=no PG_LDFLAGS="-Wl,--disable-new-dtags -Wl,-rpath,$PG_PREFIX/lib/oracle" "$@" ;;
      tds)    make -s USE_PGXS=1 PG_CONFIG="$PGC" TDS_INCLUDE="-I$P/freetds/include" PG_LDFLAGS="-L$P/freetds/lib -Wl,-rpath,$PG_PREFIX/lib" "$@" ;;
    esac )
}

install() {
  local L="$PG_PREFIX/lib"
  for f in mysql oracle tds; do fdw_make $f install >/dev/null; done   # module + control + SQL, where pg_config says
  cp -fL "$P/mariadb/lib/mariadb/libmariadb.so.3" "$L/"
  cp -fL "$P/freetds/lib/libsybdb.so.5" "$L/"
  # DB-Library hands SQL Server's DATETIME/SMALLDATETIME over as text in this format; FreeTDS' own
  # default ("Jun  1 2024 06:30:00:000PM") is nothing PostgreSQL reads. %z is milliseconds.
  mkdir -p "$PG_PREFIX/share/freetds"
  printf '[default]\n\tdate format = %%Y-%%m-%%d %%H:%%M:%%S.%%z\n' > "$PG_PREFIX/share/freetds/locales.conf"
  # Instant Client keeps its own directory; Oracle's license and readme go with it (a condition of its terms)
  rm -rf "$L/oracle.new"; mkdir -p "$L/oracle.new"
  ( cd "$P/instantclient" && cp -a *.so* BASIC_*LICENSE* BASIC_*README* "$L/oracle.new/" )
  cp -fL "$P/libaio/lib/libaio.so.1" "$L/oracle.new/"
  rm -rf "$L/oracle"; mv "$L/oracle.new" "$L/oracle"
  for f in mysql_fdw oracle_fdw tds_fdw; do echo "== $f"; ldd "$L/postgresql/$f.so" | { grep -E "mariadb|sybdb|clntsh|not found" || true; } | awk '{print "  " $1, $3}'; done
}

case "$MODE" in
  stage) stage ;;
  install) install ;;
  *) stage; install ;;
esac
