"""저장소 안에서 **표준 MCP 표면에 붙는 유일한 구현.**

board(spec 011)와 답변 모드(spec 012)가 둘 다 `ontology_mcp` 를 경유해서만 온톨로지·데이터에
닿는다. 그 접속 코드가 두 벌이 되면 원칙 III 이 경고하는 divergence 가 그대로 재현되므로 —
한쪽만 프로토콜 변화를 따라가고 다른 쪽은 조용히 빈 결과를 내기 시작한다 — 여기 한 벌만 둔다
(spec 012 FR-050).

**왜 같은 저장소 안에 있으면서 MCP 로 도는가.** 직접 부르면 다음을 전부 다시 구현하고 다시
검증해야 한다: 카탈로그·발행 레지스트리 라벨 차단(평문 password 와 `sql_template`), 바인딩
테이블 밖 SQL 금지, PII 컬럼 제거, 서버측 LIMIT, 읽기 전용 강제. MCP 를 거치면 그것이 전부
따라오고, 원격 MCP(중앙 엔드포인트)로 옮길 때 코드가 갈라지지 않는다.

**세션은 호출 단위로 연다.** 오래 유지하는 편이 왕복은 아끼지만, MCP SDK 의 세션은 anyio task
group 에 묶여 있어 진입한 태스크와 다른 태스크에서 빠져나오면 깨진다. FastAPI 는 요청마다 다른
태스크에서 돈다. 여러 호출이 필요한 곳(프로파일링 = count + 샘플)은 `session()` 컨텍스트로
묶어 한 번만 연다.

접속 설정은 **환경변수 접두사**로 갈린다 (`BOARD_MCP_*`, `ANSWER_MCP_*`). 값이 없으면 MCP
서버 자신의 설정에서 유도한다 — 루트 `.env` 하나가 원천이라는 원칙 VI 를 소비자마다 키를
새로 요구하는 방식으로 깨지 않기 위해서다.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

#: streamable HTTP 트랜스포트의 표준 경로. FastMCP 가 이 경로로 마운트한다.
MCP_HTTP_PATH = "/mcp"

#: 설정이 비었을 때 띄우는 서버. 백엔드와 같은 이미지의 진입점이다.
DEFAULT_STDIO_COMMAND = ("python", "-m", "backend.src.modules.ontology_mcp")


class McpUnavailable(RuntimeError):
    """MCP 서버에 닿지 못했다. 도구가 돌려준 `{"error": ...}` 와는 다른 것이다."""


def normalize_mcp_url(raw: str) -> str:
    """무엇을 주든 `.../mcp` 로 끝나는 URL 하나로 만든다.

    받아들이는 형태 — 전부 같은 결과를 낸다:

    >>> normalize_mcp_url("http://127.0.0.1:8100")
    'http://127.0.0.1:8100/mcp'
    >>> normalize_mcp_url("http://127.0.0.1:8100/")
    'http://127.0.0.1:8100/mcp'
    >>> normalize_mcp_url("http://127.0.0.1:8100/mcp")
    'http://127.0.0.1:8100/mcp'
    >>> normalize_mcp_url("http://127.0.0.1:8100/mcp/")
    'http://127.0.0.1:8100/mcp'
    """

    url = (raw or "").strip().rstrip("/")
    if not url:
        return ""
    if url.endswith(MCP_HTTP_PATH):
        return url
    return url + MCP_HTTP_PATH


@dataclass(frozen=True)
class McpSettings:
    """소비자 하나가 MCP 에 붙는 방법."""

    transport: str          # "http" | "stdio"
    url: str                # http 일 때. 항상 정규화되어 있다
    command: list[str]      # stdio 일 때 띄울 명령
    request_timeout: float
    sample_limit: int = 50  # board 의 프로파일링 표본 크기
    extras: dict = field(default_factory=dict)
    #: http 요청마다 붙일 헤더. 키네틱 MCP(spec 014)는 `Authorization: Bearer` 가 필요하다.
    #: 값은 비밀이므로 `target` 이나 오류 메시지에 싣지 않는다.
    headers: dict = field(default_factory=dict)

    @property
    def target(self) -> str:
        """사람이 읽는 접속 대상. 실패 메시지에 그대로 싣는다."""

        return self.url if self.transport == "http" else " ".join(self.command)


def get_mcp_settings(prefix: str, **extras) -> McpSettings:
    """루트 `.env` 에서 읽는다. 서브모듈에 `.env` 를 만들지 않는다 (원칙 VI)."""

    def env(key: str, default: str = "") -> str:
        return os.environ.get(f"{prefix}_{key}", default).strip()

    transport = (env("TRANSPORT", "http").lower() or "http")
    if transport not in ("http", "stdio"):
        transport = "http"

    raw_url = env("URL")
    if not raw_url:
        # MCP 서버 자신의 설정에서 유도한다. MCP_HOST 는 바인드 주소이므로
        # 접속 주소로 쓰지 않는다 — 0.0.0.0 은 붙을 수 있는 주소가 아니다 (원칙 VI).
        port = os.environ.get("MCP_PORT", "8100").strip() or "8100"
        raw_url = f"http://127.0.0.1:{port}"

    raw_command = env("COMMAND")
    command = shlex.split(raw_command) if raw_command else list(DEFAULT_STDIO_COMMAND)

    return McpSettings(
        transport=transport,
        url=normalize_mcp_url(raw_url),
        command=command,
        request_timeout=float(env("TIMEOUT", "60") or "60"),
        sample_limit=int(env("SAMPLE_LIMIT", "50") or "50"),
        extras=extras,
    )


def _unwrap(payload: Any) -> Any:
    """도구 결과를 파이썬 값으로 되돌린다.

    FastMCP 는 dict 반환을 JSON 텍스트로 직렬화한다. 최신 프로토콜은 여기에
    `structuredContent` 를 함께 싣는다. 둘 다 받는다 — 한쪽만 보면 서버 버전이 오를 때
    조용히 빈 결과가 된다.
    """

    structured = getattr(payload, "structuredContent", None)
    if isinstance(structured, dict):
        return _unwrap_result(structured)

    content = getattr(payload, "content", None) or []
    texts = [c.text for c in content if getattr(c, "type", None) == "text"]
    if not texts:
        return {}
    joined = "".join(texts)
    try:
        return _unwrap_result(json.loads(joined))
    except ValueError:
        # 도구가 순수 문자열을 돌려준 경우. 감싸지 않고 그대로 준다.
        return joined


def _unwrap_result(value: Any) -> Any:
    """FastMCP 가 씌운 `{"result": ...}` 한 겹을 벗긴다.

    **텍스트 경로에도 적용해야 한다.** 서버·프로토콜 버전에 따라 `structuredContent` 없이
    텍스트만 오는 경우가 있고, 그때 껍데기를 남기면 결과가 `{"result": "{\"rows\": …}"}`
    처럼 **문자열 한 겹 더** 들어간 모양이 된다. 도구는 여전히 값을 돌려주므로 답변은
    나오지만, 그 안을 파싱하는 쪽(궤적 추출)은 조용히 0건이 된다 — spec 012 의 브라우저
    검증에서 이 모양으로 잡혔다.

    한 번 더 문자열이면 그것도 JSON 으로 읽어 본다.
    """

    if isinstance(value, dict) and set(value.keys()) == {"result"}:
        value = value["result"]
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def unwrap_tool_result(value: Any) -> Any:
    """FastMCP 봉투를 벗긴다 — 이 모듈 밖에서 쓰는 공개 이음매.

    봉투 해제 규칙은 여기 한 곳에만 둔다 (spec 012 FR-050). 이 함수를 두는 이유는 **도구
    결과를 이 클라이언트를 거치지 않고 받는 경로가 있기** 때문이다 — 외부 CLI 에이전트
    (`AGENT_BACKEND=cliagents`)는 MCP 응답 텍스트를 그대로 중계하므로, 스튜디오는 봉투가
    씌워진 문자열을 받는다. 그 문자열을 파싱하는 쪽(궤적 추출·데이터소스 진행 칩)이 봉투를
    벗기지 않으면 조용히 0건이 된다.
    """

    return _unwrap_result(value)


def unwrap_tool_text(content: str) -> str:
    """봉투가 씌워진 도구 결과 **문자열**을 알맹이 문자열로 되돌린다.

    문자열을 그대로 유지하는 이유는 호출부가 JSON 파싱 외에 정규식으로도 훑기 때문이다.
    봉투가 없으면 원본을 그대로 돌려준다 — 내장 에이전트 경로는 이미 벗겨진 값을 준다.
    """

    if not isinstance(content, str) or '"result"' not in content:
        return content
    try:
        parsed = json.loads(content)
    except ValueError:
        return content
    inner = _unwrap_result(parsed)
    if inner is parsed:
        return content
    return inner if isinstance(inner, str) else json.dumps(inner, ensure_ascii=False)


def _cause(exc: BaseException, depth: int = 0) -> str:
    """사람이 읽을 수 있는 원인 한 줄.

    anyio 는 실패를 `ExceptionGroup` 으로 감싸므로 그대로 찍으면 *"unhandled errors in a
    TaskGroup"* 만 남는다. 정작 필요한 것(연결 거부·인증 실패·404)은 그 안에 있다 —
    그것이 없으면 사용자는 무엇을 고쳐야 할지 알 수 없다.
    """

    inner = getattr(exc, "exceptions", None)
    if inner and depth < 4:
        return "; ".join(_cause(e, depth + 1) for e in inner[:3])
    text = str(exc).strip()
    return text or exc.__class__.__name__


class McpSession:
    """열린 MCP 세션 하나. 여러 호출을 묶어 왕복을 아낀다."""

    def __init__(self, session: Any) -> None:
        self._session = session

    async def call(self, tool: str, **arguments: Any) -> Any:
        result = await self._session.call_tool(tool, arguments)
        return _unwrap(result)

    async def read_resource(self, uri: str) -> Any:
        result = await self._session.read_resource(uri)
        for item in getattr(result, "contents", []) or []:
            text = getattr(item, "text", None)
            if text:
                try:
                    return json.loads(text)
                except ValueError:
                    return text
        return {}

    async def tool_names(self) -> list[str]:
        listing = await self._session.list_tools()
        return sorted(t.name for t in listing.tools)


class McpClient:
    """설정대로 MCP 에 붙는다. stdio 와 streamable HTTP 가 같은 코드다."""

    def __init__(self, settings: McpSettings) -> None:
        self._settings = settings

    @property
    def settings(self) -> McpSettings:
        return self._settings

    @asynccontextmanager
    async def session(self):
        """세션 하나를 연다. 여러 호출을 이 안에서 한다."""

        try:
            from mcp import ClientSession
        except ImportError as exc:  # pragma: no cover - 의존성 누락
            raise McpUnavailable(f"mcp 패키지를 불러올 수 없습니다: {exc}") from exc

        cfg = self._settings
        try:
            if cfg.transport == "stdio":
                from mcp import StdioServerParameters
                from mcp.client.stdio import stdio_client

                params = StdioServerParameters(command=cfg.command[0], args=cfg.command[1:])
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        yield McpSession(session)
                return

            from mcp.client.streamable_http import streamablehttp_client

            async with streamablehttp_client(cfg.url, headers=dict(cfg.headers) or None) as (
                read, write, _sid,
            ):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield McpSession(session)
        except McpUnavailable:
            raise
        except Exception as exc:
            raise McpUnavailable(
                f"MCP 에 연결하지 못했습니다 ({cfg.transport}: {cfg.target}): {_cause(exc)}"
            ) from exc

    async def call(self, tool: str, **arguments: Any) -> Any:
        """호출 하나만 필요할 때의 지름길."""

        async with self.session() as s:
            return await s.call(tool, **arguments)

    async def read_resource(self, uri: str) -> Any:
        async with self.session() as s:
            return await s.read_resource(uri)

    async def tool_names(self) -> list[str]:
        async with self.session() as s:
            return await s.tool_names()

    async def health(self) -> dict:
        """UI 가 "왜 안 되는지" 를 말할 수 있게 하는 유일한 경로 (spec 011 FR-004)."""

        cfg = self._settings
        base = {"transport": cfg.transport, "target": cfg.target}
        try:
            names = await self.tool_names()
        except McpUnavailable as exc:
            return {**base, "mcp": "unreachable", "datasource_expansion": False,
                    "tools": [], "error": str(exc)}

        # 하이브리드 도구는 MCP_ALLOW_DATASOURCE_EXPANSION 이 켜져야 등록된다.
        # 목록에 있는지로 판정한다 — 서버 설정을 우리가 읽을 수는 없다.
        expansion = "ontology_get_datasource_schema" in names
        return {**base, "mcp": "ok", "datasource_expansion": expansion, "tools": names}


def run_sync(coro):
    """코루틴을 **동기 문맥과 비동기 문맥 양쪽에서** 돌린다 (spec 012 FR-006).

    내장 답변 에이전트의 스트림은 전용 스레드에서 동기로 돌고, 같은 도구 함수가
    agent-bridge(FastMCP)에서는 이벤트 루프 안에서 await 된다. 루프가 이미 돌고 있으면
    `asyncio.run` 은 예외를 던지므로, 그때만 별도 스레드에 루프를 하나 세운다.
    """

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    box: dict[str, Any] = {}

    def runner() -> None:
        try:
            box["value"] = asyncio.run(coro)
        except BaseException as exc:  # noqa: BLE001 - 스레드 밖으로 그대로 되던진다
            box["error"] = exc

    thread = threading.Thread(target=runner, name="mcp-call", daemon=True)
    thread.start()
    thread.join()
    if "error" in box:
        raise box["error"]
    return box.get("value")


_clients: dict[str, McpClient] = {}


def get_client(prefix: str, **extras) -> McpClient:
    """접두사별 싱글턴. 설정을 매 호출 다시 읽지 않는다."""

    if prefix not in _clients:
        _clients[prefix] = McpClient(get_mcp_settings(prefix, **extras))
    return _clients[prefix]


def reset_clients() -> None:
    """테스트용. 설정을 바꾼 뒤 캐시된 클라이언트를 버린다."""

    _clients.clear()
