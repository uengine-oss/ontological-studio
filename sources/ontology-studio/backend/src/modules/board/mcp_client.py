"""Board 의 **유일한** 데이터 출입구.

이 모듈 말고는 어떤 board 코드도 온톨로지나 데이터에 닿지 않는다. Neo4j 드라이버도,
데이터소스 커넥션도, `ontology_runtime` 도 import 하지 않는다 —
`tests/modules/board/test_no_direct_graph_access.py` 가 import 그래프로 강제한다.

**구현은 여기 없다.** 세션 관리·결과 언랩·URL 정규화는 `shared/kernel/mcp_client.py` 한
곳에 있다 (spec 012 FR-050). 답변 모드(spec 012)가 같은 표면에 붙게 되면서 같은 코드가 두
벌이 될 뻔했고, 그러면 한쪽만 프로토콜 변화를 따라가고 다른 쪽은 조용히 빈 결과를 내기
시작한다. 이 모듈은 board 의 접두사를 고르고 이름을 유지하는 층이다.
"""

from __future__ import annotations

from ...shared.kernel.mcp_client import (  # noqa: F401 - 재수출
    McpClient,
    McpSession,
    McpUnavailable,
    _unwrap,
)
from .settings import ENV_PREFIX, BoardSettings, get_board_settings  # noqa: F401

#: 기존 이름을 쓰던 board 코드가 그대로 돈다.
BoardMcpSession = McpSession
BoardMcpClient = McpClient

_client: McpClient | None = None


def get_client() -> McpClient:
    """board 접두사(`BOARD_MCP_*`)로 설정된 클라이언트.

    공용 `get_client(prefix)` 를 쓰지 않는 이유는 하나다 — board 는 `BOARD_SAMPLE_LIMIT`
    이라는 접두사 규칙 이전의 이름을 아직 받아야 한다 (`settings.get_board_settings`).
    """

    global _client
    if _client is None:
        _client = McpClient(get_board_settings())
    return _client


def reset_client() -> None:
    """테스트용. 설정을 바꾼 뒤 캐시된 클라이언트를 버린다."""

    global _client
    _client = None
