FROM python:3.12-slim

# uv 설치 (Python 패키지 관리를 uv로 통일)
RUN pip install --no-cache-dir uv==0.7.0

# LibreOffice: xlsx 스킬의 recalc.py에서 사용
# curl: 헬스체크
RUN apt-get update && \
    apt-get install -y --no-install-recommends libreoffice-calc curl && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

COPY pyproject.toml uv.lock ./
# pyproject.toml 의 [tool.uv.sources] 가 `cliagents = { path = "cliagents" }` 로
# 서브모듈 디렉터리를 가리킨다. 이걸 COPY 하지 않으면 `uv sync --frozen` 이 실패한다.
COPY cliagents/ ./cliagents/
COPY backend/ ./backend/
# 에이전트 지시문의 단일 원천. spec 005 로 backend/skills → <repo>/skills 로 옮겨졌고,
# 런타임이 읽는 경로도 `skill_registry.SKILLS_ROOT = <repo>/skills` 다. backend/ 만
# COPY 하면 이미지 안에 존재하지 않게 된다.
COPY skills/ ./skills/

RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:${PATH}"

# 컨테이너 자체가 격리 경계이므로 샌드박스는 local 모드로 실행한다.
# 에이전트 명령은 이 컨테이너 안에서만 돌고 호스트 파일시스템에는 닿지 않는다.
ENV SANDBOX_BACKEND=local \
    LOCAL_SANDBOX_ROOT=/workspace \
    SANDBOX_WORKDIR=/workspace \
    BACKEND_HOST=0.0.0.0 \
    BACKEND_PORT=8000

RUN mkdir -p /workspace/uploads /workspace/output

EXPOSE 8000

CMD ["ontology-studio-backend"]
