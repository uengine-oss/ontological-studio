#!/usr/bin/env bash
# Builds the recording's base data folder: the 「통신 장애 탐지」 project copied out of the server's data
# (its graph, sessions, kinetic systems/actions and the code app 「선로·장비 실시간 현황」), opened by default,
# with the fabric's SQL bridge on (the AlarmEvent class reads the view mindsdb.v_fm_alarm through it).
#   bash prepare.sh <base folder> [source data folder] [project id]
# The project's PostgreSQL must not be running while it is copied (no worker for it on the server).
set -euo pipefail
BASE=${1:?base folder}
SRC=${2:-$HOME/.local/share/ontological-studio}
PID=${3:-p-69c1d4}
HERE=$(cd "$(dirname "$0")" && pwd)
[ -f "$SRC/projects/$PID/pgdata/postmaster.pid" ] && { echo "$PID 의 PostgreSQL 이 돌고 있습니다 — 서버에서 그 프로젝트를 닫은 뒤 다시"; exit 1; }
rm -rf "$BASE"; mkdir -p "$BASE/projects"
rsync -a --exclude logs --exclude run --exclude agents --exclude 'sessions.db-shm' --exclude 'sessions.db-wal' "$SRC/projects/$PID" "$BASE/projects/"
python3 - "$SRC/projects.json" "$BASE/projects.json" "$PID" <<'PY'
import json, sys
src, dst, pid = sys.argv[1:]
p = [x for x in json.load(open(src))["projects"] if x["id"] in ("default", pid)]
json.dump({"active": pid, "projects": p}, open(dst, "w"), ensure_ascii=False, indent=1)
PY
cp "$HERE/../../resources/studio.env.example" "$BASE/studio.env"
printf '\nFABRIC_BRIDGE_SQL=true\nFABRIC_BRIDGE_SQL_TIMEZONE=Asia/Seoul\n' >> "$BASE/studio.env"
echo "base: $BASE ($PID)"
