"""한 번에 점검 — 형상 검증 · 고립 노드 · 식별자 해소 · 누락 보정 제안.

화면(보류함의 '지금 점검하기')과 빌드 스킬의 검수 단계(`quality_checkup` 도구)가 **같은 함수**를
부른다. 두 경로가 다른 점검을 하면 화면에서 본 숫자와 에이전트가 보고한 숫자가 어긋난다.
"""

from __future__ import annotations

from typing import Any

from . import identity, imputation, lint, shapes, store


def run(schema_id: str) -> dict[str, Any]:
    shape = shapes.run(schema_id)
    orphan = lint.run(schema_id)
    ident = identity.run(schema_id)
    impute = imputation.run(schema_id)
    by_kind: dict[str, int] = {}
    for result in shape["results"]:
        kind = result["shape"]["kind"]
        by_kind[kind] = by_kind.get(kind, 0) + result["violations"]
    report = {
        "missing_values": by_kind.get("min_count", 0),
        "wrong_format": by_kind.get("datatype", 0),
        "link_rules": by_kind.get("max_count", 0) + by_kind.get("min_rel", 0)
        + by_kind.get("disjoint", 0),
        "resolved": shape["resolved"] + orphan["resolved"],
        "unlinked": orphan["orphans"],
        "same_entity_linked": ident["auto_linked"],
        "same_entity_to_confirm": ident["proposals"],
        "value_conflicts": ident["conflicts"],
        "suggestions": impute["pending"],
    }
    store.save_report(schema_id, "checkup", "", report)
    return {**report, "details": {"shapes": shape, "lint": orphan, "identity": ident,
                                  "impute": impute}}


def review_status(schema_id: str) -> dict[str, Any]:
    """빌드 보고서·검수 탭 배지가 쓰는 요약 — 사람이 판단할 것이 몇 건인가."""

    counts = store.candidate_counts(schema_id)
    pending = sum(per.get("pending", 0) for per in counts.values())
    in_graph = sum(per.get(s, 0) for per in counts.values()
                   for s in ("auto_ingested", "approved", "edited"))
    held = store.dlq_counts(schema_id)
    return {"schema_id": schema_id, "to_review": pending, "held": sum(held.values()),
            "held_by_reason": held, "in_graph": in_graph,
            "pending_by_kind": {k: v.get("pending", 0) for k, v in counts.items() if v.get("pending")}}
