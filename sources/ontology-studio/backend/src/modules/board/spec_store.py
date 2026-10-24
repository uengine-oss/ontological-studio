"""`DashboardSpec` 의 검증·저장·열기·패치.

**쓰기는 여기에만 있다.** MCP 표면은 읽기 전용을 보장하므로 대시보드 저장을 거기 올리지
않는다 — spec 004 FR-013 이 *"읽기 전용 검색 서버의 보안 경계를 넓히면 안 된다"* 고 못박았다.

저장물은 **자격증명 없는 텍스트**다 (spec 009 의 원칙 재사용). 질의문도 담지 않는다 —
Cypher 도 SQL 도 조회 시점에 만든다.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import WIDGET_KINDS, DashboardSpec, WidgetSpec

#: 저장물에 절대 있으면 안 되는 키. 이름만 봐도 자격증명인 것들.
FORBIDDEN_KEYS = ("password", "passwd", "secret", "token", "host", "port", "user", "username")

#: 질의문이 새어 들어갔는지 보는 신호.
_QUERY_PAT = re.compile(r"\b(SELECT|MATCH|MERGE|INSERT|UPDATE|DELETE)\b\s", re.IGNORECASE)


class SpecInvalid(ValueError):
    def __init__(self, errors: list[dict]) -> None:
        super().__init__(f"{len(errors)}건의 문제가 있습니다.")
        self.errors = errors


def storage_dir() -> Path:
    raw = os.environ.get("BOARD_STORAGE_DIR", "").strip()
    base = Path(raw) if raw else Path(__file__).resolve().parents[3] / "data" / "boards"
    base.mkdir(parents=True, exist_ok=True)
    return base


# ---------------------------------------------------------------------------
# 불변식
# ---------------------------------------------------------------------------

def _walk(node: Any, path: str = "$"):
    yield path, node
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _walk(value, f"{path}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _walk(value, f"{path}[{i}]")


def validate(spec: DashboardSpec) -> list[dict]:
    """저장·열기 양쪽에서 돈다. 하나라도 어기면 저장하지 않는다."""

    errors: list[dict] = []
    payload = spec.model_dump()

    for path, node in _walk(payload):
        if isinstance(node, dict):
            for key in node:
                if key.lower() in FORBIDDEN_KEYS:
                    errors.append({"path": f"{path}.{key}",
                                   "reason": f"'{key}' 는 자격증명 계열 키라 저장할 수 없습니다."})
        if isinstance(node, str) and _QUERY_PAT.search(node):
            errors.append({"path": path,
                           "reason": "질의문은 저장하지 않습니다. 조회 시점에 만듭니다."})

    seen: set[str] = set()
    for i, widget in enumerate(spec.widgets):
        where = f"$.widgets[{i}]"
        if widget.widget_kind not in WIDGET_KINDS:
            errors.append({"path": f"{where}.widget_kind",
                           "reason": f"알 수 없는 위젯 종류입니다: {widget.widget_kind}"})
        if widget.id in seen:
            errors.append({"path": f"{where}.id", "reason": f"위젯 id 가 중복입니다: {widget.id}"})
        seen.add(widget.id)
        for j, f in enumerate(widget.filters):
            if f.param_key not in spec.params:
                errors.append({"path": f"{where}.filters[{j}].param_key",
                               "reason": f"'{f.param_key}' 가 params 에 없습니다."})
    return errors


# ---------------------------------------------------------------------------
# 저장 · 열기
# ---------------------------------------------------------------------------

def storage_key(dashboard_id: str) -> str:
    """파일명으로 쓰는 안전한 키. 프론트가 같은 값으로 다시 열어야 하므로 노출한다."""

    return re.sub(r"[^A-Za-z0-9_가-힣-]", "_", dashboard_id or "")[:80]


def _path_for(dashboard_id: str) -> Path:
    safe = storage_key(dashboard_id)
    if not safe:
        raise SpecInvalid([{"path": "$.id", "reason": "대시보드 id 가 비어 있습니다."}])
    return storage_dir() / f"{safe}.json"


def save(dashboard_id: str, spec: DashboardSpec) -> DashboardSpec:
    errors = validate(spec)
    if errors:
        raise SpecInvalid(errors)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    spec.updated_at = now
    spec.created_at = spec.created_at or now
    _path_for(dashboard_id).write_text(
        json.dumps(spec.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
    return spec


def load(dashboard_id: str) -> DashboardSpec:
    path = _path_for(dashboard_id)
    if not path.exists():
        raise FileNotFoundError(f"대시보드 '{dashboard_id}' 가 없습니다.")
    return DashboardSpec(**json.loads(path.read_text(encoding="utf-8")))


def listing() -> list[dict]:
    out = []
    for path in sorted(storage_dir().glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        out.append({"id": path.stem, "name": data.get("name") or path.stem,
                    "widgets": len(data.get("widgets") or []),
                    "updated_at": data.get("updated_at", "")})
    return out


def delete(dashboard_id: str) -> bool:
    path = _path_for(dashboard_id)
    if path.exists():
        path.unlink()
        return True
    return False


# ---------------------------------------------------------------------------
# 열 때의 해소 — 하나가 깨져도 나머지는 연다
# ---------------------------------------------------------------------------

def resolve(spec: DashboardSpec, graph_map: dict, *,
            expansion_enabled: bool = True) -> list[dict]:
    """위젯마다 그릴 수 있는지 판정한다.

    009 의 전부-또는-전무(FR-020)와 다르다. 저쪽은 *모델*을 적용하는 것이라 반쯤 적용되면
    온톨로지가 깨진다. 여기는 *보기*라서 반쯤 그려도 아무것도 깨지지 않고, 오히려 전부
    막으면 사용자가 무엇이 문제인지 못 본다.
    """

    by_name: dict[str, list[dict]] = {}
    for c in graph_map.get("classes") or []:
        by_name.setdefault(c["class_name"], []).append(c)

    out = []
    for widget in spec.widgets:
        entry = {"widget_id": widget.id, "class_name": widget.class_name, "status": "ok"}
        candidates = by_name.get(widget.class_name) or []
        if widget.schema_name:
            narrowed = [c for c in candidates if c.get("schema_name") == widget.schema_name]
            candidates = narrowed or candidates
        if not candidates:
            entry.update(status="missing_class",
                         reason=f"'{widget.class_name}' 이 발행된 온톨로지에 없습니다.")
        elif len(candidates) > 1:
            entry.update(status="ambiguous_class",
                         reason=f"'{widget.class_name}' 이 여러 그룹에 있습니다.",
                         schema_names=sorted({c.get("schema_name") or "" for c in candidates}))
        else:
            cls = candidates[0]
            if cls.get("binding_kind") == "virtual" and not expansion_enabled:
                entry.update(status="expansion_disabled",
                             reason="데이터소스 확장이 꺼져 있어 이 클래스를 읽을 수 없습니다.")
            else:
                known = set(cls.get("property_names") or [])
                used = set(widget.dimensions) | {m.property for m in widget.measures
                                                 if m.property != "*"}
                missing = sorted(used - known) if known else []
                if missing:
                    entry.update(status="missing_property",
                                 reason=f"속성이 없습니다: {', '.join(missing)}")
        out.append(entry)
    return out


# ---------------------------------------------------------------------------
# 패치 — 기본이 dry_run 이다
# ---------------------------------------------------------------------------

def apply_patch(spec: DashboardSpec, patch: list[dict], graph_map: dict) -> dict:
    """`{op, widget_id, field, value}` 목록을 적용한다. 임의 코드가 아니다.

    적용 전에 **반드시** diff 를 낸다 (FR-052). 검증에 걸리면 아무것도 바꾸지 않는다.
    """

    draft = spec.model_copy(deep=True)
    diff, errors = [], []
    by_id = {w.id: w for w in draft.widgets}
    known_classes = {c["class_name"]: c for c in (graph_map.get("classes") or [])}

    for i, op in enumerate(patch):
        where = f"$.patch[{i}]"
        action = (op.get("op") or "set").lower()

        if action == "remove":
            target = by_id.pop(op.get("widget_id", ""), None)
            if target is None:
                errors.append({"path": where, "reason": "그 id 의 위젯이 없습니다."})
                continue
            draft.widgets = [w for w in draft.widgets if w.id != target.id]
            diff.append({"op": "remove", "widget_id": target.id})
            continue

        # `add` 는 두 가지로 읽힌다 — 위젯을 더하거나, 목록 필드에 값을 더하거나.
        # `field` 가 있으면 후자다. 모델이 `{"op":"add","field":"dimensions",
        # "value":"plant_type"}` 를 낸 것을 실측했고, 그것이 자연스러운 표현이다.
        if action in ("add", "append") and not op.get("field"):
            try:
                widget = WidgetSpec(**(op.get("value") or {}))
            except Exception as exc:  # noqa: BLE001
                errors.append({"path": f"{where}.value", "reason": f"위젯 형식이 아닙니다: {exc}"})
                continue
            draft.widgets.append(widget)
            by_id[widget.id] = widget
            diff.append({"op": "add", "widget_id": widget.id,
                         "widget_kind": widget.widget_kind})
            continue

        target = by_id.get(op.get("widget_id", ""))
        if target is None:
            errors.append({"path": where, "reason": "그 id 의 위젯이 없습니다."})
            continue
        field, value = op.get("field"), op.get("value")
        if field not in WidgetSpec.model_fields:
            errors.append({"path": f"{where}.field", "reason": f"없는 필드입니다: {field}"})
            continue
        before = getattr(target, field)
        if action in ("add", "append"):
            if not isinstance(before, list):
                errors.append({"path": f"{where}.field",
                               "reason": f"'{field}' 는 목록이 아니라 값을 더할 수 없습니다."})
                continue
            value = [*before, *(value if isinstance(value, list) else [value])]
        try:
            setattr(target, field, value)
        except Exception as exc:  # noqa: BLE001
            # 대입 검증이 걸린 것이다. 사유를 그대로 전한다 — 어느 필드가 왜 안 되는지
            # 말해 주지 않으면 에이전트도 사용자도 고칠 수 없다.
            errors.append({"path": f"{where}.value", "reason": _readable(field, exc)})
            continue
        # 사람이 손댄 것과 같은 취급 — 자동 추천이 다시 덮지 않는다.
        target.pinned = True
        diff.append({"op": "set", "widget_id": target.id, "field": field,
                     "before": _plain(before), "after": _plain(value)})

    # 참조 무결성 — 없는 클래스·속성을 가리키면 거부한다.
    for widget in draft.widgets:
        cls = known_classes.get(widget.class_name)
        if cls is None:
            errors.append({"path": f"$.widgets[{widget.id}].class_name",
                           "reason": f"'{widget.class_name}' 이 발행된 온톨로지에 없습니다."})
            continue
        known = set(cls.get("property_names") or [])
        if not known:
            continue
        used = set(widget.dimensions) | {m.property for m in widget.measures
                                         if m.property != "*"}
        for missing in sorted(used - known):
            errors.append({"path": f"$.widgets[{widget.id}]",
                           "reason": f"'{widget.class_name}' 에 '{missing}' 속성이 없습니다."})

    errors.extend(validate(draft))
    return {"valid": not errors, "diff": diff, "errors": errors,
            "draft": draft.model_dump() if not errors else None}


def _readable(field: str, exc: Exception) -> str:
    """Pydantic 오류를 사람이 읽는 한 줄로."""

    text = str(exc)
    first = text.splitlines()[0] if text else "값이 올바르지 않습니다."
    return f"'{field}' 에 넣을 수 없는 값입니다: {first}"


def _plain(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value
