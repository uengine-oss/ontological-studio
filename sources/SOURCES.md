# Build sources (snapshot)

Made by `scripts/snapshot-sources.sh` on 2026-12-14T10:33Z. Only committed state is copied.

| directory | repository | branch | commit |
|---|---|---|---|
| ontological | https://github.com/uengine-oss/ontological-db.git | main | 42bb77b + patches/ontological |
| ontology-studio | https://github.com/uengine-oss/ontology-studio.git | feat/kinetic-action-layer | 4d6844d (cliagents 9adb52b, https://github.com/uengine-oss/cliagents.git) |
| kinetic-action | https://github.com/uengine-oss/ontologic.git (kinetic-action/) | feat/kinetic-action-layer | 935e168 |
| resources/relinfer (copy, not in sources/) | https://github.com/uengine-oss/robo-data-catalog.git (relinfer/) | — | eaed1e8 (scripts/sync-relinfer.sh) |

Note: sources/ontology-studio keeps the 0.1.4 snapshot's backend/src/modules/quality and frontend/src/features/quality files (they differ from 4d6844d; snapshot-sources.sh would take 4d6844d's).
