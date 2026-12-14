#!/usr/bin/env bash
# 녹화용 Claude Code: 사용자의 설정·로그인과 분리된 설정 폴더(CLAUDE_CONFIG_DIR)에서, 사내 Frentis 게이트웨이 모델로 띄운다.
# 브라우저 열기는 fakebin/open 이 가로채 주소만 opened-urls.txt 에 남긴다(녹화기가 그 주소를 연다). 키는 파일에서 읽고 출력하지 않는다.
RUN=/Users/uengine/worktrees/nv-run/course
ENVF=/Users/uengine/uengine-platform/process-gpt-lite-agentic/server/.env
val() { grep -E "^$1=" "$ENVF" | head -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//'; }
base="$(val PRO_LLM_BASE_URL)"; base="${base%/}"; base="${base%/v1}"
unset ANTHROPIC_API_KEY
# 이 스크립트를 부른 Claude Code 세션의 표식(CLAUDECODE·CLAUDE_CODE_*·메시지 소켓 등)을 물려받지 않게 모두 지운다
for v in $(env | grep -o '^CLAUDE[A-Z_]*'); do unset "$v"; done
export CLAUDE_CONFIG_DIR="$RUN/claude-config"
export ANTHROPIC_BASE_URL="$base" ANTHROPIC_AUTH_TOKEN="$(val PRO_LLM_API_KEY)"
m="$(val PRO_LLM_MODEL)"
export ANTHROPIC_MODEL="$m" ANTHROPIC_DEFAULT_HAIKU_MODEL="$m" ANTHROPIC_DEFAULT_SONNET_MODEL="$m" ANTHROPIC_DEFAULT_OPUS_MODEL="$m"
export CLAUDE_CODE_EFFORT_LEVEL=low MAX_THINKING_TOKENS=0 DISABLE_AUTOUPDATER=1 CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
export PATH="$RUN/fakebin:$PATH"
# 녹화 셸은 $RUN/bin/claude(이 스크립트를 부르는 짧은 이름)를 PATH 앞에 둔다 → 진짜 claude 는 그 폴더를 빼고 찾는다
REAL="$(PATH="${PATH//$RUN\/bin:/}" command -v claude)"
[ -n "$REAL" ] || REAL=/opt/homebrew/bin/claude
exec "$REAL" "$@"
