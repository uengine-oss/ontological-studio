"""품질 파이프라인 HTTP API — 추출 실행, 검수 큐, DLQ, 정책.

검수 결정(`/decide`)은 사람의 판단이라 에이전트 도구로 노출하지 않는다(`causal_apply` 와 같은
원칙). 화면과 사람이 쓰는 경로는 이 라우터뿐이다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import anyio
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..agent_session import session_store
from . import codes, ingest_gate, pipeline, store
from .policy import QualityPolicy

router = APIRouter(prefix="/api/quality", tags=["quality"])


def _schema_or_404(schema_id: str) -> dict:
    schema = session_store.get_schema(schema_id)
    if not schema:
        raise HTTPException(404, f"스키마를 찾을 수 없습니다: {schema_id}")
    return schema


# ── 정책 ────────────────────────────────────────────────────────────────────

@router.get("/policy/{schema_id}")
async def get_policy(schema_id: str) -> dict:
    _schema_or_404(schema_id)
    return {"schema_id": schema_id, "policy": store.get_policy(schema_id).to_dict()}


@router.put("/policy/{schema_id}")
async def put_policy(schema_id: str, body: dict[str, Any]) -> dict:
    _schema_or_404(schema_id)
    merged = {**store.get_policy(schema_id).to_dict(), **(body.get("policy") or body)}
    policy = QualityPolicy.from_dict(merged)
    errors = policy.validate()
    if errors:
        raise HTTPException(422, "; ".join(errors))
    store.save_policy(schema_id, policy)
    return {"schema_id": schema_id, "policy": policy.to_dict()}


# ── 추출 ────────────────────────────────────────────────────────────────────

class ExtractRequest(BaseModel):
    schema_id: str
    text: str = ""
    filename: str = ""          # 업로드 폴더의 파일 이름
    session_id: str = ""
    doc: str = ""
    samples: int | None = Field(default=None, ge=1, le=10)
    max_chunks: int = Field(default=50, ge=1, le=500)


def read_document(filename: str, session_id: str = "") -> str:
    from ..document_indexing.service import DocumentIndexingService
    from ..files import workspace

    with workspace.session_scope(session_id):
        root = workspace.get_local_upload_root()
    path = (root / filename).resolve()
    if root.resolve() not in path.parents or not path.is_file():
        raise HTTPException(404, f"업로드 파일을 찾을 수 없습니다: {filename}")
    if path.suffix.lower() == ".pdf":
        try:
            import pdfplumber

            with pdfplumber.open(str(path)) as pdf:
                return "\n\n".join((page.extract_text() or "") for page in pdf.pages)
        except Exception as exc:
            raise HTTPException(422, f"PDF 텍스트를 읽지 못했습니다: {exc}") from exc
    return DocumentIndexingService._read_document_text(path)


@router.post("/extract")
async def extract(req: ExtractRequest) -> dict:
    from . import extraction

    _schema_or_404(req.schema_id)
    text = req.text
    doc = req.doc or req.filename or "pasted-text"
    if not text and req.filename:
        text = read_document(req.filename, req.session_id)
    if not text.strip():
        raise HTTPException(422, "추출할 텍스트가 없습니다 (text 또는 filename)")
    try:
        return await anyio.to_thread.run_sync(
            lambda: extraction.run_extraction(
                req.schema_id, text, doc=Path(doc).name, actor="studio:ui",
                samples=req.samples, max_chunks=req.max_chunks))
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


# ── 검수 큐 ─────────────────────────────────────────────────────────────────

@router.get("/candidates")
async def list_candidates(schema_id: str, status: str = "pending", kind: str = "",
                          limit: int = 100, offset: int = 0) -> dict:
    _schema_or_404(schema_id)
    items = store.list_candidates(schema_id, status=status, kind=kind,
                                  limit=max(1, min(limit, 500)), offset=max(0, offset))
    return {"items": items, "count": len(items)}


@router.get("/candidates/{candidate_id}")
async def get_candidate(candidate_id: str) -> dict:
    row = store.get_candidate(candidate_id)
    if not row:
        raise HTTPException(404, "후보를 찾을 수 없습니다")
    return row


@router.get("/candidates/{candidate_id}/neighborhood")
async def candidate_neighborhood(candidate_id: str) -> dict:
    row = store.get_candidate(candidate_id)
    if not row:
        raise HTTPException(404, "후보를 찾을 수 없습니다")
    keys = []
    if row["kind"] != "tbox":
        keys.append(ingest_gate.entity_key(row["subject"] or {}))
        if row["kind"] == "relation":
            keys.append(ingest_gate.entity_key(row["object"] or {}))
    try:
        graph = await anyio.to_thread.run_sync(lambda: ingest_gate.neighborhood(keys))
    except Exception as exc:  # noqa: BLE001 — 그래프가 없어도 검수는 할 수 있어야 한다
        return {"nodes": [], "edges": [], "error": str(exc)[:200], "keys": keys}
    return {**graph, "keys": keys}


class DecideRequest(BaseModel):
    decision: str
    reviewer: str = "reviewer"
    edit: dict[str, Any] | None = None


@router.post("/candidates/{candidate_id}/decide")
async def decide(candidate_id: str, req: DecideRequest) -> dict:
    try:
        return await anyio.to_thread.run_sync(
            lambda: pipeline.decide(candidate_id, req.decision, reviewer=req.reviewer,
                                    edit=req.edit))
    except pipeline.DecisionError as exc:
        raise HTTPException(422, str(exc)) from exc


class BulkDecideRequest(BaseModel):
    ids: list[str]
    decision: str
    reviewer: str = "reviewer"


@router.post("/candidates/bulk-decide")
async def bulk_decide(req: BulkDecideRequest) -> dict:
    if req.decision not in ("approve", "reject"):
        raise HTTPException(422, "일괄 처리는 approve | reject 만 됩니다")

    def _run() -> list[dict]:
        out = []
        for cid in req.ids:
            try:
                out.append(pipeline.decide(cid, req.decision, reviewer=req.reviewer))
            except pipeline.DecisionError as exc:
                out.append({"id": cid, "error": str(exc)})
        return out

    return {"results": await anyio.to_thread.run_sync(_run)}


# ── DLQ ─────────────────────────────────────────────────────────────────────

@router.get("/dlq")
async def list_dlq(schema_id: str, status: str = "open", reason_code: str = "",
                   limit: int = 200) -> dict:
    _schema_or_404(schema_id)
    items = store.list_dlq(schema_id, status=status, reason_code=reason_code,
                           limit=max(1, min(limit, 1000)))
    for item in items:
        item["reason_description"] = codes.describe(item["reason_code"])
    return {"items": items, "counts": store.dlq_counts(schema_id, status or "open")}


class RedriveRequest(BaseModel):
    ids: list[str] = []
    schema_id: str = ""
    reason_code: str = ""       # ids 가 비면 이 스키마·코드의 열린 항목 전체


@router.post("/dlq/redrive")
async def redrive(req: RedriveRequest) -> dict:
    ids = list(req.ids)
    if not ids and req.schema_id:
        ids = [i["id"] for i in store.list_dlq(req.schema_id, status="open",
                                               reason_code=req.reason_code, limit=1000)]
    if not ids:
        raise HTTPException(422, "재처리할 항목이 없습니다")

    def _run() -> dict:
        from . import extraction

        extract_items = []
        other = []
        for item_id in ids:
            item = store.get_dlq(item_id)
            if item and item["stage"] == "extract" and item["status"] == "open":
                extract_items.append(item)
            else:
                other.append(item_id)
        result = pipeline.redrive(other) if other else {"results": []}
        for item in extract_items:
            payload = item["payload"] or {}
            store.mark_dlq(item["id"], attempted=True)
            try:
                stats = extraction.run_extraction(item["schema_id"], payload.get("text", ""),
                                                  doc=payload.get("doc", "document"),
                                                  actor="studio:redrive", max_chunks=5)
            except Exception as exc:  # noqa: BLE001
                result["results"].append({"id": item["id"], "outcome": "still_failing",
                                          "detail": str(exc)[:200]})
                continue
            if stats["parse_errors"]:
                result["results"].append({"id": item["id"], "outcome": "still_failing"})
            else:
                store.mark_dlq(item["id"], status="redriven")
                result["results"].append({"id": item["id"], "outcome": "reextracted",
                                          "run_id": stats["run_id"]})
        return result

    return await anyio.to_thread.run_sync(_run)


@router.post("/dlq/{item_id}/discard")
async def discard(item_id: str) -> dict:
    try:
        pipeline.discard(item_id)
    except pipeline.DecisionError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {"id": item_id, "status": "discarded"}


# ── 요약 ────────────────────────────────────────────────────────────────────

@router.get("/summary")
async def summary(schema_id: str) -> dict:
    _schema_or_404(schema_id)
    return pipeline.summary(schema_id)


@router.get("/codes")
async def reason_codes() -> dict:
    return {"codes": codes.DESCRIPTIONS, "hard": sorted(codes.HARD), "soft": sorted(codes.SOFT)}


# ── 2단계: 원천 검증 · 형상 · 린팅 ───────────────────────────────────────────

class RuleRequest(BaseModel):
    schema_id: str
    layer: str                  # source | shape
    rule: dict[str, Any]
    target: str = ""


@router.get("/rules")
async def list_rules(schema_id: str, layer: str = "") -> dict:
    _schema_or_404(schema_id)
    return {"items": store.list_rules(schema_id, layer=layer)}


@router.post("/rules")
async def add_rule(req: RuleRequest) -> dict:
    from . import expectations, shapes

    _schema_or_404(req.schema_id)
    if req.layer == "source":
        try:
            expectations.validate_rule(req.rule)
        except expectations.RuleError as exc:
            raise HTTPException(422, str(exc)) from exc
    elif req.layer == "shape":
        if req.rule.get("kind") not in shapes.KINDS:
            raise HTTPException(422, f"shape kind 는 {sorted(shapes.KINDS)} 중 하나입니다")
    else:
        raise HTTPException(422, "layer 는 source | shape 입니다")
    return {"id": store.add_rule(req.schema_id, req.layer, req.rule, req.target)}


@router.delete("/rules/{rule_id}")
async def delete_rule(rule_id: str) -> dict:
    store.delete_rule(rule_id)
    return {"id": rule_id, "deleted": True}


class TabularRequest(BaseModel):
    schema_id: str
    filename: str
    session_id: str = ""
    mapping: dict[str, Any]
    dry_run: bool = False


@router.post("/source/ingest")
async def source_ingest(req: TabularRequest) -> dict:
    from . import tabular

    _schema_or_404(req.schema_id)
    try:
        path = tabular.resolve_upload(req.filename, req.session_id)
        return await anyio.to_thread.run_sync(lambda: tabular.ingest(
            req.schema_id, path, req.mapping, dry_run=req.dry_run, session_id=req.session_id))
    except (tabular.MappingError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc


class TableCheckRequest(BaseModel):
    schema_id: str
    datasource: str
    table: str
    rules: list[dict[str, Any]]


@router.post("/source/check-table")
async def source_check_table(req: TableCheckRequest) -> dict:
    """바인딩된 원천 테이블 — 집계 SQL 을 text2sql 경유로 실행한다."""

    from . import expectations

    _schema_or_404(req.schema_id)
    try:
        report = await anyio.to_thread.run_sync(
            lambda: expectations.evaluate_table(req.datasource, req.table, req.rules))
    except expectations.RuleError as exc:
        raise HTTPException(422, str(exc)) from exc
    store.save_report(req.schema_id, "source", f"{req.datasource}.{req.table}", report)
    if report["blocked"]:
        store.add_dlq(req.schema_id, stage="source", reason_code=codes.SRC_TABLE_BLOCKED,
                      payload={"source": "table", **req.model_dump()},
                      reasons=[r["code"] for r in report["rules"] if not r.get("passed")],
                      detail=f"{req.table} 적재 중단", source_ref=req.table,
                      candidate_id=f"table:{req.datasource}.{req.table}")
    return report


@router.get("/shapes")
async def list_shapes(schema_id: str) -> dict:
    from . import shapes

    schema = _schema_or_404(schema_id)
    items = shapes.generate(schema, store.list_rules(schema_id, layer="shape"))
    return {"items": [{**s, "description": shapes.describe_shape(s)} for s in items]}


class SchemaRequest(BaseModel):
    schema_id: str


@router.post("/shapes/run")
async def run_shapes(req: SchemaRequest) -> dict:
    from . import shapes

    _schema_or_404(req.schema_id)
    return await anyio.to_thread.run_sync(lambda: shapes.run(req.schema_id))


@router.post("/lint")
async def run_lint(req: SchemaRequest) -> dict:
    from . import lint

    _schema_or_404(req.schema_id)
    return await anyio.to_thread.run_sync(lambda: lint.run(req.schema_id))


@router.get("/reports")
async def reports(schema_id: str, limit: int = 20) -> dict:
    _schema_or_404(schema_id)
    return {"items": store.latest_reports(schema_id, limit=max(1, min(limit, 100)))}


# ── 3단계: 식별자 해소 · 결측 보정 ───────────────────────────────────────────

@router.post("/identity/run")
async def identity_run(req: SchemaRequest) -> dict:
    from . import identity

    _schema_or_404(req.schema_id)
    return await anyio.to_thread.run_sync(lambda: identity.run(req.schema_id))


@router.get("/identity/clusters")
async def identity_clusters(schema_id: str) -> dict:
    from . import identity

    _schema_or_404(schema_id)
    return {"items": await anyio.to_thread.run_sync(lambda: identity.clusters(schema_id))}


class ResolveRequest(BaseModel):
    value: Any
    source: str = ""
    reviewer: str = "reviewer"


@router.post("/identity/conflicts/{item_id}/resolve")
async def identity_resolve(item_id: str, req: ResolveRequest) -> dict:
    from . import identity

    try:
        return identity.resolve_conflict(item_id, req.value, req.source, req.reviewer)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/impute")
async def impute(req: SchemaRequest) -> dict:
    from . import imputation

    _schema_or_404(req.schema_id)
    return await anyio.to_thread.run_sync(lambda: imputation.run(req.schema_id))


# ── 4단계: KGE · 학습 데이터 내보내기 ────────────────────────────────────────

@router.post("/kge/train")
async def kge_train(req: SchemaRequest) -> dict:
    from . import kge

    _schema_or_404(req.schema_id)
    try:
        return await anyio.to_thread.run_sync(lambda: kge.train_for_schema(req.schema_id))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/kge")
async def kge_status(schema_id: str) -> dict:
    from . import kge

    _schema_or_404(schema_id)
    return kge.status(schema_id)


@router.get("/export/feedback.jsonl")
async def export_feedback(schema_id: str):
    """검수 판정 → 파인튜닝용 대화 형식 JSONL. 승인·수정은 정답, 기각은 음성 예시."""

    import json as _json

    from fastapi.responses import PlainTextResponse

    _schema_or_404(schema_id)
    lines = []
    for fb in store.recent_feedback(schema_id, limit=10000):
        before = {k: v for k, v in (fb["before"] or {}).items() if k != "evidence"}
        evidence = " ".join(e.get("quote") or e.get("text", "")[:300]
                            for e in (fb["before"] or {}).get("evidence") or [])
        answer = fb["after"] if fb["decision"] in ("approve", "edit") else None
        lines.append(_json.dumps({
            "decision": fb["decision"], "label": answer is not None,
            "messages": [{"role": "user", "content": evidence},
                         {"role": "assistant", "content": _json.dumps(
                             answer or before, ensure_ascii=False)}]}, ensure_ascii=False))
    return PlainTextResponse("\n".join(lines) + ("\n" if lines else ""),
                             media_type="application/jsonl")


@router.get("/export/kge-triples.tsv")
async def export_triples(schema_id: str):
    """KGE 재학습용 양성 삼중주 — 그래프의 관계(자동 적재 + 사람 승인분)."""

    from fastapi.responses import PlainTextResponse

    from . import kge

    schema = _schema_or_404(schema_id)
    triples = await anyio.to_thread.run_sync(lambda: kge.graph_triples(schema))
    return PlainTextResponse("".join(f"{h}\t{r}\t{t}\n" for h, r, t in triples),
                             media_type="text/tab-separated-values")


class PreviewRequest(BaseModel):
    filename: str
    session_id: str = ""


@router.post("/source/preview")
async def source_preview(req: PreviewRequest) -> dict:
    """정형 파일의 컬럼과 앞쪽 행 — 화면이 매핑 초안을 만드는 데 쓴다."""

    from . import tabular

    try:
        rows = tabular.read_rows(tabular.resolve_upload(req.filename, req.session_id))
    except tabular.MappingError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"columns": list(rows[0].keys()) if rows else [], "rows": rows[:8],
            "row_count": len(rows)}


@router.get("/kge/score")
async def kge_score(schema_id: str, h: str, r: str, t: str) -> dict:
    """(h, r, t) 의 KGE 확률과 (h, r, ?) 상위 꼬리 — 링크 예측이 왜 그렇게 판단했는지 보여 준다."""

    from . import kge

    _schema_or_404(schema_id)
    try:
        return kge.score_keys(schema_id, h, r, t)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


# ── 쉬운 화면용: 한 번에 점검 · 직접 입력 ────────────────────────────────────

@router.post("/checkup")
async def checkup(req: SchemaRequest) -> dict:
    """형상 검증 · 고립 노드 · 식별자 해소 · 누락 보정 제안을 한 번에 (빌드 스킬과 같은 함수)."""

    from . import checkup as checkup_mod

    _schema_or_404(req.schema_id)
    return await anyio.to_thread.run_sync(lambda: checkup_mod.run(req.schema_id))


@router.get("/review-status")
async def review_status(schema_id: str) -> dict:
    from . import checkup as checkup_mod

    _schema_or_404(schema_id)
    return checkup_mod.review_status(schema_id)


class ManualValueRequest(BaseModel):
    schema_id: str
    key: str
    name: str = ""
    class_name: str
    property: str
    value: Any
    reviewer: str = "studio-user"


@router.post("/manual-value")
async def manual_value(req: ManualValueRequest) -> dict:
    """사람이 빠진 값을 직접 넣는다. 사람 입력도 같은 게이트를 지나 그래프에 쓰인다."""

    from . import shapes

    _schema_or_404(req.schema_id)
    candidate = {"kind": "property",
                 "subject": {"id": req.key, "name": req.name or req.key, "class": req.class_name},
                 "predicate": req.property, "value": req.value,
                 "evidence": [{"doc": "사람 입력", "text": f"{req.reviewer} 가 직접 입력"}]}
    run_id = store.start_run(req.schema_id, "manual", req.key, store.get_policy(req.schema_id),
                             req.reviewer)
    row, _ = store.upsert_candidate(req.schema_id, run_id, candidate, scores={"method": "manual"},
                                    s_c=1.0, reasons=[], status="pending")
    try:
        result = await anyio.to_thread.run_sync(
            lambda: pipeline.decide(row["id"], "approve", reviewer=req.reviewer))
    except pipeline.DecisionError as exc:
        store.set_candidate_status(row["id"], "rejected", reviewer=req.reviewer, decided=True)
        raise HTTPException(422, str(exc)) from exc
    shape = await anyio.to_thread.run_sync(lambda: shapes.run(req.schema_id))
    return {**result, "resolved": shape["resolved"]}
