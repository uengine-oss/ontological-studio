"""Board 가 붙을 MCP 엔드포인트 설정.

**조립은 여기서 하지 않는다.** 접속 설정과 URL 정규화는
`shared/kernel/mcp_client.py` 한 곳에 있고 (spec 012 FR-050), 이 모듈은 board 의 접두사
(`BOARD_MCP_*`)를 고르는 얇은 층이다.

정규화가 왜 한 곳이어야 하는지는 constitution 원칙 VI 가 기록해 두었다 —
`TEXT2SQL_BASE_URL` 은 라우터 접두사를 포함하고 `TEXT2SQL_URL` 은 포함하지 않아서, 양쪽을
구분하지 않은 코드가 `/text2sql/text2sql/...` 을 만들어 404 를 받고 조용히 폴백했다. 같은
종류의 버그가 서비스마다 반복됐다.
"""

from __future__ import annotations

import dataclasses
import os

from ...shared.kernel.mcp_client import (  # noqa: F401 - 재수출
    MCP_HTTP_PATH,
    McpSettings,
    get_mcp_settings,
    normalize_mcp_url,
)

#: board 의 환경변수 접두사. `BOARD_MCP_TRANSPORT` · `BOARD_MCP_URL` ·
#: `BOARD_MCP_COMMAND` · `BOARD_MCP_TIMEOUT` · `BOARD_MCP_SAMPLE_LIMIT`.
ENV_PREFIX = "BOARD_MCP"

#: 기존 이름을 쓰던 코드가 그대로 돈다.
BoardSettings = McpSettings


def get_board_settings() -> McpSettings:
    """루트 `.env` 에서 읽는다. 서브모듈에 `.env` 를 만들지 않는다 (원칙 VI).

    `BOARD_SAMPLE_LIMIT` 은 접두사 규칙(`BOARD_MCP_*`)보다 먼저 있던 이름이다. 이름을
    맞추자고 기존 배포의 값을 조용히 무시하지 않는다 — 둘 다 받는다.
    """

    settings = get_mcp_settings(ENV_PREFIX)
    legacy_sample = os.environ.get("BOARD_SAMPLE_LIMIT", "").strip()
    if legacy_sample and not os.environ.get(f"{ENV_PREFIX}_SAMPLE_LIMIT", "").strip():
        settings = dataclasses.replace(settings, sample_limit=int(legacy_sample))
    return settings
