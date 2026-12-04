#!/usr/bin/env bash
# Runs record.js under its own Xvfb (1920×1080) on a fresh copy of the base folder (prepare.sh).
#   DEMO_BASE=<base folder> DEMO_USER_DATA=<new folder> bash record.sh
set -euo pipefail
cd "$(dirname "$0")"
: "${DEMO_BASE:?prepare.sh 로 만든 기준 폴더}" "${DEMO_USER_DATA:?녹화에 쓸 새 폴더}"
rm -rf "$DEMO_USER_DATA"; cp -a "$DEMO_BASE" "$DEMO_USER_DATA"
D=${DEMO_DISPLAY:-:97}
Xvfb "$D" -screen 0 1920x1080x24 -nolisten tcp >/dev/null 2>&1 &
X=$!
trap 'kill $X 2>/dev/null || true' EXIT
sleep 1
DISPLAY="$D" node record.js
