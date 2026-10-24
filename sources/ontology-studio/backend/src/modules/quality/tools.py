"""빌드 에이전트용 품질 도구.

에이전트는 추출을 **요청**하고 결과를 **읽을** 수만 있다. 검수 결정(승인·기각·수정)과
DLQ 재처리는 도구로 주지 않는다 — 사람의 판단을 구조적으로 강제한다(`causal_apply` 와 같은
이유).
"""

from __future__ import annotations

import json

from ..agent_session import session_store
from . import pipeline


def extract_triples(source: str, schema_name: str, samples: int = 0) -> str:
    """문서 텍스트(또는 /workspace/ 아래 파일 경로)에서 스키마 제약을 지키는 엔터티·관계·속성 후보를
    LLM 으로 추출한다. 결과는 바로 그래프에 쓰이지 않는다: 신뢰도 S_c ≥ 0.85 는 자동 적재,
    0.60~0.85 는 사람 검수 큐, 그 미만이나 스키마 위반은 DLQ 로 간다. 실행 통계를 돌려준다."""

    from . import extraction

    try:
        schema = session_store.get_schema_by_name(schema_name)
        if not schema:
            return json.dumps({"error": f"스키마를 찾을 수 없습니다: {schema_name}"},
                              ensure_ascii=False)
        text, doc = source, "agent-text"
        stripped = source.strip()
        if stripped.startswith("/workspace/") and "\n" not in stripped:
            from ...shared.sandbox import get_sandbox_backend

            download = get_sandbox_backend().download_files([stripped])[0]
            if download.error or download.content is None:
                return json.dumps({"error": f"파일을 읽을 수 없습니다: {stripped}"},
                                  ensure_ascii=False)
            text = download.content.decode("utf-8", errors="replace")
            doc = stripped.rsplit("/", 1)[-1]
        stats = extraction.run_extraction(schema["id"], text, doc=doc, actor="studio:agent",
                                          samples=samples or None, max_chunks=50)
        stats["note"] = ("검수 대기(pending)와 DLQ 항목은 사용자가 품질 화면에서 판단합니다. "
                         "대신 승인하거나 재처리하지 마세요.")
        return json.dumps(stats, ensure_ascii=False, default=str)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def quality_report(schema_name: str) -> str:
    """스키마의 추출 후보 상태별 개수, 열린 DLQ 원인 코드별 개수, 최근 실행 통계를 돌려준다."""

    try:
        schema = session_store.get_schema_by_name(schema_name)
        if not schema:
            return json.dumps({"error": f"스키마를 찾을 수 없습니다: {schema_name}"},
                              ensure_ascii=False)
        report = pipeline.summary(schema["id"])
        report.pop("policy", None)
        return json.dumps(report, ensure_ascii=False, default=str)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def table_ingest(source: str, mapping_json: str, schema_name: str, dry_run: bool = False) -> str:
    """정형 파일(CSV, /workspace/ 경로)을 원천 검증 규칙으로 점검한 뒤 신뢰도 게이트로 적재한다.
    mapping_json: {"source_system", "class", "key", "name", "properties": {열: 속성},
    "relations": [{"column", "predicate", "target_class"}], "expectations": [{"type": not_null|unique|
    between|in_set|fk, "column", "severity": row|block, ...}]}. 실패한 행은 보류함으로 가고, block 규칙이
    실패하면 아무것도 넣지 않는다. dry_run=true 면 점검만 한다."""

    import tempfile
    from pathlib import Path

    from . import tabular

    try:
        schema = session_store.get_schema_by_name(schema_name)
        if not schema:
            return json.dumps({"error": f"스키마를 찾을 수 없습니다: {schema_name}"}, ensure_ascii=False)
        mapping = json.loads(mapping_json) if isinstance(mapping_json, str) else mapping_json
        path_text = source.strip()
        filename = path_text.rsplit("/", 1)[-1]
        session = _current_session()
        local = None
        try:
            local = tabular.resolve_upload(filename, session)
        except tabular.MappingError:
            if path_text.startswith("/workspace/"):
                from ...shared.sandbox import get_sandbox_backend

                download = get_sandbox_backend().download_files([path_text])[0]
                if download.error or download.content is None:
                    return json.dumps({"error": f"파일을 읽을 수 없습니다: {path_text}"},
                                      ensure_ascii=False)
                local = Path(tempfile.mkdtemp(prefix="table-ingest-")) / filename
                local.write_bytes(download.content)
            elif Path(path_text).is_file():
                local = Path(path_text)
        if local is None:
            return json.dumps({"error": f"파일을 찾을 수 없습니다: {source}"}, ensure_ascii=False)
        result = tabular.ingest(schema["id"], local, mapping, dry_run=dry_run, actor="studio:agent",
                                session_id=session)
        report = result["report"]
        out = {"blocked": result.get("blocked", False), "dry_run": dry_run,
               "rows": report["rows"], "stats": result.get("stats"),
               "failed_rules": [{k: r[k] for k in ("type", "column", "severity", "failing_count",
                                                  "observed")} for r in report["rules"] if not r["passed"]],
               "note": "보류된 행은 사용자가 검수 탭에서 판단합니다. 대신 처리하지 마세요."}
        return json.dumps(out, ensure_ascii=False, default=str)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def quality_checkup(schema_name: str) -> str:
    """구축이 끝난 뒤 지식 지도를 한 번에 점검한다: 필수 속성 누락·형식(형상 검증), 연결 없는 노드,
    다른 원천의 같은 대상(SAME_AS 자동 연결·확인 요청), 값 충돌, 빠진 값 제안. 결과 숫자와, 사람이
    검수 탭에서 판단할 건수(to_review, held)를 돌려준다. 승인·재처리는 하지 않는다."""

    from . import checkup

    try:
        schema = session_store.get_schema_by_name(schema_name)
        if not schema:
            return json.dumps({"error": f"스키마를 찾을 수 없습니다: {schema_name}"}, ensure_ascii=False)
        report = checkup.run(schema["id"])
        report.pop("details", None)
        report["review"] = checkup.review_status(schema["id"])
        return json.dumps(report, ensure_ascii=False, default=str)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def _current_session() -> str:
    try:
        from ..files import workspace

        return workspace._current_session.get()
    except Exception:  # noqa: BLE001
        return ""
