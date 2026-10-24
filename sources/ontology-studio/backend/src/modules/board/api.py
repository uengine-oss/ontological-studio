"""Board HTTP API. 프론트엔드가 소비한다.

`/api/board` 로 마운트한다 — 프론트와 **같은 오리진**이다 (constitution 원칙 VIII).
**새 호스트 포트를 열지 않는다.**

MCP 가 준 오류 문구는 **가공하지 않고 그대로** 내보낸다 (FR-005). 우리가 다시 쓰면
사용자가 서버에 실제로 무슨 일이 있었는지 알 수 없게 된다.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import service, spec_store, superset_export
from .mcp_client import McpUnavailable
from .models import DashboardSpec, GlobalFilter, Selection, WidgetSpec
from .profile import AmbiguousClass, build_profile, fetch_map, get_cache

router = APIRouter(prefix="/api/board", tags=["board"])


class QueryBody(BaseModel):
    widget: WidgetSpec
    params: dict[str, Any] = {}
    global_filters: list[GlobalFilter] = []
    selection: Selection | None = None


class AskBody(BaseModel):
    question: str
    widget_id: str = ""


class ComposeBody(BaseModel):
    schema_name: str = ""
    dashboard_id: str = ""
    use_agent: bool = True


class PatchBody(BaseModel):
    patch: list[dict] = []
    dry_run: bool = True


@router.get("/health")
async def health() -> dict:
    return await service.health()


@router.get("/models")
async def models() -> dict:
    try:
        graph_map = await fetch_map()
    except McpUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"models": graph_map.get("models") or [],
            "counts": graph_map.get("counts") or {},
            "note": graph_map.get("note")}


@router.get("/classes")
async def classes(schema_name: str = "") -> dict:
    try:
        return await service.list_classes(schema_name or None)
    except McpUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/classes/{class_name}/profile")
async def class_profile(class_name: str, schema_name: str = "",
                        refresh: bool = False) -> dict:
    try:
        profile = await build_profile(class_name, schema_name or None, refresh=refresh)
    except AmbiguousClass as exc:
        # 임의로 하나를 고르면 다른 테이블의 컬럼으로 위젯을 만든다. 사용자가 고르게 한다.
        raise HTTPException(status_code=409,
                            detail={"error": str(exc), "ambiguous": True,
                                    "schema_names": exc.schema_names}) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except McpUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return profile.model_dump(by_alias=True)


@router.get("/classes/{class_name}/related")
async def related(class_name: str, schema_name: str = "") -> dict:
    """`_datasource_refs` 기반 "연관 위젯 추천". 워크스루가 다음 단계를 찾은 그 단서다."""

    try:
        profile = await build_profile(class_name, schema_name or None)
    except (KeyError, AmbiguousClass) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"related": [r.model_dump(by_alias=True) for r in profile.datasource_refs]}


@router.post("/classes/{class_name}/recommend")
async def recommend(class_name: str, schema_name: str = "", refresh: bool = False) -> dict:
    try:
        return await service.recommend_for(class_name, schema_name or None, refresh=refresh)
    except AmbiguousClass as exc:
        raise HTTPException(status_code=409,
                            detail={"error": str(exc), "ambiguous": True,
                                    "schema_names": exc.schema_names}) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except McpUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/widgets/query")
async def query(body: QueryBody) -> dict:
    outcome = await service.run_widget(
        body.widget, body.params,
        global_filters=body.global_filters, selection=body.selection)
    return outcome.model_dump()


@router.get("/classes/{class_name}/values")
async def values(class_name: str, property: str, schema_name: str = "",
                 limit: int = 50) -> dict:
    """필터 위젯이 고를 수 있는 값 목록. 전역 필터 UI 가 쓴다."""

    try:
        return await service.distinct_values(class_name, property,
                                             schema_name or None, limit)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except McpUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/filters/applicability")
async def filter_applicability(body: dict) -> dict:
    """이 필터가 어느 위젯에 걸리는지 미리 본다.

    UI 가 "이 필터는 3개 중 2개에 걸립니다" 를 말할 수 있어야 한다 — 걸리지 않는 위젯이
    있는데 아무 표시가 없으면 사용자는 필터가 동작하지 않는다고 생각한다.
    """

    return await service.filter_applicability(
        body.get("source_class", ""), body.get("property", ""),
        body.get("class_names") or [])


# ---------------------------------------------------------------------------
# 대시보드
# ---------------------------------------------------------------------------

@router.get("/dashboards")
async def dashboards() -> dict:
    return {"dashboards": spec_store.listing()}


@router.get("/dashboards/{dashboard_id}")
async def open_dashboard(dashboard_id: str) -> dict:
    try:
        spec = spec_store.load(dashboard_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    graph_map = await fetch_map()
    expansion = bool((await service.health()).get("datasource_expansion"))
    return {"dashboard": spec.model_dump(),
            "resolution": spec_store.resolve(spec, graph_map,
                                             expansion_enabled=expansion)}


@router.put("/dashboards/{dashboard_id}")
async def save_dashboard(dashboard_id: str, spec: DashboardSpec) -> dict:
    try:
        saved = spec_store.save(dashboard_id, spec)
    except spec_store.SpecInvalid as exc:
        # 어느 위젯의 어느 필드인지 말해 준다. "3건의 오류" 는 도움이 되지 않는다.
        raise HTTPException(status_code=422, detail={"errors": exc.errors}) from exc
    return {"dashboard": saved.model_dump()}


@router.delete("/dashboards/{dashboard_id}")
async def delete_dashboard(dashboard_id: str) -> dict:
    return {"deleted": spec_store.delete(dashboard_id)}


@router.post("/dashboards/{dashboard_id}/patch")
async def patch_dashboard(dashboard_id: str, body: PatchBody) -> dict:
    from .tools import dashboard_patch
    return await dashboard_patch(dashboard_id, body.patch, body.dry_run)


@router.post("/dashboards/{dashboard_id}/ask")
async def ask_dashboard(dashboard_id: str, body: AskBody) -> dict:
    """자연어로 고치기. 제안만 하고 **적용하지 않는다** — diff 를 승인해야 적용된다."""

    from . import ask as ask_module

    try:
        return await ask_module.ask(dashboard_id, body.question, body.widget_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ask_module.AskUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/dashboards/{dashboard_id}/ask/stream")
async def ask_dashboard_stream(dashboard_id: str, body: AskBody):
    """자연어 편집 — **진행을 SSE 로 흘린다.**

    화면이 "생각 중…" 만 20~30초 보여 주면 멈춘 것과 구분되지 않는다. 에이전트가 무엇을
    하고 있는지 보여 준다 (스튜디오 채팅과 같은 이벤트 어휘).
    """

    import json as _json

    from fastapi.responses import StreamingResponse

    from . import ask as ask_module

    async def events():
        try:
            async for kind, payload in ask_module.ask_stream(
                    dashboard_id, body.question, body.widget_id):
                yield f"data: {_json.dumps({'kind': kind, **payload}, ensure_ascii=False)}\n\n"
        except FileNotFoundError as exc:
            yield f"data: {_json.dumps({'kind': 'error', 'message': str(exc)}, ensure_ascii=False)}\n\n"
        except ask_module.AskUnavailable as exc:
            yield f"data: {_json.dumps({'kind': 'error', 'message': str(exc)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@router.post("/compose")
async def compose_dashboard(body: ComposeBody):
    """발행 모델 하나에서 대시보드를 구성한다. **진행을 SSE 로 흘린다.**

    위젯 종류는 여기서도 엔진이 정한다 — 에이전트는 선택·순서·제목만 정한다 (AD-13).
    """

    import json as _json

    from fastapi.responses import StreamingResponse

    from . import compose as compose_module

    async def events():
        # **큐를 두고 태스크로 돌린다.** 리스트에 모았다가 끝나고 내보내면 스트리밍이
        # 아니다 — 화면은 30초 동안 아무것도 못 받고, 로그가 결과와 동시에 도착한다.
        # 실제로 그렇게 났다.
        import asyncio

        queue: asyncio.Queue = asyncio.Queue()
        DONE = object()

        async def emit(kind: str, payload: dict):
            await queue.put({"kind": kind, **payload})

        async def worker():
            try:
                spec, skipped, note = await compose_module.compose(
                    body.schema_name or None, use_agent=body.use_agent, emit=emit)
            except McpUnavailable as exc:
                await queue.put({"kind": "error", "message": str(exc)})
                await queue.put(DONE)
                return
            except Exception as exc:  # noqa: BLE001
                await queue.put({"kind": "error", "message": str(exc)[:300]})
                await queue.put(DONE)
                return

            if spec is None:
                await queue.put({"kind": "result", "created": False,
                                 "skipped": skipped, "reason": note})
            else:
                dashboard_id = body.dashboard_id or spec.name
                try:
                    saved = spec_store.save(dashboard_id, spec)
                except spec_store.SpecInvalid as exc:
                    await queue.put({"kind": "result", "created": False,
                                     "errors": exc.errors})
                else:
                    await queue.put({
                        "kind": "result", "created": True,
                        "dashboard_id": spec_store.storage_key(dashboard_id),
                        "dashboard": saved.model_dump(),
                        "skipped": skipped, "note": note})
            await queue.put(DONE)

        task = asyncio.create_task(worker())
        try:
            while True:
                item = await queue.get()
                if item is DONE:
                    break
                yield f"data: {_json.dumps(item, ensure_ascii=False)}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@router.post("/dashboards/{dashboard_id}/export/superset")
async def export_superset(dashboard_id: str) -> dict:
    try:
        spec = spec_store.load(dashboard_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    graph_map = await fetch_map()
    kinds = {c["class_name"]: c.get("binding_kind") or "materialized"
             for c in (graph_map.get("classes") or [])}
    profiles = {}
    for widget in spec.widgets:
        if widget.class_name in profiles:
            continue
        try:
            profiles[widget.class_name] = await build_profile(
                widget.class_name, widget.schema_name, graph_map=graph_map)
        except Exception:  # noqa: BLE001 - 프로파일이 없어도 제외 사유는 낼 수 있다
            continue
    return superset_export.export(spec, profiles, kinds)


@router.post("/cache/clear")
async def clear_cache() -> dict:
    get_cache().clear()
    service.reset_expansion_cache()
    return {"cleared": True}
