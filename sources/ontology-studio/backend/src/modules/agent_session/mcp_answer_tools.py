"""답변 모드의 도구 — **표준 MCP 표면을 경유한다** (spec 012).

여기 있는 함수는 어느 것도 Neo4j 드라이버나 데이터소스 커넥션을 잡지 않는다. 전부
`ontology_mcp` 서버(spec 010)에 붙어 같은 이름의 도구를 부른다. board 가 같은 저장소 안에
있으면서 같은 선택을 한 이유와 같다 — 직접 부르면 카탈로그·발행 레지스트리 라벨 차단(평문
password 와 `sql_template`), PII 컬럼 제거, 바인딩 테이블 밖 SQL 금지, 서버측 LIMIT, 읽기
전용 강제를 전부 다시 구현하고 다시 검증해야 한다.

**반환은 JSON 문자열이다.** 내장 도구들이 그렇고, 궤적 추출(`_extract_node_ids`)이 도구
결과를 `json.loads` 로 읽기 때문이다. dict 를 그대로 돌려주면 ToolMessage 의 content 가
파이썬 repr(작은따옴표)이 되어 파싱이 조용히 실패하고 하이라이트가 사라진다.

**독스트링이 곧 도구 설명이다.** 여기 적힌 문장은 MCP 서버가 같은 도구에 붙여 둔 설명을
줄인 것이고, "어떤 순서로 무엇을 쓸지" 의 원천은 `skills/ontologic-agentic-rag/SKILL.md`
하나다 (constitution — 지시문은 SKILL.md 하나가 원천). 여기에 방법론을 적지 않는다.
"""

from __future__ import annotations

import json
from typing import Any

from ...shared.kernel.mcp_client import (
    McpClient,
    McpUnavailable,
    get_mcp_settings,
    run_sync,
)
from ...shared.kernel.settings import get_settings

#: 답변 모드의 환경변수 접두사. `ANSWER_MCP_TRANSPORT` · `ANSWER_MCP_URL` ·
#: `ANSWER_MCP_COMMAND` · `ANSWER_MCP_TIMEOUT`. 값이 없으면 `MCP_PORT` 에서 유도한다.
ENV_PREFIX = "ANSWER_MCP"

#: 발행된 온톨로지 지도. MCP 에서는 도구가 아니라 **리소스**다.
GRAPH_SCHEMA_URI = "graph://schema"

#: 실데이터에 닿는 도구. `MCP_ALLOW_DATASOURCE_EXPANSION` 이 켜져야 서버가 등록한다.
#: `ontology_mcp.server.DATASOURCE_TOOL_NAMES` 와 **같아야 한다** —
#: `test_mcp_answer_tools.py` 가 두 목록을 맞춰 본다 (import 순환을 피해 복사해 둔다).
DATASOURCE_TOOL_NAMES = (
    "ontology_resolve_entity",
    "ontology_graph_cypher",
    "ontology_get_datasource_schema",
    "ontology_query_datasource_sql",
)

#: 답변 모드가 **절대 등록하지 않는** MCP 도구. 이 도구가 답변 에이전트를 구동하므로,
#: 등록하면 에이전트가 자기 자신을 부른다 (spec 012 FR-004).
EXCLUDED_TOOL_NAMES = ("ontology_query",)

_client: McpClient | None = None
#: 성공한 도구 목록 탐색 결과. 실패는 캐시하지 않는다 — 서버가 늦게 떠도 다음 번에 붙는다.
_server_tools: list[str] | None = None


def answer_via_mcp() -> bool:
    """답변 모드가 표준 MCP 표면을 경유하는가 (spec 012 FR-030)."""

    return bool(get_settings().answer_tools_via_mcp)


def answer_skill_name() -> str:
    """답변 모드의 지시문. **그 모드가 실제로 쥔 도구를 설명하는 파일**이어야 한다.

    도구 표면이 바뀌면 지시문도 바뀐다 — 도구 이름을 파이썬에서 문장으로 조립해 덧붙이는
    대신 스킬 파일을 고른다 (spec 012 FR-020/FR-021). 두 에이전트 백엔드가 이 함수 하나를
    본다. langchain 을 끌어오지 않는 모듈에 두는 이유가 그것이다 (spec 004 FR-030).
    """

    return "ontologic-agentic-rag" if answer_via_mcp() else "ontology-answer"


#: 질의·액션 통합 모드(`act`)의 액션 지시문.
ACT_SKILL_NAME = "ontology-act"

#: 통합 지시문의 머리말. **절차는 두 SKILL.md 에 있고 여기에는 라우팅만 있다** — 어느 부를
#: 따를지, 그리고 두 부가 부딪칠 때(“조회 전용” vs 액션) 무엇이 우선인지.
ACT_PREAMBLE = """한국어로 응답하세요. 당신은 온톨로지 위에서 **질문에 답하고, 지시하면 실제 시스템에
액션을 거는** 질의·액션 에이전트입니다. 한 대화에서 사용자는 질문도 하고 실행·취소도 지시합니다.
아래 두 지시문을 함께 따릅니다.

- **질문**(무엇·몇·얼마·왜·어디·보여줘) → **1부(질문 답변)** 절차로 조회해 답합니다. 아무것도 바꾸지 않습니다.
- **바꾸라는 요청**(바꿔·전환해·정지시켜·등록해) → **2부(액션 실행)** 절차 — 계획(plan) → 보여 주기 →
  확인(필요하면 사람 승인) → 실행.
- **취소·되돌려·원복** → 2부의 「취소(보상)」 절차.
- **섞인 요청**("80도 넘는 설비가 뭐야? 그것들 점검 모드로 바꿔")은 1부로 대상을 조회해 보여 준 뒤 2부로
  넘어갑니다. 질문만 받았으면 액션을 제안할 수는 있어도 계획·실행하지 않습니다.

1부의 「조회 전용」은 그래프·데이터소스 조회 도구에 대한 말입니다. 외부 시스템을 바꾸는 **유일한** 길은
2부의 키네틱 도구이고, 2부의 절대 규칙(승인 우회 금지·명시적 확인 없이 실행 금지)이 언제나 우선합니다.
1부의 "맡지 않는 것"·"언제 쓰는가" 문장은 이 통합 모드에서는 2부가 맡는 범위를 빼고 읽으세요."""


def compose_act_body(answer_body: str, act_body: str) -> str:
    """질의·액션 모드의 지시문 = 머리말 + 답변 지시문(1부) + 액션 지시문(2부)."""

    return (
        f"{ACT_PREAMBLE}\n\n---\n\n# 1부 — 질문 답변\n\n{answer_body.strip()}"
        f"\n\n---\n\n# 2부 — 액션 실행\n\n{act_body.strip()}\n"
    )


def act_skill_package():
    """질의·액션 모드의 스킬 패키지 — 두 백엔드가 이 함수 하나를 본다.

    이름·메타데이터는 `ontology-act` 의 것이고, 본문은 답변 지시문과 합친 것, 참조 파일은
    두 스킬의 것을 합친 것이다(답변 지시문이 `references/…` 를 읽으라고 하므로 같은 폴더에
    있어야 한다). 답변 지시문은 **그 모드가 실제로 쥔 도구**에 맞춰 고른다(`answer_skill_name`).
    """

    import dataclasses

    from . import skill_registry

    answer = skill_registry.load_skill(answer_skill_name())
    act = skill_registry.load_skill(ACT_SKILL_NAME)
    files = {k: v for k, v in answer.files.items() if k != "SKILL.md"}
    files.update(act.files)
    return dataclasses.replace(act, body=compose_act_body(answer.body, act.body), files=files)


def get_client() -> McpClient:
    global _client
    if _client is None:
        _client = McpClient(get_mcp_settings(ENV_PREFIX))
    return _client


def reset() -> None:
    """테스트용. 설정과 서버 탐색 결과를 버린다."""

    global _client, _server_tools
    _client = None
    _server_tools = None


def _dump(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def _call(tool: str, **arguments: Any) -> str:
    """MCP 도구 하나를 부르고 JSON 문자열로 돌려준다.

    연결 실패는 `{"error": ...}` 로 바꿔 준다. 도구가 예외를 던지면 LangChain 이 턴을
    끊어 버리고, 사용자는 "왜" 를 못 본다 — 에이전트가 읽고 사용자에게 옮길 수 있는 값이
    돼야 한다 (spec 012 US3).
    """

    try:
        return _dump(run_sync(get_client().call(tool, **arguments)))
    except McpUnavailable as exc:
        return json.dumps(
            {
                "error": f"온톨로지 {exc}",
                "hint": "ontology_mcp 서버(기본 8100)가 떠 있는지 확인하세요. "
                        "이 답변 경로는 MCP 를 경유합니다 (spec 012).",
            },
            ensure_ascii=False,
        )
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"error": f"{tool} 호출이 실패했습니다: {exc}"}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 도구. 이름은 MCP 서버의 도구 이름과 **같아야 한다** — SKILL.md 가 그 이름으로 쓰였다.
# ---------------------------------------------------------------------------

def ontology_graph_schema() -> str:
    """발행된 온톨로지 지도 — 어떤 클래스가 있고 어느 것이 데이터소스를 갖는지.

    **여기서 시작하세요.** 컬럼과 SQL 은 일부러 빠져 있다. 필요한 클래스 하나의 컬럼은
    그때 `ontology_get_datasource_schema` 로 받는다.

    MCP 에서 이것은 `graph://schema` 리소스다. 리소스를 읽지 못하는 에이전트를 위해 도구로
    감쌌을 뿐, 값은 그 리소스를 읽어서 온다.
    """

    try:
        return _dump(run_sync(get_client().read_resource(GRAPH_SCHEMA_URI)))
    except McpUnavailable as exc:
        return json.dumps(
            {"error": f"온톨로지 {exc}"}, ensure_ascii=False
        )
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"error": f"graph://schema 를 읽지 못했습니다: {exc}"},
                          ensure_ascii=False)


def ontology_list_schemas() -> str:
    """스키마 그룹 목록 — 그룹별 클래스와 엔티티 수."""

    return _call("ontology_list_schemas")


def ontology_get_schema(schema_name: str = "") -> str:
    """스키마 그룹 하나의 전체 정의, 또는 인자를 비우면 통합 스키마."""

    return _call("ontology_get_schema", schema_name=schema_name)


def ontology_list_entities(
    class_name: str = "",
    schema_name: str = "",
    criteria: str = "",
    semantic_query: str = "",
    limit: int = 0,
) -> str:
    """엔티티 노드 묶음을 가져온다. 선택자는 하나만 준다.

    `semantic_query` 는 의미 검색(문서 기반 질문의 진입점), `class_name`(+`criteria`,
    예: `name:foo`)은 클래스 안 조회, `schema_name` 은 그룹 전체다.
    """

    return _call(
        "ontology_list_entities",
        class_name=class_name,
        schema_name=schema_name,
        criteria=criteria,
        semantic_query=semantic_query,
        limit=limit,
    )


def ontology_resolve_entity(text: str, class_name: str = "", limit: int = 5) -> str:
    """사람이 부르는 이름을 실제 인스턴스와 캐노니컬 키로 바꾼다.

    질문이 대상을 이름으로 부르면(`고정밀 베어링 A형`, `낙동강 유역`) **여기서 시작한다.**
    그래프 탐색은 키 값에서 출발한다. ID 를 지어내지 않는 유일한 방법이다.
    """

    return _call("ontology_resolve_entity", text=text, class_name=class_name, limit=limit)


def ontology_graph_cypher(query: str, params: str = "{}") -> str:
    """읽기 전용 Cypher 로 온톨로지 그래프를 탐색한다.

    결과 노드에는 `_datasource_refs` 가 붙는다 — 그 클래스에서 갈 수 있는 가상 클래스와
    조인할 컬럼이다. 다음 단계의 손잡이가 그것이다.

    데이터 패브릭 카탈로그 라벨(DataSource·Schema·Table·Column)과 발행 레지스트리는
    조회할 수 없다.
    """

    return _call("ontology_graph_cypher", query=query, params=params)


def ontology_get_datasource_schema(class_name: str, schema_name: str = "") -> str:
    """**클래스 하나**의 데이터소스 스키마를, 필요해진 그 시점에 받는다.

    컬럼·키 컬럼·항상 걸리는 base 조건·제공 behavior 가 온다. 다른 클래스의 스키마는
    나오지 않고 SQL 템플릿은 서버 밖으로 나가지 않는다. SQL 을 쓰기 전에 부른다.
    """

    return _call("ontology_get_datasource_schema", class_name=class_name,
                 schema_name=schema_name)


def ontology_query_datasource_sql(sql: str, limit: int = 0) -> str:
    """집계·순위·그룹핑을 위한 읽기 전용 SELECT.

    `ontology_get_datasource_schema` 가 준 `column` 값으로 쓴다 — 온톨로지 속성명은 물리
    컬럼명이 아닌 경우가 많다. 발행된 클래스에 바인딩된 테이블만 참조할 수 있다.
    `LIMIT` 은 직접 쓰지 말고 `limit` 인자로 넘긴다. **집계는 DB 가 하게 한다.**
    """

    return _call("ontology_query_datasource_sql", sql=sql, limit=limit)


#: MCP 표면 전체. 순서는 SKILL.md 의 단계 순서를 따른다.
ALL_TOOLS = (
    ontology_graph_schema,
    ontology_list_schemas,
    ontology_get_schema,
    ontology_list_entities,
    ontology_resolve_entity,
    ontology_graph_cypher,
    ontology_get_datasource_schema,
    ontology_query_datasource_sql,
)

#: 서버에 같은 이름의 도구가 있는지 확인할 대상. `ontology_graph_schema` 는 리소스를 감싼
#: 로컬 래퍼이므로 목록 대조에서 제외한다 (spec 012 FR-003).
_LOCAL_WRAPPERS = ("ontology_graph_schema",)


def server_tool_names() -> list[str] | None:
    """서버가 실제로 등록한 도구 이름. 닿지 못하면 `None`.

    `MCP_ALLOW_DATASOURCE_EXPANSION` 이 도구 등록을 가르므로, 있다고 가정하고 부르면
    런타임에 unknown tool 로 실패한다. 물어보고 있는 것만 등록한다 (FR-002).
    """

    global _server_tools
    if _server_tools is not None:
        return list(_server_tools)
    try:
        names = run_sync(get_client().tool_names())
    except McpUnavailable:
        return None
    except Exception:  # noqa: BLE001
        return None
    _server_tools = list(names)
    return list(_server_tools)


def tools(include_datasource: bool = True) -> list:
    """답변 모드가 쥘 도구.

    서버에 닿으면 **서버가 등록한 것만** 남긴다. 닿지 못하면 전체를 돌려주고 호출 시점에
    연결 실패를 알린다 — 여기서 예외를 던지면 agent-bridge 마운트(앱 기동)가 함께 죽는다.
    """

    available = server_tool_names()
    selected = []
    for tool in ALL_TOOLS:
        name = tool.__name__
        if name in EXCLUDED_TOOL_NAMES:
            continue
        if not include_datasource and name in DATASOURCE_TOOL_NAMES:
            continue
        if available is not None and name not in _LOCAL_WRAPPERS and name not in available:
            continue
        selected.append(tool)
    return selected
