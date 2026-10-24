"""액션 모드(`act`)의 키네틱 도구 — kinetic-action MCP(계약 §4)를 경유한다.

여기 함수는 어느 것도 HTTP 를 직접 열지 않는다. 접속은 `shared/kernel/mcp_client.py`
**한 곳**이다 (CLAUDE.md — MCP 클라이언트 구현은 한 벌). 답변 모드의 `mcp_answer_tools` 와
같은 모양으로, 결과는 **JSON 문자열**로 돌려준다 (궤적·plan 카드 추출이 `json.loads` 로 읽는다).

**도구 이름은 MCP 서버의 도구 이름과 같다** — `skills/ontology-act/SKILL.md` 가 그 이름으로
쓰였다. 승인(`approve`)은 일부러 없다. 계약 §3: 승인은 REST 로만, 사람이 스튜디오 화면에서
한다 — 에이전트가 스스로 승인하지 못하게 하는 것을 프롬프트가 아니라 **구조**로 강제한다.

인증: `KINETIC_AGENT_TOKEN` 이 이 에이전트의 신원이다. 에이전트가 만든 plan 의 작성자가 이
토큰의 `sub` 이므로, 실행(`execute_plan`)도 같은 신원인 에이전트가 한다.
"""

from __future__ import annotations

import json
import os
from typing import Any

from ...shared.kernel.mcp_client import McpClient, McpSettings, McpUnavailable, run_sync

#: api-gateway 의 `/mcp/kinetic/**` → kinetic-action `/mcp/**` (계약 §6).
#: `localhost` 대신 `127.0.0.1` (constitution VI).
DEFAULT_KINETIC_MCP_URL = "http://127.0.0.1:9000/mcp/kinetic/"

_client: McpClient | None = None


def kinetic_mcp_settings() -> McpSettings:
    """URL 은 **정규화하지 않는다.** `normalize_mcp_url` 은 끝에 `/mcp` 를 붙이는데, 게이트웨이
    경로(`/mcp/kinetic/`)는 그 규칙에 맞지 않는다 — 붙이면 `/mcp/kinetic/mcp` 가 된다."""

    url = (os.environ.get("KINETIC_MCP_URL") or "").strip() or DEFAULT_KINETIC_MCP_URL
    token = (os.environ.get("KINETIC_AGENT_TOKEN") or "").strip()
    return McpSettings(
        transport="http",
        url=url,
        command=[],
        request_timeout=float(os.environ.get("KINETIC_MCP_TIMEOUT", "60") or "60"),
        headers={"Authorization": f"Bearer {token}"} if token else {},
    )


def get_client() -> McpClient:
    global _client
    if _client is None:
        _client = McpClient(kinetic_mcp_settings())
    return _client


def reset() -> None:
    """테스트용."""

    global _client
    _client = None


def _dump(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def _json_arg(value: Any, fallback: Any, what: str) -> Any:
    """에이전트가 JSON 문자열로 주든 구조로 주든 받는다."""

    if value is None or value == "":
        return fallback
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError as exc:
            raise ValueError(f"{what} 가 올바른 JSON 이 아닙니다: {exc}") from exc
    return value


def _call(tool: str, **arguments: Any) -> str:
    """연결 실패는 `{"error": ...}` 로 돌려준다 — 예외는 턴을 끊고 사용자는 이유를 못 본다."""

    try:
        return _dump(run_sync(get_client().call(tool, **arguments)))
    except McpUnavailable as exc:
        return json.dumps(
            {
                "error": f"키네틱 {exc}",
                "hint": "kinetic-action(8030)과 api-gateway(9000)가 떠 있는지, "
                        "KINETIC_MCP_URL·KINETIC_AGENT_TOKEN 이 맞는지 확인하세요.",
            },
            ensure_ascii=False,
        )
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"error": f"{tool} 호출이 실패했습니다: {exc}"}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 도구 (계약 §4). 독스트링이 곧 도구 설명이다 — 절차는 SKILL.md 에 있다.
# ---------------------------------------------------------------------------

def list_actions(class_name: str = "") -> str:
    """**호출자가 쓸 수 있는** 키네틱 액션 목록. `class_name` 을 주면 그 클래스만.

    각 항목: class · action · description · parameters(JSON Schema) · effect ·
    confirm_threshold · max_targets · system · operation_id. 여기 없는 액션은 정책상 쓸 수
    없는 것이다 — 지어내지 않는다.
    """

    args = {"class": class_name} if class_name else {}
    return _call("list_actions", **args)


def plan_action(class_name: str, action: str, where: str = "[]", params: str = "{}") -> str:
    """조건에 맞는 대상에 액션을 걸 **계획(plan)** 을 만든다. 아직 아무것도 실행하지 않는다.

    `where` 는 구조화 필터의 JSON 배열이다 — 원문 Cypher 는 받지 않는다.
    필터: {"prop": "<속성>", "op": "=|!=|>|>=|<|<=|in|contains|starts_with|is_null|not_null",
    "value": <값>}. 예: [{"prop": "status", "op": "=", "value": "RUNNING"}]
    `params` 는 액션 파라미터의 JSON 객체다 (list_actions 의 parameters 스키마를 따른다).

    결과 plan 에 allowed(허용 대상)·denied(거부 대상과 사유)·preview(호출 미리보기)·
    requires_approval 이 있다. **승인이 필요하면(requires_approval=true) 사람이 Studio 화면의
    plan 카드에서 승인해야 한다** — 에이전트는 승인할 수 없다.
    """

    try:
        return _call(
            "plan_action",
            **{
                "class": class_name,
                "action": action,
                "where": _json_arg(where, [], "where"),
                "params": _json_arg(params, {}, "params"),
            },
        )
    except ValueError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def plan_action_ids(class_name: str, action: str, ids: str = "[]", params: str = "{}") -> str:
    """대상 키 목록을 직접 지목해 plan 을 만든다. 키는 조회 도구로 **확인한 값**만 쓴다.

    `ids` 는 키 문자열의 JSON 배열, `params` 는 파라미터 JSON 객체다. 승인 규칙은
    plan_action 과 같다 — 승인이 필요하면 사람이 Studio 에서 승인해야 한다.
    """

    try:
        return _call(
            "plan_action_ids",
            **{
                "class": class_name,
                "action": action,
                "ids": [str(i) for i in _json_arg(ids, [], "ids")],
                "params": _json_arg(params, {}, "params"),
            },
        )
    except ValueError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def execute_plan(plan_id: str) -> str:
    """plan 을 실행한다. **사용자가 명시적으로 실행을 확인한 뒤에만** 부른다.

    승인이 필요한 plan 은 승인 전에는 거부된다(approval_required). 만료된 plan 은 다시
    plan 을 만든다(plan_expired). 같은 plan 을 다시 실행하면 기존 run 을 돌려준다.
    """

    return _call("execute_plan", plan_id=plan_id)


def get_plan(plan_id: str) -> str:
    """plan 의 현재 상태 — 사람이 승인했는지(status=approved) 확인할 때 쓴다."""

    return _call("get_plan", plan_id=plan_id)


def get_run(run_id: str) -> str:
    """실행(run) 결과 — 대상별·단계별 성공·실패·건너뜀, 자동 보상 여부와 보상 이력
    (`compensations`, 호출 순서대로)."""

    return _call("get_run", run_id=run_id)


def list_runs(limit: int = 10) -> str:
    """**내가 실행한 최근 run 목록** (최근 것부터: run_id · class · action · status · targets · cancellable).

    "방금 처리한 건 모두 취소해" 는 대화 기록을 뒤지지 말고 이 목록에서 cancellable 인 run 을
    **최근 것부터** 하나씩 `compensate_run` 한다 — 앞 턴의 run id 를 놓치지 않으려고.
    """

    return _call("list_runs", limit=int(limit))


def compensate_run(run_id: str, reason: str = "") -> str:
    """실행(run)을 **취소**한다 — 성공한 대상을 실행 완료 역순으로, 각 대상 안에서는 단계
    역순으로 보상 호출해 되돌린다 ("취소해", "되돌려", "원복해").

    **사용자가 취소를 명시적으로 요청·확인한 뒤에만** 부른다. 원상 복구 방향이라 승인은
    필요 없다(plan 작성자 또는 approver). 같은 run 을 다시 취소하면 기존 결과를 돌려준다.
    결과 run 의 status 는 compensated(전부) 또는 partially_compensated(일부), 되돌린 순서는
    `compensations` 의 seq 순서다. 보상이 정의되지 않은 단계는 되돌리지 않는다.
    """

    args: dict[str, Any] = {"run_id": run_id}
    if reason:
        args["reason"] = reason
    return _call("compensate_run", **args)


def query_system(system: str, operation_id: str, path_params: str = "{}", query: str = "{}") -> str:
    """등록 시스템의 **조회(GET) API** 로 현재 값을 확인한다 — 읽기 전용, 계획·승인 없음 (계약 §9.2).

    온톨로지 스냅숏이 오래됐을 수 있는 값(금형 남은 타수, 자재 재고·소요 등)을 계획 전에
    확인할 때 쓴다. **쓰기에 쓰지 않는다** — GET 이 아닌 operation 은 not_readonly 로 거절되고,
    쓰기는 오직 plan_action → 승인 → execute_plan 으로 한다.
    `path_params`·`query` 는 JSON 객체 문자열. 결과 `{ok, http_status, data, truncated, latency_ms}`.
    """

    try:
        args: dict[str, Any] = {"system": system, "operation_id": operation_id}
        path_value = _json_arg(path_params, {}, "path_params")
        query_value = _json_arg(query, {}, "query")
    except ValueError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)
    if path_value:
        args["path_params"] = path_value
    if query_value:
        args["query"] = query_value
    return _call("query_system", **args)


#: act 모드에 얹는 키네틱 도구. 순서는 SKILL.md 의 단계 순서.
ALL_TOOLS = (
    query_system,
    list_actions,
    plan_action,
    plan_action_ids,
    get_plan,
    execute_plan,
    get_run,
    list_runs,
    compensate_run,
)

TOOL_NAMES = tuple(tool.__name__ for tool in ALL_TOOLS)

#: plan · run 을 돌려주는 도구. 화면이 plan 카드를 그리는 신호로 쓴다 (`service`).
PLAN_TOOL_NAMES = ("plan_action", "plan_action_ids", "get_plan")
RUN_TOOL_NAMES = ("execute_plan", "get_run", "compensate_run")
