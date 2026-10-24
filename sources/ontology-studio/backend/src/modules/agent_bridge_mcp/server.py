"""FastMCP servers exposing the studio's own agent tools over MCP.

This is how the ``cliagents`` agent backend reaches the studio: instead of an
in-process LangChain graph holding the tool callables, an external CLI agent
calls the *same* callables over MCP. Nothing is reimplemented here — the tool
lists are imported from `agent_session.service`, so a tool added there shows up
on this surface automatically.

Separate from `ontology_mcp`, which is a deliberately read-only *search* server
for third-party clients. Mixing the two would silently widen that server's
security boundary.

One server per agent mode, because the modes differ in exactly the way that
matters: build mode may mutate the graph, answer mode may not. Serving one
combined tool set would hand answer mode write access it does not have today.
"""

from __future__ import annotations

from ..agent_session.service import (
    AgentMode,
    _BRIEF_DRAFT_TOOLS,
    _BUILD_MODE_TOOLS,
    act_mode_tools,
    answer_mode_tools,
    dashboard_mode_tools,
)

#: Mounted under this prefix; each mode gets its own sub-path.
MOUNT_PREFIX = "/mcp/agent-bridge"


def tools_for(mode: AgentMode) -> list:
    """Return the tool callables an external agent gets for ``mode``."""

    if mode == "build":
        return list(_BUILD_MODE_TOOLS)
    # 브리프 초안은 답변 모드보다도 좁다. 내장 에이전트가 이 모드에서 갖는 권한과
    # **정확히 같아야** 하므로 같은 목록을 그대로 쓴다 (constitution — 모드별 권한을
    # 넓히지 않는다).
    if mode == "brief_draft":
        return list(_BRIEF_DRAFT_TOOLS)
    # 대시보드 편집. 쓰기 도구가 여기 있고 **읽기 전용 ontology_mcp 서버에는 없다** —
    # spec 004 FR-013 이 그 서버의 보안 경계를 넓히지 말라고 못박았다.
    if mode == "dashboard":
        return dashboard_mode_tools()
    # 액션 모드 (spec 014). 내장 에이전트와 **같은 목록** — 답변 읽기 도구 + 키네틱 MCP 도구.
    # 승인 도구는 어느 쪽에도 없다 (계약 §3).
    if mode == "act":
        return act_mode_tools()
    return answer_mode_tools(include_datasource=mode != "answer_nods")


def build_server(mode: AgentMode = "build"):
    """Construct a FastMCP server carrying ``mode``'s tools."""

    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP(f"ontology-studio-agent-bridge-{mode}", streamable_http_path="/")
    for tool in tools_for(mode):
        mcp.add_tool(tool)
    return mcp
