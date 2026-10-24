"""프로파일 → 추천 → 질의 → 결과. Board 의 조립 지점.

여기서만 MCP 클라이언트를 두 번 이상 부르므로, 왕복을 아끼려고 한 세션에 묶는다.
"""

from __future__ import annotations

import re
from typing import Any

from .mcp_client import BoardMcpClient, McpUnavailable, get_client
from . import linkage
from .models import (
    Filter, GlobalFilter, ObjectProfile, QueryOutcome, Selection, WidgetSpec,
)
from .profile import AmbiguousClass, build_profile, fetch_map, get_cache
from .query_gen import (
    UnsafeIdentifier, build_cypher, build_sql, normalize_rows, outcome_from, promote_grain,
)
from .widget_map import Guard, recommend

#: 집계 승격을 몇 번까지 시도할지. 계열 축소 → 일→월 → 월→년 이면 충분하다.
MAX_PROMOTIONS = 2


def _reduce(widget: WidgetSpec, profile: ObjectProfile) -> tuple[WidgetSpec | None, dict]:
    """상한을 넘겼을 때 무엇을 먼저 줄일 것인가.

    **계열을 먼저 버리고 시간 해상도는 나중에 버린다.** 실측에서 12개월 × 상태 3종 = 36
    그룹이 30행 상한에 걸렸는데, 시간 입도만 올리면 월→년이 되어 점이 3개짜리 "추이"가
    나왔다. 계열 하나를 버리면 같은 상한 안에서 12개월 추이가 그대로 남는다.

    시간축이 없는 위젯은 애초에 줄일 시간이 없으므로 상위 N 으로 자른다.
    """

    temporal = {p.name for p in profile.properties if p.role == "temporal"}
    extra = [d for d in widget.dimensions if d not in temporal]
    if widget.time_grain and len(extra) >= 1:
        dropped = extra[-1]
        return (widget.model_copy(update={
            "dimensions": [d for d in widget.dimensions if d != dropped]}),
            {"dropped_series": dropped})

    nxt = promote_grain(widget)
    if nxt is not None:
        return nxt, {"from": widget.time_grain, "to": nxt.time_grain}
    return None, {}


async def health() -> dict:
    client = get_client()
    info = await client.health()
    # 행 예산은 MCP 인스턴스의 설정이다. 우리가 읽을 수 없으므로 **실측해서** 알아낸다 —
    # 서버가 자기 상한을 응답에 싣지 않기 때문이다. 대시보드가 전용 프로파일에 붙었는지
    # (AD-10 ③) 아니면 에이전트용 기본값(20/30)에 붙었는지가 여기서 드러난다.
    info["row_budget"] = await _probe_row_budget()
    info["cached_profiles"] = len(get_cache())
    return info


_budget_cache: dict | None = None


async def _probe_row_budget() -> dict:
    """상한을 한 번 재서 캐시한다. `count()` 는 1행이라 상한과 무관하므로 쓸 수 없고,
    **일부러 많이 나오는 질의**를 던져 몇 개가 돌아오는지 본다."""

    global _budget_cache
    if _budget_cache is not None:
        return _budget_cache
    client = get_client()
    probe = {"cypher": None, "sql": None}
    try:
        async with client.session() as s:
            out = await s.call(
                "ontology_graph_cypher",
                query="MATCH (n:_Entity) WITH n LIMIT 5000 RETURN id(n) AS i")
            probe["cypher"] = len(out.get("rows") or []) if not out.get("error") else None
    except Exception:  # noqa: BLE001 - 상한을 못 재도 대시보드는 돌아야 한다
        pass
    _budget_cache = probe
    return probe


async def list_classes(schema_name: str | None = None,
                       client: BoardMcpClient | None = None) -> dict:
    """팔레트. `graph://schema` 를 그대로 낸다 — **타입은 여기 없다**."""

    graph_map = await fetch_map(client)
    if graph_map.get("error"):
        return graph_map
    classes = graph_map.get("classes") or []
    if schema_name:
        classes = [c for c in classes if c.get("schema_name") == schema_name]
    return {
        "models": graph_map.get("models") or [],
        "classes": classes,
        "counts": graph_map.get("counts") or {},
        "note": graph_map.get("note"),
    }


def _self_referencing(graph_map: dict, class_name: str) -> bool:
    return any(r.get("from_class") == class_name and r.get("to_class") == class_name
               for r in (graph_map.get("relationships") or []))


async def recommend_for(class_name: str, schema_name: str | None = None, *,
                        refresh: bool = False) -> dict:
    """주 위젯과 보조 위젯. **결정적이다** — 같은 프로파일은 같은 결과."""

    client = get_client()
    graph_map = await fetch_map(client)
    profile = await build_profile(class_name, schema_name, refresh=refresh,
                                  client=client, graph_map=graph_map)
    expansion = await _expansion_enabled(client)
    try:
        primary, secondary = recommend(
            profile,
            self_ref=_self_referencing(graph_map, class_name),
            expansion_enabled=expansion,
        )
    except Guard as guard:
        return {"guard": guard.code, "reason": guard.message,
                "profile": profile.model_dump(by_alias=True)}
    return {
        "primary": primary.model_dump(),
        "secondary": [w.model_dump() for w in secondary],
        "profile": profile.model_dump(by_alias=True),
    }


_expansion_cache: bool | None = None


async def _expansion_enabled(client: BoardMcpClient) -> bool:
    global _expansion_cache
    if _expansion_cache is None:
        info = await client.health()
        _expansion_cache = bool(info.get("datasource_expansion"))
    return _expansion_cache


def reset_expansion_cache() -> None:
    global _expansion_cache
    _expansion_cache = None


# ---------------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------------

def _count_cypher(widget: WidgetSpec, profile: ObjectProfile,
                  params: dict[str, Any]) -> str | None:
    """그룹 개수를 세는 질의. 잘림을 정직하게 표시하려면 참값이 필요하다 (CR-5).

    `count()` 결과는 1행이라 행 상한과 무관하다 — 총계를 아는 유일한 경로다.
    """

    try:
        query, _ = build_cypher(widget, profile, params)
    except UnsafeIdentifier:
        return None
    m = re.match(r"^(MATCH .+?)\s+WITH\s+(.+?)\s+RETURN\s", query)
    if not m:
        cls = widget.class_name
        return f"MATCH (n:_Entity:{cls}) RETURN count(n) AS c"
    dims = [seg.strip() for seg in _split_top(m.group(2))
            if " AS " in seg and not re.match(r"^(avg|sum|min|max|count)\s*\(", seg.strip(), re.I)]
    if not dims:
        return None
    return f"{m.group(1)} WITH DISTINCT {', '.join(dims)} RETURN count(*) AS c"


def _split_top(text: str) -> list[str]:
    """괄호 밖의 콤마로만 자른다. `avg(a, b)` 를 쪼개지 않기 위해서다."""

    out, depth, cur = [], 0, ""
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur)
    return out


def apply_context(widget: WidgetSpec, profile: ObjectProfile, graph_map: dict,
                  global_filters: list[GlobalFilter], selection: Selection | None,
                  params: dict[str, Any]) -> tuple[WidgetSpec, dict[str, Any], list[dict]]:
    """전역 필터와 클릭 선택을 이 위젯에 **걸 수 있으면** 건다.

    걸 수 없으면 조용히 건너뛴다. 추측해서 엉뚱한 컬럼에 걸면 숫자가 틀리는데 화면에는
    아무 표시가 없어 아무도 눈치채지 못한다. 대신 무엇이 걸렸고 무엇이 안 걸렸는지를
    `applied` 로 돌려준다 — 사용자가 볼 수 있어야 한다.
    """

    own = {p.name for p in profile.properties}
    hops = linkage.build_hops(graph_map)
    extra: list[Filter] = []
    bound = dict(params)
    applied: list[dict] = []

    sources: list[tuple[str, Any]] = []
    for gf in global_filters:
        if gf.value in (None, "", []):
            continue
        sources.append(("filter", gf))
    if selection is not None and selection.value not in (None, ""):
        sources.append(("selection", selection))

    for kind, src in sources:
        link = linkage.resolve(src.source_class, src.property, widget.class_name,
                               own, graph_map, hops)
        entry = {"kind": kind, "id": getattr(src, "id", "selection"),
                 "label": getattr(src, "label", "") or src.property,
                 "source": f"{src.source_class}.{src.property}"}
        if link is None:
            applied.append({**entry, "applied": False,
                            "reason": f"'{widget.class_name}' 에 연결할 속성이 없습니다."})
            continue
        key = f"__ctx_{len(extra)}"
        op = getattr(src, "op", "eq")
        if op == "between" and isinstance(src.value, (list, tuple)) and len(src.value) == 2:
            extra.append(Filter(property=link["property"], op="gte", param_key=key + "_a"))
            extra.append(Filter(property=link["property"], op="lte", param_key=key + "_b"))
            bound[key + "_a"], bound[key + "_b"] = src.value[0], src.value[1]
        else:
            extra.append(Filter(property=link["property"], op=op, param_key=key))
            bound[key] = src.value
        applied.append({**entry, "applied": True, "how": link["how"],
                        "property": link["property"], "via": link.get("via")})

    if not extra:
        return widget, bound, applied
    return widget.model_copy(update={"filters": [*widget.filters, *extra]}), bound, applied


async def run_widget(widget: WidgetSpec, params: dict[str, Any] | None = None,
                     *, schema_name: str | None = None,
                     global_filters: list[GlobalFilter] | None = None,
                     selection: Selection | None = None) -> QueryOutcome:
    """위젯 하나의 데이터. 상한을 넘으면 **집계를 먼저 승격**한다 (AD-10 ①)."""

    params = params or {}
    client = get_client()
    try:
        graph_map = await fetch_map(client)
        profile = await build_profile(widget.class_name, schema_name or widget.schema_name,
                                      client=client, graph_map=graph_map)
    except AmbiguousClass as exc:
        return QueryOutcome(error=str(exc))
    except McpUnavailable as exc:
        return QueryOutcome(error=str(exc))

    widget, params, context = apply_context(
        widget, profile, graph_map, global_filters or [], selection, params)

    current = widget
    promoted: dict | None = None
    async with client.session() as s:
        for attempt in range(MAX_PROMOTIONS + 1):
            try:
                rows, truncated, total = await _execute(s, current, profile, params)
            except UnsafeIdentifier as exc:
                return QueryOutcome(error=str(exc))
            except McpUnavailable as exc:
                return QueryOutcome(error=str(exc))
            if isinstance(rows, str):          # 도구가 오류 문구를 돌려준 경우
                return QueryOutcome(error=rows)

            if not truncated or attempt == MAX_PROMOTIONS:
                break
            nxt, how = _reduce(current, profile)
            if nxt is None:
                break
            promoted = {**(promoted or {}), **how}
            current = nxt

    rows = normalize_rows(rows, profile, current)
    outcome = outcome_from(rows, total, truncated=truncated, promoted=promoted, widget=current)
    outcome.context = context
    return outcome


async def _execute(session, widget: WidgetSpec, profile: ObjectProfile,
                   params: dict[str, Any]):
    if profile.binding_kind == "virtual":
        sql = build_sql(widget, profile, params)
        out = await session.call("ontology_query_datasource_sql", sql=sql, limit=500)
        if out.get("error"):
            return out["error"], False, None
        rows = out.get("rows") or []
        # 이 경로의 row_count 는 **참값이다** (가져온 행 수). Cypher 쪽과 다르다.
        total = out.get("row_count")
        return rows, bool(out.get("truncated_for_agent")), total

    query, bound = build_cypher(widget, profile, params)
    out = await session.call("ontology_graph_cypher", query=query,
                             params=_json(bound))
    if out.get("error"):
        return out["error"], False, None
    rows = out.get("rows") or []
    truncated = bool(out.get("truncated"))

    total = None
    count_query = _count_cypher(widget, profile, params)
    if count_query:
        cnt = await session.call("ontology_graph_cypher", query=count_query,
                                 params=_json(bound))
        if not cnt.get("error") and cnt.get("rows"):
            total = cnt["rows"][0].get("c")
    return rows, truncated, total


def _json(payload: dict) -> str:
    import json
    return json.dumps(payload, ensure_ascii=False, default=str)


async def distinct_values(class_name: str, property_name: str,
                          schema_name: str | None = None, limit: int = 50) -> dict:
    """필터가 고를 수 있는 값. 카디널리티가 크면 상위 N 만 주고 그 사실을 밝힌다."""

    client = get_client()
    graph_map = await fetch_map(client)
    profile = await build_profile(class_name, schema_name, client=client,
                                  graph_map=graph_map)
    prop = profile.get(property_name)
    if prop is None:
        raise KeyError(f"'{class_name}' 에 '{property_name}' 속성이 없습니다.")

    widget = WidgetSpec(id="__values", class_name=class_name,
                        schema_name=profile.schema_name, widget_kind="table",
                        dimensions=[property_name])
    async with client.session() as s:
        if profile.binding_kind == "virtual":
            column = prop.column or property_name
            src = profile.source or {}
            table = f"{src.get('schema')}.{src.get('table')}" if src.get("schema") \
                else src.get("table")
            out = await s.call("ontology_query_datasource_sql",
                               sql=f"SELECT DISTINCT {column} FROM {table} ORDER BY {column}",
                               limit=limit)
            rows = out.get("rows") or []
            values = [list(r.values())[0] for r in rows]
        else:
            out = await s.call(
                "ontology_graph_cypher",
                query=(f"MATCH (n:_Entity:{widget.class_name}) "
                       f"WITH DISTINCT n.{property_name} AS v "
                       f"WHERE v IS NOT NULL RETURN v ORDER BY v"))
            values = [r.get("v") for r in (out.get("rows") or [])]

    return {"class_name": class_name, "property": property_name,
            "type": prop.type, "role": prop.role,
            "values": values,
            "truncated": len(values) >= limit,
            "distinct_count": prop.distinct_count}


async def filter_applicability(source_class: str, property_name: str,
                               class_names: list[str]) -> dict:
    """대시보드에 올라온 클래스들에 이 필터가 걸리는지."""

    client = get_client()
    graph_map = await fetch_map(client)
    by_name = {c["class_name"]: set(c.get("property_names") or [])
               for c in (graph_map.get("classes") or [])}
    targets = {name: by_name.get(name, set()) for name in class_names}
    resolved = linkage.applicability(source_class, property_name, targets, graph_map)
    return {
        "source": f"{source_class}.{property_name}",
        "applies_to": {k: v for k, v in resolved.items() if v},
        "not_applicable": [k for k, v in resolved.items() if not v],
    }
