#!/usr/bin/env bash
# Everything the package needs, from sources, into runtime/. Then: npm run dist
set -euo pipefail
D="$(dirname "$0")"
bash "$D/fetch-sources.sh"
node "$D/check-relinfer.js"       # resources/relinfer = the pinned robo-data-catalog copy (scripts/sync-relinfer.sh)
bash "$D/build-toolchain.sh"
bash "$D/build-postgres.sh"
bash "$D/build-ontological.sh"
bash "$D/fix-dylibs.sh"
bash "$D/build-fdw.sh"       # mysql_fdw · oracle_fdw · tds_fdw + client libraries (runs fix-dylibs again)
bash "$D/build-studio.sh"
bash "$D/build-kinetic.sh"
python3 "$D/third-party-notices.py"   # legal/third-party/ + THIRD_PARTY_NOTICES.md from what was just built
