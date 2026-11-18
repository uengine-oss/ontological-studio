"""후보 → 게이트 → 점수 → 분기(자동 적재 / 검수 / DLQ), 그리고 검수 결정과 Re-drive.

외부 의존(그래프 읽기·쓰기, 엔터티 해소)은 `Deps` 로 주입한다. 기본값은 실제 구현이고,
테스트는 가짜를 넣는다 — 모의 객체가 통과해도 "동작"으로 보고하지 않는다(통합 검증은 따로).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..agent_session import session_store
from . import codes, confidence, gate, ingest_gate, store
from .policy import QualityPolicy

logger = logging.getLogger(__name__)

AUTO_ACTOR = "studio:auto"


@dataclass
class Deps:
    write: Callable[..., dict] = ingest_gate.write_candidate
    outgoing_count: Callable[[dict, str], int] | None = ingest_gate.outgoing_count
    support_paths: Callable[[dict, dict, str], tuple[bool, list[float], bool]] | None = \
        ingest_gate.support_paths
    # (이름, 클래스) → margin. None 이면 엔터티 모호성 검사를 하지 않는다.
    resolve_margin: Callable[[str, str], float | None] | None = None
    max_counts: dict[tuple[str, str], int] = field(default_factory=dict)
    # (주어, 술어, 목적어) → KGE 확률 또는 None (4단계). 모델이 없으면 None.
    kge_score: Callable[[dict, str, dict], float | None] | None = None


def default_resolve_margin(name: str, class_name: str) -> float | None:
    """발행된 그래프에 대해 엔터티 해소를 돌려 1·2위 점수 차를 본다. 실패하면 None."""

    try:
        from ..ontology_runtime import entity_resolution

        result = entity_resolution.resolve(name, class_name=class_name or None, limit=3)
    except Exception:  # noqa: BLE001 — 해소 서비스가 없으면 모호성 검사를 건너뛴다
        return None
    matches = result.get("matches") or []
    if len(matches) < 2:
        return None
    first = float(matches[0].get("score") or 0)
    second = float(matches[1].get("score") or 0)
    return first - second


def default_deps(schema_id: str) -> Deps:
    """실제 그래프·해소 서비스·학습된 KGE 를 쓰는 기본 의존성."""

    from . import kge

    return Deps(resolve_margin=default_resolve_margin, kge_score=kge.scorer_for(schema_id))


def _schema(schema_id: str) -> dict:
    schema = session_store.get_schema(schema_id)
    if not schema:
        raise ValueError(f"스키마를 찾을 수 없습니다: {schema_id}")
    return schema


# ── 점수 ────────────────────────────────────────────────────────────────────

def evaluate(candidate: dict, view: gate.SchemaView, policy: QualityPolicy,
             deps: Deps) -> tuple[confidence.Score, gate.GateResult, dict]:
    """후보 하나의 게이트와 S_c. 후보에 이미 담긴 신호(freq, logprob, cos, ...)를 쓴다."""

    result = gate.check(candidate, view, policy, existing_count=deps.outgoing_count,
                        max_counts=deps.max_counts)
    signals = dict(candidate.get("signals") or {})
    kind = candidate.get("kind")

    llm = confidence.s_llm(signals.get("logprob"), float(signals.get("freq", 1.0)),
                           policy.alpha)

    evidence = candidate.get("evidence") or []
    text = " ".join(str(e.get("text") or "") for e in evidence if isinstance(e, dict))
    # 문서 머리말도 근거로 본다. 추출기가 "본 증권" 을 머리말의 정식 상품명으로 바꿔 쓰면 그 이름은
    # 청크에 없다 — 머리말을 빼면 올바르게 풀어 쓴 사실일수록 근거 점수가 깎인다(증권 실험 v2).
    headers = {str(e.get("header")) for e in evidence if isinstance(e, dict) and e.get("header")}
    lexical_text = " ".join([text, *sorted(headers)]) if headers else text
    subject = candidate.get("subject") or {}
    obj = candidate.get("object") or {}
    mentions = [subject.get("name")]
    if kind == "relation":
        mentions.append(obj.get("name"))
    elif kind == "property":
        mentions.append(str(candidate.get("value") or ""))
    if "lexical" in signals:
        lexical = float(signals["lexical"])
    elif text:
        lexical = confidence.lexical_support(lexical_text, mentions)
    else:
        lexical = 0.0
    if "cos" in signals:
        cos_norm = confidence.normalize_cosine(float(signals["cos"]), policy.cos_floor,
                                               policy.cos_ceil)
    else:
        cos_norm = lexical  # 임베딩이 없으면 어휘 근거로 대신한다
    distance = signals.get("distance")
    if distance is None and kind == "relation" and text:
        distance = confidence.word_distance(text, subject.get("name") or "", obj.get("name") or "")
    ground = confidence.s_ground(lexical, cos_norm,
                                 confidence.distance_decay(distance, policy.decay_lambda))
    if "ground" in signals:  # 결정적 파서처럼 근거가 자명한 경로
        ground = float(signals["ground"])

    known, paths, direct = (False, [], False)
    if kind == "relation" and not result.hard and deps.support_paths:
        known, paths, direct = deps.support_paths(subject, obj, result.predicate)
    graph = confidence.s_graph_from_paths(paths, policy.graph_prior, known, direct)
    kge = None
    if kind == "relation" and not result.hard and deps.kge_score and not direct:
        kge = deps.kge_score(subject, result.predicate, obj)
        if kge is not None:
            graph = (1 - policy.kge_weight) * graph + policy.kge_weight * kge

    soft = list(result.soft) + [f for f in (candidate.get("flags") or []) if f in codes.SOFT]
    if kind == "entity" and deps.resolve_margin and not result.hard:
        margin = deps.resolve_margin(subject.get("name") or "", subject.get("class") or "")
        if margin is not None and margin < 0.15:
            soft.append(codes.ENTITY_AMBIGUOUS)

    scored = confidence.score(llm=llm, ground=ground, graph=graph, m_vocab=result.m_vocab,
                              hard=result.hard, soft=soft, policy=policy)
    if not result.hard and (kind == "tbox" or codes.ALWAYS_REVIEW & set(soft)):
        # 스키마 제안·결측 보정·링크 예측·동일 개체 제안은 근거가 원문이 아니라 추론이다.
        # 점수로 버리지도 자동 반영하지도 않는다 — 항상 사람이 본다.
        scored.route = confidence.REVIEW
        scored.hard = []
    breakdown = {
        **scored.to_dict(),
        "logprob": signals.get("logprob"), "freq": signals.get("freq"),
        "lexical": round(lexical, 4), "cos": signals.get("cos"),
        "cos_norm": round(cos_norm, 4), "distance": distance,
        "graph_paths": len(paths), "graph_endpoints_known": known, "graph_direct": direct,
        "kge": None if kge is None else round(kge, 4), "flags": candidate.get("flags") or [],
        "method": signals.get("method"),
        "notes": result.notes, "policy": {
            "w": [policy.w_llm, policy.w_ground, policy.w_graph], "combine": policy.combine,
            "auto": policy.auto_threshold, "review": policy.review_threshold},
    }
    return scored, result, breakdown


# ── 처리 ────────────────────────────────────────────────────────────────────

def _typed(candidate: dict, view: gate.SchemaView | None) -> dict:
    """속성값을 스키마 선언 타입으로 — 그래프에 문자열 "88" 대신 88 이 들어가야 비교·정렬이 된다."""

    if candidate.get("kind") != "property" or view is None:
        return candidate
    decl = view.property_decl((candidate.get("subject") or {}).get("class") or "",
                              candidate.get("predicate") or "")
    if not decl or not decl.get("type"):
        return candidate
    return {**candidate, "value": gate.coerce(candidate.get("value"), str(decl["type"]))}


def _write(candidate: dict, s_c: float, run_id: str, actor: str, reason: str,
           deps: Deps, view: gate.SchemaView | None = None) -> tuple[bool, str]:
    candidate = _typed(candidate, view)
    try:
        deps.write(candidate, confidence=s_c, run_id=run_id, actor=actor, reason=reason)
        return True, ""
    except ingest_gate.WriteRejected as exc:
        return False, f"{exc.code}: {exc}"
    except Exception as exc:  # noqa: BLE001 — 그래프 오류는 DLQ 로 격리하고 다음 후보로
        logger.warning("quality write failed: %s", exc)
        return False, f"{codes.WRITE_FAILED}: {exc}"


def process(schema_id: str, candidates: list[dict], *, run_id: str, actor: str = AUTO_ACTOR,
            policy: QualityPolicy | None = None, deps: Deps | None = None,
            source_ref: str = "") -> dict[str, Any]:
    """후보 묶음을 분기한다. 사람이 이미 결정한 사실은 다시 판단하지 않는다."""

    deps = deps or default_deps(schema_id)
    policy = policy or store.get_policy(schema_id)
    view = gate.SchemaView(_schema(schema_id))
    stats = {"total": 0, "auto_ingested": 0, "pending": 0, "dlq": 0, "preserved": 0,
             "write_failed": 0, "by_reason": {}}

    for candidate in candidates:
        stats["total"] += 1
        fp = store.fingerprint(schema_id, candidate)
        prior = store.get_candidate_by_fingerprint(schema_id, fp)
        if prior and prior["status"] in ("approved", "edited", "rejected"):
            store.upsert_candidate(schema_id, run_id, candidate, scores=prior["scores"],
                                   s_c=prior["s_c"], reasons=prior["reasons"],
                                   status=prior["status"])
            stats["preserved"] += 1
            continue

        scored, result, breakdown = evaluate(candidate, view, policy, deps)
        if prior and prior["status"] == "dlq" and scored.route != confidence.DLQ:
            # 다시 실행해 보니 이제 통과한다(스키마를 고쳤거나 근거가 늘었다) — 보류 항목을 닫는다.
            stale = store.find_open_dlq(schema_id, prior["id"])
            if stale:
                store.mark_dlq(stale["id"], status="redriven", detail="재실행에서 통과")
        if result.predicate and candidate.get("kind") == "relation":
            candidate = {**candidate, "predicate": result.predicate}
        reasons = scored.hard + scored.soft

        if scored.route == confidence.AUTO:
            ok, error = _write(candidate, scored.s_c, run_id, actor,
                               f"S_c={scored.s_c:.2f}", deps, view)
            if ok:
                store.upsert_candidate(schema_id, run_id, candidate, scores=breakdown,
                                       s_c=scored.s_c, reasons=reasons, status="auto_ingested")
                stats["auto_ingested"] += 1
                continue
            row, _ = store.upsert_candidate(schema_id, run_id, candidate, scores=breakdown,
                                            s_c=scored.s_c, reasons=[codes.WRITE_FAILED],
                                            status="dlq")
            store.add_dlq(schema_id, stage="write", reason_code=codes.WRITE_FAILED,
                          payload=candidate, detail=error, source_ref=source_ref,
                          candidate_id=row["id"])
            stats["write_failed"] += 1
            stats["dlq"] += 1
            continue

        if scored.route == confidence.REVIEW:
            store.upsert_candidate(schema_id, run_id, candidate, scores=breakdown,
                                   s_c=scored.s_c, reasons=reasons, status="pending")
            stats["pending"] += 1
            for code in scored.soft:
                stats["by_reason"][code] = stats["by_reason"].get(code, 0) + 1
            continue

        row, _ = store.upsert_candidate(schema_id, run_id, candidate, scores=breakdown,
                                        s_c=scored.s_c, reasons=reasons, status="dlq")
        primary = scored.hard[0] if scored.hard else codes.LOW_CONFIDENCE
        store.add_dlq(schema_id, stage="gate", reason_code=primary, payload=candidate,
                      reasons=scored.hard, detail="; ".join(result.notes),
                      source_ref=source_ref, candidate_id=row["id"])
        stats["dlq"] += 1
        stats["by_reason"][primary] = stats["by_reason"].get(primary, 0) + 1
    return stats


# ── 검수 결정 ───────────────────────────────────────────────────────────────

class DecisionError(ValueError):
    pass


def _apply_tbox(schema_id: str, tbox: dict) -> None:
    """TBox 제안을 스키마에 반영한다. 사람 승인 뒤에만 불린다."""

    kind = tbox.get("kind")
    if kind == "class":
        props = tbox.get("properties") or []
        import json as _json

        session_store.add_class_to_schema(schema_id, tbox["name"], tbox.get("description", ""),
                                          _json.dumps(props, ensure_ascii=False))
    elif kind == "relationship":
        session_store.add_relationship_to_schema(
            schema_id, tbox["name"], tbox.get("from_class", ""), tbox.get("to_class", ""),
            tbox.get("description", ""), "[]")
    else:
        raise DecisionError(f"알 수 없는 TBox 제안 종류: {kind}")
    from ..ontology import provenance

    element_kind = "class" if kind == "class" else "relationship"
    key = tbox["name"] if kind == "class" else \
        f"{tbox['name']}:{tbox.get('from_class', '')}:{tbox.get('to_class', '')}"
    try:
        provenance.record(schema_id, element_kind, key, strategy="manual",
                          evidence_kind="human", evidence_ref="hitl:tbox_proposal")
    except Exception:  # noqa: BLE001 — 출처 기록 실패가 승인 자체를 막지는 않는다
        logger.warning("provenance record failed for %s", key)


def decide(candidate_id: str, decision: str, *, reviewer: str = "reviewer",
           edit: dict | None = None, deps: Deps | None = None) -> dict:
    """approve | reject | edit. 승인·수정은 게이트를 다시 통과해야 그래프에 쓴다."""

    deps = deps or Deps()
    row = store.get_candidate(candidate_id)
    if not row:
        raise DecisionError(f"후보를 찾을 수 없습니다: {candidate_id}")
    if row["status"] in ("approved", "edited", "rejected", "auto_ingested"):
        raise DecisionError(f"이미 처리된 후보입니다 ({row['status']})")
    if decision not in ("approve", "reject", "edit"):
        raise DecisionError("decision 은 approve | reject | edit 입니다")

    schema_id = row["schema_id"]
    before = {k: row[k] for k in ("kind", "subject", "predicate", "object", "value", "evidence")}

    if decision == "reject":
        store.set_candidate_status(candidate_id, "rejected", reviewer=reviewer, decided=True)
        store.add_feedback(schema_id, candidate_id, "reject", before, None, reviewer)
        _close_dlq_for(schema_id, candidate_id, "discarded")
        return {"status": "rejected", "id": candidate_id}

    if row["kind"] == "tbox":
        tbox = dict(row["object"] or {})
        if decision == "edit":
            tbox.update((edit or {}).get("tbox") or {})
        if not gate.valid_name(tbox.get("name", "")):
            raise DecisionError(f"이름으로 쓸 수 없습니다: {tbox.get('name')!r}")
        _apply_tbox(schema_id, tbox)
        status = "edited" if decision == "edit" else "approved"
        store.set_candidate_status(candidate_id, status, reviewer=reviewer, decided=True,
                                   edit=edit if decision == "edit" else None, obj=tbox)
        store.add_feedback(schema_id, candidate_id, decision, before, {"tbox": tbox}, reviewer)
        return {"status": status, "id": candidate_id, "applied": "schema"}

    if row["kind"] == "identity" and decision == "edit":
        raise DecisionError("동일 개체 제안은 승인·기각만 됩니다")
    candidate = {"kind": row["kind"], "subject": dict(row["subject"] or {}),
                 "predicate": row["predicate"], "object": dict(row["object"] or {}),
                 "value": row["value"], "evidence": row["evidence"]}
    if decision == "edit":
        edit = edit or {}
        if edit.get("subject"):
            candidate["subject"].update(edit["subject"])
        if edit.get("object"):
            candidate["object"].update(edit["object"])
        if edit.get("predicate"):
            candidate["predicate"] = edit["predicate"]
        if "value" in edit:
            candidate["value"] = edit["value"]

    policy = store.get_policy(schema_id)
    view = gate.SchemaView(_schema(schema_id))
    result = gate.check(candidate, view, policy, existing_count=deps.outgoing_count,
                        max_counts=deps.max_counts)
    if result.hard:
        # 사람이 승인해도 스키마를 어기는 사실은 쓰지 않는다 — 스키마를 먼저 고친다.
        raise DecisionError(
            "스키마 제약 위반으로 적재할 수 없습니다: "
            + ", ".join(f"{c}({codes.describe(c)})" for c in result.hard)
            + (f" — {'; '.join(result.notes)}" if result.notes else ""))
    if result.predicate and candidate["kind"] == "relation":
        candidate["predicate"] = result.predicate

    ok, error = _write(candidate, max(float(row["s_c"] or 0), policy.auto_threshold),
                       row["run_id"], reviewer, f"hitl:{decision}", deps, view)
    if not ok:
        raise DecisionError(f"그래프 쓰기 실패: {error}")
    status = "edited" if decision == "edit" else "approved"
    store.set_candidate_status(
        candidate_id, status, reviewer=reviewer, decided=True,
        edit=edit if decision == "edit" else None,
        subject=candidate["subject"], predicate=candidate["predicate"],
        obj=candidate["object"], value=candidate["value"])
    after = {k: candidate[k] for k in ("kind", "subject", "predicate", "object", "value")}
    store.add_feedback(schema_id, candidate_id, decision, before, after, reviewer)
    _close_dlq_for(schema_id, candidate_id, "redriven")
    return {"status": status, "id": candidate_id, "applied": "graph"}


def _close_dlq_for(schema_id: str, candidate_id: str, status: str) -> None:
    for item in store.list_dlq(schema_id, status="open", limit=1000):
        if item["candidate_id"] == candidate_id:
            store.mark_dlq(item["id"], status=status)


# ── Re-drive ────────────────────────────────────────────────────────────────

MAX_ATTEMPTS = 3


def redrive(item_ids: list[str], *, actor: str = AUTO_ACTOR, deps: Deps | None = None) -> dict:
    """DLQ 항목을 **현재** 스키마·정책으로 다시 판단한다. MERGE 와 fingerprint 로 멱등이다."""

    results: list[dict] = []
    runs: dict[str, str] = {}
    for item_id in item_ids:
        item = store.get_dlq(item_id)
        if not item or item["status"] != "open":
            results.append({"id": item_id, "outcome": "skipped"})
            continue
        schema_id = item["schema_id"]
        payload = item["payload"] or {}
        if payload.get("source") == "parser":
            results.append(_redrive_parser(item))
            continue
        if item["stage"] in ("source", "shape", "lint", "identity"):
            results.append(_redrive_stage(item))
            continue
        if not payload.get("kind"):
            # 원천·린팅 단계 항목은 2단계의 전용 재처리기가 다룬다.
            results.append({"id": item_id, "outcome": "unsupported_stage", "stage": item["stage"]})
            continue
        if schema_id not in runs:
            runs[schema_id] = store.start_run(schema_id, "redrive", item_id,
                                              store.get_policy(schema_id), actor)
        # 이전 판단을 지우고 다시 본다 — 같은 fingerprint 의 dlq 행을 다시 쓴다.
        if item["candidate_id"]:
            store.set_candidate_status(item["candidate_id"], "pending")
        stats = process(schema_id, [payload], run_id=runs[schema_id], actor=actor,
                        deps=deps or default_deps(schema_id),
                        source_ref=item["source_ref"])
        store.mark_dlq(item_id, attempted=True)
        if stats["dlq"]:
            refreshed = store.get_dlq(item_id) or item
            exhausted = refreshed["attempts"] >= MAX_ATTEMPTS
            results.append({"id": item_id, "outcome": "still_failing",
                            "reason_code": refreshed["reason_code"],
                            "attempts": refreshed["attempts"], "exhausted": exhausted})
        else:
            store.mark_dlq(item_id, status="redriven")
            outcome = "ingested" if stats["auto_ingested"] else "queued_for_review"
            results.append({"id": item_id, "outcome": outcome})
    for run_id in runs.values():
        store.finish_run(run_id, {"redrive": len(item_ids)})
    return {"results": results}


def _redrive_stage(item: dict) -> dict:
    """2·3단계 항목: 원천은 현재 파일로, 형상은 재검사로, 고립은 재추출로, 충돌은 재탐지로."""

    try:
        if item["stage"] == "source":
            from . import tabular

            return tabular.redrive_item(item, tabular.resolve_upload)
        if item["stage"] == "shape":
            from . import shapes

            return shapes.redrive_item(item)
        if item["stage"] == "lint":
            from . import lint

            return lint.redrive_item(item)
        from . import identity

        store.mark_dlq(item["id"], attempted=True)
        identity.detect_conflicts(item["schema_id"])
        refreshed = store.get_dlq(item["id"]) or item
        return {"id": item["id"], "outcome": "resolved" if refreshed["status"] != "open"
                else "still_failing", "detail": "대표 값을 고르면 해소됩니다"}
    except Exception as exc:  # noqa: BLE001 — 한 항목의 실패가 묶음 전체를 멈추지 않는다
        return {"id": item["id"], "outcome": "still_failing", "detail": str(exc)[:200]}


def _redrive_parser(item: dict) -> dict:
    """파서 경로 항목은 같은 `batch_ingest` 로 다시 넣는다 — 같은 선별을 다시 거친다."""

    import json as _json

    from ..ontology import tools

    payload = item["payload"] or {}
    schema = session_store.get_schema(item["schema_id"]) or {}
    body = {"nodes": [payload["node"]] if payload.get("node") else [],
            "relationships": [payload["relationship"]] if payload.get("relationship") else []}
    store.mark_dlq(item["id"], attempted=True)
    raw = _json.loads(tools.batch_ingest(_json.dumps(body, ensure_ascii=False),
                                         schema.get("name", "")))
    if raw.get("error") or raw.get("quarantined"):
        # 재선별에서 다시 걸리면 새 DLQ 행이 생긴다 — 이 행은 그 행으로 대체됐다.
        store.mark_dlq(item["id"], status="redriven" if raw.get("quarantined") else None,
                       detail=str(raw.get("error") or "재선별에서 다시 격리됨"))
        return {"id": item["id"], "outcome": "still_failing",
                "detail": raw.get("error") or raw.get("quarantined")}
    store.mark_dlq(item["id"], status="redriven")
    return {"id": item["id"], "outcome": "ingested"}


def discard(item_id: str) -> None:
    item = store.get_dlq(item_id)
    if not item:
        raise DecisionError(f"DLQ 항목을 찾을 수 없습니다: {item_id}")
    store.mark_dlq(item_id, status="discarded")
    if item["candidate_id"]:
        cand = store.get_candidate(item["candidate_id"])
        if cand and cand["status"] == "dlq":
            store.set_candidate_status(item["candidate_id"], "rejected", decided=True,
                                       reviewer="dlq:discard")


def summary(schema_id: str) -> dict:
    counts = store.candidate_counts(schema_id)
    totals: dict[str, int] = {}
    for per_status in counts.values():
        for status, n in per_status.items():
            totals[status] = totals.get(status, 0) + n
    dlq = store.dlq_counts(schema_id)
    return {
        "candidates": counts, "totals": totals,
        "dlq_open": dlq, "dlq_open_total": sum(dlq.values()),
        "reason_descriptions": {code: codes.describe(code) for code in dlq},
        "policy": store.get_policy(schema_id).to_dict(),
        "runs": store.list_runs(schema_id, limit=10),
        "last_checkup": store.last_report(schema_id, "checkup"),
    }
