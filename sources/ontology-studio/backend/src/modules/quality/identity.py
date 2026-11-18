"""3단계 — 식별자 해소 계층 (Entity Resolution).

여러 원천(ERP 마스터, 문서 추출 …)에 같은 개체가 다른 키로 들어온다. 이를 **하나로 덮어쓰지
않는다.** 각 노드는 자기 원천 키(`_source_system/_source_key`)와 속성을 그대로 갖고,
같은 개체라는 판단만 `SAME_AS` 엣지로 남긴다(owl:sameAs, Identity Preservation).

- 점수 ≥ identity_auto → SAME_AS 자동 (식별 속성 일치·정규화 이름 일치)
- identity_review ≤ 점수 < identity_auto → 검수 큐 (`SAME_AS_PROPOSAL`)
- 이어진 개체끼리 같은 속성의 값이 다르면 → DLQ(`ER_CONFLICT`). 값을 고르지 않는다. 사람이
  대표 값을 고르면 그 선택만 기록한다(그래프의 원천 값은 그대로).
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable
from typing import Any

from . import codes, gate, ingest_gate, pipeline, store
from .policy import QualityPolicy

DOC_SOURCE = "문서 추출"
_LEGAL = re.compile(r"\(주\)|㈜|주식회사|\(유\)|유한회사|co\.?,?\s*ltd\.?|inc\.?|corp\.?|corporation",
                    re.IGNORECASE)


def normalize_name(name: str) -> str:
    text = _LEGAL.sub("", name or "")
    return re.sub(r"[\s\-_.,·()\[\]]+", "", text).lower()


def identifier_props(cls: dict) -> list[str]:
    """식별 속성: 선언에 `identifier: true` 가 있거나 이름이 사업자번호·코드류인 것."""

    out = []
    for prop in cls.get("properties") or []:
        if not isinstance(prop, dict) or not prop.get("name"):
            continue
        if prop.get("identifier") or prop["name"] in ("biz_no", "business_no", "duns", "lei"):
            out.append(prop["name"])
    return out


def _declared(cls: dict) -> list[str]:
    return [p["name"] for p in cls.get("properties") or []
            if isinstance(p, dict) and p.get("name") and gate.valid_name(p["name"])]


def fetch_nodes(cls: dict, read: Callable[[str, dict], list[dict]]) -> list[dict]:
    name = cls["class_name"]
    props = _declared(cls)
    extra = "".join(f", n.`{p}` AS `p_{p}`" for p in props)
    rows = read(f"MATCH (n:_Entity:`{name}`) RETURN n._source_id AS key, n.name AS name, "
                f"n._source_system AS source_system{extra} LIMIT 5000", {})
    out = []
    for row in rows:
        out.append({"key": row["key"], "name": row.get("name") or "", "class": name,
                    "source_system": row.get("source_system") or DOC_SOURCE,
                    "props": {p: row.get(f"p_{p}") for p in props
                              if row.get(f"p_{p}") not in (None, "")}})
    return out


def pair_score(a: dict, b: dict, id_props: list[str]) -> tuple[float, str]:
    for prop in id_props:
        va, vb = a["props"].get(prop), b["props"].get(prop)
        if va not in (None, "") and vb not in (None, ""):
            same = re.sub(r"\D", "", str(va)) == re.sub(r"\D", "", str(vb)) or \
                str(va).strip() == str(vb).strip()
            return (1.0, f"key:{prop}") if same else (0.0, f"key_mismatch:{prop}")
    na, nb = normalize_name(a["name"]), normalize_name(b["name"])
    if not na or not nb:
        return 0.0, "none"
    if na == nb:
        return 0.97, "name"
    return difflib.SequenceMatcher(None, na, nb).ratio(), "fuzzy"


def existing_links(read) -> set[tuple[str, str]]:
    rows = read("MATCH (a:_Entity)-[:SAME_AS]->(b:_Entity) RETURN a._source_id AS a, "
                "b._source_id AS b", {})
    return {tuple(sorted((r["a"], r["b"]))) for r in rows}


def _entity(node: dict) -> dict:
    return {"id": node["key"], "name": node["name"], "class": node["class"]}


def run(schema_id: str, *, read=None, write_same_as=None, deps: pipeline.Deps | None = None
        ) -> dict:
    from ..agent_session import session_store

    read = read or ingest_gate._read
    write_same_as = write_same_as or ingest_gate.write_same_as
    policy: QualityPolicy = store.get_policy(schema_id)
    schema = session_store.get_schema(schema_id) or {}
    linked = existing_links(read)
    run_id = store.start_run(schema_id, "identity", "", policy, "studio:auto")
    auto, proposals = [], []
    for cls in schema.get("classes") or []:
        if not gate.valid_name(cls["class_name"]):
            continue
        nodes = fetch_nodes(cls, read)
        id_props = identifier_props(cls)
        for i, a in enumerate(nodes):
            for b in nodes[i + 1:]:
                if a["source_system"] == b["source_system"] != DOC_SOURCE:
                    # 한 정형 원천 안의 중복은 원천 검증(unique)이 다룬다. 문서 추출은 다르다 —
                    # 같은 회사가 "현대차증권 주식회사"·"현대차증권" 처럼 표기만 달리 여러 번 나온다
                    # (증권 투자설명서 실험에서 확인).
                    continue
                pair = tuple(sorted((a["key"], b["key"])))
                if pair in linked:
                    continue
                score, method = pair_score(a, b, id_props)
                if score >= policy.identity_auto:
                    write_same_as(_entity(a), _entity(b), score=score, method=method,
                                  run_id=run_id, actor="studio:auto",
                                  reason=f"ER {method} {score:.2f}")
                    linked.add(pair)
                    cand = {"kind": "identity", "subject": _entity(a), "object": _entity(b),
                            "predicate": "SAME_AS", "evidence": [{"doc": "identity", "text":
                            f"{a['source_system']} '{a['name']}' ↔ {b['source_system']} "
                            f"'{b['name']}' ({method} {score:.2f})"}],
                            "signals": {"freq": score, "ground": score, "method": method}}
                    store.upsert_candidate(schema_id, run_id, cand, scores={
                        "s_c": score, "method": method, "route": "auto"}, s_c=score,
                        reasons=[], status="auto_ingested")
                    auto.append({"a": a["name"], "b": b["name"], "score": score,
                                 "method": method})
                elif score >= policy.identity_review:
                    proposals.append({"kind": "identity", "subject": _entity(a),
                                      "object": _entity(b), "predicate": "SAME_AS",
                                      "evidence": [{"doc": "identity", "text":
                                                    f"{a['source_system']} '{a['name']}' ↔ "
                                                    f"{b['source_system']} '{b['name']}'"}],
                                      "signals": {"freq": score, "ground": score,
                                                  "method": method}})
    stats = pipeline.process(schema_id, proposals, run_id=run_id, actor="studio:auto",
                             deps=deps) if proposals else {"pending": 0}
    conflicts = detect_conflicts(schema_id, read=read)
    report = {"auto_linked": len(auto), "auto": auto[:20], "proposals": stats.get("pending", 0),
              "conflicts": conflicts}
    store.finish_run(run_id, report)
    store.save_report(schema_id, "identity", "", report)
    return report


# ── 클러스터 · 충돌 ─────────────────────────────────────────────────────────

def clusters(schema_id: str, *, read=None) -> list[dict]:
    """SAME_AS 로 이어진 묶음과, 속성별 원천 값 · 대표 값."""

    from ..agent_session import session_store

    read = read or ingest_gate._read
    schema = session_store.get_schema(schema_id) or {}
    nodes: dict[str, dict] = {}
    for cls in schema.get("classes") or []:
        if gate.valid_name(cls["class_name"]):
            for node in fetch_nodes(cls, read):
                nodes[node["key"]] = node
    parent = {k: k for k in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in existing_links(read):
        if a in parent and b in parent:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
    groups: dict[str, list[dict]] = {}
    for key, node in nodes.items():
        groups.setdefault(find(key), []).append(node)
    prefs = store.preferences(schema_id)
    out = []
    for root, members in groups.items():
        if len(members) < 2:
            continue
        props: dict[str, list[dict]] = {}
        for m in members:
            for prop, value in m["props"].items():
                props.setdefault(prop, []).append(
                    {"value": value, "source": m["source_system"], "key": m["key"]})
        view = {}
        for prop, values in props.items():
            distinct = {str(v["value"]).strip() for v in values}
            pref = prefs.get((root, prop))
            view[prop] = {"values": values, "conflict": len(distinct) > 1,
                          "preferred": pref, "canonical": pref["value"] if pref else
                          (values[0]["value"] if len(distinct) == 1 else None)}
        out.append({"cluster_key": root, "class": members[0]["class"],
                    "members": [{k: m[k] for k in ("key", "name", "source_system")}
                                for m in members], "properties": view})
    return out


def detect_conflicts(schema_id: str, *, read=None) -> int:
    prefs = store.preferences(schema_id)
    current = set()
    counted = 0
    for cluster in clusters(schema_id, read=read):
        for prop, info in cluster["properties"].items():
            if not info["conflict"] or (cluster["cluster_key"], prop) in prefs:
                continue
            marker = f"conflict:{cluster['cluster_key']}:{prop}"
            current.add(marker)
            counted += bool(store.add_dlq(
                          schema_id, stage="identity", reason_code=codes.ER_CONFLICT,
                          payload={"source": "identity", "cluster_key": cluster["cluster_key"],
                                   "class": cluster["class"], "property": prop,
                                   "values": info["values"],
                                   "members": cluster["members"]},
                          detail=f"{cluster['members'][0]['name']}.{prop}: " + " / ".join(
                              f"{v['source']}={v['value']}" for v in info["values"]),
                          source_ref=cluster["cluster_key"], candidate_id=marker,
                          respect_discard=True))
    for item in store.list_dlq(schema_id, status="open", limit=5000):
        if item["stage"] == "identity" and item["candidate_id"] not in current:
            store.mark_dlq(item["id"], status="redriven", detail="충돌 해소됨")
    return counted


def resolve_conflict(item_id: str, value: Any, source: str, reviewer: str) -> dict:
    item = store.get_dlq(item_id)
    if not item or item["stage"] != "identity":
        raise ValueError("식별자 충돌 항목이 아닙니다")
    payload = item["payload"] or {}
    store.set_preference(item["schema_id"], payload["cluster_key"], payload["property"],
                         value, source, reviewer)
    store.mark_dlq(item_id, status="redriven", detail=f"대표 값 선택: {value} ({source})")
    return {"id": item_id, "preferred": value, "source": source}
