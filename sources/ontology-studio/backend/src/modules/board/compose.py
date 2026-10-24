"""발행된 온톨로지 하나에서 대시보드를 **처음부터** 구성한다.

빈 캔버스는 진입 장벽이다. 그런데 모델을 만든 사람은 이미 무엇을 보고 싶은지를
`golden_questions` 로 적어 뒀다 — 그것을 버리고 다시 조립하게 할 이유가 없다.

**분업이 이 파일의 요점이다** (AD-13).

    에이전트  : 어떤 클래스를 · 어떤 순서로 · 무슨 제목으로
    엔진      : 위젯 종류 · 축 · 지표 · 시간 입도
    결정적 코드: 배치 · 전역 필터 후보

에이전트가 위젯 종류를 정하지 않는다. 자연어 편집에서 이미 겪었다 — 도구를 못 쓰자 스스로
`table` 을 골랐고 결정성이 거기서 깨졌다. 여기서는 애초에 **클래스 이름만 받는다.**

에이전트를 못 쓰면(키 없음·CLI 없음) 결정적 순서로 폴백한다. 자동 구성이 에이전트 가용성에
걸려 실패하면 안 된다 (FR-112).
"""

from __future__ import annotations

import json
from typing import Any

from .models import DashboardSpec, GlobalFilter, Layout, WidgetSpec

#: 한 화면에 이보다 많으면 아무것도 안 읽힌다.
MAX_WIDGETS = 8

#: 전역 필터로 제안할 최소 적용 범위. 하나짜리는 그 위젯의 필터지 전역이 아니다.
MIN_FILTER_SCOPE = 2

#: 결정적 폴백의 우선순위. 사람은 "무엇이 지금 어떤가" 를 먼저 본다.
_RULE_PRIORITY = {
    "O1": 0,   # 시계열 관측
    "O4": 1, "O5": 1, "O6": 1,   # 공간
    "O2": 2, "O8": 2,            # 분포·매트릭스
    "O3": 3,                     # 계층
    "R6": 4, "R7": 4, "R10": 4, "R11": 4,
    "O7": 5, "O9": 5,
    "O10": 9,  # 표 폴백은 맨 뒤
}


def _order_key(entry: dict) -> tuple:
    rule = entry["widget"].rule
    rows = entry["profile"].data_row_count or 0
    return (_RULE_PRIORITY.get(rule, 6), -rows, entry["widget"].class_name)


async def _recommend_all(schema_name: str | None, emit):
    """모델의 클래스를 하나씩 프로파일링하고 추천한다. 진행을 흘린다."""

    from . import service
    from .profile import build_profile, fetch_map
    from .widget_map import Guard, recommend

    graph_map = await fetch_map()
    classes = [c for c in (graph_map.get("classes") or [])
               if schema_name is None or c.get("schema_name") == schema_name]
    if not classes:
        return graph_map, [], [{"class_name": "*", "reason": "발행된 클래스가 없습니다."}]

    expansion = bool((await service.health()).get("datasource_expansion"))
    self_refs = {r.get("from_class") for r in (graph_map.get("relationships") or [])
                 if r.get("from_class") == r.get("to_class")}

    made, skipped = [], []
    for entry in classes:
        name = entry["class_name"]
        await emit("tool_start", {"name": "widget_recommend", "args": {"class_name": name}})
        try:
            profile = await build_profile(name, entry.get("schema_name"),
                                          graph_map=graph_map)
            widget, _ = recommend(profile, self_ref=name in self_refs,
                                  expansion_enabled=expansion)
        except Guard as guard:
            skipped.append({"class_name": name, "guard": guard.code,
                            "reason": guard.message})
            await emit("tool_result", {"content": f"{name}: 건너뜀 — {guard.message}"})
            continue
        except Exception as exc:  # noqa: BLE001 - 한 클래스가 실패해도 나머지는 만든다
            skipped.append({"class_name": name, "reason": str(exc)[:160]})
            await emit("tool_result", {"content": f"{name}: 실패 — {str(exc)[:100]}"})
            continue
        made.append({"widget": widget, "profile": profile, "entry": entry})
        await emit("tool_result",
                   {"content": f"{name} → {widget.widget_kind} ({widget.rule})"})
    return graph_map, made, skipped


async def _agent_selection(model: dict, made: list, emit) -> dict | None:
    """에이전트에게 **선택과 순서와 제목**만 묻는다. 실패하면 None."""

    from . import ask as ask_module

    catalog = [{
        "class_name": m["widget"].class_name,
        "display": (m["entry"].get("description") or "").split(" — ")[0]
                   or m["widget"].class_name,
        "rows": m["profile"].data_row_count,
        "properties": [p.name for p in m["profile"].properties][:12],
    } for m in made]

    contract = (
        '{"title": "대시보드 제목", '
        '"widgets": [{"class_name": "…", "title": "위젯 제목"}], '
        '"note": "왜 이렇게 골랐는지 한 문장"}\n'
        f"widgets 는 최대 {MAX_WIDGETS}개. 목록에 있는 class_name 만 씁니다. "
        "위젯 종류는 적지 마세요 — 엔진이 정합니다."
    )
    user = (
        "[모델]\n" + json.dumps({
            "name": model.get("name"), "intent": model.get("intent"),
            "golden_questions": _loads(model.get("golden_questions")),
        }, ensure_ascii=False, indent=1)
        + "\n\n[담을 수 있는 클래스]\n"
        + json.dumps(catalog, ensure_ascii=False, indent=1)[:5000]
        + "\n\n[응답 형식]\n" + contract
    )

    try:
        system = ask_module.load_compose_skill()
    except Exception as exc:  # noqa: BLE001
        await emit("error", {"message": f"스킬을 읽지 못했습니다: {exc}"})
        return None

    raw = ""
    try:
        backend = (ask_module.get_settings().agent_backend or "").strip().lower()
        if backend == "deepagents":
            raw = ask_module._call_openai(system, user)
        else:
            for kind, payload in ask_module.stream_cli(system, user):
                if kind == "final":
                    raw = payload["text"]
                else:
                    await emit(kind, payload)
    except ask_module.AskUnavailable as exc:
        # 폴백은 실패가 아니다. 왜 결정적 순서로 갔는지만 알린다.
        await emit("token", {"text": f"에이전트를 쓸 수 없어 결정적 순서로 채웁니다. ({exc})"})
        return None

    parsed = ask_module._extract_json(raw)
    if not parsed or not isinstance(parsed.get("widgets"), list):
        await emit("token", {"text": "에이전트 응답에서 선택을 읽지 못해 결정적 순서로 채웁니다."})
        return None
    return parsed


def _loads(raw: Any) -> Any:
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return raw
    return raw


def propose_filters(made: list, graph_map: dict) -> list[GlobalFilter]:
    """여러 위젯에 닿는 속성을 전역 필터로 제안한다.

    **하나짜리는 제안하지 않는다** — 그것은 그 위젯의 필터지 전역이 아니다 (FR-114).
    """

    from . import linkage

    targets = {m["widget"].class_name: {p.name for p in m["profile"].properties}
               for m in made}
    seen: set[tuple[str, str]] = set()
    out: list[GlobalFilter] = []

    for m in made:
        cls = m["widget"].class_name
        for prop in m["profile"].properties:
            if prop.role not in ("temporal", "categorical"):
                continue
            k = prop.distinct_count
            if prop.role == "categorical" and (k is None or k < 2 or k > 50):
                continue
            key = (prop.name, prop.role)
            if key in seen:
                continue
            resolved = linkage.applicability(cls, prop.name, targets, graph_map)
            scope = sum(1 for v in resolved.values() if v)
            if scope < MIN_FILTER_SCOPE:
                continue
            seen.add(key)
            out.append(GlobalFilter(
                id=f"gf_{len(out) + 1}",
                kind="time" if prop.role == "temporal" else "category",
                label=prop.name, source_class=cls, property=prop.name,
                op="between" if prop.role == "temporal" else "eq",
            ))
    return out[:3]


async def compose(schema_name: str | None = None, *, use_agent: bool = True, emit=None):
    """모델 하나 → `DashboardSpec`. 진행을 `emit` 으로 흘린다."""

    async def _noop(kind, payload):
        return None

    emit = emit or _noop

    from .profile import fetch_map

    graph_map, made, skipped = await _recommend_all(schema_name, emit)
    if not made:
        # 빈 대시보드를 만들지 않는다. 왜 못 만들었는지가 답이다 (FR-116).
        return None, skipped, "위젯을 하나도 만들지 못했습니다."

    models = graph_map.get("models") or []
    model = next((m for m in models if schema_name is None or m.get("name") == schema_name),
                 models[0] if models else {})

    made.sort(key=_order_key)
    chosen = made[:MAX_WIDGETS]
    title = f"{model.get('name') or '온톨로지'} 대시보드"
    note = ""

    if use_agent:
        picked = await _agent_selection(model, made, emit)
        if picked:
            by_name = {m["widget"].class_name: m for m in made}
            ordered, titles = [], {}
            for item in picked["widgets"][:MAX_WIDGETS]:
                m = by_name.get((item or {}).get("class_name"))
                if m and m not in ordered:
                    ordered.append(m)
                    if item.get("title"):
                        titles[m["widget"].class_name] = item["title"]
            if ordered:
                chosen = ordered
                title = picked.get("title") or title
                note = picked.get("note") or ""
                for m in chosen:
                    t = titles.get(m["widget"].class_name)
                    if t:
                        m["widget"].title = t

    widgets: list[WidgetSpec] = []
    for i, m in enumerate(chosen):
        w = m["widget"]
        w.layout = Layout(x=(i % 2) * 6, y=(i // 2) * 2, w=6, h=2)
        widgets.append(w)

    spec = DashboardSpec(
        name=title,
        description=note,
        model={"schema_id": model.get("schema_id"), "schema_name": model.get("name")},
        widgets=widgets,
        global_filters=propose_filters(chosen, graph_map),
    )
    del fetch_map
    return spec, skipped, note
