#!/usr/bin/env bash
# Runs record.js under its own Xvfb (1920×1080) — the screen ffmpeg records.
#   DEMO_USER_DATA=<new folder> bash record.sh
set -euo pipefail
cd "$(dirname "$0")"
D=${DEMO_DISPLAY:-:97}
Xvfb "$D" -screen 0 1920x1080x24 -nolisten tcp >/dev/null 2>&1 &
X=$!
trap 'kill $X 2>/dev/null || true' EXIT
sleep 1
DISPLAY="$D" node record.js
