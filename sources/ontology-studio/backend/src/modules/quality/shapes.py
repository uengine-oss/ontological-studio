"""2단계 — 시맨틱 그래프 계층 검증 (SHACL 부분집합).

스키마에서 Shape 를 **자동 생성**하고(스키마가 바뀌면 같이 바뀐다), 사용자 규칙을 덧붙인다.
각 Shape 는 읽기 전용 Cypher 로 컴파일해 Bolt 로 돌린다 — Neo4j·ontological-db 공통 경로다.
ontological 이 피하라는 `properties(n)`, `n[k]`, `db.schema.*` 는 쓰지 않고 속성명을 명시한다.

| Shape | 근거 | 위반 코드 |
|---|---|---|
| min_count (속성) | 클래스 속성의 `required: true` | SHAPE_MIN_COUNT |
| datatype | 클래스 속성의 `type` | SHAPE_DATATYPE |
| max_count (관계) | 규칙 `{kind: max_count, class, predicate, max}` | SHAPE_MAX_COUNT |
| min_rel (관계) | 규칙 `{kind: min_rel, class, predicate, min}` | SHAPE_MIN_REL |
| disjoint | 규칙 `{kind: disjoint, classes: [A, B]}` | SHAPE_DISJOINT |

ontological 의 SHACL(spec 006 T019)이 구현되면 관리 API 로 위임할 자리다.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import codes, gate, ingest_gate, store

KINDS = {"min_count", "datatype", "max_count", "min_rel", "disjoint"}
_SKIP_TYPES = {"", "string", "str", "text", "any", "unknown"}


def generate(schema: dict, rules: list[dict] | None = None) -> list[dict]:
    shapes: list[dict] = []
    for cls in schema.get("classes") or []:
        name = cls["class_name"]
        for prop in cls.get("properties") or []:
            if not isinstance(prop, dict) or not prop.get("name") or prop.get("virtual"):
                continue
            if prop.get("required"):
                shapes.append({"id": f"{name}.{prop['name']}:min_count", "kind": "min_count",
                               "class": name, "property": prop["name"], "origin": "schema"})
            if str(prop.get("type") or "").lower() not in _SKIP_TYPES:
                shapes.append({"id": f"{name}.{prop['name']}:datatype", "kind": "datatype",
                               "class": name, "property": prop["name"],
                               "datatype": prop["type"], "origin": "schema"})
    for rule in rules or []:
        kind = rule.get("kind")
        if kind not in KINDS:
            continue
        rid = rule.get("id") or kind
        shapes.append({**rule, "id": f"rule:{rid}", "origin": "rule"})
    return shapes


def _q(name: str) -> str:
    if not gate.valid_name(name or ""):
        raise ValueError(f"이름으로 쓸 수 없습니다: {name!r}")
    return f"`{name}`"


_RET = ("RETURN elementId(n) AS eid, n._source_id AS key, n.name AS name, "
        "n._source_system AS source_system")


def compile_shape(shape: dict) -> tuple[str, dict]:
    """(읽기 전용 Cypher, 파라미터). 결과 행 하나가 위반 노드 하나다."""

    kind = shape["kind"]
    cls = _q(shape.get("class") or "") if kind != "disjoint" else ""
    if kind == "min_count":
        query = (f"MATCH (n:_Entity:{cls}) WHERE n.{_q(shape['property'])} IS NULL "
                 f"{_RET} LIMIT 500")
        return query, {}
    if kind == "datatype":
        # 타입 판정은 파이썬(gate.datatype_ok)에서 한다 — Cypher 타입 함수는 백엔드마다 다르다.
        prop = _q(shape["property"])
        query = (f"MATCH (n:_Entity:{cls}) WHERE n.{prop} IS NOT NULL "
                 f"{_RET}, n.{prop} AS value LIMIT 2000")
        return query, {}
    if kind == "max_count":
        query = (f"MATCH (n:_Entity:{cls})-[r:{_q(shape['predicate'])}]->() "
                 f"WITH n, count(r) AS c WHERE c > $limit {_RET}, c AS observed LIMIT 500")
        return query, {"limit": int(shape["max"])}
    if kind == "min_rel":
        # 패턴 술어(WHERE NOT (n)-->()) 대신 OPTIONAL MATCH + count — 두 백엔드에서 같다.
        query = (f"MATCH (n:_Entity:{cls}) "
                 f"OPTIONAL MATCH (n)-[r:{_q(shape['predicate'])}]->() "
                 f"WITH n, count(r) AS c WHERE c < $limit {_RET}, c AS observed LIMIT 500")
        return query, {"limit": int(shape.get("min", 1))}
    if kind == "disjoint":
        a, b = shape["classes"][:2]
        return f"MATCH (n:_Entity:{_q(a)}:{_q(b)}) {_RET} LIMIT 500", {}
    raise ValueError(f"알 수 없는 shape: {kind}")


CODE = {"min_count": codes.SHAPE_MIN_COUNT, "datatype": codes.SHAPE_DATATYPE,
        "max_count": codes.SHAPE_MAX_COUNT, "min_rel": codes.SHAPE_MIN_REL,
        "disjoint": codes.SHAPE_DISJOINT}


def describe_shape(shape: dict) -> str:
    kind = shape["kind"]
    if kind == "min_count":
        return f"{shape['class']}.{shape['property']} 필수"
    if kind == "datatype":
        return f"{shape['class']}.{shape['property']} : {shape['datatype']}"
    if kind == "max_count":
        return f"{shape['class']} -{shape['predicate']}-> 최대 {shape['max']}"
    if kind == "min_rel":
        return f"{shape['class']} -{shape['predicate']}-> 최소 {shape.get('min', 1)}"
    return f"{' ⊥ '.join(shape['classes'][:2])} 배타"


def check(shape: dict, read: Callable[[str, dict], list[dict]]) -> list[dict]:
    query, params = compile_shape(shape)
    rows = read(query, params)
    if shape["kind"] == "datatype":
        rows = [r for r in rows if not gate.datatype_ok(r.get("value"), shape["datatype"])]
    return rows


def run(schema_id: str, *, read: Callable[[str, dict], list[dict]] | None = None) -> dict:
    """모든 Shape 를 돌리고 위반 노드를 DLQ(stage=shape)로 보낸다. 해소된 항목은 닫는다."""

    from ..agent_session import session_store

    read = read or ingest_gate._read
    schema = session_store.get_schema(schema_id) or {}
    shapes = generate(schema, store.list_rules(schema_id, layer="shape"))
    results, still_open = [], set()
    for shape in shapes:
        try:
            rows = check(shape, read)
        except Exception as exc:  # noqa: BLE001 — Shape 하나의 실패가 나머지를 막지 않는다
            results.append({"shape": shape, "error": str(exc)[:200], "violations": 0})
            continue
        counted = 0
        for row in rows:
            marker = f"shape:{shape['id']}:{row.get('key')}"
            still_open.add(marker)
            detail = describe_shape(shape)
            if "observed" in row:
                detail += f" — 현재 {row['observed']}"
            if "value" in row:
                detail += f" — 값 '{row['value']}'"
            counted += bool(store.add_dlq(
                          schema_id, stage="shape", reason_code=CODE[shape["kind"]],
                          payload={"source": "shape", "shape": shape, "node": {
                              k: row.get(k) for k in ("key", "name", "source_system")},
                              **({"value": row["value"]} if "value" in row else {})},
                          detail=detail, source_ref=str(row.get("key") or ""),
                          candidate_id=marker, respect_discard=True))
        results.append({"shape": shape, "description": describe_shape(shape),
                        "violations": counted,
                        "samples": [{k: r.get(k) for k in ("key", "name", "value", "observed")
                                     if k in r} for r in rows[:5]]})
    resolved = 0
    for item in store.list_dlq(schema_id, status="open", limit=5000):
        if item["stage"] == "shape" and item["candidate_id"] not in still_open:
            store.mark_dlq(item["id"], status="redriven", detail="재검증에서 해소됨")
            resolved += 1
    report: dict[str, Any] = {"shapes": len(shapes),
                              "violations": sum(r["violations"] for r in results),
                              "resolved": resolved, "results": results}
    store.save_report(schema_id, "shape", "", report)
    return report


def redrive_item(item: dict, read=None) -> dict:
    """형상 위반은 데이터가 고쳐졌는지 **다시 검사**하는 것이 재처리다."""

    read = read or ingest_gate._read
    payload = item["payload"] or {}
    shape = payload["shape"]
    store.mark_dlq(item["id"], attempted=True)
    keys = {r.get("key") for r in check(shape, read)}
    if (payload.get("node") or {}).get("key") in keys:
        return {"id": item["id"], "outcome": "still_failing"}
    store.mark_dlq(item["id"], status="redriven", detail="재검증에서 해소됨")
    return {"id": item["id"], "outcome": "resolved"}
