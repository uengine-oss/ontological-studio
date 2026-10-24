#!/usr/bin/env bash
# Real-run measurement of the packaged app (writes docs/measurements.json).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec env -u ELECTRON_RUN_AS_NODE "$ROOT/runtime/studio/python/bin/python3" -I "$ROOT/scripts/measure.py" --fresh "$@"
