"""2단계 — 고립 노드(Orphan) 린팅과 관계 재추출 큐.

스키마 클래스의 `_Entity` 중 관계가 하나도 없는 노드를 찾아 DLQ(ORPHAN_NODE)로 보낸다.
재처리 = 그 엔터티를 언급한 원문(후보의 근거 텍스트)을 다시 추출해 관계를 찾는 것이다.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from . import codes, ingest_gate, store

_SKIP = {"SAME_AS"}  # 동일 개체 링크만 있는 노드도 의미 관계는 없다


def find_orphans(schema: dict, read: Callable[[str, dict], list[dict]]) -> list[dict]:
    out = []
    for cls in schema.get("classes") or []:
        name = cls["class_name"]
        if cls.get("binding_kind") == "virtual" or not ingest_gate.valid_name(name):
            continue
        rows = read(
            f"MATCH (n:_Entity:`{name}`) OPTIONAL MATCH (n)-[r]-() "
            "WITH n, [x IN collect(type(r)) WHERE x IS NOT NULL AND NOT x IN $skip] AS rels "
            "WHERE size(rels) = 0 "
            "RETURN n._source_id AS key, n.name AS name, n._source_system AS source_system "
            "LIMIT 500", {"skip": sorted(_SKIP)})
        out.extend({**row, "class": name} for row in rows)
    return out


def run(schema_id: str, *, read=None) -> dict:
    from ..agent_session import session_store

    read = read or ingest_gate._read
    schema = session_store.get_schema(schema_id) or {}
    orphans = find_orphans(schema, read)
    current = set()
    counted = 0
    for node in orphans:
        marker = f"orphan:{node['key']}"
        current.add(marker)
        counted += bool(store.add_dlq(schema_id, stage="lint", reason_code=codes.ORPHAN_NODE,
                      payload={"source": "lint", "node": node},
                      detail=f"{node['class']} '{node.get('name')}' — 관계 없음, 관계 재추출 대상",
                      source_ref=str(node["key"]), candidate_id=marker,
                      respect_discard=True))
    resolved = 0
    for item in store.list_dlq(schema_id, status="open", limit=5000):
        if item["stage"] == "lint" and item["candidate_id"] not in current:
            store.mark_dlq(item["id"], status="redriven", detail="관계가 생겨 해소됨")
            resolved += 1
    report = {"orphans": counted, "resolved": resolved,
              "samples": orphans[:10]}
    store.save_report(schema_id, "lint", "", report)
    return report


def evidence_texts(schema_id: str, name: str, limit: int = 3) -> list[tuple[str, str]]:
    """그 엔터티를 언급한 원문 (문서명, 텍스트). 후보 테이블의 근거에서 찾는다."""

    seen, out = set(), []
    for cand in store.list_candidates(schema_id, status="", limit=2000):
        for ev in cand.get("evidence") or []:
            text = ev.get("text") or ""
            doc = ev.get("doc") or "document"
            if name and name in text and ev.get("row") is None and text not in seen:
                seen.add(text)
                out.append((doc, text))
                if len(out) >= limit:
                    return out
    return out


def redrive_item(item: dict, *, extract=None, read=None) -> dict[str, Any]:
    from ..agent_session import session_store

    read = read or ingest_gate._read
    node = (item["payload"] or {}).get("node") or {}
    store.mark_dlq(item["id"], attempted=True)
    texts = evidence_texts(item["schema_id"], node.get("name") or "")
    if not texts:
        return {"id": item["id"], "outcome": "still_failing",
                "detail": "이 엔터티를 언급한 원문이 없습니다 — 문서를 추가하세요"}
    if extract is None:
        from .extraction import run_extraction as extract
    runs = [extract(item["schema_id"], text, doc=doc, actor="studio:lint", max_chunks=5)
            for doc, text in texts]
    schema = session_store.get_schema(item["schema_id"]) or {}
    still = {o["key"] for o in find_orphans(schema, read)}
    pending = sum(r["pending"] for r in runs)
    if node.get("key") in still and pending:
        # 새로 찾은 관계가 검수 큐에 있다 — 이 항목의 일은 끝났다. 승인되면 다음 린팅에서 해소된다.
        store.mark_dlq(item["id"], status="redriven",
                       detail=f"재추출 → 관계 후보 {pending}건 검수 대기")
        return {"id": item["id"], "outcome": "queued_for_review", "pending": pending}
    if node.get("key") in still:
        return {"id": item["id"], "outcome": "still_failing",
                "detail": f"재추출 {len(runs)}회 — 관계를 찾지 못함"}
    store.mark_dlq(item["id"], status="redriven", detail="재추출로 관계가 생김")
    return {"id": item["id"], "outcome": "reextracted"}
