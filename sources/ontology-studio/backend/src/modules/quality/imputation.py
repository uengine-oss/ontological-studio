"""3·4단계 — 누락 보정 제안.

필수 식별자가 없으면 노드로 승격하지 않는다(원천 검증·게이트가 이미 막는다). 여기서 다루는 것은
**부가 속성·관계의 누락**이고, 값을 지어내지 않고 **제안**만 한다. 모든 제안은 원문 근거가
없으므로 `IMPUTED` / `LINK_PREDICTED` 플래그로 항상 검수로 간다.

1. 동일 개체의 다른 원천 값 — SAME_AS 로 이어진 노드가 그 속성을 갖고 있으면 그 값
2. 인접 노드 관계 패턴 — 같은 이웃에 같은 관계로 붙은 같은 클래스 노드들의 최빈값
3. 클래스 기본값 상속 — 속성 선언의 `default`
4. KGE 링크 예측 — 선언된 관계가 하나도 없는 노드에 (h, r, ?) 상위 꼬리

한 (노드, 속성)에는 제안을 하나만 낸다. 위 순서가 우선순위다 — 근거가 구체적인 것부터.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from . import codes, gate, ingest_gate, kge, pipeline, store

MIN_LINK_PROB = 0.7
MAX_LINKS = 20


def _subject(key: str, name: str, cls: str) -> dict:
    return {"id": key, "name": name or key, "class": cls}


def same_as_candidates(schema: dict, read) -> list[dict]:
    out = []
    for cls in schema.get("classes") or []:
        name = cls["class_name"]
        for prop in cls.get("properties") or []:
            pname = prop.get("name") if isinstance(prop, dict) else None
            if not pname or not gate.valid_name(pname) or prop.get("virtual"):
                continue
            rows = read(
                f"MATCH (n:_Entity:`{name}`)-[:SAME_AS]-(m:_Entity:`{name}`) "
                f"WHERE n.`{pname}` IS NULL AND m.`{pname}` IS NOT NULL "
                f"RETURN n._source_id AS key, n.name AS name, toString(m.`{pname}`) AS v, "
                f"m._source_system AS src, m.name AS mname LIMIT 500", {})
            seen = set()
            for row in rows:
                if row["key"] in seen:
                    continue
                seen.add(row["key"])
                out.append({
                    "kind": "property", "subject": _subject(row["key"], row.get("name"), name),
                    "predicate": pname, "value": row["v"], "flags": [codes.IMPUTED],
                    "evidence": [{"doc": "same_as", "text":
                                  f"동일 개체 {row.get('src') or '문서 추출'} '{row.get('mname')}' 의 "
                                  f"{pname}='{row['v']}'"}],
                    "signals": {"freq": 1.0, "ground": 0.0, "method": "same_as"}})
    return out


def default_candidates(schema: dict, read) -> list[dict]:
    out = []
    for cls in schema.get("classes") or []:
        name = cls["class_name"]
        for prop in cls.get("properties") or []:
            if not isinstance(prop, dict) or prop.get("default") in (None, "") or \
                    not gate.valid_name(prop.get("name", "")):
                continue
            rows = read(f"MATCH (n:_Entity:`{name}`) WHERE n.`{prop['name']}` IS NULL "
                        "RETURN n._source_id AS key, n.name AS name LIMIT 500", {})
            for row in rows:
                out.append({
                    "kind": "property", "subject": _subject(row["key"], row.get("name"), name),
                    "predicate": prop["name"], "value": prop["default"],
                    "flags": [codes.IMPUTED],
                    "evidence": [{"doc": "schema", "text":
                                  f"{name}.{prop['name']} 클래스 기본값 '{prop['default']}'"}],
                    "signals": {"freq": 1.0, "ground": 0.0, "method": "class_default"}})
    return out


def neighbor_candidates(schema: dict, read, min_share: float, min_support: int) -> list[dict]:
    out = []
    for cls in schema.get("classes") or []:
        name = cls["class_name"]
        for prop in cls.get("properties") or []:
            pname = prop.get("name") if isinstance(prop, dict) else None
            if not pname or not gate.valid_name(pname) or prop.get("virtual"):
                continue
            rows = read(
                f"MATCH (n:_Entity:`{name}`) WHERE n.`{pname}` IS NULL "
                f"MATCH (n)-[r1]-(x:_Entity)-[r2]-(m:_Entity:`{name}`) "
                f"WHERE type(r1) = type(r2) AND m.`{pname}` IS NOT NULL "
                f"AND elementId(m) <> elementId(n) "
                f"RETURN n._source_id AS key, n.name AS name, x.name AS via, type(r1) AS rel, "
                f"toString(m.`{pname}`) AS v LIMIT 5000", {})
            per_node: dict[str, Counter] = defaultdict(Counter)
            meta: dict[str, dict] = {}
            for row in rows:
                per_node[row["key"]][row["v"]] += 1
                meta[row["key"]] = row
            for key, counter in per_node.items():
                value, top = counter.most_common(1)[0]
                total = sum(counter.values())
                share = top / total
                if top < min_support or share < min_share:
                    continue
                row = meta[key]
                out.append({
                    "kind": "property", "subject": _subject(key, row.get("name"), name),
                    "predicate": pname, "value": value, "flags": [codes.IMPUTED],
                    "evidence": [{"doc": "graph", "text":
                                  f"'{row.get('via')}' 에 {row.get('rel')} 로 연결된 {name} "
                                  f"{total}건 중 {top}건이 {pname}='{value}'"}],
                    "signals": {"freq": round(share, 4), "ground": 0.0,
                                "method": "neighbor_pattern"}})
    return out


def link_candidates(schema_id: str, schema: dict, read) -> list[dict]:
    loaded = store.load_kge(schema_id)
    if not loaded:
        return []
    model = loaded[0]
    classes = {c["class_name"] for c in schema.get("classes") or []}
    rows = read("MATCH (n:_Entity) WHERE any(l IN labels(n) WHERE l IN $classes) "
                "RETURN n._source_id AS key, n.name AS name, labels(n) AS labels",
                {"classes": sorted(classes)})
    node_class = {}
    names = {}
    for row in rows:
        cls = next((x for x in row["labels"] if x in classes), None)
        if cls:
            node_class[row["key"]] = cls
            names[row["key"]] = row.get("name")
    out_rels = defaultdict(set)
    for h, r, t in kge.graph_triples(schema):
        out_rels[h].add(r)
    out = []
    for rel in schema.get("relationships") or []:
        for key, cls in node_class.items():
            if cls != rel["from_class"] or rel["name"] in out_rels[key]:
                continue
            for tail, prob in kge.predict_tails(model, key, rel["name"], k=5):
                if node_class.get(tail) != rel["to_class"] or prob < MIN_LINK_PROB:
                    continue
                out.append({
                    "kind": "relation",
                    "subject": _subject(key, names.get(key), cls),
                    "predicate": rel["name"],
                    "object": _subject(tail, names.get(tail), rel["to_class"]),
                    "flags": [codes.LINK_PREDICTED],
                    "evidence": [{"doc": "kge", "text":
                                  f"TransE 링크 예측: ({names.get(key)}, {rel['name']}, ?) → "
                                  f"{names.get(tail)} p={prob:.2f}"}],
                    "signals": {"freq": round(prob, 4), "ground": 0.0, "method": "kge"}})
                break
            if len(out) >= MAX_LINKS:
                return out
    return out


def run(schema_id: str, *, read=None, deps: pipeline.Deps | None = None) -> dict[str, Any]:
    from ..agent_session import session_store

    read = read or ingest_gate._read
    policy = store.get_policy(schema_id)
    schema = session_store.get_schema(schema_id) or {}
    taken: set[tuple[str, str]] = set()

    def first(cands: list[dict]) -> list[dict]:
        kept = []
        for c in cands:
            slot = (c["subject"]["id"], c["predicate"])
            if slot not in taken:
                taken.add(slot)
                kept.append(c)
        return kept

    same = first(same_as_candidates(schema, read))
    neighbors = first(neighbor_candidates(schema, read, policy.impute_min_share,
                                          policy.impute_min_support))
    defaults = first(default_candidates(schema, read))
    links = link_candidates(schema_id, schema, read)
    candidates = same + neighbors + defaults + links
    run_id = store.start_run(schema_id, "impute", "", policy, "studio:auto")
    stats = pipeline.process(schema_id, candidates, run_id=run_id, actor="studio:auto",
                             deps=deps) if candidates else {"pending": 0, "dlq": 0}
    report = {"same_as": len(same), "class_default": len(defaults),
              "neighbor_pattern": len(neighbors),
              "kge_links": len(links), "pending": stats.get("pending", 0),
              "dlq": stats.get("dlq", 0)}
    store.finish_run(run_id, report)
    store.save_report(schema_id, "impute", "", report)
    return report
