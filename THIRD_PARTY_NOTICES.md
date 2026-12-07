# Third-party notices — Ontological Studio

Ontological Studio 0.1.2 for macOS (arm64) contains the components below. Each keeps its own license; the app's own license (`LICENSE`, with `LICENSE-ADDITIONAL-TERMS.md`) does not change theirs.
The full license, notice and copyright texts are in `legal/third-party/<folder>/` — in the app: **Help › License and open-source notices**, folder `third-party`.

This file and `legal/third-party/` are generated from the build by `scripts/third-party-notices.py`; do not edit them by hand.

## uEngine Solutions components under their own licenses

- **Ontological DB** (the `ontological` PostgreSQL extension, the Bolt gateway `ontological-bolt` and the portal): **Apache-2.0** — <https://github.com/uengine-oss/ontological-db>. Folder `ontological-db`.
- **cliagents**: **MIT** — <https://github.com/uengine-oss/cliagents>. Folder `cliagents`.

## Components

| Component | Version | License | How it is combined | Source | Folder |
|---|---|---|---|---|---|
| Electron | 33.2.1 | MIT | application runtime: the app's own JavaScript runs on it | https://github.com/electron/electron/tree/v33.2.1 | `electron` |
| Chromium (in Electron Framework) | 130.0.6723.137 | BSD-3-Clause and the licenses listed in LICENSES.chromium.html (incl. LGPL-2.1 Blink, MPL-2.0 NSS) | statically linked into Electron Framework | https://chromium.googlesource.com/chromium/src/+/refs/tags/130.0.6723.137 | `electron` |
| FFmpeg (Chromium build) | Chromium 130.0.6723.137 | LGPL-2.1-or-later | dynamic library Electron Framework.framework/Libraries/libffmpeg.dylib | https://chromium.googlesource.com/chromium/third_party/ffmpeg (revision in Chromium's DEPS) | `electron` |
| Node.js (in Electron) | 20.18.1 | MIT (+ bundled components, see LICENSES.chromium.html) | statically linked into Electron Framework | https://github.com/nodejs/node/tree/v20.18.1 | `electron` |
| Squirrel.Mac, Mantle, ReactiveObjC | Electron 33.2.1 | MIT (Squirrel.Mac also BSD-2-Clause bsdiff) | macOS frameworks inside the app bundle (Electron's auto-update support) | https://github.com/Squirrel/Squirrel.Mac | `electron` |
| PostgreSQL (server, client tools, libpq, postgres_fdw) | 16.15 | PostgreSQL | separate process (server and client tools); built from source without readline, ICU, OpenSSL | https://ftp.postgresql.org/pub/source/v16.15/postgresql-16.15.tar.bz2 | `postgresql` |
| pgvector | 0.8.7 | PostgreSQL | extension module loaded by the PostgreSQL server | https://github.com/pgvector/pgvector/archive/refs/tags/v0.8.7.tar.gz | `pgvector` |
| mysql_fdw | 2.9.3 | PostgreSQL (EnterpriseDB) | extension module loaded by the PostgreSQL server | https://github.com/EnterpriseDB/mysql_fdw/archive/refs/tags/REL-2_9_3.tar.gz | `mysql_fdw` |
| oracle_fdw | 2.9.0 | PostgreSQL (CYBERTEC, Stadt Wien) | extension module loaded by the PostgreSQL server | https://github.com/laurenz/oracle_fdw/archive/refs/tags/ORACLE_FDW_2_9_0.tar.gz | `oracle_fdw` |
| tds_fdw | 2.0.5 | PostgreSQL (Geoff Montee) | extension module loaded by the PostgreSQL server | https://github.com/tds-fdw/tds_fdw/archive/refs/tags/v2.0.5.tar.gz | `tds_fdw` |
| MariaDB Connector/C | 3.4.11 | LGPL-2.1-or-later | dynamic library lib/libmariadb.3.dylib, loaded at run time by mysql_fdw; built unmodified (auth plugins compiled in, no parsec) | https://github.com/mariadb-corporation/mariadb-connector-c/archive/refs/tags/v3.4.11.tar.gz | `mariadb-connector-c` |
| FreeTDS (DB-Library, libsybdb) | 1.5.19 | LGPL-2.0-or-later | dynamic library lib/libsybdb.5.dylib, linked by tds_fdw; built unmodified (no tools, no ODBC) | https://www.freetds.org/files/stable/freetds-1.5.19.tar.gz | `freetds` |
| OpenSSL (libssl, libcrypto) | 3.5.9 | Apache-2.0 | dynamic libraries lib/libssl.3.dylib, libcrypto.3.dylib, used by MariaDB Connector/C and FreeTDS | https://github.com/openssl/openssl/releases/download/openssl-3.5.9/openssl-3.5.9.tar.gz | `openssl` |
| Oracle Instant Client Basic Light | 23.3.0.23.09 | Proprietary — Oracle Free Distribution, Hosting, and Use Terms and Conditions | dynamic libraries in lib/oracle, linked by oracle_fdw; redistributed unmodified | https://www.oracle.com/database/technologies/instant-client.html (no source; not open source) | `oracle-instant-client` |
| Ontological DB: extension `ontological`, `ontological-bolt`, portal (uEngine Solutions) | 0.1.0 | Apache-2.0 | extension module loaded by the PostgreSQL server; Bolt gateway and portal are separate processes | https://github.com/uengine-oss/ontological-db (build: sources/ontological in this repository) | `ontological-db` |
| CPython (python-build-standalone build) | 3.12.12 (20251209) | PSF-2.0 | separate processes: Studio backend, kinetic-action, sample services | https://www.python.org/downloads/source/ · https://github.com/astral-sh/python-build-standalone/releases/tag/20251209 | `cpython` |
| OpenSSL (in CPython) | 3.5.4 | Apache-2.0 | compiled into libpython / its extension modules | see CPython | `cpython` |
| SQLite (in CPython) | 3.50.4 | blessing (public domain) | compiled into libpython / its extension modules | see CPython | `cpython` |
| expat (in CPython) | 2.6.3 | MIT | compiled into libpython / its extension modules | see CPython | `cpython` |
| mpdecimal (in CPython) | 4.0.0 | BSD-2-Clause | compiled into libpython / its extension modules | see CPython | `cpython` |
| libffi, bzip2, xz (liblzma), libuuid (in CPython) |  | MIT · bzip2-1.0.6 · 0BSD · BSD-3-Clause | compiled into libpython / its extension modules | see CPython | `cpython` |
| Tcl/Tk (libtcl8.6, libtk8.6) | 8.6 | TCL | dynamic libraries in python/lib (tkinter's, unused) | see CPython | `cpython` |
| vue (resources/codeapp/runtime/vue.js) | 3.5.31 | MIT | script file served to the code apps the app generates | https://www.npmjs.com/package/vue/v/3.5.31 | `codeapp-runtime/vue@3.5.31` |
| echarts (resources/codeapp/runtime/echarts.min.js) | 6.1.0 | Apache-2.0 | script file served to the code apps the app generates | https://www.npmjs.com/package/echarts/v/6.1.0 | `codeapp-runtime/echarts@6.1.0` |
| cliagents (uEngine Solutions) | 0.1.0 | MIT | Python package inside the Studio backend (runtime/studio/app/cliagents) | https://github.com/uengine-oss/cliagents | `cliagents` |
| Roboto Bold (glyph outlines in the wordmark artwork) | 2.x | Apache-2.0 | converted to SVG paths in src/renderer/brand-lockup.svg; no font file ships | https://github.com/googlefonts/roboto | `_texts` |
| npm packages — Electron main process (10) | see below | see below | JavaScript module in app.asar, loaded by the Electron main process | see below | `npm-app/` |
| Rust crates (132) | see below | see below | statically linked into ontological.dylib (extension) and/or runtime/bin/ontological-bolt (bolt); the note column says which | see below | `rust-crates/` |
| Python packages — Studio backend (83) | see below | see below | Python package imported by the Studio backend (runtime/studio, separate process) | see below | `python-studio/` |
| Python packages — kinetic-action (50) | see below | see below | Python package imported by kinetic-action and the sample services (runtime/kinetic/site) | see below | `python-kinetic/` |
| npm packages — Ontological portal (14) | see below | see below | JavaScript module of the Ontological portal server (separate process on Electron's Node.js) | see below | `npm-portal/` |
| npm packages — Studio web app (30) | see below | see below | bundled into the Studio web app (runtime/frontend/assets) | see below | `npm-frontend/` |

### npm packages — Electron main process

JavaScript module in app.asar, loaded by the Electron main process.

| Name | Version | License | Source | Note |
|---|---|---|---|---|
| base64-js | 1.5.1 | MIT | https://www.npmjs.com/package/base64-js/v/1.5.1 |  |
| ieee754 | 1.2.1 | BSD-3-Clause | https://www.npmjs.com/package/ieee754/v/1.2.1 |  |
| neo4j-driver | 5.28.1 | Apache-2.0 | https://www.npmjs.com/package/neo4j-driver/v/5.28.1 |  |
| neo4j-driver-bolt-connection | 5.28.1 | Apache-2.0 | https://www.npmjs.com/package/neo4j-driver-bolt-connection/v/5.28.1 |  |
| buffer | 6.0.3 | MIT | https://www.npmjs.com/package/buffer/v/6.0.3 |  |
| neo4j-driver-core | 5.28.1 | Apache-2.0 | https://www.npmjs.com/package/neo4j-driver-core/v/5.28.1 |  |
| rxjs | 7.8.2 | Apache-2.0 | https://www.npmjs.com/package/rxjs/v/7.8.2 |  |
| safe-buffer | 5.2.1 | MIT | https://www.npmjs.com/package/safe-buffer/v/5.2.1 |  |
| string_decoder | 1.3.0 | MIT | https://www.npmjs.com/package/string_decoder/v/1.3.0 |  |
| tslib | 2.8.1 | 0BSD | https://www.npmjs.com/package/tslib/v/2.8.1 |  |

### Rust crates

Statically linked into ontological.dylib (extension) and/or runtime/bin/ontological-bolt (bolt); the note column says which.

| Name | Version | License | Source | Note |
|---|---|---|---|---|
| base64 | 0.22.1 | MIT OR Apache-2.0 | https://crates.io/crates/base64/0.22.1 | bolt + extension |
| bitflags | 2.13.1 | MIT OR Apache-2.0 | https://crates.io/crates/bitflags/2.13.1 | bolt |
| bitflags | 2.13.2 | MIT OR Apache-2.0 | https://crates.io/crates/bitflags/2.13.2 | extension |
| bitvec | 1.1.1 | MIT | https://crates.io/crates/bitvec/1.1.1 | extension |
| block-buffer | 0.12.1 | MIT OR Apache-2.0 | https://crates.io/crates/block-buffer/0.12.1 | bolt |
| byteorder | 1.5.0 | Unlicense OR MIT | https://crates.io/crates/byteorder/1.5.0 | bolt |
| bytes | 1.12.1 | MIT | https://crates.io/crates/bytes/1.12.1 | bolt |
| cee-scape | 0.2.0 | MIT OR Apache-2.0 | https://crates.io/crates/cee-scape/0.2.0 | extension |
| cfg-if | 1.0.4 | MIT OR Apache-2.0 | https://crates.io/crates/cfg-if/1.0.4 | bolt |
| cfg-if | 1.0.5 | MIT OR Apache-2.0 | https://crates.io/crates/cfg-if/1.0.5 | extension |
| chacha20 | 0.10.1 | MIT OR Apache-2.0 | https://crates.io/crates/chacha20/0.10.1 | bolt |
| cmov | 0.5.4 | Apache-2.0 OR MIT | https://crates.io/crates/cmov/0.5.4 | bolt |
| const-oid | 0.10.2 | Apache-2.0 OR MIT | https://crates.io/crates/const-oid/0.10.2 | bolt |
| convert_case | 0.11.0 | MIT | https://crates.io/crates/convert_case/0.11.0 | extension |
| cpufeatures | 0.3.0 | MIT OR Apache-2.0 | https://crates.io/crates/cpufeatures/0.3.0 | bolt |
| crypto-common | 0.2.2 | MIT OR Apache-2.0 | https://crates.io/crates/crypto-common/0.2.2 | bolt |
| ctutils | 0.4.2 | Apache-2.0 OR MIT | https://crates.io/crates/ctutils/0.4.2 | bolt |
| digest | 0.11.3 | MIT OR Apache-2.0 | https://crates.io/crates/digest/0.11.3 | bolt |
| enum-map | 2.7.3 | MIT OR Apache-2.0 | https://crates.io/crates/enum-map/2.7.3 | extension |
| equivalent | 1.0.3 | Apache-2.0 OR MIT | https://crates.io/crates/equivalent/1.0.3 | extension |
| eyre | 0.6.14 | MIT OR Apache-2.0 | https://crates.io/crates/eyre/0.6.14 | extension |
| fallible-iterator | 0.2.0 | MIT/Apache-2.0 | https://crates.io/crates/fallible-iterator/0.2.0 | bolt |
| fixedbitset | 0.5.7 | MIT OR Apache-2.0 | https://crates.io/crates/fixedbitset/0.5.7 | extension |
| foldhash | 0.1.5 | Zlib | https://crates.io/crates/foldhash/0.1.5 | extension |
| form_urlencoded | 1.2.2 | MIT OR Apache-2.0 | https://crates.io/crates/form_urlencoded/1.2.2 | extension |
| funty | 2.0.0 | MIT | https://crates.io/crates/funty/2.0.0 | extension |
| futures-channel | 0.3.33 | MIT OR Apache-2.0 | https://crates.io/crates/futures-channel/0.3.33 | bolt |
| futures-core | 0.3.33 | MIT OR Apache-2.0 | https://crates.io/crates/futures-core/0.3.33 | bolt |
| futures-sink | 0.3.33 | MIT OR Apache-2.0 | https://crates.io/crates/futures-sink/0.3.33 | bolt |
| futures-task | 0.3.33 | MIT OR Apache-2.0 | https://crates.io/crates/futures-task/0.3.33 | bolt |
| futures-util | 0.3.33 | MIT OR Apache-2.0 | https://crates.io/crates/futures-util/0.3.33 | bolt |
| getrandom | 0.2.17 | MIT OR Apache-2.0 | https://crates.io/crates/getrandom/0.2.17 | extension |
| getrandom | 0.4.3 | MIT OR Apache-2.0 | https://crates.io/crates/getrandom/0.4.3 | bolt + extension |
| half | 1.8.3 | MIT OR Apache-2.0 | https://crates.io/crates/half/1.8.3 | extension |
| hashbrown | 0.15.5 | MIT OR Apache-2.0 | https://crates.io/crates/hashbrown/0.15.5 | extension |
| hashbrown | 0.17.1 | MIT OR Apache-2.0 | https://crates.io/crates/hashbrown/0.17.1 | extension |
| hmac | 0.13.0 | MIT OR Apache-2.0 | https://crates.io/crates/hmac/0.13.0 | bolt |
| hybrid-array | 0.4.14 | MIT OR Apache-2.0 | https://crates.io/crates/hybrid-array/0.4.14 | bolt |
| icu_collections | 2.4.0 | Unicode-3.0 | https://crates.io/crates/icu_collections/2.4.0 | extension |
| icu_locale_core | 2.4.0 | Unicode-3.0 | https://crates.io/crates/icu_locale_core/2.4.0 | extension |
| icu_normalizer | 2.4.0 | Unicode-3.0 | https://crates.io/crates/icu_normalizer/2.4.0 | extension |
| icu_normalizer_data | 2.4.0 | Unicode-3.0 | https://crates.io/crates/icu_normalizer_data/2.4.0 | extension |
| icu_properties | 2.4.0 | Unicode-3.0 | https://crates.io/crates/icu_properties/2.4.0 | extension |
| icu_properties_data | 2.4.0 | Unicode-3.0 | https://crates.io/crates/icu_properties_data/2.4.0 | extension |
| icu_provider | 2.4.0 | Unicode-3.0 | https://crates.io/crates/icu_provider/2.4.0 | extension |
| idna | 1.1.0 | MIT OR Apache-2.0 | https://crates.io/crates/idna/1.1.0 | extension |
| idna_adapter | 1.2.2 | Apache-2.0 OR MIT | https://crates.io/crates/idna_adapter/1.2.2 | extension |
| indenter | 0.3.4 | MIT OR Apache-2.0 | https://crates.io/crates/indenter/0.3.4 | extension |
| indexmap | 2.14.2 | Apache-2.0 OR MIT | https://crates.io/crates/indexmap/2.14.2 | extension |
| itoa | 1.0.18 | MIT OR Apache-2.0 | https://crates.io/crates/itoa/1.0.18 | bolt + extension |
| libc | 0.2.189 | MIT OR Apache-2.0 | https://crates.io/crates/libc/0.2.189 | bolt |
| libc | 0.2.191 | MIT OR Apache-2.0 | https://crates.io/crates/libc/0.2.191 | extension |
| litemap | 0.8.3 | Unicode-3.0 | https://crates.io/crates/litemap/0.8.3 | extension |
| lock_api | 0.4.14 | MIT OR Apache-2.0 | https://crates.io/crates/lock_api/0.4.14 | bolt |
| log | 0.4.33 | MIT OR Apache-2.0 | https://crates.io/crates/log/0.4.33 | bolt |
| log | 0.4.34 | MIT OR Apache-2.0 | https://crates.io/crates/log/0.4.34 | extension |
| md-5 | 0.11.0 | MIT OR Apache-2.0 | https://crates.io/crates/md-5/0.11.0 | bolt |
| memchr | 2.8.3 | Unlicense OR MIT | https://crates.io/crates/memchr/2.8.3 | bolt + extension |
| mio | 1.2.2 | MIT | https://crates.io/crates/mio/1.2.2 | bolt |
| objc2-core-foundation | 0.3.2 | Zlib OR Apache-2.0 OR MIT | https://crates.io/crates/objc2-core-foundation/0.3.2 | bolt; license file from the project's repository |
| objc2-system-configuration | 0.3.2 | Zlib OR Apache-2.0 OR MIT | https://crates.io/crates/objc2-system-configuration/0.3.2 | bolt; license file from the project's repository |
| once_cell | 1.21.4 | MIT OR Apache-2.0 | https://crates.io/crates/once_cell/1.21.4 | extension |
| parking_lot | 0.12.5 | MIT OR Apache-2.0 | https://crates.io/crates/parking_lot/0.12.5 | bolt |
| parking_lot_core | 0.9.12 | MIT OR Apache-2.0 | https://crates.io/crates/parking_lot_core/0.9.12 | bolt |
| percent-encoding | 2.3.2 | MIT OR Apache-2.0 | https://crates.io/crates/percent-encoding/2.3.2 | bolt + extension |
| petgraph | 0.8.3 | MIT OR Apache-2.0 | https://crates.io/crates/petgraph/0.8.3 | extension |
| pgrx | 0.19.2 | MIT | https://crates.io/crates/pgrx/0.19.2 | extension; license file from the project's repository |
| pgrx-pg-sys | 0.19.2 | MIT | https://crates.io/crates/pgrx-pg-sys/0.19.2 | extension; license file from the project's repository |
| pgrx-sql-entity-graph | 0.19.2 | MIT | https://crates.io/crates/pgrx-sql-entity-graph/0.19.2 | extension; license file from the project's repository |
| phf | 0.13.1 | MIT | https://crates.io/crates/phf/0.13.1 | bolt |
| phf_shared | 0.13.1 | MIT | https://crates.io/crates/phf_shared/0.13.1 | bolt |
| pin-project-lite | 0.2.17 | Apache-2.0 OR MIT | https://crates.io/crates/pin-project-lite/0.2.17 | bolt |
| postgres | 0.19.14 | MIT OR Apache-2.0 | https://crates.io/crates/postgres/0.19.14 | bolt |
| postgres-protocol | 0.6.12 | MIT OR Apache-2.0 | https://crates.io/crates/postgres-protocol/0.6.12 | bolt |
| postgres-types | 0.2.14 | MIT OR Apache-2.0 | https://crates.io/crates/postgres-types/0.2.14 | bolt |
| potential_utf | 0.1.6 | Unicode-3.0 | https://crates.io/crates/potential_utf/0.1.6 | extension |
| proc-macro2 | 1.0.107 | MIT OR Apache-2.0 | https://crates.io/crates/proc-macro2/1.0.107 | extension |
| quote | 1.0.47 | MIT OR Apache-2.0 | https://crates.io/crates/quote/1.0.47 | extension |
| radium | 0.7.0 | MIT | https://crates.io/crates/radium/0.7.0 | extension |
| rand | 0.10.2 | MIT OR Apache-2.0 | https://crates.io/crates/rand/0.10.2 | bolt |
| rand_core | 0.10.1 | MIT OR Apache-2.0 | https://crates.io/crates/rand_core/0.10.1 | bolt |
| ring | 0.17.14 | Apache-2.0 AND ISC | https://crates.io/crates/ring/0.17.14 | extension |
| rustls | 0.23.46 | Apache-2.0 OR ISC OR MIT | https://crates.io/crates/rustls/0.23.46 | extension |
| rustls-pki-types | 1.15.1 | MIT OR Apache-2.0 | https://crates.io/crates/rustls-pki-types/1.15.1 | extension |
| rustls-webpki | 0.103.16 | ISC | https://crates.io/crates/rustls-webpki/0.103.16 | extension |
| scopeguard | 1.2.0 | MIT OR Apache-2.0 | https://crates.io/crates/scopeguard/1.2.0 | bolt |
| seahash | 4.1.0 | MIT | https://crates.io/crates/seahash/4.1.0 | extension; license file from the project's repository |
| serde | 1.0.229 | MIT OR Apache-2.0 | https://crates.io/crates/serde/1.0.229 | extension |
| serde_cbor | 0.11.2 | MIT/Apache-2.0 | https://crates.io/crates/serde_cbor/0.11.2 | extension |
| serde_core | 1.0.229 | MIT OR Apache-2.0 | https://crates.io/crates/serde_core/1.0.229 | bolt + extension |
| serde_json | 1.0.151 | MIT OR Apache-2.0 | https://crates.io/crates/serde_json/1.0.151 | bolt |
| serde_json | 1.0.154 | MIT OR Apache-2.0 | https://crates.io/crates/serde_json/1.0.154 | extension |
| sha2 | 0.11.0 | MIT OR Apache-2.0 | https://crates.io/crates/sha2/0.11.0 | bolt |
| siphasher | 1.0.3 | MIT/Apache-2.0 | https://crates.io/crates/siphasher/1.0.3 | bolt |
| smallvec | 1.15.2 | MIT OR Apache-2.0 | https://crates.io/crates/smallvec/1.15.2 | bolt |
| smallvec | 1.16.4 | MIT OR Apache-2.0 | https://crates.io/crates/smallvec/1.16.4 | extension |
| socket2 | 0.6.5 | MIT OR Apache-2.0 | https://crates.io/crates/socket2/0.6.5 | bolt |
| stable_deref_trait | 1.2.1 | MIT OR Apache-2.0 | https://crates.io/crates/stable_deref_trait/1.2.1 | extension |
| stringprep | 0.1.5 | MIT/Apache-2.0 | https://crates.io/crates/stringprep/0.1.5 | bolt |
| subtle | 2.6.1 | BSD-3-Clause | https://crates.io/crates/subtle/2.6.1 | extension |
| syn | 2.0.119 | MIT OR Apache-2.0 | https://crates.io/crates/syn/2.0.119 | extension |
| tap | 1.0.1 | MIT | https://crates.io/crates/tap/1.0.1 | extension |
| thiserror | 2.0.21 | MIT OR Apache-2.0 | https://crates.io/crates/thiserror/2.0.21 | extension |
| tinystr | 0.8.5 | Unicode-3.0 | https://crates.io/crates/tinystr/0.8.5 | extension |
| tinyvec | 1.12.0 | Zlib OR Apache-2.0 OR MIT | https://crates.io/crates/tinyvec/1.12.0 | bolt |
| tinyvec_macros | 0.1.1 | MIT OR Apache-2.0 OR Zlib | https://crates.io/crates/tinyvec_macros/0.1.1 | bolt |
| tokio | 1.53.1 | MIT | https://crates.io/crates/tokio/1.53.1 | bolt |
| tokio-postgres | 0.7.18 | MIT OR Apache-2.0 | https://crates.io/crates/tokio-postgres/0.7.18 | bolt |
| tokio-util | 0.7.19 | MIT | https://crates.io/crates/tokio-util/0.7.19 | bolt |
| typenum | 1.20.1 | MIT OR Apache-2.0 | https://crates.io/crates/typenum/1.20.1 | bolt |
| unescape | 0.1.0 | MIT | https://crates.io/crates/unescape/0.1.0 | extension |
| unicode-bidi | 0.3.18 | MIT OR Apache-2.0 | https://crates.io/crates/unicode-bidi/0.3.18 | bolt |
| unicode-ident | 1.0.27 | (MIT OR Apache-2.0) AND Unicode-3.0 | https://crates.io/crates/unicode-ident/1.0.27 | extension |
| unicode-normalization | 0.1.25 | MIT OR Apache-2.0 | https://crates.io/crates/unicode-normalization/0.1.25 | bolt |
| unicode-properties | 0.1.4 | MIT/Apache-2.0 | https://crates.io/crates/unicode-properties/0.1.4 | bolt |
| unicode-segmentation | 1.13.3 | MIT OR Apache-2.0 | https://crates.io/crates/unicode-segmentation/1.13.3 | extension |
| untrusted | 0.9.0 | ISC | https://crates.io/crates/untrusted/0.9.0 | extension |
| ureq | 2.12.1 | MIT OR Apache-2.0 | https://crates.io/crates/ureq/2.12.1 | extension |
| url | 2.5.8 | MIT OR Apache-2.0 | https://crates.io/crates/url/2.5.8 | extension |
| utf8_iter | 1.0.4 | Apache-2.0 OR MIT | https://crates.io/crates/utf8_iter/1.0.4 | extension |
| uuid | 1.29.0 | Apache-2.0 OR MIT | https://crates.io/crates/uuid/1.29.0 | extension |
| webpki-roots | 0.26.11 | CDLA-Permissive-2.0 | https://crates.io/crates/webpki-roots/0.26.11 | extension |
| webpki-roots | 1.0.11 | CDLA-Permissive-2.0 | https://crates.io/crates/webpki-roots/1.0.11 | extension |
| whoami | 2.1.2 | Apache-2.0 OR BSL-1.0 OR MIT | https://crates.io/crates/whoami/2.1.2 | bolt |
| writeable | 0.6.4 | Unicode-3.0 | https://crates.io/crates/writeable/0.6.4 | extension |
| wyz | 0.5.1 | MIT | https://crates.io/crates/wyz/0.5.1 | extension |
| yoke | 0.8.4 | Unicode-3.0 | https://crates.io/crates/yoke/0.8.4 | extension |
| zerofrom | 0.1.8 | Unicode-3.0 | https://crates.io/crates/zerofrom/0.1.8 | extension |
| zeroize | 1.9.1 | Apache-2.0 OR MIT | https://crates.io/crates/zeroize/1.9.1 | extension |
| zerotrie | 0.2.5 | Unicode-3.0 | https://crates.io/crates/zerotrie/0.2.5 | extension |
| zerovec | 0.11.9 | Unicode-3.0 | https://crates.io/crates/zerovec/0.11.9 | extension |
| zmij | 1.0.23 | MIT | https://crates.io/crates/zmij/1.0.23 | bolt + extension |

### Python packages — Studio backend

Python package imported by the Studio backend (runtime/studio, separate process).

| Name | Version | License | Source | Note |
|---|---|---|---|---|
| aiosqlite | 0.22.1 | MIT | https://pypi.org/project/aiosqlite/0.22.1/ |  |
| annotated-doc | 0.0.4 | MIT | https://pypi.org/project/annotated-doc/0.0.4/ |  |
| annotated-types | 0.7.0 | MIT | https://pypi.org/project/annotated-types/0.7.0/ |  |
| anthropic | 0.95.0 | MIT | https://pypi.org/project/anthropic/0.95.0/ |  |
| anyio | 4.13.0 | MIT | https://pypi.org/project/anyio/4.13.0/ |  |
| attrs | 26.1.0 | MIT | https://pypi.org/project/attrs/26.1.0/ |  |
| bracex | 2.6 | MIT | https://pypi.org/project/bracex/2.6/ |  |
| certifi | 2026.2.25 | MPL-2.0 **(copyleft)** | https://pypi.org/project/certifi/2026.2.25/ |  |
| cffi | 2.0.0 | MIT | https://pypi.org/project/cffi/2.0.0/ |  |
| charset-normalizer | 3.4.7 | MIT | https://pypi.org/project/charset-normalizer/3.4.7/ |  |
| click | 8.3.2 | BSD-3-Clause | https://pypi.org/project/click/8.3.2/ |  |
| cryptography | 46.0.7 | Apache-2.0 OR BSD-3-Clause | https://pypi.org/project/cryptography/46.0.7/ |  |
| deepagents | 0.5.3 | MIT | https://pypi.org/project/deepagents/0.5.3/ | license file from the project's repository |
| distro | 1.9.0 | Apache License, Version 2.0 | https://pypi.org/project/distro/1.9.0/ |  |
| docstring_parser | 0.18.0 | MIT | https://pypi.org/project/docstring_parser/0.18.0/ |  |
| fastapi | 0.135.3 | MIT | https://pypi.org/project/fastapi/0.135.3/ |  |
| filetype | 1.2.0 | MIT | https://pypi.org/project/filetype/1.2.0/ |  |
| google-auth | 2.49.2 | Apache 2.0 | https://pypi.org/project/google-auth/2.49.2/ |  |
| google-genai | 1.73.1 | Apache-2.0 | https://pypi.org/project/google-genai/1.73.1/ |  |
| h11 | 0.16.0 | MIT | https://pypi.org/project/h11/0.16.0/ |  |
| httpcore | 1.0.9 | BSD-3-Clause | https://pypi.org/project/httpcore/1.0.9/ |  |
| httpx | 0.28.1 | BSD-3-Clause | https://pypi.org/project/httpx/0.28.1/ |  |
| httpx-sse | 0.4.3 | MIT | https://pypi.org/project/httpx-sse/0.4.3/ |  |
| idna | 3.11 | BSD-3-Clause | https://pypi.org/project/idna/3.11/ |  |
| jiter | 0.14.0 | MIT | https://pypi.org/project/jiter/0.14.0/ |  |
| jsonpatch | 1.33 | Modified BSD License | https://pypi.org/project/jsonpatch/1.33/ |  |
| jsonpointer | 3.1.1 | Modified BSD License | https://pypi.org/project/jsonpointer/3.1.1/ |  |
| jsonschema | 4.26.0 | MIT | https://pypi.org/project/jsonschema/4.26.0/ |  |
| jsonschema-specifications | 2025.9.1 | MIT | https://pypi.org/project/jsonschema-specifications/2025.9.1/ |  |
| langchain | 1.2.15 | MIT | https://pypi.org/project/langchain/1.2.15/ |  |
| langchain-anthropic | 1.4.0 | MIT | https://pypi.org/project/langchain-anthropic/1.4.0/ |  |
| langchain-core | 1.2.30 | MIT | https://pypi.org/project/langchain-core/1.2.30/ | license file from the project's repository |
| langchain-google-genai | 4.2.2 | MIT | https://pypi.org/project/langchain-google-genai/4.2.2/ |  |
| langchain-openai | 1.1.13 | MIT | https://pypi.org/project/langchain-openai/1.1.13/ |  |
| langgraph | 1.1.6 | MIT | https://pypi.org/project/langgraph/1.1.6/ |  |
| langgraph-checkpoint | 4.0.2 | MIT | https://pypi.org/project/langgraph-checkpoint/4.0.2/ |  |
| langgraph-checkpoint-sqlite | 3.0.3 | MIT | https://pypi.org/project/langgraph-checkpoint-sqlite/3.0.3/ |  |
| langgraph-prebuilt | 1.0.9 | MIT | https://pypi.org/project/langgraph-prebuilt/1.0.9/ |  |
| langgraph-sdk | 0.3.13 | MIT | https://pypi.org/project/langgraph-sdk/0.3.13/ |  |
| langsmith | 0.7.32 | MIT | https://pypi.org/project/langsmith/0.7.32/ | license file from the project's repository |
| mcp | 1.28.1 | MIT | https://pypi.org/project/mcp/1.28.1/ |  |
| neo4j | 6.1.0 | Apache-2.0 AND Python-2.0 | https://pypi.org/project/neo4j/6.1.0/ |  |
| openai | 2.32.0 | Apache-2.0 | https://pypi.org/project/openai/2.32.0/ |  |
| orjson | 3.11.8 | MPL-2.0 AND (Apache-2.0 OR MIT) **(copyleft)** | https://pypi.org/project/orjson/3.11.8/ |  |
| ormsgpack | 1.12.2 | Apache-2.0 OR MIT | https://pypi.org/project/ormsgpack/1.12.2/ |  |
| packaging | 26.1 | Apache-2.0 OR BSD-2-Clause | https://pypi.org/project/packaging/26.1/ |  |
| pdfminer.six | 20251230 | MIT | https://pypi.org/project/pdfminer.six/20251230/ |  |
| pdfplumber | 0.11.9 | MIT | https://pypi.org/project/pdfplumber/0.11.9/ |  |
| pillow | 12.2.0 | MIT-CMU | https://pypi.org/project/pillow/12.2.0/ |  |
| pyasn1 | 0.6.3 | BSD-2-Clause | https://pypi.org/project/pyasn1/0.6.3/ |  |
| pyasn1_modules | 0.4.2 | BSD | https://pypi.org/project/pyasn1_modules/0.4.2/ |  |
| pycparser | 3.0 | BSD-3-Clause | https://pypi.org/project/pycparser/3.0/ |  |
| pydantic | 2.13.1 | MIT | https://pypi.org/project/pydantic/2.13.1/ |  |
| pydantic_core | 2.46.1 | MIT | https://pypi.org/project/pydantic_core/2.46.1/ |  |
| pydantic-settings | 2.14.2 | MIT | https://pypi.org/project/pydantic-settings/2.14.2/ |  |
| PyJWT | 2.13.0 | MIT | https://pypi.org/project/PyJWT/2.13.0/ |  |
| pypdf | 6.10.2 | BSD-3-Clause | https://pypi.org/project/pypdf/6.10.2/ |  |
| pypdfium2 | 5.7.0 | BSD-3-Clause, Apache-2.0, dependency licenses | https://pypi.org/project/pypdfium2/5.7.0/ |  |
| python-dotenv | 1.2.2 | BSD-3-Clause | https://pypi.org/project/python-dotenv/1.2.2/ |  |
| python-multipart | 0.0.26 | Apache-2.0 | https://pypi.org/project/python-multipart/0.0.26/ |  |
| pytz | 2026.1.post1 | MIT | https://pypi.org/project/pytz/2026.1.post1/ |  |
| PyYAML | 6.0.3 | MIT | https://pypi.org/project/PyYAML/6.0.3/ |  |
| referencing | 0.37.0 | MIT | https://pypi.org/project/referencing/0.37.0/ |  |
| regex | 2026.4.4 | Apache-2.0 AND CNRI-Python | https://pypi.org/project/regex/2026.4.4/ |  |
| requests | 2.33.1 | Apache-2.0 | https://pypi.org/project/requests/2.33.1/ |  |
| requests-toolbelt | 1.0.0 | Apache 2.0 | https://pypi.org/project/requests-toolbelt/1.0.0/ |  |
| rpds-py | 2026.6.3 | MIT | https://pypi.org/project/rpds-py/2026.6.3/ |  |
| sniffio | 1.3.1 | MIT OR Apache-2.0 | https://pypi.org/project/sniffio/1.3.1/ |  |
| sqlite-vec | 0.1.9 | MIT License, Apache License, Version 2.0 | https://pypi.org/project/sqlite-vec/0.1.9/ | license file from the project's repository |
| sse-starlette | 3.4.5 | BSD-3-Clause | https://pypi.org/project/sse-starlette/3.4.5/ |  |
| starlette | 1.0.0 | BSD-3-Clause | https://pypi.org/project/starlette/1.0.0/ |  |
| tenacity | 9.1.4 | Apache 2.0 | https://pypi.org/project/tenacity/9.1.4/ |  |
| tiktoken | 0.12.0 | MIT | https://pypi.org/project/tiktoken/0.12.0/ | license from its license file |
| tqdm | 4.67.3 | MPL-2.0 AND MIT **(copyleft)** | https://pypi.org/project/tqdm/4.67.3/ |  |
| typing_extensions | 4.15.0 | PSF-2.0 | https://pypi.org/project/typing_extensions/4.15.0/ |  |
| typing-inspection | 0.4.2 | MIT | https://pypi.org/project/typing-inspection/0.4.2/ |  |
| urllib3 | 2.6.3 | MIT | https://pypi.org/project/urllib3/2.6.3/ |  |
| uuid_utils | 0.14.1 | BSD-3-Clause | https://pypi.org/project/uuid_utils/0.14.1/ |  |
| uvicorn | 0.44.0 | BSD-3-Clause | https://pypi.org/project/uvicorn/0.44.0/ |  |
| wcmatch | 10.1 | MIT | https://pypi.org/project/wcmatch/10.1/ |  |
| websockets | 16.0 | BSD-3-Clause | https://pypi.org/project/websockets/16.0/ |  |
| xxhash | 3.6.0 | BSD | https://pypi.org/project/xxhash/3.6.0/ |  |
| zstandard | 0.25.0 | BSD-3-Clause | https://pypi.org/project/zstandard/0.25.0/ |  |

### Python packages — kinetic-action

Python package imported by kinetic-action and the sample services (runtime/kinetic/site).

| Name | Version | License | Source | Note |
|---|---|---|---|---|
| annotated-doc | 0.0.5 | MIT | https://pypi.org/project/annotated-doc/0.0.5/ |  |
| annotated-types | 0.8.0 | MIT | https://pypi.org/project/annotated-types/0.8.0/ |  |
| anyio | 4.15.1 | MIT | https://pypi.org/project/anyio/4.15.1/ |  |
| attrs | 26.1.0 | MIT | https://pypi.org/project/attrs/26.1.0/ |  |
| cel-python | 0.5.0 | Apache-2.0 | https://pypi.org/project/cel-python/0.5.0/ | license from its license file |
| certifi | 2026.10.19 | MPL-2.0 **(copyleft)** | https://pypi.org/project/certifi/2026.10.19/ |  |
| cffi | 2.1.1 | MIT-0 | https://pypi.org/project/cffi/2.1.1/ |  |
| click | 8.5.0 | BSD-3-Clause | https://pypi.org/project/click/8.5.0/ |  |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause | https://pypi.org/project/cryptography/50.0.2/ |  |
| fastapi | 0.156.8 | MIT | https://pypi.org/project/fastapi/0.156.8/ |  |
| google-re2 | 1.1.20251105 | BSD | https://pypi.org/project/google-re2/1.1.20251105/ |  |
| h11 | 0.16.0 | MIT | https://pypi.org/project/h11/0.16.0/ |  |
| httpcore | 1.0.9 | BSD-3-Clause | https://pypi.org/project/httpcore/1.0.9/ |  |
| httptools | 0.9.0 | MIT | https://pypi.org/project/httptools/0.9.0/ |  |
| httpx | 0.28.1 | BSD-3-Clause | https://pypi.org/project/httpx/0.28.1/ |  |
| httpx-sse | 0.4.3 | MIT | https://pypi.org/project/httpx-sse/0.4.3/ |  |
| idna | 3.20 | BSD-3-Clause | https://pypi.org/project/idna/3.20/ |  |
| jmespath | 1.1.0 | MIT | https://pypi.org/project/jmespath/1.1.0/ |  |
| jsonschema | 4.26.0 | MIT | https://pypi.org/project/jsonschema/4.26.0/ |  |
| jsonschema-specifications | 2025.9.1 | MIT | https://pypi.org/project/jsonschema-specifications/2025.9.1/ |  |
| lark | 1.3.1 | MIT | https://pypi.org/project/lark/1.3.1/ |  |
| mcp | 1.30.0 | MIT | https://pypi.org/project/mcp/1.30.0/ |  |
| neo4j | 6.4.1 | Apache-2.0 AND Python-2.0 | https://pypi.org/project/neo4j/6.4.1/ |  |
| opentelemetry-api | 1.45.1 | Apache-2.0 | https://pypi.org/project/opentelemetry-api/1.45.1/ |  |
| pendulum | 3.3.0 | MIT License | https://pypi.org/project/pendulum/3.3.0/ |  |
| psycopg | 3.3.6 | LGPL-3.0-only **(copyleft)** | https://pypi.org/project/psycopg/3.3.6/ | LGPL-3.0 with the GPL-3.0 text it builds on |
| psycopg-binary | 3.3.6 | LGPL-3.0-only **(copyleft)** | https://pypi.org/project/psycopg-binary/3.3.6/ | LGPL-3.0 with the GPL-3.0 text it builds on |
| pycparser | 3.11 | BSD-3-Clause | https://pypi.org/project/pycparser/3.11/ |  |
| pydantic | 2.14.1 | MIT | https://pypi.org/project/pydantic/2.14.1/ |  |
| pydantic_core | 2.50.1 | MIT | https://pypi.org/project/pydantic_core/2.50.1/ |  |
| pydantic-settings | 2.16.1 | MIT | https://pypi.org/project/pydantic-settings/2.16.1/ |  |
| PyJWT | 2.15.1 | MIT | https://pypi.org/project/PyJWT/2.15.1/ |  |
| python-dateutil | 2.9.0.post0 | Dual License | https://pypi.org/project/python-dateutil/2.9.0.post0/ |  |
| python-dotenv | 1.2.4 | BSD-3-Clause | https://pypi.org/project/python-dotenv/1.2.4/ |  |
| python-multipart | 0.0.32 | Apache-2.0 | https://pypi.org/project/python-multipart/0.0.32/ |  |
| pytz | 2026.5 | MIT | https://pypi.org/project/pytz/2026.5/ |  |
| PyYAML | 6.0.3 | MIT | https://pypi.org/project/PyYAML/6.0.3/ |  |
| referencing | 0.37.0 | MIT | https://pypi.org/project/referencing/0.37.0/ |  |
| rpds-py | 2026.9.1 | MIT | https://pypi.org/project/rpds-py/2026.9.1/ |  |
| six | 1.17.0 | MIT | https://pypi.org/project/six/1.17.0/ |  |
| SQLAlchemy | 2.1.5 | MIT | https://pypi.org/project/SQLAlchemy/2.1.5/ |  |
| sse-starlette | 3.5.0 | BSD-3-Clause | https://pypi.org/project/sse-starlette/3.5.0/ |  |
| starlette | 1.9.0 | BSD-3-Clause | https://pypi.org/project/starlette/1.9.0/ |  |
| typing_extensions | 4.16.0 | PSF-2.0 | https://pypi.org/project/typing_extensions/4.16.0/ |  |
| typing-inspection | 0.4.4 | MIT | https://pypi.org/project/typing-inspection/0.4.4/ |  |
| tzdata | 2026.5 | Apache-2.0 | https://pypi.org/project/tzdata/2026.5/ |  |
| uvicorn | 0.54.0 | BSD-3-Clause | https://pypi.org/project/uvicorn/0.54.0/ |  |
| uvloop | 0.23.0 | MIT License | https://pypi.org/project/uvloop/0.23.0/ |  |
| watchfiles | 1.3.0 | MIT | https://pypi.org/project/watchfiles/1.3.0/ |  |
| websockets | 17.3 | BSD-3-Clause | https://pypi.org/project/websockets/17.3/ |  |

### npm packages — Ontological portal

JavaScript module of the Ontological portal server (separate process on Electron's Node.js).

| Name | Version | License | Source | Note |
|---|---|---|---|---|
| pg | 8.22.0 | MIT | https://www.npmjs.com/package/pg/v/8.22.0 |  |
| pg-cloudflare | 1.4.0 | MIT | https://www.npmjs.com/package/pg-cloudflare/v/1.4.0 |  |
| pg-connection-string | 2.14.0 | MIT | https://www.npmjs.com/package/pg-connection-string/v/2.14.0 |  |
| pg-int8 | 1.0.1 | ISC | https://www.npmjs.com/package/pg-int8/v/1.0.1 |  |
| pg-pool | 3.14.0 | MIT | https://www.npmjs.com/package/pg-pool/v/3.14.0 |  |
| pg-protocol | 1.15.0 | MIT | https://www.npmjs.com/package/pg-protocol/v/1.15.0 |  |
| pg-types | 2.2.0 | MIT | https://www.npmjs.com/package/pg-types/v/2.2.0 | license text in its README |
| pgpass | 1.0.5 | MIT | https://www.npmjs.com/package/pgpass/v/1.0.5 | license text in its README |
| postgres-array | 2.0.0 | MIT | https://www.npmjs.com/package/postgres-array/v/2.0.0 |  |
| postgres-bytea | 1.0.1 | MIT | https://www.npmjs.com/package/postgres-bytea/v/1.0.1 |  |
| postgres-date | 1.0.7 | MIT | https://www.npmjs.com/package/postgres-date/v/1.0.7 |  |
| postgres-interval | 1.2.0 | MIT | https://www.npmjs.com/package/postgres-interval/v/1.2.0 |  |
| split2 | 4.2.0 | ISC | https://www.npmjs.com/package/split2/v/4.2.0 |  |
| xtend | 4.0.2 | MIT | https://www.npmjs.com/package/xtend/v/4.0.2 |  |

### npm packages — Studio web app

Bundled into the Studio web app (runtime/frontend/assets). vue's runtime dependencies in the lock file include its template compiler (@vue/compiler-*, @babel/parser, postcss …), which Vite runs at build time; they are listed for completeness.

| Name | Version | License | Source | Note |
|---|---|---|---|---|
| @babel/helper-string-parser | 7.27.1 | MIT | https://www.npmjs.com/package/@babel/helper-string-parser/v/7.27.1 |  |
| @babel/helper-validator-identifier | 7.28.5 | MIT | https://www.npmjs.com/package/@babel/helper-validator-identifier/v/7.28.5 |  |
| @babel/parser | 7.29.2 | MIT | https://www.npmjs.com/package/@babel/parser/v/7.29.2 |  |
| @babel/types | 7.29.0 | MIT | https://www.npmjs.com/package/@babel/types/v/7.29.0 |  |
| @jridgewell/sourcemap-codec | 1.5.5 | MIT | https://www.npmjs.com/package/@jridgewell/sourcemap-codec/v/1.5.5 |  |
| @vue/compiler-core | 3.5.31 | MIT | https://www.npmjs.com/package/@vue/compiler-core/v/3.5.31 |  |
| @vue/compiler-dom | 3.5.31 | MIT | https://www.npmjs.com/package/@vue/compiler-dom/v/3.5.31 |  |
| @vue/compiler-sfc | 3.5.31 | MIT | https://www.npmjs.com/package/@vue/compiler-sfc/v/3.5.31 |  |
| @vue/compiler-ssr | 3.5.31 | MIT | https://www.npmjs.com/package/@vue/compiler-ssr/v/3.5.31 |  |
| @vue/reactivity | 3.5.31 | MIT | https://www.npmjs.com/package/@vue/reactivity/v/3.5.31 |  |
| @vue/runtime-core | 3.5.31 | MIT | https://www.npmjs.com/package/@vue/runtime-core/v/3.5.31 |  |
| @vue/runtime-dom | 3.5.31 | MIT | https://www.npmjs.com/package/@vue/runtime-dom/v/3.5.31 |  |
| @vue/server-renderer | 3.5.31 | MIT | https://www.npmjs.com/package/@vue/server-renderer/v/3.5.31 |  |
| @vue/shared | 3.5.31 | MIT | https://www.npmjs.com/package/@vue/shared/v/3.5.31 |  |
| csstype | 3.2.3 | MIT | https://www.npmjs.com/package/csstype/v/3.2.3 |  |
| cytoscape | 3.33.2 | MIT | https://www.npmjs.com/package/cytoscape/v/3.33.2 |  |
| echarts | 6.1.0 | Apache-2.0 | https://www.npmjs.com/package/echarts/v/6.1.0 |  |
| tslib | 2.3.0 | 0BSD | https://www.npmjs.com/package/tslib/v/2.3.0 |  |
| entities | 7.0.1 | BSD-2-Clause | https://www.npmjs.com/package/entities/v/7.0.1 |  |
| estree-walker | 2.0.2 | MIT | https://www.npmjs.com/package/estree-walker/v/2.0.2 |  |
| gridstack | 13.0.2 | MIT | https://www.npmjs.com/package/gridstack/v/13.0.2 |  |
| magic-string | 0.30.21 | MIT | https://www.npmjs.com/package/magic-string/v/0.30.21 |  |
| marked | 18.0.0 | MIT | https://www.npmjs.com/package/marked/v/18.0.0 |  |
| nanoid | 3.3.11 | MIT | https://www.npmjs.com/package/nanoid/v/3.3.11 |  |
| picocolors | 1.1.1 | ISC | https://www.npmjs.com/package/picocolors/v/1.1.1 |  |
| postcss | 8.5.8 | MIT | https://www.npmjs.com/package/postcss/v/8.5.8 |  |
| source-map-js | 1.2.1 | BSD-3-Clause | https://www.npmjs.com/package/source-map-js/v/1.2.1 |  |
| vue | 3.5.31 | MIT | https://www.npmjs.com/package/vue/v/3.5.31 |  |
| zrender | 6.1.0 | BSD-3-Clause | https://www.npmjs.com/package/zrender/v/6.1.0 |  |
| tslib | 2.3.0 | 0BSD | https://www.npmjs.com/package/tslib/v/2.3.0 |  |

## Source code

### Copyleft components

These components are under licenses (LGPL, MPL) that give you the right to their source code. This is where to get the exact versions in this app:

| Component | Version | License | Source | How we use it |
|---|---|---|---|---|
| Chromium (in Electron Framework) | 130.0.6723.137 | BSD-3-Clause and the licenses listed in LICENSES.chromium.html (incl. LGPL-2.1 Blink, MPL-2.0 NSS) | https://chromium.googlesource.com/chromium/src/+/refs/tags/130.0.6723.137 | statically linked into Electron Framework |
| FFmpeg (Chromium build) | Chromium 130.0.6723.137 | LGPL-2.1-or-later | https://chromium.googlesource.com/chromium/third_party/ffmpeg (revision in Chromium's DEPS) | dynamic library Electron Framework.framework/Libraries/libffmpeg.dylib |
| MariaDB Connector/C | 3.4.11 | LGPL-2.1-or-later | https://github.com/mariadb-corporation/mariadb-connector-c/archive/refs/tags/v3.4.11.tar.gz | dynamic library lib/libmariadb.3.dylib, loaded at run time by mysql_fdw; built unmodified (auth plugins compiled in, no parsec) |
| FreeTDS (DB-Library, libsybdb) | 1.5.19 | LGPL-2.0-or-later | https://www.freetds.org/files/stable/freetds-1.5.19.tar.gz | dynamic library lib/libsybdb.5.dylib, linked by tds_fdw; built unmodified (no tools, no ODBC) |
| certifi | 2026.2.25 | MPL-2.0 | https://pypi.org/project/certifi/2026.2.25/ (source distribution under *Download files*) | unmodified package from PyPI/npm |
| orjson | 3.11.8 | MPL-2.0 AND (Apache-2.0 OR MIT) | https://pypi.org/project/orjson/3.11.8/ (source distribution under *Download files*) | unmodified package from PyPI/npm |
| tqdm | 4.67.3 | MPL-2.0 AND MIT | https://pypi.org/project/tqdm/4.67.3/ (source distribution under *Download files*) | unmodified package from PyPI/npm |
| certifi | 2026.10.19 | MPL-2.0 | https://pypi.org/project/certifi/2026.10.19/ (source distribution under *Download files*) | unmodified package from PyPI/npm |
| psycopg | 3.3.6 | LGPL-3.0-only | https://pypi.org/project/psycopg/3.3.6/ (source distribution under *Download files*) | unmodified package from PyPI/npm |
| psycopg-binary | 3.3.6 | LGPL-3.0-only | https://pypi.org/project/psycopg-binary/3.3.6/ (source distribution under *Download files*) | unmodified package from PyPI/npm |

You may replace any of these libraries with your own build of the same interface: they are separate files in the app (`Contents/Resources/runtime/pg/lib/*.dylib`, the Python packages in `runtime/studio` and `runtime/kinetic/site`, `Electron Framework.framework/Libraries/libffmpeg.dylib`), and nothing in this app's terms forbids modifying them or reverse engineering the app to debug such modifications.

### Components we build from source

Built from the unmodified upstream archives listed in the table above, with the options in `scripts/build-postgres.sh`, `scripts/build-fdw.sh` and `scripts/build-ontological.sh` (mysql_fdw: its Makefile is pointed at the bundled client library; Ontological DB: `sources/ontological` with the patches in `patches/ontological`):

- PostgreSQL (server, client tools, libpq, postgres_fdw) 16.15 — https://ftp.postgresql.org/pub/source/v16.15/postgresql-16.15.tar.bz2
- pgvector 0.8.7 — https://github.com/pgvector/pgvector/archive/refs/tags/v0.8.7.tar.gz
- mysql_fdw 2.9.3 — https://github.com/EnterpriseDB/mysql_fdw/archive/refs/tags/REL-2_9_3.tar.gz
- oracle_fdw 2.9.0 — https://github.com/laurenz/oracle_fdw/archive/refs/tags/ORACLE_FDW_2_9_0.tar.gz
- tds_fdw 2.0.5 — https://github.com/tds-fdw/tds_fdw/archive/refs/tags/v2.0.5.tar.gz
- MariaDB Connector/C 3.4.11 — https://github.com/mariadb-corporation/mariadb-connector-c/archive/refs/tags/v3.4.11.tar.gz
- FreeTDS (DB-Library, libsybdb) 1.5.19 — https://www.freetds.org/files/stable/freetds-1.5.19.tar.gz
- OpenSSL (libssl, libcrypto) 3.5.9 — https://github.com/openssl/openssl/releases/download/openssl-3.5.9/openssl-3.5.9.tar.gz
- Ontological DB: extension `ontological`, `ontological-bolt`, portal (uEngine Solutions) 0.1.0 — https://github.com/uengine-oss/ontological-db (build: sources/ontological in this repository)

### Written offer

For at least three years after we last distribute this version of Ontological Studio, uEngine Solutions (유엔진솔루션즈) will give anyone who asks a complete machine-readable copy of the corresponding source code of every component listed under *Copyleft components* and *Components we build from source*, in the versions in this app, together with the scripts used to build and install them, on a medium customarily used for software interchange, for a charge no more than our cost of physically performing that distribution. Ask through <https://www.uengine.org/contents/contactus.html>, naming the app version and platform (0.1.2, macOS arm64). This offer is valid for anyone in receipt of this information.

## Oracle Instant Client

`runtime/pg/lib/oracle` holds Oracle Instant Client Basic Light 23.3.0.23.09, used by `oracle_fdw` to reach Oracle Database. It is not open source: it is Oracle's software under the **Oracle Free Distribution, Hosting, and Use Terms and Conditions**, whose full text ships next to the libraries (`runtime/pg/lib/oracle/BASIC_LITE_LICENSE`) and in `legal/third-party/oracle-instant-client/`. We redistribute it unmodified and charge no fee for it. Under those terms you may not reverse engineer, disassemble or decompile it, must keep Oracle's notices, and must comply with U.S. and other applicable export control and sanctions laws. This app's own license does not apply to it.

## Windows build

The Windows installer (`scripts/win/build-windows.sh`) is assembled differently. This script runs on macOS builds only, so `legal/third-party/` does not yet cover it. Before a Windows release:

- **PostgreSQL** comes from EDB's binaries zip (`postgresql-<version>-1-windows-x64-binaries.zip`), not from source. The zip carries third-party DLLs; verify the list against the zip. Expected: OpenSSL 3 (`libssl-3-x64.dll`, `libcrypto-3-x64.dll`, Apache-2.0); ICU (`icu*.dll`, Unicode); libxml2 and libxslt (MIT); zlib (`zlib1.dll`); lz4 (BSD-2-Clause); zstd (BSD-3-Clause); MIT Kerberos (`krb5_64.dll`, `comerr64.dll`, `gssapi64.dll`, `k5sprt64.dll`); gettext's **libintl** (`libintl-*.dll`, **LGPL-2.1-or-later**); GNU **libiconv** (`libiconv-2.dll`, **LGPL-2.1-or-later**); libwinpthread; and the Microsoft Visual C++ runtime (`vcruntime140.dll`, `msvcp140.dll`, under Microsoft's redistributable terms). Needed: their license texts (electron-builder's `runtime/pg` filter drops `doc/**`, where EDB keeps its notices), PostgreSQL's COPYRIGHT, and LGPL source for the exact libintl and libiconv versions in the zip, with the written offer above extended to them.
- **busybox-w32** (`runtime/bin/bash.exe`, also copied next to `python.exe`) is **GPL-2.0-only**. It is a separate program — Studio's local sandbox runs `bash -lc` as a subprocess — so it does not affect the license of anything else. The version is pinned (FRP-6354-g5f09fb446, checked by sha256); the binary and that version's source (`busybox-w32-FRP-6354-g5f09fb446.tgz`) are kept on this repository's `build-deps` release, which CI downloads from. Still needed: ship the GPL-2.0 text, and ship that source next to the installer or cover it with the written offer — a link to upstream alone is not enough for distribution under GPL-2.0 section 3.
- **CPython** is python-build-standalone's Windows build (OpenSSL, SQLite, libffi, bzip2, xz, zlib, mpdecimal, expat, Tcl/Tk; no GPL parts). The Python packages are their Windows wheels; `psycopg-binary` for Windows bundles libpq and OpenSSL DLLs.
- **Electron**: on Windows electron-builder writes `LICENSE.electron.txt` and `LICENSES.chromium.html` next to the executable; check `dist/win-unpacked/`.
- **No data-fabric connectors** on Windows: no Oracle Instant Client, MariaDB Connector/C, FreeTDS or their FDWs.
- pgvector and the Ontological extension are built from `sources/` as on macOS; the Rust crates are the same crates for the Windows target.
