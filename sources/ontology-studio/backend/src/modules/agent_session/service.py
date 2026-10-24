"""Agent lifecycle and SSE streaming service."""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import Any, Literal

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, ToolMessage

from ..files.service import ensure_workspace_dirs, list_output_filenames
from ..ontology.tools import (
    action_create,
    action_delete,
    action_dry_run,
    action_list,
    schema_publish,
    system_list,
    system_operations,
    system_query,
    batch_ingest,
    behavior_create,
    behavior_delete,
    behavior_invoke,
    behavior_list,
    class_bind_datasource,
    class_binding_get,
    class_unbind_datasource,
    datasource_describe,
    datasource_list,
    datasource_query_preview,
    datasource_sql_query,
    datasource_view_create,
    datasource_view_drop,
    entity_create,
    entity_fetch,
    entity_search,
    graph_stats,
    neo4j_cypher,
    neo4j_cypher_readonly,
    relationship_create,
    schema_create_class,
    schema_create_relationship_type,
    schema_get,
    schema_group_create,
    schema_group_list,
    schema_ontology_generate,
    vector_search,
)
from ..ontology.tools import (
    build_strategy_recommend,
    causal_discover,
    reverse_bind_apply,
    reverse_bind_preview,
)
from ...shared.logging import SmartLogger, log_agent_event
from ...shared.kernel.model_profiles import (
    resolve_model_profile,
    should_use_openai_responses_api,
)
from ...shared.kernel.mcp_client import unwrap_tool_text
from ...shared.kernel.settings import get_session_db_path, get_settings
from ...shared.sandbox import get_sandbox_backend
from . import skill_registry as _skill_registry
from . import skill_sync
from .sandbox_tools import (
    ensure_sandbox_ready,
    execute,
    sandbox_ls,
    sandbox_read,
    sandbox_write,
)
from .session_store import (
    delete_session_messages as _db_delete_messages,
    ensure_session as _db_ensure_session,
    init_db as _db_init,
    load_build_context as _db_load_build_context,
    save_build_context as _db_save_build_context,
    touch_session as _db_touch_session,
)

# "answer_nods" = answer mode with datasource tools withheld (MCP default).
# "brief_draft" = 브리프 초안 전용. 소스만 들여다보고 의도·골든 퀘스천을 제안하는
#   한 턴짜리 읽기 전용 모드다. 별도 모드인 이유는 스킬이 모드에 묶여 있기 때문이다 —
#   build 모드에 얹으면 "지금은 구축 말고 초안을 내라" 는 **지시문을 파이썬에서 조립**해야
#   하고, 그것이 constitution 이 금지하는 바로 그것이다.
from ..board import tools as _board_tools
from ..quality.tools import extract_triples, quality_checkup, quality_report, table_ingest
from . import mcp_answer_tools as _mcp_answer_tools
from .mcp_answer_tools import answer_skill_name, answer_via_mcp  # noqa: F401 - 재수출
# "act" = 액션 모드 (spec 014). 답변 모드의 읽기 도구 + kinetic-action MCP 도구. 답변 모드는
#   그대로 읽기 전용으로 남는다 — 쓰기(외부 시스템 호출)가 필요한 대화는 이 모드로만 한다.
from ..kinetic import mcp_tools as _kinetic_tools

AgentMode = Literal["build", "answer", "answer_nods", "brief_draft", "dashboard", "act"]

_agents: dict[AgentMode, object] = {}
_sessions: dict[str, list] = {}

# --- SqliteSaver checkpointer (LangGraph native) ---
_DB_PATH = get_session_db_path()

def _get_checkpointer():
    """Return a shared SqliteSaver checkpointer backed by SQLite."""
    import sqlite3
    from langgraph.checkpoint.sqlite import SqliteSaver

    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(_DB_PATH), check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    return SqliteSaver(conn)

# --- History management constants ---
# Rough chars-to-tokens ratio for Korean text (conservative)
_CHARS_PER_TOKEN = 2.5
_MAX_HISTORY_TOKENS = 12000  # leave headroom for system prompt + new response
_TOOL_RESULT_TRUNCATE_CHARS = 2000  # max chars kept per tool result in history
_TOOL_RESULT_SUMMARY_SUFFIX = "\n... [결과가 잘렸습니다. 필요시 다시 조회하세요.]"

def load_skill(name: str) -> str:
    """The instructions for a mode, as a system prompt.

    Both agent backends resolve skills through `skill_registry` and nowhere
    else, so a change to `skills/<name>/SKILL.md` reaches both. The reference
    material the body points at stays on disk and is read on demand — see
    `skill_sync.sync_to_sandbox`.
    """

    return _skill_registry.load_skill(name).body


ONTOLOGY_BUILD_SYSTEM_PROMPT = load_skill("ontology-build")
DASHBOARD_EDIT_SYSTEM_PROMPT = load_skill("dashboard-edit")

_SENTINEL = object()
_NEO4J_TOOL_NAMES = {
    "schema_create_class",
    "schema_create_relationship_type",
    "schema_group_create",
    "entity_create",
    "entity_search",
    "relationship_create",
    "neo4j_cypher",
}

_BUILD_MODE_TOOLS = [
    neo4j_cypher,
    schema_create_class,
    schema_create_relationship_type,
    schema_get,
    schema_group_create,
    schema_group_list,
    entity_create,
    entity_search,
    relationship_create,
    batch_ingest,
    graph_stats,
    execute,
    sandbox_ls,
    sandbox_read,
    sandbox_write,
    # Data source tools. Build mode is where the physical layer is resolved:
    # explore the sources, settle any join, freeze it as a MindsDB view, then
    # bind the class to that view. Doing it here is what lets the answer side
    # query the ontology alone.
    datasource_list,
    datasource_describe,
    datasource_query_preview,
    datasource_view_create,
    datasource_view_drop,
    class_bind_datasource,
    class_unbind_datasource,
    class_binding_get,
    schema_ontology_generate,
    # Strategy selection and the two non-catalog strategies. `causal_apply` is
    # deliberately absent: promoting a statistical hypothesis to a relationship
    # is a human judgement, and withholding the tool enforces that structurally
    # rather than by prompt instruction.
    build_strategy_recommend,
    reverse_bind_preview,
    reverse_bind_apply,
    causal_discover,
    behavior_create,
    behavior_delete,
    behavior_list,
    behavior_invoke,
    # 키네틱 액션 정의 (spec 014). 정의만 한다 — 실행 도구는 act 모드에, 승인은 어디에도 없다.
    action_create,
    action_list,
    action_delete,
    # 골든 커맨드 (spec 014): 등록 시스템의 API 를 **읽어** 액션(다단계·보상)을 만들고,
    # 발행 뒤 dry-run plan 으로 검증한다. 실행(execute)·승인·레지스트리 쓰기는 없다.
    system_list,
    system_operations,
    # 등록 시스템의 조회(GET) API 로 인스턴스를 적재한다 (계약 §9.2). 읽기 전용.
    system_query,
    schema_publish,
    action_dry_run,
    entity_fetch,
    # 추출은 후보를 만들 뿐이고 결과는 신뢰도 게이트를 지난다(spec 013). 검수 결정과 DLQ
    # 재처리 도구는 일부러 없다 — 사람의 판단이다.
    extract_triples,
    table_ingest,
    quality_checkup,
    quality_report,
]

# 브리프 초안 모드의 도구. **읽기 전용이고, 답변 모드보다도 좁다.**
#
# `datasource_sql_query` 를 빼는 이유: 초안을 만드는 데 필요한 것은 소스의 *구조*이지
# 실데이터의 답이 아니다. 임의 SQL 을 쥐여 주면 에이전트는 초안을 내기 전에 질문에
# 답해 보려 하고, 그것은 이 턴이 하려는 일이 아니다.
# `vector_search` 를 빼는 이유: 아직 그래프에 아무것도 없는 시점이 정상이다.
_BRIEF_DRAFT_TOOLS = [
    datasource_list,
    datasource_describe,
    schema_get,
    graph_stats,
    sandbox_ls,
    sandbox_read,
]

_ANSWER_MODE_TOOLS = [
    schema_get,
    entity_search,
    neo4j_cypher_readonly,
    graph_stats,
    vector_search,
    sandbox_read,
    behavior_list,
    behavior_invoke,
    entity_fetch,
    datasource_sql_query,
]

# Tools that reach live data sources. Kept separate from _NEO4J_TOOL_NAMES:
# virtual classes create no nodes, so firing a graph refresh would be noise.
_DATASOURCE_TOOL_NAMES = {
    "class_bind_datasource",
    "class_unbind_datasource",
    "behavior_create",
    "behavior_delete",
    "behavior_invoke",
    "entity_fetch",
    "datasource_sql_query",
    "datasource_view_create",
    "datasource_view_drop",
}

#: 데이터소스 진행 칩(`datasource_update`)을 내는 도구.
#:
#: 위 `_DATASOURCE_TOOL_NAMES` 와 **일부러 분리한다.** 그쪽은 `answer_nods` 모드에서 로컬
#: 도구를 걸러내는 데 쓰이므로 내장 도구 이름만 담아야 하고, 이쪽은 화면 효과의 대상이라
#: MCP 경유 이름까지 담아야 한다. 한 집합에 두 뜻을 담으면 한쪽을 고칠 때 다른 쪽이 조용히
#: 바뀐다 (spec 012 FR-010 과 같은 계열의 회귀다).
_DATASOURCE_CHIP_TOOLS = _DATASOURCE_TOOL_NAMES | {
    "ontology_get_datasource_schema",
    "ontology_query_datasource_sql",
}

#: 궤적(그래프 하이라이트)을 만드는 조회 도구.
#:
#: **도구 이름에 붙어 있다.** 답변 경로를 표준 MCP 로 옮기면서 이름이 통째로 바뀌었고
#: (`neo4j_cypher_readonly` → `ontology_graph_cypher`), 이 집합을 함께 고치지 않으면
#: 화면은 정상으로 보이면서 하이라이트만 조용히 사라진다 (spec 012 FR-010).
_QA_NODE_TOOLS = {
    # 내장 도구 경로
    "entity_search",
    "neo4j_cypher_readonly",
    "vector_search",
    # 표준 MCP 경유 (spec 012)
    "ontology_graph_cypher",
    "ontology_list_entities",
    "ontology_resolve_entity",
}

_BUILD_REPORT_PATTERN = re.compile(
    r"```ontology_build_report\s*(\{.*?\})\s*```",
    re.DOTALL,
)
_TEXT_CONTENT_BLOCK_TYPES = {"text", "output_text"}


def _parse_json_if_possible(value: str) -> Any | None:
    """Best-effort JSON parsing for tool outputs."""

    normalized = value.strip()
    if not normalized or normalized[0] not in "{[":
        return None
    try:
        return json.loads(normalized)
    except json.JSONDecodeError:
        return None


def _detect_tool_failure(content: str) -> str | None:
    """Infer likely tool failures from raw tool output."""

    parsed = _parse_json_if_possible(content)
    if isinstance(parsed, dict):
        error_value = parsed.get("error")
        if error_value:
            return _clean_text(error_value)
        exit_code = parsed.get("exit_code")
        if isinstance(exit_code, int) and exit_code != 0:
            return f"exit_code={exit_code}"
        status_value = _clean_text(parsed.get("status")).lower()
        if status_value in {"error", "failed", "failure", "timeout"}:
            return _clean_text(parsed.get("message")) or status_value

    exit_code_match = re.search(r"\bexit[_ ]code\b[^0-9-]*(-?\d+)", content, re.IGNORECASE)
    if exit_code_match:
        exit_code = int(exit_code_match.group(1))
        if exit_code != 0:
            return f"exit_code={exit_code}"

    lowered = content.lower()
    if "traceback" in lowered:
        return "traceback_detected"
    if "timed out" in lowered:
        return "timeout_detected"
    return None


def _summarize_tool_runs(tool_runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate tool calls by tool name for end-of-run summaries."""

    aggregated: dict[str, dict[str, Any]] = {}
    for tool_run in tool_runs:
        tool_name = _clean_text(tool_run.get("name")) or "unknown"
        current = aggregated.setdefault(
            tool_name,
            {
                "name": tool_name,
                "count": 0,
                "failure_count": 0,
                "total_duration_ms": 0,
                "max_duration_ms": 0,
            },
        )
        current["count"] += 1
        if tool_run.get("failed"):
            current["failure_count"] += 1
        duration_ms = tool_run.get("duration_ms")
        if isinstance(duration_ms, int):
            current["total_duration_ms"] += duration_ms
            current["max_duration_ms"] = max(current["max_duration_ms"], duration_ms)

    summaries = []
    for item in aggregated.values():
        count = item["count"] or 1
        item["avg_duration_ms"] = int(item["total_duration_ms"] / count)
        summaries.append(item)
    summaries.sort(key=lambda item: item["name"])
    return summaries


def _clean_text(value: Any) -> str:
    """Normalize arbitrary values into stripped strings."""

    if value is None:
        return ""
    return str(value).strip()


def _parse_build_context(raw_context: str | None) -> dict[str, Any]:
    """Parse optional build context provided by the frontend."""

    default_context = {
        "intent": "",
        "golden_questions": [],
        "review_feedback": [],
        "datasources": [],
        "target_schema": "",
        "new_schema_name": "",
        "documents": [],
        "golden_commands": [],
        "systems": [],
    }
    if not raw_context:
        return default_context

    try:
        payload = json.loads(raw_context)
    except json.JSONDecodeError:
        return default_context

    golden_questions = [
        _clean_text(item)
        for item in payload.get("golden_questions", [])
        if _clean_text(item)
    ]
    review_feedback = []
    for item in payload.get("review_feedback", []):
        if not isinstance(item, dict):
            continue
        question = _clean_text(item.get("question"))
        if not question:
            continue
        review_feedback.append(
            {
                "question": question,
                "answer": _clean_text(item.get("answer")),
                "status": _clean_text(item.get("status")) or "answerable",
                "verdict": _clean_text(item.get("verdict")),
                "feedback": _clean_text(item.get("feedback")),
            }
        )

    datasources = []
    for item in payload.get("datasources", []):
        if not isinstance(item, dict):
            continue
        name = _clean_text(item.get("name"))
        if not name:
            continue
        datasources.append({
            "name": name,
            "schemas": [_clean_text(s) for s in item.get("schemas", []) if _clean_text(s)],
        })

    return {
        "intent": _clean_text(payload.get("intent")),
        "golden_questions": golden_questions,
        "review_feedback": review_feedback,
        "datasources": datasources,
        # 브리프의 '대상 스키마'. 프론트는 보내 왔는데 여기서 버려져 에이전트가 받지 못했다 —
        # 스킬 입력표의 `[대상 스키마]` 가 한 번도 채워지지 않았던 원인.
        "target_schema": _clean_text(payload.get("target_schema")),
        # 새로 만들 스키마의 이름 — 대상 스키마(기존 것에 추가)와 뜻이 정반대라 키를 나눈다.
        "new_schema_name": _clean_text(payload.get("new_schema_name")),
        # 업로드 문서 이름 — 경로는 샌드박스 기준 `/workspace/uploads/<이름>`.
        "documents": [
            _clean_text(name).replace("/", "")
            for name in (payload.get("documents") or [])
            if isinstance(name, str) and _clean_text(name)
        ],
        # 골든 커맨드 (spec 014) — 이 온톨로지가 **실행할 수 있어야 하는** 지시문. 골든 퀘스천과
        # 같은 규칙으로 정리한다(원문 유지, 빈 줄 제거).
        "golden_commands": [
            _clean_text(item)
            for item in payload.get("golden_commands", []) or []
            if _clean_text(item)
        ],
        # 소스로 고른 등록 시스템(서비스 레지스트리 이름). 문자열이든 {name} 이든 받는다.
        "systems": [
            name
            for name in (
                _clean_text(item.get("name") if isinstance(item, dict) else item)
                for item in payload.get("systems", []) or []
            )
            if name
        ],
    }


def _compose_build_prompt(prompt: str, build_context: dict[str, Any]) -> str:
    """Label the values the form collected. Nothing more.

    What to *do* with each label — how to treat a datasource, that golden
    questions define the schema, what counts as done, what to ask for when a
    label is missing — lives in `skills/ontology-build/SKILL.md`. Assembling
    instructions here too would put half the prompt somewhere a standalone user
    never sees, which is how this function drifted from the skill file before.

    Only labels with values are emitted; their absence is what triggers the
    skill's interview.
    """

    sections = [f"[사용자 작업 요청]\n{prompt.strip()}"]

    if build_context["intent"]:
        sections.append(f"[구축 의도]\n{build_context['intent']}")

    datasources = build_context.get("datasources") or []
    if datasources:
        datasource_lines = "\n".join(
            f"{index}. {item['name']}"
            + (f" (스키마: {', '.join(item['schemas'])})" if item.get("schemas") else "")
            for index, item in enumerate(datasources, start=1)
        )
        sections.append(f"[연결 데이터소스]\n{datasource_lines}")

    if build_context.get("documents"):
        sections.append(
            "[업로드 문서]\n"
            + "\n".join(f"- /workspace/uploads/{name}" for name in build_context["documents"])
        )

    if build_context.get("target_schema"):
        sections.append(f"[대상 스키마]\n{build_context['target_schema']}")
    elif build_context.get("new_schema_name"):
        sections.append(f"[새 스키마 이름]\n{build_context['new_schema_name']}")

    if build_context["golden_questions"]:
        golden_question_lines = "\n".join(
            f"{index}. {question}"
            for index, question in enumerate(build_context["golden_questions"], start=1)
        )
        sections.append(f"[골든 퀘스천]\n{golden_question_lines}")

    systems = build_context.get("systems") or []
    if systems:
        sections.append(
            "[연결 시스템]\n"
            + "\n".join(f"{index}. {name}" for index, name in enumerate(systems, start=1))
        )
        # 문서·데이터소스가 없으면 인스턴스의 원천은 시스템이다. 방법은 SKILL 참조 문서에 있다.
        if not datasources and not build_context.get("documents"):
            sections.append("[인스턴스 원천]\n등록 시스템의 조회 API (system_query)")

    if build_context.get("golden_commands"):
        from ..kinetic.client import role_catalog

        roles = role_catalog()
        if roles:
            sections.append(
                "[실행 역할] — 액션 정책 roles 에는 이 이름만 쓴다\n"
                + "\n".join(
                    f"- {r['role']}: {r.get('description', '')}"
                    + (f" (클레임: {', '.join(r['claims'])})" if r.get("claims") else "")
                    for r in roles
                )
            )
        sections.append(
            "[골든 커맨드]\n"
            + "\n".join(
                f"{index}. {command}"
                for index, command in enumerate(build_context["golden_commands"], start=1)
            )
        )

    if build_context["review_feedback"]:
        feedback_lines = []
        for index, item in enumerate(build_context["review_feedback"], start=1):
            feedback_lines.append(
                "\n".join(
                    [
                        f"{index}. 질문: {item['question']}",
                        f"   이전 판정: {item['verdict'] or '미지정'}",
                        f"   이전 상태: {item['status']}",
                        f"   기존 답변: {item['answer'] or '없음'}",
                        f"   사용자 피드백: {item['feedback'] or '없음'}",
                    ]
                )
            )
        sections.append("[검토 피드백]\n" + "\n".join(feedback_lines))

    return "\n\n".join(section for section in sections if section.strip())


def _summarize_previous_session(session_id: str, mode: AgentMode) -> str:
    """Build a compact summary of what the previous agent session accomplished."""

    cp = _get_shared_checkpointer()
    thread_id = _session_key(session_id, mode)
    try:
        checkpoint = cp.get({"configurable": {"thread_id": thread_id}})
    except Exception:
        return ""
    if not checkpoint:
        return ""

    msgs = checkpoint.get("channel_values", {}).get("messages", [])
    if not msgs:
        return ""

    # Collect tool calls made and their results (compact)
    schema_actions = []
    data_actions = []
    errors = []

    for msg in msgs:
        if isinstance(msg, AIMessage) and msg.tool_calls:
            for tc in msg.tool_calls:
                name = tc.get("name", "")
                if name.startswith("schema_create"):
                    args = tc.get("args", {})
                    schema_actions.append(f"{name}({args.get('name', '')})")
                elif name in ("execute", "batch_ingest"):
                    data_actions.append(name)
                elif name == "graph_stats":
                    data_actions.append("graph_stats")
        elif isinstance(msg, ToolMessage):
            content = msg.content if isinstance(msg.content, str) else str(msg.content)
            if '"error"' in content or "exit_code" in content:
                errors.append(f"{msg.name}: {content[:100]}")

    # Extract last AI text (final report/summary)
    last_ai_text = ""
    for msg in reversed(msgs):
        if isinstance(msg, AIMessage) and isinstance(msg.content, str) and len(msg.content) > 50:
            last_ai_text = msg.content[:500]
            break

    lines = []
    if schema_actions:
        lines.append(f"스키마 작업: {', '.join(schema_actions[:10])}")
    if data_actions:
        from collections import Counter
        counts = Counter(data_actions)
        lines.append(f"데이터 작업: {', '.join(f'{k}({v}회)' for k, v in counts.items())}")
    if errors:
        lines.append(f"에러 {len(errors)}건 (예: {errors[0][:80]})")
    lines.append(f"총 메시지 수: {len(msgs)}")
    if last_ai_text:
        lines.append(f"마지막 에이전트 응답 요약: {last_ai_text[:300]}")

    return "\n".join(lines)


def _list_sandbox_output_files() -> list[str]:
    """List files in /workspace/output/ on the active sandbox backend."""

    try:
        return list_output_filenames()
    except Exception:
        return []


def _compose_continuation_prompt(
    prompt: str,
    build_context: dict[str, Any],
    session_id: str,
    mode: AgentMode,
) -> str:
    """Compose a follow-up prompt with mission context, previous session summary, and existing artifacts."""

    sections = [f"[사용자 후속 요청]\n{prompt.strip()}"]

    # 1. Original mission (intent + golden questions)
    if build_context.get("intent"):
        sections.append(f"[최초 구축 의도]\n{build_context['intent']}")
    if build_context.get("golden_questions"):
        gq_lines = "\n".join(
            f"{i}. {q}" for i, q in enumerate(build_context["golden_questions"], 1)
        )
        sections.append(f"[골든 퀘스천]\n{gq_lines}")
    if build_context.get("systems"):
        sections.append("[연결 시스템]\n" + "\n".join(
            f"{i}. {name}" for i, name in enumerate(build_context["systems"], 1)
        ))
    if build_context.get("golden_commands"):
        sections.append("[골든 커맨드]\n" + "\n".join(
            f"{i}. {c}" for i, c in enumerate(build_context["golden_commands"], 1)
        ))

    # 2. Review feedback if any
    if build_context.get("review_feedback"):
        feedback_lines = []
        for i, item in enumerate(build_context["review_feedback"], 1):
            feedback_lines.append(
                f"{i}. {item['question']} → 판정: {item.get('verdict', '미지정')}, "
                f"피드백: {item.get('feedback', '없음')}"
            )
        sections.append("[검토 피드백]\n" + "\n".join(feedback_lines))

    # 3. Previous session summary
    summary = _summarize_previous_session(session_id, mode)
    if summary:
        sections.append(f"[이전 에이전트 세션 요약]\n{summary}")

    # 4. Existing artifacts in sandbox
    output_files = _list_sandbox_output_files()
    if output_files:
        sections.append(
            "[기존 산출물 파일]\n" + "\n".join(f"- {f}" for f in output_files)
        )

    # 5. Current graph stats (compact)
    try:
        from ..ontology.tools import graph_stats as _graph_stats_fn
        stats = _graph_stats_fn()
        sections.append(f"[현재 그래프 상태]\n{stats}")
    except Exception:
        pass

    # 6. Search hints (if generated by previous build)
    if "_search_hints.json" in output_files:
        try:
            from .sandbox_tools import sandbox_read
            hints = sandbox_read("/workspace/output/_search_hints.json", limit=500)
            if hints and not hints.startswith("{\"error"):
                sections.append(f"[검색 힌트]\n{hints[:1000]}")
        except Exception:
            pass

    # No completion criteria here: the skill body carries them, so a follow-up
    # turn and a standalone run are held to the same standard.
    return "\n\n".join(s for s in sections if s.strip())


def _normalize_build_report_question(
    item: dict[str, Any],
    fallback_question: str,
) -> dict[str, str]:
    """Normalize a single build report question entry."""

    return {
        "question": _clean_text(item.get("question")) or fallback_question,
        "answer": _clean_text(item.get("answer")),
        "status": _clean_text(item.get("status")) or "answerable",
        "confidence": _clean_text(item.get("confidence")) or "medium",
    }


def _quality_status_for(session_id: str, tool_runs: list[dict] | None = None) -> dict[str, Any] | None:
    """빌드 보고서에 붙이는 검수 현황. 에이전트가 적은 숫자가 아니라 저장소의 실제 숫자다.

    어느 온톨로지인가: 세션에 기록된 스키마 → 이번 턴 도구 호출의 `schema_name` 인자(마지막 것).
    외부 CLI 백엔드는 schema_created 이벤트를 내지 않아 세션에 이름이 안 남는다(실측).
    """

    try:
        from ..quality import checkup

        from . import session_store as _ss

        session = _ss.get_session(session_id) or {}
        name = session.get("schema_name") or ""
        if not name:
            for run in reversed(tool_runs or []):
                if run.get("schema_name"):
                    name = str(run["schema_name"])
                    _ss.update_session_schema_name(session_id, name)
                    break
        schema = _ss.get_schema_by_name(name) if name else None
        if not schema:
            return None
        return {**checkup.review_status(schema["id"]), "schema_name": schema["name"]}
    except Exception:  # noqa: BLE001 — 검수 현황이 없어도 보고서는 나간다
        return None


_JSON_BLOCK_PATTERN = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def _loose_build_report(text: str) -> tuple[dict | None, str]:
    """표식 없는 ```json 블록 가운데 마지막 「보고서처럼 생긴」 것 — (payload, 원문 블록)."""

    found: tuple[dict | None, str] = (None, "")
    for m in _JSON_BLOCK_PATTERN.finditer(text):
        try:
            obj = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and len(obj) == 1 and isinstance(next(iter(obj.values())), dict):
            inner = next(iter(obj.values()))
            if "golden_questions" in inner or "golden_commands" in inner:
                obj = inner
        if isinstance(obj, dict) and ("golden_questions" in obj or "golden_commands" in obj):
            found = (obj, m.group(0))
    return found


def _extract_build_report(
    text: str,
    build_context: dict[str, Any],
) -> tuple[str, dict[str, Any] | None]:
    """Split the visible assistant text from the structured build report."""

    if not text:
        return "", None

    match = _BUILD_REPORT_PATTERN.search(text)
    if not match:
        # 에이전트가 표식(```ontology_build_report) 대신 ```json 으로 내는 경우가 실측으로 있다.
        # 골든 퀘스천·커맨드를 담은 JSON 블록이면 보고서로 받는다 (한 겹 감싼 형태 포함).
        payload, block = _loose_build_report(text)
        if payload is None:
            return text.strip(), None
        text = text.replace(block, "```ontology_build_report\n{}\n```")
    else:
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError:
            cleaned_text = _BUILD_REPORT_PATTERN.sub("", text).strip()
            return cleaned_text, None

    raw_items = payload.get("golden_questions", [])
    normalized_items = []
    fallback_questions = build_context.get("golden_questions", [])
    if isinstance(raw_items, list):
        for index, raw_item in enumerate(raw_items):
            if not isinstance(raw_item, dict):
                continue
            fallback_question = (
                fallback_questions[index] if index < len(fallback_questions) else ""
            )
            normalized_items.append(
                _normalize_build_report_question(raw_item, fallback_question)
            )

    if not normalized_items and fallback_questions:
        normalized_items = [
            {
                "question": question,
                "answer": "",
                "status": "not_yet_answerable",
                "confidence": "low",
            }
            for question in fallback_questions
        ]

    cleaned_text = _BUILD_REPORT_PATTERN.sub("", text).strip()
    report = {
        "intent": _clean_text(payload.get("intent")) or build_context.get("intent", ""),
        "summary": _clean_text(payload.get("summary")),
        "next_action": _clean_text(payload.get("next_action")),
        "golden_questions": normalized_items,
    }
    commands = _normalize_build_report_commands(
        payload.get("golden_commands"), build_context.get("golden_commands") or []
    )
    if commands:
        report["golden_commands"] = commands
    _persist_golden_commands(build_context)
    return cleaned_text, report


def _persist_golden_commands(build_context: dict) -> None:
    """브리프의 골든 커맨드를 구축된 스키마에 남긴다 (골든 퀘스천처럼 스키마의 일부).

    스키마 그룹은 에이전트가 구축 중에 만들므로 구축이 시작될 때는 아직 없다 — 끝난 뒤에 붙인다.
    이미 값이 있으면 건드리지 않는다 (사람이 고친 것을 덮지 않게).
    """
    commands = build_context.get("golden_commands") or []
    name = build_context.get("new_schema_name") or build_context.get("target_schema")
    if not commands or not name:
        return
    try:
        from .session_store import get_schema_by_name, update_schema_brief

        schema = get_schema_by_name(name)
        if schema and not schema.get("golden_commands"):
            update_schema_brief(
                schema["id"], schema.get("intent") or build_context.get("intent", ""),
                json.dumps(schema.get("golden_questions") or [], ensure_ascii=False),
                json.dumps(commands, ensure_ascii=False),
            )
    except Exception:  # noqa: BLE001 - 보고서 생성은 저장 실패와 무관하게 나간다
        pass


#: 에이전트가 커맨드 앞에 붙이는 번호("1. ", "2) ") — 비교할 때 뗀다. 원문 비교만 하면 같은 커맨드가 두 줄이 된다.
_NUMBERING = re.compile(r"^\s*\d+\s*[.)]\s*")


def _strip_numbering(text: str) -> str:
    return _NUMBERING.sub("", text or "").strip()


#: 취소형 골든 커맨드 — 보상 흐름으로 충족된다.
_CANCEL_COMMAND = re.compile(r"취소|되돌|원복|원래대로|롤백|undo|cancel", re.I)


def _normalize_build_report_commands(raw_items: Any, fallback: list[str]) -> list[dict[str, Any]]:
    """골든 커맨드 → 액션 → 단계 → 검증. 에이전트가 빠뜨린 커맨드는 '미구현' 으로 채운다.

    `verified` 는 에이전트의 말이 아니라 **저장소의 검증 기록**(action_dry_run 이 남긴
    verified_at)으로 덮어쓴다 — 골든 퀘스천 검수 현황을 저장소 숫자로 보이는 것과 같은 이유.
    """

    items: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_items if isinstance(raw_items, list) else []):
        if not isinstance(raw, dict):
            continue
        command = _strip_numbering(_clean_text(raw.get("command"))) or (fallback[index] if index < len(fallback) else "")
        if not command:
            continue
        steps = raw.get("steps") if isinstance(raw.get("steps"), list) else []
        items.append({
            "command": command,
            "class": _clean_text(raw.get("class")),
            "action": _clean_text(raw.get("action")),
            "steps": [
                _clean_text(step.get("name") if isinstance(step, dict) else step)
                for step in steps
                if _clean_text(step.get("name") if isinstance(step, dict) else step)
            ],
            "verified": bool(raw.get("verified")),
            "note": _clean_text(raw.get("note")),
        })
    try:
        from .session_store import list_all_actions

        stored = {(a["class_name"], a["action_name"]): a for a in list_all_actions()}
    except Exception:  # noqa: BLE001 - 보고서는 저장소 없이도 나간다
        stored = {}
    def _resolve(command: str) -> dict | None:
        """커맨드 문장 → 저장된 액션. 문장 매칭, 아니면 취소형은 보상 흐름으로."""
        found = next((a for a in stored.values()
                      if _strip_numbering(_clean_text(a.get("golden_command"))) == _strip_numbering(command)), None)
        if found is not None:
            return {"class": found["class_name"], "action": found["action_name"], "steps": [], "note": ""}
        # 「취소·되돌려」 커맨드는 별도 액션이 아니라 앞 커맨드 액션의 보상(compensate_run)으로 실행된다.
        if _CANCEL_COMMAND.search(command):
            undoable = next((a for a in stored.values() if a.get("steps") and all(
                (st or {}).get("compensation") for st in a["steps"])), None)
            if undoable is not None:
                return {"class": undoable["class_name"], "action": undoable["action_name"],
                        "steps": ["보상(역순)"], "note": "보상 흐름 — compensate_run"}
        return None

    # 에이전트가 보고했지만 액션을 비워 둔 항목 (예: 취소를 「보상으로 처리」라고만 적은 경우)
    for item in items:
        if not item["action"]:
            hit = _resolve(item["command"])
            if hit:
                item.update({k: v for k, v in hit.items() if v or k in ("class", "action")})
    seen = {item["command"] for item in items}
    for command in fallback:
        if _strip_numbering(command) in seen:
            continue
        # 에이전트가 리포트에 빠뜨려도 액션에는 그 커맨드 문장이 남아 있다 (action_create 의 golden_command).
        hit = _resolve(command)
        if hit:
            items.append({"command": command, "verified": False, **hit})
            continue
        items.append({"command": command, "class": "", "action": "", "steps": [],
                      "verified": False, "note": "액션이 만들어지지 않았습니다."})
    for item in items:
        action = stored.get((item["class"], item["action"]))
        if action is None and item["action"]:
            action = next((a for (c, n), a in stored.items() if n == item["action"]), None)
        if action is not None:
            item["verified"] = bool(action.get("verified_at"))
            if not item["steps"]:  # 취소형은 위에서 「보상(역순)」 으로 채웠다
                item["steps"] = [s.get("name") for s in action.get("steps") or []] or ["main"]
        elif item["action"]:
            item["verified"] = False
    return items


def _extract_text_from_content(content: Any) -> str:
    """Extract assistant-visible text from LangChain/OpenAI content blocks."""

    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(_extract_text_from_content(item) for item in content)
    if isinstance(content, dict):
        block_type = _clean_text(content.get("type"))
        if block_type in _TEXT_CONTENT_BLOCK_TYPES:
            return _extract_text_from_content(content.get("text"))
        if "content" in content:
            nested = _extract_text_from_content(content.get("content"))
            if nested:
                return nested
        if "output" in content:
            nested = _extract_text_from_content(content.get("output"))
            if nested:
                return nested
        if isinstance(content.get("text"), str):
            return content["text"]
        if isinstance(content.get("text"), dict):
            return _extract_text_from_content(content["text"])
    return ""


def _merge_stream_text(current_text: str, incoming_text: str) -> tuple[str, str]:
    """Append only the new delta when updates repeat the full assistant text."""

    if not incoming_text:
        return current_text, ""
    if not current_text:
        return incoming_text, incoming_text
    if incoming_text == current_text or current_text.endswith(incoming_text):
        return current_text, ""
    if incoming_text.startswith(current_text):
        delta = incoming_text[len(current_text) :]
        return incoming_text, delta

    max_overlap = min(len(current_text), len(incoming_text))
    for overlap in range(max_overlap, 0, -1):
        if current_text.endswith(incoming_text[:overlap]):
            delta = incoming_text[overlap:]
            return current_text + delta, delta

    return current_text + incoming_text, incoming_text


def _resolve_agent_model_profile(mode: AgentMode):
    """Resolve the configured model profile for a given agent mode."""

    settings = get_settings()
    if mode == "build":
        return resolve_model_profile(
            purpose="major",
            model_name=settings.major_model,
            reasoning_effort=settings.major_model_reasoning_effort,
            openai_base_url=settings.openai_base_url,
            openai_api_key=settings.openai_api_key,
        )
    return resolve_model_profile(
        purpose="minor",
        model_name=settings.minor_model,
        reasoning_effort=settings.minor_model_reasoning_effort,
        openai_base_url=settings.openai_base_url,
        openai_api_key=settings.openai_api_key,
    )


def _init_model(mode: AgentMode):
    """Create the configured model instance or provider string."""

    profile = _resolve_agent_model_profile(mode)
    if profile.is_openai:
        from langchain_openai import ChatOpenAI

        kwargs = {
            "model": profile.model_name,
            "api_key": profile.api_key,
            "temperature": 0,
            "use_responses_api": should_use_openai_responses_api(profile),
            "streaming": False,
        }
        if profile.reasoning_effort and profile.reasoning_effort != "none":
            kwargs["reasoning_effort"] = profile.reasoning_effort
        if profile.base_url:
            kwargs["base_url"] = profile.base_url
        return ChatOpenAI(**kwargs)
    return profile.raw_name


_checkpointer = None

def _get_shared_checkpointer():
    """Return (and cache) the shared SqliteSaver instance."""
    global _checkpointer
    if _checkpointer is None:
        _checkpointer = _get_checkpointer()
    return _checkpointer


def _prepared_system_prompt(skill_name: str) -> str:
    """The skill body plus where this run's directories actually are.

    The body is written to be environment-agnostic so the same file works when
    a user copies it into their own agent; the binding block is the one place
    that says where things are here. Syncing the folder into the sandbox is what
    makes the body's `references/...` paths resolvable for the file tools.
    """

    # 질의·액션 통합 모드는 답변 지시문과 액션 지시문을 합친 패키지다 (`act_skill_package`).
    pkg = (
        _mcp_answer_tools.act_skill_package()
        if skill_name == _mcp_answer_tools.ACT_SKILL_NAME
        else _skill_registry.load_skill(skill_name)
    )
    settings = get_settings()
    workdir = settings.sandbox_workdir or "/workspace"
    skill_dir = f"{workdir.rstrip('/')}/{skill_sync.SKILLS_SUBDIR}/{pkg.name}"

    try:
        skill_dir = skill_sync.sync_to_sandbox(pkg, get_sandbox_backend(), workdir)
    except Exception as exc:  # sandbox may not be up yet during import-time use
        SmartLogger.log(
            "WARNING",
            "스킬 참조 자료를 샌드박스로 동기화하지 못했습니다",
            category="agent_backend",
            params={"skill": pkg.name, "error": str(exc)},
        )

    binding = _skill_registry.environment_binding_block(
        skill_dir=skill_dir,
        uploads=f"{workdir.rstrip('/')}/uploads",
        output=f"{workdir.rstrip('/')}/output",
    )
    return f"{pkg.body}\n\n{binding}"


def _create_build_agent():
    """Create the ontology construction agent with sandbox access."""

    from langchain.agents import create_agent
    from .tool_call_parser import ToolCallParserMiddleware
    from .history_compression import HistoryCompressionMiddleware

    return create_agent(
        model=_init_model("build"),
        tools=_BUILD_MODE_TOOLS,
        system_prompt=_prepared_system_prompt("ontology-build"),
        checkpointer=_get_shared_checkpointer(),
        middleware=[HistoryCompressionMiddleware(), ToolCallParserMiddleware()],
    )


#: 대시보드 편집 모드. **읽기는 MCP 표면이 하고 쓰기는 이 셋뿐이다.**
#: `execute` 를 올리지 않는다 — "바이브코딩"은 코드 실행이 아니라 검증된 스펙 패치다.
_DASHBOARD_MODE_TOOLS = list(_board_tools.DASHBOARD_MODE_TOOLS)


def dashboard_mode_tools() -> list:
    """`dashboard` 모드의 도구. 내장 경로와 agent-bridge 가 **같은 함수 객체**를 쓴다."""

    return list(_DASHBOARD_MODE_TOOLS)


def answer_mode_tools(include_datasource: bool = True) -> list:
    """Return the answer-mode tool list, optionally without datasource access.

    Datasource tools read live production data. The studio UI gets them; MCP
    clients only do when `MCP_ALLOW_DATASOURCE_EXPANSION` is explicitly on.

    기본 경로는 **표준 MCP 경유**다 (spec 012). `sandbox_read` 만 로컬로 남는다 — MCP
    표면에 대응물이 없고 그래프·데이터에 닿지 않는다 (FR-005).
    """

    if answer_via_mcp():
        return [sandbox_read, *_mcp_answer_tools.tools(include_datasource)]
    if include_datasource:
        return list(_ANSWER_MODE_TOOLS)
    return [
        tool for tool in _ANSWER_MODE_TOOLS
        if tool.__name__ not in _DATASOURCE_TOOL_NAMES
    ]


def act_mode_tools() -> list:
    """`act` 모드의 도구 = 답변 모드의 읽기 도구 + 키네틱 MCP 도구 (spec 014).

    대상 조건을 정하려면 먼저 그래프를 읽어야 하므로 읽기 도구를 그대로 쥔다. 쓰기는
    kinetic-action 을 경유하는 것뿐이고, **승인 도구는 없다** — 계약 §3, 사람이 화면에서 한다.
    내장 경로와 agent-bridge 가 이 함수 하나를 본다 (모드별 권한을 넓히지 않는다).
    """

    return [*answer_mode_tools(include_datasource=True), *_kinetic_tools.ALL_TOOLS]


def _create_act_agent():
    """키네틱 액션을 계획·실행하는 에이전트. 지시문은 `skills/ontology-act/SKILL.md`."""

    from langchain.agents import create_agent
    from .tool_call_parser import ToolCallParserMiddleware
    from .history_compression import HistoryCompressionMiddleware

    return create_agent(
        model=_init_model("act"),
        tools=act_mode_tools(),
        system_prompt=_prepared_system_prompt("ontology-act"),
        checkpointer=_get_shared_checkpointer(),
        middleware=[HistoryCompressionMiddleware(), ToolCallParserMiddleware()],
    )


def _create_answer_agent(include_datasource_tools: bool = True):
    """Create the question-answering agent with read-only ontology tools."""

    from langchain.agents import create_agent
    from .tool_call_parser import ToolCallParserMiddleware
    from .history_compression import HistoryCompressionMiddleware

    return create_agent(
        model=_init_model("answer"),
        tools=answer_mode_tools(include_datasource_tools),
        system_prompt=_prepared_system_prompt(answer_skill_name()),
        checkpointer=_get_shared_checkpointer(),
        middleware=[HistoryCompressionMiddleware(), ToolCallParserMiddleware()],
    )


def _create_brief_draft_agent():
    """소스를 훑어 브리프 초안을 내는 에이전트 (읽기 전용, 한 턴).

    checkpointer 를 달지 않는다. 이 모드는 대화가 아니라 **매번 새로 계산하는 한 번의
    호출**이고, 이력을 남기면 사용자가 소스를 바꿔 재생성했을 때 앞 소스의 초안이
    문맥으로 끌려 들어온다.
    """

    from langchain.agents import create_agent
    from .tool_call_parser import ToolCallParserMiddleware

    return create_agent(
        model=_init_model("brief_draft"),
        tools=list(_BRIEF_DRAFT_TOOLS),
        system_prompt=_prepared_system_prompt("ontology-brief-draft"),
        middleware=[ToolCallParserMiddleware()],
    )


def get_agent(mode: AgentMode = "build"):
    """Return the singleton agent instance for the requested mode.

    `settings.agent_backend` picks the strategy: the in-process LangChain graph
    ("deepagents", the default) or an external CLI coding agent driven over MCP
    ("cliagents"). Both satisfy the same `.stream()` / `.invoke()` /
    `.get_state()` surface, so callers never branch on the choice.

    `answer_nods` is the answer agent with datasource tools withheld — used by
    MCP clients when live-data expansion is not permitted.
    """

    if mode not in _agents:
        if get_settings().agent_backend == "cliagents":
            from .cliagents_backend import CliAgentAdapter

            _agents[mode] = CliAgentAdapter(mode)
        elif mode == "build":
            _agents[mode] = _create_build_agent()
        elif mode == "brief_draft":
            _agents[mode] = _create_brief_draft_agent()
        elif mode == "answer_nods":
            _agents[mode] = _create_answer_agent(include_datasource_tools=False)
        elif mode == "act":
            _agents[mode] = _create_act_agent()
        else:
            _agents[mode] = _create_answer_agent()
    return _agents[mode]


def steer_running_agent(session_id: str, mode: AgentMode, text: str) -> bool:
    """Deliver `text` into a turn that is already running, if one can take it.

    Only the external-CLI backend keeps a turn open to further input; the
    in-process graph runs a turn to completion. Returns whether it landed so
    the caller can fall back to a normal follow-up turn.
    """

    agent = _agents.get(mode)
    steer = getattr(agent, "steer", None)
    if steer is None:
        return False
    return bool(steer(session_id, mode, text))


def is_agent_running(session_id: str, mode: AgentMode) -> bool:
    """Whether a steerable turn is in flight on this session."""

    agent = _agents.get(mode)
    probe = getattr(agent, "is_running", None)
    return bool(probe(session_id, mode)) if probe is not None else False


def _has_existing_checkpoint(session_id: str, mode: AgentMode) -> bool:
    """Check if a previous checkpoint exists for this session+mode thread."""
    try:
        cp = _get_shared_checkpointer()
        thread_id = _session_key(session_id, mode)
        checkpoint = cp.get({"configurable": {"thread_id": thread_id}})
        if checkpoint and checkpoint.get("channel_values", {}).get("messages"):
            return len(checkpoint["channel_values"]["messages"]) > 0
        return False
    except Exception:
        return False


def _session_key(session_id: str, mode: AgentMode) -> str:
    """Return the in-memory session key for the mode-specific conversation."""

    return f"{session_id}:{mode}"


def warm_up_agent() -> None:
    """Initialize agent dependencies eagerly on app startup."""

    settings = get_settings()
    _db_init()
    _get_shared_checkpointer().setup()
    try:
        ensure_sandbox_ready()
    except Exception as exc:
        SmartLogger.log(
            "ERROR",
            "DeepAgent sandbox sanity check failed during backend startup",
            category="backend_status",
            params={
                "phase": "startup",
                "container_name": settings.container_name,
                "sandbox_workdir": settings.sandbox_workdir,
                "error": str(exc),
            },
        )
        raise

    SmartLogger.log(
        "INFO",
        "DeepAgent sandbox passed startup sanity check",
        category="backend_status",
        params={
            "phase": "startup",
            "container_name": settings.container_name,
            "sandbox_workdir": settings.sandbox_workdir,
        },
    )
    get_agent("build")
    get_agent("answer")
    ensure_workspace_dirs()


# --- 브리프 초안 (한 턴, 읽기 전용) -------------------------------------------

_BRIEF_DRAFT_PATTERN = re.compile(
    r"```ontology_brief_draft\s*(\{.*?\})\s*```",
    re.DOTALL,
)


def _compose_brief_draft_prompt(
    datasources: list[dict[str, Any]],
    documents: list[str],
    target_schema: str,
    existing_intent: str,
    existing_questions: list[str],
) -> str:
    """폼이 모은 **값**에 라벨만 붙인다. 그 이상은 하지 않는다.

    무엇을 보고 무엇을 낼지, 이미 채워진 칸을 어떻게 다룰지는 전부
    `skills/ontology-brief-draft/SKILL.md` 에 있다. 여기서 문장을 만들면 지시문 원천이
    둘이 되고, 스킬만 가져간 사용자는 절반만 갖게 된다 (constitution — "지시문과 값을
    섞지 않는다").

    값이 있는 라벨만 낸다. 라벨의 부재가 곧 스킬의 분기 조건이다.
    """

    sections: list[str] = []

    if datasources:
        lines = "\n".join(
            f"{index}. {item['name']}"
            + (f" (스키마: {', '.join(item['schemas'])})" if item.get("schemas") else "")
            for index, item in enumerate(datasources, start=1)
        )
        sections.append(f"[연결 데이터소스]\n{lines}")

    if documents:
        lines = "\n".join(f"{index}. {name}" for index, name in enumerate(documents, start=1))
        sections.append(f"[업로드 문서]\n{lines}")

    if target_schema:
        sections.append(f"[대상 스키마]\n{target_schema}")

    if existing_intent:
        sections.append(f"[기존 구축 의도]\n{existing_intent}")

    if existing_questions:
        lines = "\n".join(f"{index}. {q}" for index, q in enumerate(existing_questions, start=1))
        sections.append(f"[기존 골든 퀘스천]\n{lines}")

    return "\n\n".join(sections)


def _parse_brief_draft(text: str) -> dict[str, Any]:
    """응답에서 `ontology_brief_draft` 블록을 꺼낸다.

    블록이 없거나 깨졌으면 **빈 초안**을 돌려준다. 여기서 본문을 어떻게든 해석해 보려고
    하면(첫 문단을 의도로 삼는 등) 근거 없는 문장이 사용자 화면의 빈 칸에 그대로 들어간다.
    초안이 없는 것보다 나쁘다 — 사용자는 그것이 에이전트가 소스를 보고 쓴 것이라고 믿는다.
    """

    match = _BRIEF_DRAFT_PATTERN.search(text or "")
    if not match:
        return {"intent": "", "questions": [], "note": "", "parsed": False}

    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError:
        return {"intent": "", "questions": [], "note": "", "parsed": False}

    questions: list[dict[str, str]] = []
    for item in payload.get("questions", []):
        if isinstance(item, str):
            question, evidence = _clean_text(item), ""
        elif isinstance(item, dict):
            question = _clean_text(item.get("question"))
            evidence = _clean_text(item.get("evidence"))
        else:
            continue
        if question:
            questions.append({"question": question, "evidence": evidence})

    return {
        "intent": _clean_text(payload.get("intent")),
        "questions": questions,
        "note": _clean_text(payload.get("note")),
        "parsed": True,
    }


def draft_build_brief(
    *,
    datasources: list[dict[str, Any]] | None = None,
    documents: list[str] | None = None,
    target_schema: str = "",
    existing_intent: str = "",
    existing_questions: list[str] | None = None,
) -> dict[str, Any]:
    """소스를 훑어 구축 의도·골든 퀘스천 **초안**을 만든다.

    두 에이전트 백엔드 모두에서 같은 방식으로 돈다: `get_agent("brief_draft")` 가
    백엔드를 고르고, 둘 다 `.invoke()` 를 갖는다. 스킬에는 `skill_registry` 로만 닿으므로
    지시문 원천도 하나다.

    **실패는 예외가 아니라 값이다.** 이 초안은 사용자를 돕는 부가 기능이고, 실패했다고
    브리프 작성 자체를 막으면 안 된다. 그래서 모든 실패 경로가 `error` 를 담은 빈 초안을
    돌려준다.
    """

    datasources = datasources or []
    documents = documents or []
    existing_questions = [q for q in (existing_questions or []) if _clean_text(q)]

    if not datasources and not documents:
        return {
            "intent": "",
            "questions": [],
            "note": "데이터소스나 문서를 먼저 고르면 초안을 만들 수 있습니다.",
            "error": "",
        }

    prompt = _compose_brief_draft_prompt(
        datasources, documents, target_schema, existing_intent, existing_questions
    )
    session_id = f"brief-draft-{uuid.uuid4().hex[:12]}"
    thread_id = _session_key(session_id, "brief_draft")
    started = time.time()

    try:
        agent = get_agent("brief_draft")
        result = agent.invoke(
            {"messages": [HumanMessage(content=prompt)]},
            config={"configurable": {"thread_id": thread_id}},
        )
    except Exception as exc:  # noqa: BLE001 — 어떤 실패든 빈 초안으로 내려간다
        SmartLogger.log(
            "WARNING",
            "브리프 초안 생성 실패",
            category="brief_draft",
            params={"error": str(exc)},
        )
        return {"intent": "", "questions": [], "note": "", "error": str(exc)}
    finally:
        # 외부 CLI 백엔드는 thread 별 대화를 들고 있다. 일회용 세션을 남겨 두면
        # 재생성할 때마다 앞 초안이 문맥으로 끌려 들어온다.
        forget = getattr(_agents.get("brief_draft"), "forget_session", None)
        if forget is not None:
            try:
                forget(session_id)
            except Exception:  # noqa: BLE001
                pass

    messages = result.get("messages", []) if isinstance(result, dict) else []
    text = ""
    for message in reversed(messages):
        content = getattr(message, "content", None)
        if content is None and isinstance(message, dict):
            content = message.get("content")
        rendered = _extract_text_from_content(content) if content is not None else ""
        if rendered.strip():
            text = rendered
            break

    draft = _parse_brief_draft(text)
    SmartLogger.log(
        "INFO",
        "브리프 초안 생성",
        category="brief_draft",
        params={
            "parsed": draft["parsed"],
            "questions": len(draft["questions"]),
            "elapsed_sec": round(time.time() - started, 1),
        },
    )
    if not draft["parsed"]:
        return {
            "intent": "",
            "questions": [],
            "note": "",
            "error": "에이전트가 초안 형식(ontology_brief_draft)을 반환하지 않았습니다.",
        }
    return {
        "intent": draft["intent"],
        "questions": draft["questions"],
        "note": draft["note"],
        "error": "",
    }


def clear_session(session_id: str) -> None:
    """Drop checkpointed history and session metadata."""

    for mode in ("build", "answer"):
        _sessions.pop(_session_key(session_id, mode), None)
    # The external-CLI backend keeps its own conversation per thread; without
    # this a reset session would resume the old one and the agent would answer
    # as if the previous turn's work were still in play.
    for agent in _agents.values():
        forget = getattr(agent, "forget_session", None)
        if forget is not None:
            forget(session_id)
    # Delete session metadata from our sessions table
    _db_delete_messages(session_id)
    # Delete LangGraph checkpointer data for this session's threads
    try:
        cp = _get_shared_checkpointer()
        for m in ("build", "answer"):
            thread_id = _session_key(session_id, m)
            # SqliteSaver stores by thread_id; delete its checkpoints
            cp.conn.execute(
                "DELETE FROM checkpoints WHERE thread_id = ?", (thread_id,)
            )
            cp.conn.execute(
                "DELETE FROM writes WHERE thread_id = ?", (thread_id,)
            )
        cp.conn.commit()
    except Exception:
        pass  # best-effort cleanup


def _format_sse(event: str, data: dict) -> str:
    encoded = json.dumps(data, ensure_ascii=False)
    return f"event: {event}\ndata: {encoded}\n\n"


def _datasource_event(tool_name: str, content: str) -> dict:
    """Summarize a datasource tool result for the `datasource_update` event.

    Only scalars the UI needs — never rows, never SQL. The chat transcript
    already carries the tool result; this is just the progress chip.
    """

    payload: dict = {"tool": tool_name}
    parsed = _parse_json_if_possible(content or "")
    if not isinstance(parsed, dict):
        return payload
    for key in ("class", "behavior", "row_count", "elapsed_ms", "binding_kind"):
        if key in parsed:
            payload["class_name" if key == "class" else key] = parsed[key]
    source = parsed.get("source") or parsed.get("bound")
    if isinstance(source, dict):
        payload["datasource"] = source.get("datasource", "")
        payload["table"] = source.get("table", "")
    if "error" in parsed:
        payload["error"] = str(parsed["error"])[:300]
    return payload


def _build_preprocessing_todos(current_stage: str) -> list[dict[str, str]]:
    stages = [
        ("ocr", "문서 텍스트 추출"),
        ("embedding", "청크 임베딩 생성"),
        ("neo4j_upsert", "Neo4j 문서 그래프 업로드"),
        ("agent_build", "온톨로지 구축 에이전트 실행"),
    ]
    completed = True
    items = []
    for stage_id, label in stages:
        if stage_id == current_stage:
            items.append({"id": stage_id, "content": label, "status": "in_progress"})
            completed = False
            continue
        if completed:
            items.append({"id": stage_id, "content": label, "status": "completed"})
        else:
            items.append({"id": stage_id, "content": label, "status": "pending"})
    return items


def _resolve_preprocess_stage(detail: dict[str, Any] | None) -> str:
    if not detail:
        return "ocr"
    stage = _clean_text(detail.get("stage"))
    if stage in {"ocr", "embedding", "neo4j_upsert"}:
        return stage
    return "ocr"


def _describe_tool_call(tool_name: str, args: dict[str, Any] | None) -> str:
    """Generate a human-readable Korean description for a tool call."""

    args = args or {}
    if tool_name == "execute":
        cmd = args.get("command", "")
        if "pdfplumber" in cmd:
            return "PDF 문서를 파싱하여 텍스트를 추출합니다"
        if "openpyxl" in cmd:
            return "Excel 파일을 읽어 데이터를 추출합니다"
        if "json.dump" in cmd or "json.dumps" in cmd:
            return "파싱 결과를 JSON 파일로 저장합니다"
        if cmd.startswith("ls ") or cmd.startswith("find "):
            return "파일 시스템을 탐색합니다"
        if "cat " in cmd:
            return "파일 내용을 읽습니다"
        first_line = cmd.split("\n")[0][:60]
        return f"코드를 실행합니다: {first_line}"
    if tool_name == "sandbox_ls":
        return f"{args.get('path', '/workspace')} 디렉토리의 파일 목록을 조회합니다"
    if tool_name == "sandbox_read":
        path = args.get("file_path", "")
        return f"파일을 읽습니다: {Path(path).name}" if path else "파일을 읽습니다"
    if tool_name == "sandbox_write":
        path = args.get("file_path", "")
        return f"파일을 작성합니다: {Path(path).name}" if path else "파일을 작성합니다"
    if tool_name == "schema_get":
        return "현재 온톨로지 스키마를 조회합니다"
    if tool_name == "schema_create_class":
        return f"클래스 '{args.get('name', '')}' 를 생성합니다"
    if tool_name == "schema_create_relationship_type":
        return f"관계 유형 '{args.get('name', '')}' ({args.get('from_class', '')} → {args.get('to_class', '')})를 정의합니다"
    if tool_name == "entity_create":
        return f"'{args.get('class_name', '')}' 엔티티를 생성합니다"
    if tool_name == "entity_search":
        return f"'{args.get('class_name', '')}' 엔티티를 검색합니다"
    if tool_name == "relationship_create":
        return f"관계 '{args.get('relationship_type', '')}' 를 생성합니다"
    if tool_name == "batch_ingest":
        src = args.get("nodes_json", "")
        if src.startswith("/"):
            return f"파싱 결과를 Neo4j에 일괄 적재합니다: {Path(src).name}"
        return "파싱 결과를 Neo4j에 일괄 적재합니다"
    if tool_name == "graph_stats":
        return "그래프 전체 통계를 조회합니다 (노드 수, 관계 수)"
    if tool_name == "neo4j_cypher" or tool_name == "neo4j_cypher_readonly":
        query = args.get("query", "")[:60]
        return f"Cypher 쿼리를 실행합니다: {query}"
    return f"{tool_name} 도구를 실행합니다"


def _kinetic_event(tool_name: str, content: str) -> str | None:
    """plan·run 을 돌려준 도구 결과에서 **id 만** 뽑아 화면에 알린다 (spec 014).

    `tool_result` 는 3000자에서 잘리므로 큰 plan 은 JSON 으로 다시 읽을 수 없다. 화면은 이
    id 로 plan 을 REST 로 다시 받아 카드를 그린다 — 승인·실행 버튼도 그 카드에 있다.
    """

    parsed = _parse_json_if_possible(content)
    if not isinstance(parsed, dict) or parsed.get("error"):
        return None
    if tool_name in _kinetic_tools.PLAN_TOOL_NAMES and parsed.get("id") and "allowed" in parsed:
        return _format_sse(
            "kinetic_plan",
            {
                "plan_id": str(parsed["id"]),
                "status": parsed.get("status") or "",
                "requires_approval": bool(parsed.get("requires_approval")),
                "tool": tool_name,
            },
        )
    if tool_name in _kinetic_tools.RUN_TOOL_NAMES and parsed.get("id") and "targets" in parsed:
        return _format_sse(
            "kinetic_run",
            {
                "run_id": str(parsed["id"]),
                "plan_id": str(parsed.get("plan_id") or ""),
                "status": parsed.get("status") or "",
                "tool": tool_name,
            },
        )
    return None


def _emit_tool_side_effects(
    tool_name: str,
    content: str,
    generated_files: list[str],
    seen_refs: set[str],
) -> list[str]:
    events = []

    # 도구 결과가 FastMCP 봉투(`{"result": "<json>"}`)에 싸여 올 수 있다. 내장 에이전트는
    # MCP 클라이언트가 이미 벗겨서 주지만, **외부 CLI 에이전트는 응답 텍스트를 그대로
    # 중계**하므로 봉투가 남는다. 아래 파서들(궤적 추출·데이터소스 칩·스키마 생성 알림)은
    # 모두 알맹이를 보고 있으므로, 봉투를 여기서 한 번 벗겨 두 백엔드가 같은 값을 보게 한다.
    # 벗기지 않으면 답변은 그대로 나오고 화면 효과만 조용히 사라진다 (spec 012 FR-010·011).
    content = unwrap_tool_text(content)

    if tool_name == "write_todos":
        todos = []
        try:
            import ast

            bracket_start = content.find("[")
            if bracket_start >= 0:
                todos = ast.literal_eval(content[bracket_start:])
        except Exception:
            todos = []
        if todos:
            events.append(_format_sse("todos", {"items": todos}))

    if tool_name in ("ls", "read_file", "glob"):
        file_matches = re.findall(r"/workspace/uploads/[^'\"\]\n]+", content)
        for match in file_matches:
            cleaned = match.rstrip(" ,")
            filename = cleaned.split("/workspace/uploads/")[-1]
            if filename and filename not in seen_refs:
                seen_refs.add(filename)
                events.append(_format_sse("ref_file", {"name": filename, "path": cleaned}))

    if "/workspace/output/" in content:
        found = re.findall(r"/workspace/output/[\w\-\.]+", content)
        for file_path in found:
            filename = Path(file_path).name
            if filename not in generated_files:
                generated_files.append(filename)

    if tool_name in _NEO4J_TOOL_NAMES:
        events.append(_format_sse("neo4j_update", {"tool": tool_name}))


    if tool_name in _kinetic_tools.PLAN_TOOL_NAMES or tool_name in _kinetic_tools.RUN_TOOL_NAMES:
        event = _kinetic_event(tool_name, content)
        if event:
            events.append(event)

    if tool_name in _DATASOURCE_CHIP_TOOLS:
        events.append(_format_sse("datasource_update", _datasource_event(tool_name, content)))
        # A new binding changes the schema, so let the schema panel refresh too.
        if tool_name in ("class_bind_datasource", "class_unbind_datasource"):
            events.append(_format_sse("neo4j_update", {"tool": tool_name}))

    # When a schema group is created, notify frontend with the schema name
    if tool_name == "schema_group_create":
        try:
            data = json.loads(content)
            schema_name = data.get("name", "")
            if schema_name:
                events.append(_format_sse("schema_created", {"schema_name": schema_name}))
        except (json.JSONDecodeError, TypeError):
            pass

    # Extract traversed node IDs for graph visualization (QA tools)
    if tool_name in _QA_NODE_TOOLS:
        node_ids = _extract_node_ids(content, tool_name)
        if node_ids:
            events.append(_format_sse("traversed_nodes", {"tool": tool_name, "node_ids": node_ids}))

    return events


#: MCP 도구가 노드를 실어 보내는 키. 내장 도구는 최상위 리스트를 돌려주지만 MCP 응답은
#: 언제나 dict 로 감싸여 온다 — 이 목록 없이는 MCP 경유에서 항상 0건이 나온다 (FR-011).
_NODE_CONTAINER_KEYS = ("nodes", "entities", "results", "rows", "matches", "candidates",
                        "items", "records")


def _node_items(data) -> list:
    """결과에서 노드처럼 생긴 항목들을 꺼낸다. 감싼 한 겹을 벗긴다."""

    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        return []
    items: list = [data]
    for key in _NODE_CONTAINER_KEYS:
        value = data.get(key)
        if isinstance(value, list):
            items.extend(value)
    return items


def _extract_node_ids(content: str, _tool_name: str = "") -> list[str]:
    """Extract Neo4j node element IDs from tool result JSON."""
    try:
        data = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return []

    ids = []
    items = _node_items(data)
    for item in items:
        if not isinstance(item, dict):
            continue
        # vector_search: has node_id field
        if "node_id" in item:
            ids.append(item["node_id"])
        # _element_id injected by _run_readonly_query for cypher results
        elif "_element_id" in item and isinstance(item["_element_id"], str):
            ids.append(item["_element_id"])
        # entity_search / cypher: has id field (element_id format)
        elif "id" in item and isinstance(item["id"], str) and ":" in item["id"]:
            ids.append(item["id"])
        # cypher results may have nested node dicts (e.g. {"n": {"id": "..."}})
        for val in item.values():
            if isinstance(val, dict):
                if "id" in val and isinstance(val["id"], str) and ":" in val["id"]:
                    ids.append(val["id"])
                elif "_element_id" in val and isinstance(val["_element_id"], str):
                    ids.append(val["_element_id"])
    return list(dict.fromkeys(ids))  # dedupe preserving order


# Stable public seam for out-of-module consumers (e.g. ontology_mcp) that need to
# recover which Neo4j nodes an answer-mode tool result referenced.
def extract_node_ids(content: str, tool_name: str = "") -> list[str]:
    """Extract Neo4j node element IDs from an answer-tool result JSON string."""

    return _extract_node_ids(content, tool_name)


def _estimate_tokens(text: str) -> int:
    """Rough token estimate from character count."""
    return max(1, int(len(text) / _CHARS_PER_TOKEN))


def _truncate_tool_content(content: str, max_chars: int = _TOOL_RESULT_TRUNCATE_CHARS) -> str:
    """Truncate a tool result string to fit within budget."""
    if len(content) <= max_chars:
        return content
    return content[:max_chars] + _TOOL_RESULT_SUMMARY_SUFFIX


def _compress_history(messages: list, max_tokens: int = _MAX_HISTORY_TOKENS) -> list:
    """Compress conversation history to fit within the token budget.

    Strategy:
    1. Always keep the last HumanMessage (current prompt).
    2. Truncate large ToolMessage contents in older messages.
    3. If still over budget, drop oldest message pairs from the front.
    """
    if not messages:
        return messages

    # Step 1: Truncate tool results in all but the last few messages
    compressed = []
    for msg in messages:
        if isinstance(msg, ToolMessage):
            content = msg.content if isinstance(msg.content, str) else str(msg.content)
            truncated = _truncate_tool_content(content)
            if truncated != content:
                compressed.append(ToolMessage(
                    content=truncated,
                    tool_call_id=msg.tool_call_id,
                    name=msg.name,
                ))
            else:
                compressed.append(msg)
        else:
            compressed.append(msg)

    # Step 2: Estimate total tokens and trim from front if needed
    def _total_tokens(msgs):
        total = 0
        for m in msgs:
            c = m.content if isinstance(m.content, str) else str(m.content)
            total += _estimate_tokens(c)
        return total

    while len(compressed) > 1 and _total_tokens(compressed) > max_tokens:
        # Remove the oldest message, but never remove the last one
        compressed.pop(0)

    return compressed


def _run_agent_in_thread(
    prompt: str,
    session_id: str,
    mode: AgentMode,
    run_id: str,
    queue: asyncio.Queue,
    loop: asyncio.AbstractEventLoop,
) -> None:
    """Run the synchronous agent stream on a background thread."""

    try:
        agent = get_agent(mode)
        # Ensure session exists in the metadata DB
        _db_ensure_session(session_id, title=prompt[:80])

        # thread_id combines session_id and mode for checkpointer isolation
        thread_id = _session_key(session_id, mode)

        model_profile = _resolve_agent_model_profile(mode)
        stream_modes = ["messages", "updates"] if not model_profile.uses_custom_base_url else ["updates"]
        log_agent_event(
            "INFO",
            "agent_stream_thread_started",
            run_id=run_id,
            session_id=session_id,
            mode=mode,
            stream_modes=stream_modes,
        )
        # SqliteSaver checkpointer automatically persists and restores history
        # via thread_id — only send the new user message.
        from .tool_call_parser import _extract_tool_calls_from_text

        # For continuation, start a new thread to avoid bloating context
        # with the full previous conversation. The continuation prompt
        # already contains the mission, summary, and artifacts.
        # act 는 예외다 — 다음 턴("승인됐어, 실행해")이 앞 턴의 plan id 를 이어받아야 한다.
        # 새 스레드로 끊으면 에이전트가 방금 만든 계획을 잃는다 (spec 014 T043 에서 실측).
        if mode != "act" and _has_existing_checkpoint(session_id, mode):
            thread_id = f"{thread_id}:{uuid.uuid4().hex[:8]}"

        config = {"configurable": {"thread_id": thread_id}}
        input_msg = {"messages": [HumanMessage(content=prompt)]}
        max_raw_retries = 10  # prevent infinite loops

        for _retry in range(max_raw_retries):
            for event_mode, payload in agent.stream(
                input_msg,
                config=config,
                stream_mode=stream_modes,
            ):
                loop.call_soon_threadsafe(queue.put_nowait, (event_mode, payload))

            # Check if the last AIMessage contains raw tool calls
            state = agent.get_state(config)
            msgs = state.values.get("messages", [])
            last_ai = None
            for m in reversed(msgs):
                if isinstance(m, AIMessage):
                    last_ai = m
                    break
            if last_ai is None or last_ai.tool_calls:
                break  # normal finish or already has tool_calls

            content = last_ai.content if isinstance(last_ai.content, str) else str(last_ai.content)
            if "<|start|>" not in content:
                break  # no raw tool calls

            cleaned, tool_calls = _extract_tool_calls_from_text(content)
            if not tool_calls:
                break

            # Execute the parsed tool calls and inject results
            tool_results = []
            for tc in tool_calls:
                tool_name = tc["name"]
                tool_args = tc["args"]
                tool_id = tc["id"]
                # Find and execute the tool
                tool_fn = None
                # 답변 계열은 목록이 설정에 따라 갈린다 (spec 012). 상수를 그대로 쓰면
                # MCP 경유일 때 도구를 못 찾아 "Tool not found" 로 조용히 실패한다.
                active_tools = (
                    _BUILD_MODE_TOOLS if mode == "build"
                    else act_mode_tools() if mode == "act"
                    else answer_mode_tools(include_datasource=mode != "answer_nods")
                )
                for t in active_tools:
                    fn_name = getattr(t, "__name__", getattr(t, "name", ""))
                    if fn_name == tool_name:
                        tool_fn = t
                        break
                if tool_fn is None:
                    result_content = json.dumps({"error": f"Tool '{tool_name}' not found"})
                else:
                    try:
                        result_content = tool_fn(**tool_args)
                    except Exception as tool_exc:
                        result_content = json.dumps({"error": str(tool_exc)})

                # Emit tool_start and tool_result SSE events
                loop.call_soon_threadsafe(queue.put_nowait, (
                    "updates",
                    {"tools": {"messages": [ToolMessage(content=result_content, tool_call_id=tool_id, name=tool_name)]}},
                ))
                tool_results.append(ToolMessage(content=result_content, tool_call_id=tool_id, name=tool_name))

            # Update the checkpoint: replace the raw AIMessage + add ToolMessages
            new_ai = AIMessage(content=cleaned, tool_calls=tool_calls)
            agent.update_state(config, {"messages": [new_ai] + tool_results})

            # Continue the loop — agent will process tool results
            input_msg = None  # resume from checkpoint
    except Exception as exc:  # pragma: no cover - passthrough error handling
        log_agent_event(
            "ERROR",
            "agent_stream_thread_error",
            run_id=run_id,
            session_id=session_id,
            mode=mode,
            error=str(exc),
            traceback=traceback.format_exc(),
        )
        loop.call_soon_threadsafe(queue.put_nowait, ("__error__", str(exc)))
    finally:
        log_agent_event(
            "INFO",
            "agent_stream_thread_finished",
            run_id=run_id,
            session_id=session_id,
            mode=mode,
        )
        loop.call_soon_threadsafe(queue.put_nowait, _SENTINEL)


async def generate_sse(
    prompt: str,
    session_id: str,
    mode: AgentMode = "build",
    raw_build_context: str | None = None,
):
    """Yield streaming agent events as SSE messages."""

    build_context = _parse_build_context(raw_build_context if mode == "build" else "")
    has_checkpoint = _has_existing_checkpoint(session_id, mode)
    has_build_context = bool(
        build_context.get("intent") or build_context.get("golden_questions")
        or build_context.get("golden_commands")
    )

    # Save build_context on first request; restore on follow-ups
    if mode == "build" and has_build_context:
        _db_ensure_session(session_id, title=prompt[:80])
        _db_save_build_context(session_id, json.dumps(build_context, ensure_ascii=False))
    elif mode == "build" and not has_build_context:
        # Follow-up (e.g. "계속해") — restore saved context
        saved = _db_load_build_context(session_id)
        if saved:
            build_context = _parse_build_context(saved)
            has_build_context = True

    is_continuation = has_checkpoint
    if mode == "build" and not is_continuation:
        # First request — full build prompt with intent, golden questions
        effective_prompt = _compose_build_prompt(prompt, build_context)
    elif mode == "build" and is_continuation:
        # Follow-up — include mission, previous summary, and existing artifacts
        effective_prompt = _compose_continuation_prompt(
            prompt, build_context, session_id, mode
        )
    else:
        effective_prompt = prompt
    settings = get_settings()
    model_profile = _resolve_agent_model_profile(mode)
    stream_modes = ["messages", "updates"] if not model_profile.uses_custom_base_url else ["updates"]
    run_id = uuid.uuid4().hex
    run_started_at = time.perf_counter()
    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()
    log_agent_event(
        "INFO",
        "agent_run_started",
        run_id=run_id,
        session_id=session_id,
        mode=mode,
        user_prompt=prompt,
        raw_build_context=raw_build_context if mode == "build" else None,
        parsed_build_context=build_context if mode == "build" else None,
        effective_prompt=effective_prompt,
        model_name=model_profile.raw_name,
        using_custom_base_url=model_profile.uses_custom_base_url,
        sandbox_container_name=settings.container_name,
        sandbox_workdir=settings.sandbox_workdir,
        stream_modes=stream_modes,
    )
    generated_files: list[str] = []
    seen_skills: set[str] = set()
    seen_refs: set[str] = set()
    pending_tool_names: dict[str, str] = {}
    emitted_tool_starts: set[str] = set()
    emitted_tool_results: set[str] = set()
    tool_started_at: dict[str, float] = {}
    tool_runs: list[dict[str, Any]] = []
    tool_runs_by_id: dict[str, dict[str, Any]] = {}
    node_update_counts: dict[str, int] = {}
    stream_event_counts = {"messages": 0, "updates": 0}
    last_logged_node = ""
    run_failed = False
    error_message = ""
    assistant_text = ""
    mode_label = {"build": "온톨로지 구축", "act": "질의·액션"}.get(mode, "질문 응답")
    if mode == "build":
        if is_continuation:
            yield _format_sse("status", {"message": "이전 대화를 이어서 진행합니다..."})
        else:
            gq_count = len(build_context["golden_questions"]) if build_context["golden_questions"] else 0
            status_message = f"온톨로지 구축 에이전트를 시작합니다... ({gq_count}개 Golden Question)"
            yield _format_sse("status", {"message": status_message})
    else:
        yield _format_sse("status", {"message": f"{mode_label} 모드 실행 시작..."})

    thread = threading.Thread(
        target=_run_agent_in_thread,
        args=(effective_prompt, session_id, mode, run_id, queue, loop),
        daemon=True,
    )
    thread.start()

    def _register_tool_start(
        tool_call_id: str,
        tool_name: str,
        node: str,
        tool_call: Any,
    ) -> bool:
        if tool_call_id and tool_call_id in emitted_tool_starts:
            return False
        if tool_call_id:
            emitted_tool_starts.add(tool_call_id)
            tool_started_at[tool_call_id] = time.perf_counter()

        call_args = tool_call.get("args") if isinstance(tool_call, dict) else getattr(tool_call, "args", None)
        if isinstance(call_args, str):
            try:
                call_args = json.loads(call_args)
            except ValueError:
                call_args = None
        tool_run = {
            "tool_call_id": tool_call_id,
            "name": tool_name,
            "node": node,
            "started_at_ms": int(time.time() * 1000),
            "duration_ms": None,
            "failed": False,
            # 검수 현황을 붙일 온톨로지를 찾는 데만 쓴다 — 인자 전체는 로그에 이미 있다.
            "schema_name": call_args.get("schema_name") if isinstance(call_args, dict) else None,
        }
        tool_runs.append(tool_run)
        if tool_call_id:
            tool_runs_by_id[tool_call_id] = tool_run

        log_agent_event(
            "INFO",
            "tool_start",
            run_id=run_id,
            session_id=session_id,
            mode=mode,
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            node=node,
            tool_call=tool_call,
        )
        return True

    def _register_tool_result(
        tool_call_id: str,
        tool_name: str,
        content: str,
        node: str,
    ) -> bool:
        if tool_call_id and tool_call_id in emitted_tool_results:
            return False
        if tool_call_id:
            emitted_tool_results.add(tool_call_id)

        duration_ms = None
        if tool_call_id and tool_call_id in tool_started_at:
            duration_ms = int((time.perf_counter() - tool_started_at.pop(tool_call_id)) * 1000)

        failure_reason = _detect_tool_failure(content)
        tool_run = tool_runs_by_id.get(tool_call_id)
        if tool_run is None:
            tool_run = {
                "tool_call_id": tool_call_id,
                "name": tool_name,
                "node": node,
                "started_at_ms": None,
                "duration_ms": None,
                "failed": False,
            }
            tool_runs.append(tool_run)
            if tool_call_id:
                tool_runs_by_id[tool_call_id] = tool_run

        tool_run["name"] = tool_name or tool_run.get("name", "")
        tool_run["node"] = node or tool_run.get("node", "")
        tool_run["duration_ms"] = duration_ms
        tool_run["completed_at_ms"] = int(time.time() * 1000)
        tool_run["failed"] = failure_reason is not None
        if failure_reason:
            tool_run["failure_reason"] = failure_reason

        log_agent_event(
            "ERROR" if failure_reason else "INFO",
            "tool_result",
            run_id=run_id,
            session_id=session_id,
            mode=mode,
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            node=node,
            duration_ms=duration_ms,
            failed=failure_reason is not None,
            failure_reason=failure_reason,
            content=content,
        )
        return True

    def _record_node_update(node_name: str) -> None:
        nonlocal last_logged_node
        if not node_name:
            return
        node_update_counts[node_name] = node_update_counts.get(node_name, 0) + 1
        if node_name != last_logged_node:
            last_logged_node = node_name
            log_agent_event(
                "INFO",
                "node_update",
                run_id=run_id,
                session_id=session_id,
                mode=mode,
                node=node_name,
                update_count=node_update_counts[node_name],
            )

    while True:
        item = await queue.get()
        if item is _SENTINEL:
            break

        event_mode, payload = item
        if event_mode == "__error__":
            run_failed = True
            error_message = str(payload)
            log_agent_event(
                "ERROR",
                "agent_run_error_event",
                run_id=run_id,
                session_id=session_id,
                mode=mode,
                error=error_message,
                elapsed_ms=int((time.perf_counter() - run_started_at) * 1000),
            )
            yield _format_sse("error_event", {"message": str(payload)})
            break

        if event_mode == "messages":
            stream_event_counts["messages"] += 1
            msg_chunk, metadata = payload
            node = metadata.get("langgraph_node", "")
            _record_node_update(node)

            if isinstance(msg_chunk, AIMessageChunk):
                text = _extract_text_from_content(msg_chunk.content)
                assistant_text, delta = _merge_stream_text(assistant_text, text)
                if delta and not delta.lstrip().startswith("<|"):
                    yield _format_sse("token", {"text": delta, "node": node})

                if msg_chunk.tool_call_chunks:
                    for tool_call in msg_chunk.tool_call_chunks:
                        tool_call_id = tool_call.get("id") or str(tool_call.get("index", ""))
                        if tool_call_id and tool_call.get("name"):
                            pending_tool_names[tool_call_id] = tool_call["name"]
                        if tool_call.get("name") and _register_tool_start(
                            tool_call_id,
                            tool_call["name"],
                            node,
                            tool_call,
                        ):
                            tc_args = tool_call.get("args", {})
                            yield _format_sse(
                                "tool_start",
                                {
                                    "tool_call_id": tool_call_id,
                                    "name": tool_call["name"],
                                    "node": node,
                                    "args": tc_args,
                                    "description": _describe_tool_call(tool_call["name"], tc_args),
                                },
                            )

            elif isinstance(msg_chunk, ToolMessage):
                content = msg_chunk.content if isinstance(msg_chunk.content, str) else str(msg_chunk.content)
                tool_name = msg_chunk.name or pending_tool_names.get(msg_chunk.tool_call_id, "")
                for event in _emit_tool_side_effects(
                    tool_name,
                    content,
                    generated_files,
                    seen_refs,
                ):
                    yield event
                if _register_tool_result(msg_chunk.tool_call_id or "", tool_name, content, node):
                    yield _format_sse(
                        "tool_result",
                        {
                            "tool_call_id": msg_chunk.tool_call_id or "",
                            "name": tool_name,
                            "content": content[:3000],
                            "node": node,
                        },
                    )

        elif event_mode == "cli":
            # The external-CLI backend reports in plain dicts: it must not build
            # LangChain message objects, so it cannot use the branches above.
            kind = payload.get("kind")
            node = payload.get("name", "") if kind.startswith("tool") else "agent"
            _record_node_update(node)

            if kind == "token":
                text = payload.get("text", "")
                assistant_text, delta = _merge_stream_text(assistant_text, text)
                if delta:
                    yield _format_sse("token", {"text": delta, "node": "agent"})

            elif kind == "tool_start":
                tool_call_id = payload.get("tool_call_id", "")
                tool_name = payload.get("name", "")
                pending_tool_names[tool_call_id] = tool_name
                if _register_tool_start(tool_call_id, tool_name, node, payload):
                    tc_args = payload.get("args", {})
                    yield _format_sse(
                        "tool_start",
                        {
                            "tool_call_id": tool_call_id,
                            "name": tool_name,
                            "node": node,
                            "args": tc_args,
                            "description": _describe_tool_call(tool_name, tc_args),
                        },
                    )

            elif kind == "tool_result":
                tool_call_id = payload.get("tool_call_id", "")
                tool_name = payload.get("name", "") or pending_tool_names.get(tool_call_id, "")
                content = payload.get("content", "")
                for event in _emit_tool_side_effects(
                    tool_name,
                    content,
                    generated_files,
                    seen_refs,
                ):
                    yield event
                if _register_tool_result(tool_call_id, tool_name, content, node):
                    yield _format_sse(
                        "tool_result",
                        {
                            "tool_call_id": tool_call_id,
                            "name": tool_name,
                            "content": content[:3000],
                            "node": node,
                        },
                    )

            elif kind == "steered":
                # The user typed while the agent was working and it was handed
                # over mid-run; show it so the transcript explains the pivot.
                yield _format_sse("steered", {"text": payload.get("text", "")})

            elif kind == "ask_user":
                yield _format_sse("ask_user", {
                    "tool_call_id": payload.get("tool_call_id", ""),
                    "questions": payload.get("questions", []),
                })

            elif kind == "error":
                run_failed = True
                error_message = payload.get("message", "")
                yield _format_sse("error_event", {"message": error_message})

        elif event_mode == "updates":
            stream_event_counts["updates"] += 1
            for node_name, node_data in payload.items():
                if node_name.startswith("__"):
                    continue
                _record_node_update(node_name)

                if "SkillsMiddleware" in node_name and node_name not in seen_skills:
                    seen_skills.add(node_name)
                    yield _format_sse("skill_loaded", {"name": "xlsx"})

                if isinstance(node_data, dict) and "messages" in node_data:
                    raw_messages = node_data["messages"]
                    if hasattr(raw_messages, "value"):
                        raw_messages = raw_messages.value
                    if not isinstance(raw_messages, list):
                        raw_messages = [raw_messages] if raw_messages else []

                    for message in raw_messages:
                        if isinstance(message, AIMessage):
                            text = _extract_text_from_content(message.content)
                            assistant_text, delta = _merge_stream_text(assistant_text, text)
                            if delta.strip() and not delta.lstrip().startswith("<|"):
                                yield _format_sse(
                                    "token",
                                    {"text": delta, "node": node_name},
                                )
                            if message.tool_calls:
                                for tool_call in message.tool_calls:
                                    tool_name = tool_call.get("name", "")
                                    tool_call_id = tool_call.get("id", "")
                                    pending_tool_names[tool_call_id] = tool_name
                                    if _register_tool_start(
                                        tool_call_id,
                                        tool_name,
                                        node_name,
                                        tool_call,
                                    ):
                                        tc_args = tool_call.get("args", {})
                                        yield _format_sse(
                                            "tool_start",
                                            {
                                                "tool_call_id": tool_call_id,
                                                "name": tool_name,
                                                "node": node_name,
                                                "args": tc_args,
                                                "description": _describe_tool_call(tool_name, tc_args),
                                            },
                                        )
                        elif isinstance(message, ToolMessage):
                            content = (
                                message.content
                                if isinstance(message.content, str)
                                else str(message.content)
                            )
                            tool_name = message.name or pending_tool_names.get(message.tool_call_id, "")
                            for event in _emit_tool_side_effects(
                                tool_name,
                                content,
                                generated_files,
                                seen_refs,
                            ):
                                yield event
                            if _register_tool_result(
                                message.tool_call_id or "",
                                tool_name,
                                content,
                                node_name,
                            ):
                                yield _format_sse(
                                    "tool_result",
                                    {
                                        "tool_call_id": message.tool_call_id or "",
                                        "name": tool_name,
                                        "content": content[:3000],
                                        "node": node_name,
                                    },
                                )

                yield _format_sse("node_update", {"node": node_name})

    all_files = list_output_filenames() or generated_files
    final_text = assistant_text.strip()

    # If streaming filters removed all text (e.g. <|start|> tokens),
    # recover from the last AIMessage in the checkpoint
    if not final_text:
        try:
            agent = get_agent(mode)
            thread_id = _session_key(session_id, mode)
            state = agent.get_state({"configurable": {"thread_id": thread_id}})
            msgs = state.values.get("messages", [])
            for m in reversed(msgs):
                if isinstance(m, AIMessage) and isinstance(m.content, str) and m.content.strip():
                    # Clean <|start|> tokens from recovered text
                    import re as _re
                    recovered = _re.sub(r"<\|[^|]*\|>", "", m.content).strip()
                    if recovered:
                        final_text = recovered
                        break
        except Exception:
            pass

    build_report = None
    if mode == "build":
        final_text, build_report = _extract_build_report(final_text, build_context)
        if build_report is not None:
            build_report["quality"] = _quality_status_for(session_id, tool_runs)

    # Touch session metadata timestamp (SqliteSaver handles message persistence)
    if not run_failed:
        _db_touch_session(session_id)

    total_elapsed_ms = int((time.perf_counter() - run_started_at) * 1000)
    completed_tool_runs = [
        tool_run for tool_run in tool_runs if tool_run.get("completed_at_ms") is not None
    ]
    unfinished_tool_runs = [
        tool_run for tool_run in tool_runs if tool_run.get("completed_at_ms") is None
    ]
    tool_failure_count = sum(1 for tool_run in tool_runs if tool_run.get("failed"))
    total_tool_duration_ms = sum(
        tool_run["duration_ms"]
        for tool_run in tool_runs
        if isinstance(tool_run.get("duration_ms"), int)
    )
    log_agent_event(
        "ERROR" if run_failed else "INFO",
        "agent_run_finished",
        run_id=run_id,
        session_id=session_id,
        mode=mode,
        elapsed_ms=total_elapsed_ms,
        failed=run_failed,
        error=error_message or None,
        final_text=final_text,
        build_report=build_report,
    )
    log_agent_event(
        "ERROR" if run_failed or tool_failure_count else "INFO",
        "agent_run_summary",
        run_id=run_id,
        session_id=session_id,
        mode=mode,
        elapsed_ms=total_elapsed_ms,
        failed=run_failed,
        error=error_message or None,
        user_prompt=prompt,
        effective_prompt=effective_prompt,
        build_context=build_context if mode == "build" else None,
        generated_files=all_files,
        referenced_uploads=sorted(seen_refs),
        loaded_skills=sorted(seen_skills),
        stream_event_counts=stream_event_counts,
        node_update_counts=node_update_counts,
        tool_count=len(tool_runs),
        completed_tool_count=len(completed_tool_runs),
        unfinished_tool_count=len(unfinished_tool_runs),
        tool_failure_count=tool_failure_count,
        total_tool_duration_ms=total_tool_duration_ms,
        tool_runs=tool_runs,
        tool_summary=_summarize_tool_runs(tool_runs),
        final_text=final_text,
        build_report=build_report,
    )
    if mode == "build" and not run_failed:
        yield _format_sse(
            "todos",
            {
                "items": [
                    {"id": "schema_design", "content": "Phase 1: 스키마 설계", "status": "completed"},
                    {"id": "data_ingest", "content": "Phase 2: 소스 파싱 + 적재", "status": "completed"},
                    {"id": "validation", "content": "Phase 3: 검증", "status": "completed"},
                    {"id": "quality_review", "content": "Phase 4: 검수 — 사람이 판단할 항목 정리",
                     "status": "completed"},
                ]
            },
        )
    yield _format_sse(
        "done",
        {
            "message": "완료!",
            "files": all_files,
            "text": final_text,
            "build_report": build_report,
        },
    )
