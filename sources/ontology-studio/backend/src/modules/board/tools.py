"""`dashboard` 모드 에이전트 도구 — 셋뿐이다.

**임의 코드 실행이 없다.** "바이브코딩"은 코드를 짜는 것이 아니라 `DashboardSpec` 의
**검증된 패치**를 내는 것이다. `execute`·`sandbox_write` 를 이 모드에 올리지 않는다.

내장 에이전트와 agent-bridge MCP 가 **같은 함수 객체**를 쓴다 (spec 004 FR-011).
"""

from __future__ import annotations

import json
from typing import Any


async def dashboard_get(dashboard_id: str) -> dict:
    """대시보드 하나의 현재 상태와 위젯별 해소 판정. 읽기 전용."""

    from . import service, spec_store
    from .profile import fetch_map

    try:
        spec = spec_store.load(dashboard_id)
    except FileNotFoundError as exc:
        return {"error": str(exc)}
    graph_map = await fetch_map()
    return {"dashboard": spec.model_dump(),
            "resolution": spec_store.resolve(spec, graph_map)}


async def widget_recommend(class_name: str, schema_name: str = "", hint: str = "") -> dict:
    """결정적 매핑 엔진에 **물어본다.**

    에이전트가 위젯을 고르는 것이 아니다. 같은 프로파일은 언제나 같은 위젯을 낸다 —
    그것이 이 기능의 전제이고, 그 전제를 에이전트가 깨지 않도록 도구로 감쌌다.
    """

    from . import service

    del hint    # 추천은 프로파일만 본다. 힌트는 아직 쓰지 않는다 (결정성 유지)
    try:
        return await service.recommend_for(class_name, schema_name or None)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


async def dashboard_patch(dashboard_id: str, patch: Any, dry_run: bool = True) -> dict:
    """`DashboardSpec` 에 패치를 적용한다. **`dry_run` 이 기본이다.**

    `patch` 는 `{op, widget_id, field, value}` 목록이다. `op` 는 `set`·`add`·`remove`.
    검증에 걸리면 아무것도 바꾸지 않고 `errors` 를 낸다.
    """

    from . import spec_store
    from .profile import fetch_map

    if isinstance(patch, str):
        try:
            patch = json.loads(patch)
        except ValueError as exc:
            return {"valid": False, "errors": [{"path": "$.patch",
                                                "reason": f"JSON 이 아닙니다: {exc}"}]}
    if not isinstance(patch, list):
        return {"valid": False,
                "errors": [{"path": "$.patch", "reason": "목록이어야 합니다."}]}

    try:
        spec = spec_store.load(dashboard_id)
    except FileNotFoundError as exc:
        return {"valid": False, "errors": [{"path": "$", "reason": str(exc)}]}

    graph_map = await fetch_map()
    result = spec_store.apply_patch(spec, patch, graph_map)
    if dry_run or not result["valid"]:
        result.pop("draft", None)
        result["applied"] = False
        return result

    from .models import DashboardSpec
    spec_store.save(dashboard_id, DashboardSpec(**result.pop("draft")))
    result["applied"] = True
    return result


#: `agent_bridge_mcp` 와 내장 에이전트가 함께 쓰는 목록.
DASHBOARD_MODE_TOOLS = (dashboard_get, widget_recommend, dashboard_patch)
