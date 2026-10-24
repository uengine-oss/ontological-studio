#!/usr/bin/env bash
# Everything the package needs, from sources, into runtime/. Then: npm run dist
set -euo pipefail
D="$(dirname "$0")"
bash "$D/fetch-sources.sh"
bash "$D/build-toolchain.sh"
bash "$D/build-postgres.sh"
bash "$D/build-ontological.sh"
bash "$D/fix-dylibs.sh"
bash "$D/build-fdw.sh"       # mysql_fdw · oracle_fdw · tds_fdw + client libraries (runs fix-dylibs again)
bash "$D/build-studio.sh"
bash "$D/build-kinetic.sh"
