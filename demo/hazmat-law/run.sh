#!/usr/bin/env bash
# Xvfb(1920×1080)를 띄우고 그 안에서 촬영 스크립트를 실행한다.
#   bash run.sh <script.js> [인자…]        (DEMO_DISPLAY 로 화면 번호를 바꾼다, 기본 :95)
set -euo pipefail
cd "$(dirname "$0")"
D=${DEMO_DISPLAY:-:95}
Xvfb "$D" -screen 0 1920x1080x24 -nolisten tcp >/dev/null 2>&1 &
X=$!
trap 'kill $X 2>/dev/null || true' EXIT
sleep 1
# 이모지 글꼴은 이 폴더의 것을 쓴다(fonts/fonts.conf) — Xvfb 화면의 아이콘이 빈 네모로 찍히지 않게
DISPLAY="$D" FONTCONFIG_FILE="$PWD/fonts/fonts.conf" node "$@"
