#!/usr/bin/env bash
# start-course.sh 로 띄운 것만 내린다(pid 파일 기준). 데이터(ao_course DB)는 남는다. 끝에 PostgreSQL 도 내린다.
source /Users/uengine/worktrees/os-nvidia-backend/nvidia-backend/run/env.sh
RUN="$NV_RUN/course"
for name in mcp frontend ingestion backend shim; do
  pid_file="$RUN/$name.pid"
  [ -f "$pid_file" ] || continue
  pid="$(cat "$pid_file")"
  pkill -P "$pid" 2>/dev/null; kill "$pid" 2>/dev/null && echo "내림: $name ($pid)"
  rm -f "$pid_file"
done
[ "${1:-}" = "keep-pg" ] || { "$PG_BIN/pg_ctl" -D "$NV_RUN/pgdata" stop -w >/dev/null 2>&1 && echo "내림: postgres"; }
