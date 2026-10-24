"""2·3단계 — 정형 파일(CSV)을 원천 검증 → 후보 → 게이트 경로로 적재한다.

매핑(값만 담는다):

    {"source_system": "ERP", "class": "SupplyCompany",
     "key": "vendor_id", "name": "vendor_name",
     "properties": {"biz_no": "biz_no", "credit_score": "credit_score"},
     "relations": [{"column": "main_product", "predicate": "SUPPLIES",
                    "target_class": "SupplyProduct"}],
     "expectations": [{"type": "not_null", "column": "vendor_id"}, ...]}

- 노드 키는 `원천시스템:원천키` 다. 다른 원천(문서 추출 등)의 같은 개체와 **합치지 않는다** —
  다중 정체성을 보존하고, 같은 개체인지는 식별자 해소(identity.py)가 SAME_AS 로 잇는다.
- 관계의 목적어는 `클래스:이름` 키로 잇는다. 문서 추출이 만든 노드와 같은 키 형식이다.
- 정형 원천은 결정적이므로 S_llm·S_ground 는 1 로 둔다. 게이트와 S_graph 는 그대로 적용된다.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from . import codes, expectations, ingest_gate, pipeline, store


class MappingError(ValueError):
    pass


def resolve_upload(filename: str, session_id: str = "") -> Path:
    """세션 업로드 폴더 안의 파일만 연다(경로 조작 차단)."""

    from ..files import workspace

    with workspace.session_scope(session_id):
        root = workspace.get_local_upload_root()
    path = (root / filename).resolve()
    if root.resolve() not in path.parents or not path.is_file():
        raise MappingError(f"업로드 파일을 찾을 수 없습니다: {filename}")
    return path


def read_rows(path: Path) -> list[dict]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise MappingError(f"파일 인코딩을 인식할 수 없습니다: {path.name}")
    reader = csv.DictReader(io.StringIO(text))
    return [{(k or "").strip(): (v.strip() if isinstance(v, str) else v) for k, v in row.items()}
            for row in reader]


def check_mapping(mapping: dict, columns: list[str]) -> None:
    for key in ("class", "key", "source_system"):
        if not mapping.get(key):
            raise MappingError(f"매핑에 {key} 가 필요합니다")
    used = [mapping["key"], mapping.get("name") or mapping["key"]]
    used += list((mapping.get("properties") or {}).keys())
    used += [r.get("column") for r in mapping.get("relations") or []]
    missing = [c for c in used if c and c not in columns]
    if missing:
        raise MappingError(f"파일에 없는 컬럼: {missing}")


def _fk_values(ref: dict) -> set[str]:
    prop = ref.get("property") or "name"
    if not ingest_gate.valid_name(ref.get("class", "")) or not ingest_gate.valid_name(prop):
        return set()
    rows = ingest_gate._read(
        f"MATCH (n:_Entity:`{ref['class']}`) WHERE n.`{prop}` IS NOT NULL "
        f"RETURN DISTINCT toString(n.`{prop}`) AS v", {})
    return {r["v"] for r in rows}


def row_candidates(row: dict, index: int, mapping: dict, filename: str) -> list[dict]:
    sys_name = mapping["source_system"]
    key = str(row.get(mapping["key"]) or "").strip()
    name = str(row.get(mapping.get("name") or mapping["key"]) or "").strip() or key
    subject = {"id": f"{sys_name}:{key}", "name": name, "class": mapping["class"],
               "source_system": sys_name, "source_key": key}
    text = ", ".join(f"{k}={v}" for k, v in row.items() if v not in (None, ""))
    evidence = [{"doc": filename, "chunk_id": f"{filename}#row{index + 2}", "row": index + 2,
                 "text": text}]
    signals = {"freq": 1.0, "ground": 1.0, "method": "structured"}
    out = [{"kind": "entity", "subject": subject, "predicate": "", "evidence": evidence,
            "signals": signals}]
    for column, prop in (mapping.get("properties") or {}).items():
        value = row.get(column)
        if value in (None, ""):
            continue  # 결측은 쓰지 않는다 — 보정(imputation)이나 형상 검증이 다룬다
        out.append({"kind": "property", "subject": subject, "predicate": prop, "value": value,
                    "evidence": evidence, "signals": signals})
    for rel in mapping.get("relations") or []:
        value = str(row.get(rel["column"]) or "").strip()
        if not value:
            continue
        out.append({"kind": "relation", "subject": subject, "predicate": rel["predicate"],
                    "object": {"name": value, "class": rel["target_class"]},
                    "evidence": evidence, "signals": signals})
    return out


def ingest(schema_id: str, path: Path, mapping: dict, *, dry_run: bool = False,
           actor: str = "studio:ui", session_id: str = "", deps=None, fk_values=None) -> dict:
    rows = read_rows(path)
    check_mapping(mapping, list(rows[0].keys()) if rows else [])
    report = expectations.evaluate_rows(rows, mapping.get("expectations") or [],
                                        fk_values=fk_values or _fk_values)
    report["file"] = path.name
    if dry_run:
        return {"report": report, "dry_run": True}
    store.save_report(schema_id, "source", path.name, report)
    source_payload = {"source": "tabular", "filename": path.name, "session_id": session_id,
                      "mapping": mapping}

    if report["blocked"]:
        failed = [r for r in report["rules"] if not r["passed"] and r["severity"] == "block"]
        store.add_dlq(schema_id, stage="source", reason_code=codes.SRC_TABLE_BLOCKED,
                      payload=source_payload, reasons=[r["code"] for r in failed],
                      detail="; ".join(f"{r['column']} {r['type']}: {r['observed']} "
                                       f"(기준 {r['threshold']})" for r in failed),
                      source_ref=path.name, candidate_id=f"table:{path.name}")
        return {"report": report, "blocked": True, "stats": None}

    candidates: list[dict] = []
    quarantined = 0
    for index, row in enumerate(rows):
        reasons = report["failing_rows"].get(str(index))
        key = str(row.get(mapping["key"]) or "").strip()
        if reasons or not key:
            reasons = reasons or [codes.ID_MISSING]
            store.add_dlq(schema_id, stage="source", reason_code=reasons[0],
                          payload={**source_payload, "row": row, "row_index": index},
                          reasons=reasons,
                          detail=", ".join(codes.describe(c) for c in reasons),
                          source_ref=f"{path.name}#row{index + 2}",
                          candidate_id=f"row:{path.name}:{index}")
            quarantined += 1
            continue
        candidates.extend(row_candidates(row, index, mapping, path.name))

    run_id = store.start_run(schema_id, "structured", path.name, store.get_policy(schema_id),
                             actor)
    stats = pipeline.process(schema_id, candidates, run_id=run_id, actor=actor,
                             source_ref=path.name, deps=deps)
    stats["rows_quarantined"] = quarantined
    stats["rows_loaded"] = len(rows) - quarantined
    store.finish_run(run_id, stats)
    return {"report": report, "blocked": False, "stats": stats, "run_id": run_id}


def redrive_item(item: dict, resolve_path) -> dict[str, Any]:
    """원천 항목은 **현재 파일**을 다시 읽어 판단한다 — 원천 정제 뒤에 재처리하는 것이 목적이다."""

    payload = item["payload"] or {}
    path = resolve_path(payload["filename"], payload.get("session_id", ""))
    schema_id = item["schema_id"]
    store.mark_dlq(item["id"], attempted=True)
    if item["reason_code"] == codes.SRC_TABLE_BLOCKED:
        result = ingest(schema_id, path, payload["mapping"], actor="studio:redrive",
                        session_id=payload.get("session_id", ""))
        if result["blocked"]:
            return {"id": item["id"], "outcome": "still_failing"}
        store.mark_dlq(item["id"], status="redriven")
        return {"id": item["id"], "outcome": "ingested", "stats": result["stats"]}

    rows = read_rows(path)
    mapping = payload["mapping"]
    old_key = str((payload.get("row") or {}).get(mapping["key"]) or "").strip()
    index = payload.get("row_index", -1)
    # 키가 있던 행은 키로, 키가 없던 행은 같은 위치로 찾는다.
    match = next((i for i, r in enumerate(rows)
                  if old_key and str(r.get(mapping["key"]) or "").strip() == old_key), None)
    if match is None and 0 <= index < len(rows):
        match = index
    if match is None:
        return {"id": item["id"], "outcome": "still_failing", "detail": "행을 찾지 못함"}
    row = rows[match]
    report = expectations.evaluate_rows(rows, mapping.get("expectations") or [],
                                        fk_values=_fk_values)
    reasons = report["failing_rows"].get(str(match))
    if reasons or not str(row.get(mapping["key"]) or "").strip():
        store.mark_dlq(item["id"], reasons=reasons or [codes.ID_MISSING])
        return {"id": item["id"], "outcome": "still_failing", "reasons": reasons}
    run_id = store.start_run(schema_id, "redrive", item["id"], store.get_policy(schema_id),
                             "studio:redrive")
    stats = pipeline.process(schema_id, row_candidates(row, match, mapping, path.name),
                             run_id=run_id, actor="studio:redrive", source_ref=path.name)
    store.finish_run(run_id, stats)
    store.mark_dlq(item["id"], status="redriven")
    return {"id": item["id"], "outcome": "ingested", "stats": stats}
