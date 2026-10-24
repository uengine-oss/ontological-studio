"""게이트를 통과한 지식 요소를 그래프에 쓰는 **단일 진입점**.

- Bolt 만 쓴다(`tools.get_driver` + `session_kwargs`). Ontological DB 내부(SQL)를 건드리지 않는다.
- 트랜잭션 메타데이터에 `actor / source / reason` 을 싣는다. Ontological 은 이것을 감사 로그와
  `__actor/__source` 스탬프로 남기고(spec 014), Neo4j 는 트랜잭션 목록에서 보여 준다. 같은
  코드가 두 백엔드에서 돈다(constitution 원칙 0).
- 노드·엣지에는 `_confidence`, `_run_id`, `_evidence_ref` 를 남긴다. Ontological 의 예약어
  (`_id/_type/_src/_dst/__*`)는 쓰지 않는다.
"""

from __future__ import annotations

from typing import Any

from neo4j import Query

from . import codes
from .gate import valid_name


class WriteRejected(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _driver_and_kwargs():
    from ..ontology import tools

    return tools.get_driver(), tools.session_kwargs


def tx_meta(actor: str, source: str, reason: str) -> dict[str, str]:
    return {"actor": actor or "studio", "source": source or "studio", "reason": reason or ""}


def entity_key(entity: dict) -> str:
    """MERGE 키. 파서 경로의 id 를 우선하고, 없으면 `클래스:이름` 이다."""

    explicit = (entity.get("id") or "").strip()
    if explicit:
        return explicit
    return f"{entity.get('class', '')}:{(entity.get('name') or '').strip()}"


def evidence_ref(evidence: list[dict] | None) -> str:
    if not evidence:
        return ""
    first = evidence[0] or {}
    ref = str(first.get("doc") or "")
    if first.get("chunk_id"):
        ref += f"#{first['chunk_id']}"
    if first.get("page"):
        ref += f"@{first['page']}"
    if first.get("start") is not None and first.get("end") is not None:
        ref += f":{first['start']}-{first['end']}"
    return ref


def _label(name: str) -> str:
    if not valid_name(name):
        raise WriteRejected(codes.ONTO_INVALID_NAME, f"이름으로 쓸 수 없습니다: {name!r}")
    return f"`{name}`"


def _run(query: str, params: dict, meta: dict) -> list[dict]:
    driver, kwargs = _driver_and_kwargs()
    with driver.session(**kwargs()) as session:
        result = session.run(Query(query, metadata=meta), params)
        return [record.data() for record in result]


def _read(query: str, params: dict) -> list[dict]:
    from neo4j import READ_ACCESS

    driver, kwargs = _driver_and_kwargs()
    with driver.session(**kwargs(default_access_mode=READ_ACCESS)) as session:
        return [record.data() for record in session.run(query, params)]


_ENTITY_SET = """
ON CREATE SET {v}.created_at = datetime(), {v}._confidence = ${p}_conf,
              {v}._run_id = $run_id, {v}._evidence_ref = $evidence_ref,
              {v}._source_system = ${p}_sys, {v}._source_key = ${p}_skey
SET {v}.updated_at = datetime()
"""


def _merge_entity_clause(var: str, prefix: str, entity: dict, params: dict) -> str:
    label = _label(entity.get("class") or "")
    params[f"{prefix}_key"] = entity_key(entity)
    params[f"{prefix}_name"] = (entity.get("name") or "").strip() or entity_key(entity)
    params[f"{prefix}_conf"] = params["confidence"]
    # 다중 정체성 보존: 원천 시스템과 그 시스템의 키를 노드에 남긴다(덮어쓰지 않는다).
    params[f"{prefix}_sys"] = entity.get("source_system") or None
    params[f"{prefix}_skey"] = entity.get("source_key") or None
    return (f"MERGE ({var}:_Entity:{label} {{_source_id: ${prefix}_key}})"
            + _ENTITY_SET.format(v=var, p=prefix)
            + f"SET {var}.name = coalesce({var}.name, ${prefix}_name)\n")


def write_candidate(candidate: dict, *, confidence: float, run_id: str,
                    actor: str, reason: str) -> dict[str, Any]:
    """후보 하나를 그래프에 쓴다. 엔터티는 MERGE 라서 재실행해도 하나다."""

    kind = candidate.get("kind")
    params: dict[str, Any] = {
        "confidence": float(confidence), "run_id": run_id,
        "evidence_ref": evidence_ref(candidate.get("evidence")),
    }
    meta = tx_meta(actor, f"extract:{run_id}", reason)
    subject = candidate.get("subject") or {}

    if kind == "entity":
        query = _merge_entity_clause("s", "s", subject, params) + "RETURN elementId(s) AS sid"
        rows = _run(query, params, meta)
        return {"kind": kind, "subject_element_id": rows[0]["sid"] if rows else None}

    if kind == "relation":
        obj = candidate.get("object") or {}
        rel = _label(candidate.get("predicate") or "")
        query = (
            _merge_entity_clause("s", "s", subject, params)
            + "WITH s\n"
            + _merge_entity_clause("o", "o", obj, params)
            + f"WITH s, o\nMERGE (s)-[r:{rel}]->(o)\n"
            + "ON CREATE SET r.created_at = datetime(), r._confidence = $confidence, "
              "r._run_id = $run_id, r._evidence_ref = $evidence_ref\n"
            + "SET r.updated_at = datetime()\n"
            + "RETURN elementId(s) AS sid, elementId(o) AS oid, elementId(r) AS rid"
        )
        rows = _run(query, params, meta)
        row = rows[0] if rows else {}
        return {"kind": kind, "subject_element_id": row.get("sid"),
                "object_element_id": row.get("oid"), "relationship_element_id": row.get("rid")}

    if kind == "property":
        prop = candidate.get("predicate") or ""
        _label(prop)
        params["value"] = candidate.get("value")
        query = (_merge_entity_clause("s", "s", subject, params)
                 + f"SET s.`{prop}` = $value\nRETURN elementId(s) AS sid")
        rows = _run(query, params, meta)
        return {"kind": kind, "subject_element_id": rows[0]["sid"] if rows else None}

    if kind == "identity":
        return write_same_as(subject, candidate.get("object") or {}, score=confidence,
                             method=(candidate.get("signals") or {}).get("method", "name"),
                             run_id=run_id, actor=actor, reason=reason)

    raise WriteRejected(codes.PARSE_JSON, f"그래프에 쓸 수 없는 종류: {kind}")


def write_same_as(a: dict, b: dict, *, score: float, method: str, run_id: str, actor: str,
                  reason: str) -> dict[str, Any]:
    """두 원천의 같은 개체를 잇는다. 어느 쪽 속성도 덮어쓰지 않는다(Identity Preservation).

    방향은 키 사전순으로 고정해 같은 쌍이 두 엣지가 되지 않게 한다.
    """

    ka, kb = sorted([entity_key(a), entity_key(b)])
    if ka == kb:
        raise WriteRejected(codes.ER_CONFLICT, "자기 자신과는 잇지 않는다")
    meta = tx_meta(actor, f"identity:{run_id}", reason)
    rows = _run(
        "MATCH (a:_Entity {_source_id: $a}) MATCH (b:_Entity {_source_id: $b}) "
        "MERGE (a)-[r:SAME_AS]->(b) "
        "ON CREATE SET r.created_at = datetime(), r._confidence = $score, r.method = $method, "
        "r._run_id = $run_id, r.since = datetime() "
        "RETURN elementId(r) AS rid",
        {"a": ka, "b": kb, "score": float(score), "method": method, "run_id": run_id}, meta)
    if not rows:
        raise WriteRejected(codes.REL_ENDPOINT_MISSING, f"노드를 찾지 못했습니다: {ka} / {kb}")
    return {"kind": "identity", "relationship_element_id": rows[0]["rid"]}


# ── 게이트·점수 계산이 쓰는 읽기 ────────────────────────────────────────────

def outgoing_count(subject: dict, predicate: str) -> int:
    rows = _read(
        f"MATCH (s:_Entity {{_source_id: $key}})-[r:{_label(predicate)}]->() "
        "RETURN count(r) AS c", {"key": entity_key(subject)})
    return int(rows[0]["c"]) if rows else 0


def support_paths(subject: dict, obj: dict, predicate: str = "",
                  limit: int = 25) -> tuple[bool, list[float], bool]:
    """(양 끝이 그래프에 있는가, 2~3홉 우회 경로별 엣지 신뢰도 곱, 같은 관계가 이미 있는가).

    확신이 기록되지 않은 엣지(이전 적재분)는 0.7 로 본다. 실패하면 (False, [], False) — prior.
    """

    a, b = entity_key(subject), entity_key(obj)
    try:
        rows = _read(
            "MATCH (a:_Entity {_source_id: $a}) MATCH (b:_Entity {_source_id: $b}) "
            "RETURN count(a) AS na, count(b) AS nb", {"a": a, "b": b})
        if not rows or not rows[0]["na"] or not rows[0]["nb"]:
            return False, [], False
        direct = False
        if predicate and valid_name(predicate):
            hit = _read(
                f"MATCH (a:_Entity {{_source_id: $a}})-[r:`{predicate}`]->"
                "(b:_Entity {_source_id: $b}) RETURN count(r) AS c", {"a": a, "b": b})
            direct = bool(hit and hit[0]["c"])
        paths = _read(
            "MATCH (a:_Entity {_source_id: $a}) MATCH (b:_Entity {_source_id: $b}) "
            "MATCH p = (a)-[*2..3]-(b) "
            "RETURN [r IN relationships(p) | coalesce(r._confidence, 0.7)] AS confs "
            f"LIMIT {int(limit)}", {"a": a, "b": b})
    except Exception:  # noqa: BLE001 — 지지도는 보조 지표다. 못 구하면 prior 로 간다
        return False, [], False
    out = []
    for row in paths:
        product = 1.0
        for value in row.get("confs") or []:
            product *= float(value)
        out.append(product)
    return True, out, direct


def neighborhood(keys: list[str], limit: int = 40) -> dict[str, list]:
    """검수 화면용 1홉 서브그래프."""

    keys = [k for k in keys if k]
    if not keys:
        return {"nodes": [], "edges": []}
    rows = _read(
        "MATCH (n:_Entity) WHERE n._source_id IN $keys "
        "OPTIONAL MATCH (n)-[r]-(m:_Entity) "
        "RETURN elementId(n) AS nid, n.name AS nname, labels(n) AS nlabels, "
        "n._source_id AS nkey, elementId(r) AS rid, type(r) AS rtype, "
        "elementId(startNode(r)) AS rs, elementId(endNode(r)) AS re, "
        "r._confidence AS rconf, elementId(m) AS mid, m.name AS mname, labels(m) AS mlabels "
        f"LIMIT {int(limit)}", {"keys": keys})
    nodes: dict[str, dict] = {}
    edges: dict[str, dict] = {}
    for row in rows:
        nodes[row["nid"]] = {"id": row["nid"], "name": row.get("nname"), "focus": True,
                             "labels": [x for x in row.get("nlabels") or [] if x != "_Entity"]}
        if row.get("mid"):
            nodes.setdefault(row["mid"], {
                "id": row["mid"], "name": row.get("mname"), "focus": False,
                "labels": [x for x in row.get("mlabels") or [] if x != "_Entity"]})
        if row.get("rid"):
            edges[row["rid"]] = {"id": row["rid"], "type": row.get("rtype"),
                                 "source": row.get("rs"), "target": row.get("re"),
                                 "confidence": row.get("rconf")}
    return {"nodes": list(nodes.values()), "edges": list(edges.values())}
