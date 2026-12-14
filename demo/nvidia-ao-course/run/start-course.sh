#!/usr/bin/env bash
# AX School 「NVIDIA Auto Ontology 실습」 녹화용 실행 — Docker 없이, 처음 상태의 새 앱 DB 로 띄운다.
#
#   bash start-course.sh            # 띄우기 (이미 떠 있는 것은 건너뜀)
#   SHIM_REASONING_EFFORT=low bash start-course.sh shim   # 중계기만 다시(추론 강도 바꾸기)
#   bash stop-course.sh             # 이 스크립트로 띄운 것만 내리기
#
# 11-09 실험(os-nvidia-backend/nvidia-backend/run/start.sh)과 같은 바이너리·같은 포트를 쓰되 세 가지가 다르다.
#   1) 앱 DB 를 새로: POSTGRES_DATABASE=ao_course (11-14 비교에 쓴 auto_ontology DB 는 그대로 둔다)
#   2) CONNECTION_STRINGS 를 비운다: 원천 DB 를 화면(Settings → Connections)에서 처음부터 연결해 보이려고
#   3) 모델: 모든 채팅 역할을 OpenAI gpt-6.1-sol 로(중계기가 openai/ 접두사를 떼고 보냄). 임베딩은 text-embedding-3-large.
# 비밀번호·키는 파일에서 읽어 환경 변수로만 넘긴다. 출력하지 않는다.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source /Users/uengine/worktrees/os-nvidia-backend/nvidia-backend/run/env.sh
RUN="$NV_RUN/course"; mkdir -p "$RUN"
MODEL="${COURSE_MODEL:-openai/gpt-6.1-sol}"

up() { curl -sf "$1" >/dev/null 2>&1; }
wait_for() { for _ in $(seq 1 90); do up "$1" && return 0; sleep 1; done; echo "기동 실패: $1" >&2; return 1; }
daemon() { local name="$1"; shift; nohup "$@" > "$RUN/$name.log" 2>&1 & echo $! > "$RUN/$name.pid"; }

# NVIDIA 의 .env 를 먼저 읽고, 이 실습에서 바꾸는 값만 덮어쓴다(백엔드의 load_dotenv 는 이미 있는 값을 덮지 않는다).
set -a; . "$NV_SRC/.env"; set +a
export POSTGRES_DATABASE=ao_course CONNECTION_STRINGS=""
export DEFAULT_MODELS_MODEL="$MODEL" REASONING_MODEL="$MODEL" NON_REASONING_MODEL="$MODEL"

start_shim() {
  if [ -f "$RUN/shim.pid" ]; then kill "$(cat "$RUN/shim.pid")" 2>/dev/null || true; rm -f "$RUN/shim.pid"; sleep 1; fi
  if up "http://127.0.0.1:$SHIM_PORT/v1/models"; then echo "포트 $SHIM_PORT 를 다른 프로세스가 쓰고 있다" >&2; exit 1; fi
  (set -a; . /Users/uengine/uengine-platform/.env; set +a
   SHIM_PORT=$SHIM_PORT SHIM_CALL_LOG="$RUN/shim-calls.jsonl" SHIM_REASONING_EFFORT="${SHIM_REASONING_EFFORT:-}" \
     daemon shim python3 "$HERE/openai_shim.py")
  wait_for "http://127.0.0.1:$SHIM_PORT/v1/models"
  echo "중계기: 모델 ${MODEL#openai/}, 추론 강도 ${SHIM_REASONING_EFFORT:-기본값}"
}
if [ "${1:-}" = "shim" ]; then start_shim; exit 0; fi

"$PG_BIN/pg_ctl" -D "$NV_RUN/pgdata" status >/dev/null 2>&1 || \
  "$PG_BIN/pg_ctl" -D "$NV_RUN/pgdata" -o "-p $PG_PORT -k $NV_RUN -c listen_addresses=127.0.0.1" -l "$NV_RUN/pg.log" start -w >/dev/null
PGPASSWORD="$POSTGRES_PASSWORD" "$PG_BIN/psql" -h 127.0.0.1 -p "$PG_PORT" -U postgres -d postgres -tAc \
  "SELECT 1 FROM pg_database WHERE datname='ao_course'" | grep -q 1 || \
  PGPASSWORD="$POSTGRES_PASSWORD" "$PG_BIN/psql" -h 127.0.0.1 -p "$PG_PORT" -U postgres -d postgres -qc "CREATE DATABASE ao_course"

up "http://127.0.0.1:$SHIM_PORT/v1/models" || start_shim

cd "$NV_SRC"
.venv/bin/alembic upgrade head > "$RUN/migrate.log" 2>&1
(cd frontend && sh prisma/migrate.sh > "$RUN/fe-migrate.log" 2>&1)

up "http://127.0.0.1:$AO_API_PORT/api/health/live" || daemon backend .venv/bin/python -c \
  "import uvicorn; from auto_ontology.server.__main__ import create_app; uvicorn.run(create_app(), host='127.0.0.1', port=$AO_API_PORT, log_config=None)"
wait_for "http://127.0.0.1:$AO_API_PORT/api/health/live"
up "http://127.0.0.1:$AO_INGEST_PORT/health/live" || INGESTION_PORT=$AO_INGEST_PORT daemon ingestion .venv/bin/python -m auto_ontology.ingestion_service
wait_for "http://127.0.0.1:$AO_INGEST_PORT/health/live"
up "http://127.0.0.1:$AO_WEB_PORT/login" || (cd frontend && NODE_ENV=production PORT=$AO_WEB_PORT daemon frontend node_modules/.bin/next start -p "$AO_WEB_PORT")
wait_for "http://127.0.0.1:$AO_WEB_PORT/login"
if ! curl -s -o /dev/null "http://127.0.0.1:$AO_MCP_PORT/.well-known/oauth-protected-resource/mcp"; then
  (cd mcp && AUTO_ONTOLOGY_API_URL=http://localhost:$AO_WEB_PORT AUTO_ONTOLOGY_MCP_PORT=$AO_MCP_PORT AUTO_ONTOLOGY_MCP_HOST=127.0.0.1 \
    AUTO_ONTOLOGY_MCP_PUBLIC_URL=http://localhost:$AO_MCP_PORT daemon mcp uv run --quiet auto-ontology-mcp)
  wait_for "http://127.0.0.1:$AO_MCP_PORT/.well-known/oauth-protected-resource/mcp"
fi
echo "웹 http://localhost:$AO_WEB_PORT · MCP http://localhost:$AO_MCP_PORT/mcp · 앱 DB ao_course · 모델 ${MODEL#openai/}"
