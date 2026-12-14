#!/usr/bin/env bash
# Everything the package needs, from sources, into runtime/. Then: npm run dist
set -euo pipefail
D="$(dirname "$0")"
bash "$D/fetch-sources.sh"
node "$D/check-relinfer.js"       # resources/relinfer = the pinned robo-data-catalog copy (scripts/sync-relinfer.sh)
bash "$D/build-toolchain.sh"
bash "$D/build-postgres.sh"
bash "$D/build-ontological.sh"
if [ "$(uname -s)" = Darwin ]; then
  bash "$D/fix-dylibs.sh"
  bash "$D/build-fdw.sh"     # mysql_fdw · oracle_fdw · tds_fdw + client libraries (runs fix-dylibs again)
else
  # Linux (server mode): the runtime stays where it was built, so the prefix paths baked into
  # the binaries stay valid — nothing to relocate. postgres_fdw comes with PostgreSQL.
  bash "$D/build-fdw-linux.sh"   # mysql_fdw · oracle_fdw · tds_fdw + client libraries
fi
# Rust connectors, the same on every OS: og_connectors (SQLite, MongoDB, InfluxDB, ClickHouse, Snowflake,
# BigQuery, Elasticsearch/OpenSearch) and databricks_fdw
bash "$D/build-connectors.sh"
bash "$D/build-studio.sh"
bash "$D/build-kinetic.sh"
python3 "$D/third-party-notices.py"   # legal/third-party/ + THIRD_PARTY_NOTICES.md from what was just built
