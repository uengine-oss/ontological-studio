#!/usr/bin/env bash
# Everything the package needs, from sources, into runtime/. Then: npm run dist
set -euo pipefail
D="$(dirname "$0")"
bash "$D/fetch-sources.sh"
bash "$D/build-toolchain.sh"
bash "$D/build-postgres.sh"
bash "$D/build-ontological.sh"
if [ "$(uname -s)" = Darwin ]; then
  bash "$D/fix-dylibs.sh"
  bash "$D/build-fdw.sh"     # mysql_fdw · oracle_fdw · tds_fdw + client libraries (runs fix-dylibs again)
else
  # Linux (server mode): the runtime stays where it was built, so the prefix paths baked into
  # the binaries stay valid — nothing to relocate. postgres_fdw comes with PostgreSQL;
  # MySQL/MariaDB gets mysql_fdw. Oracle and SQL Server are not built here yet (the datasource
  # form greys out engines it does not have).
  bash "$D/build-fdw-linux.sh"
fi
bash "$D/build-studio.sh"
bash "$D/build-kinetic.sh"
python3 "$D/third-party-notices.py"   # legal/third-party/ + THIRD_PARTY_NOTICES.md from what was just built
