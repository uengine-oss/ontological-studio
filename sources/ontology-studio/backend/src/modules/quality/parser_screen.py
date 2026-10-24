"""정규식 파서 결과(`batch_ingest`) 선별.

파서 경로는 결정적이라 S_llm·S_ground 는 의미가 없다(항상 1). 대신 **구조 위반만** 걸러
DLQ 로 보낸다. 빌드 에이전트는 파싱한 클래스를 적재 뒤에 스키마로 등록하므로(데이터에서
스키마가 생긴다) 미등록 클래스는 막지 않는다 — 막으면 기존 구축 흐름이 깨진다.

막는 것:
- 노드 id 없음 → `ID_MISSING` (예전에는 `_source_id: ""` 하나로 전부 합쳐졌다)
- 라벨·관계 이름으로 못 쓰는 문자열 → `ONTO_INVALID_NAME`
- 양 끝 노드가 이번 묶음에도 그래프에도 없는 관계 → `REL_ENDPOINT_MISSING`
  (예전에는 MATCH 가 0건이어도 성공으로 셌다)
- 스키마에 **선언된** 관계의 정의역·공역 위반 → `ONTO_DOMAIN` / `ONTO_RANGE`
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from . import codes, gate, store


def enabled() -> bool:
    return os.environ.get("INGEST_GATE", "true").strip().lower() not in ("0", "false", "no")


def screen(nodes: list[dict], relationships: list[dict], schema: dict | None, *,
           existing_ids: Callable[[list[str]], set[str]] | None = None,
           source_ref: str = "batch_ingest") -> dict[str, Any]:
    view = gate.SchemaView(schema)
    schema_id = (schema or {}).get("id", "")
    rejected: list[dict] = []
    ok_nodes: list[dict] = []
    classes_by_id: dict[str, str] = {}

    for node in nodes:
        node_id = str(node.get("id") or "").strip()
        cls = str(node.get("class") or "").strip()
        reasons = []
        if not node_id:
            reasons.append(codes.ID_MISSING)
        if not cls:
            reasons.append(codes.ONTO_CLASS_UNKNOWN)
        elif not gate.valid_name(cls):
            reasons.append(codes.ONTO_INVALID_NAME)
        if reasons:
            rejected.append({"stage": "gate", "reasons": reasons, "payload": {"node": node}})
            continue
        classes_by_id[node_id] = cls
        ok_nodes.append(node)

    # 부모가 걸러졌으면 CONTAINS 는 매달릴 곳이 없다 — 자식은 남기되 parent 연결만 끊는다.
    for node in ok_nodes:
        parent = node.get("parent_id")
        if parent and parent not in classes_by_id:
            node.setdefault("_screen_notes", []).append("parent_missing")

    unknown_ids = {str(r.get(k) or "") for r in relationships for k in ("from_id", "to_id")}
    unknown_ids = {i for i in unknown_ids if i and i not in classes_by_id}
    graph_ids: set[str] = set()
    if unknown_ids and existing_ids:
        try:
            graph_ids = existing_ids(sorted(unknown_ids))
        except Exception:  # noqa: BLE001 — 못 보면 끝점 검사를 그래프 쪽은 통과시킨다
            graph_ids = set(unknown_ids)

    ok_rels: list[dict] = []
    for rel in relationships:
        from_id = str(rel.get("from_id") or "")
        to_id = str(rel.get("to_id") or "")
        rel_type = str(rel.get("type") or "RELATED_TO")
        reasons, notes = [], []
        if not gate.valid_name(rel_type):
            reasons.append(codes.ONTO_INVALID_NAME)
        for end in (from_id, to_id):
            if not end or (end not in classes_by_id and end not in graph_ids):
                reasons.append(codes.REL_ENDPOINT_MISSING)
                break
        if not reasons and rel_type in view.vocab:
            defs = view.vocab[rel_type]
            s_cls, o_cls = classes_by_id.get(from_id), classes_by_id.get(to_id)
            # 그래프에만 있는 끝점은 클래스를 모른다 — 아는 쪽만 검사한다.
            if s_cls and not any(d["from_class"] == s_cls for d in defs):
                reasons.append(codes.ONTO_DOMAIN)
                notes.append(f"{rel_type} 정의역 {sorted({d['from_class'] for d in defs})}, "
                             f"받은 값 {s_cls}")
            if o_cls and not any(d["to_class"] == o_cls for d in defs):
                reasons.append(codes.ONTO_RANGE)
                notes.append(f"{rel_type} 공역 {sorted({d['to_class'] for d in defs})}, "
                             f"받은 값 {o_cls}")
        if reasons:
            rejected.append({"stage": "gate", "reasons": list(dict.fromkeys(reasons)),
                             "payload": {"relationship": rel}, "detail": "; ".join(notes)})
            continue
        ok_rels.append(rel)

    dlq_ids = []
    if schema_id:
        for item in rejected:
            dlq_ids.append(store.add_dlq(
                schema_id, stage="gate", reason_code=item["reasons"][0],
                payload={**item["payload"], "source": "parser"}, reasons=item["reasons"],
                detail=item.get("detail", ""), source_ref=source_ref))
    by_reason: dict[str, int] = {}
    for item in rejected:
        by_reason[item["reasons"][0]] = by_reason.get(item["reasons"][0], 0) + 1
    return {"nodes": ok_nodes, "relationships": ok_rels, "rejected": len(rejected),
            "by_reason": by_reason, "dlq_ids": dlq_ids,
            "rejected_samples": [
                {"reasons": r["reasons"], **({"detail": r["detail"]} if r.get("detail") else {}),
                 **r["payload"]} for r in rejected[:5]]}
