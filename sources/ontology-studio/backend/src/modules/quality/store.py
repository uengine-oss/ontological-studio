"""품질 파이프라인의 SQLite 저장소.

Studio 의 관리 DB(`sessions.db`)에 같이 둔다 — 스키마 정의(`ontology_schemas` 등)가 거기
있고, 후보·DLQ 는 스키마에 딸린 것이라 CASCADE 로 함께 지워져야 한다.
`causal_hypotheses` 와 같은 원칙: 그래프에는 통과한 것만 가고, 판단 대기 중인 것은 여기 있다.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Any

from ..agent_session import session_store
from .policy import QualityPolicy

_READY = False


def _conn():
    return session_store._get_conn()


def ensure_tables() -> None:
    global _READY
    session_store._ensure_schema_tables()
    conn = _conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS quality_policy (
            schema_id   TEXT PRIMARY KEY,
            policy_json TEXT NOT NULL DEFAULT '{}',
            updated_at  REAL NOT NULL,
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS extraction_runs (
            run_id      TEXT PRIMARY KEY,
            schema_id   TEXT NOT NULL,
            source_kind TEXT NOT NULL,          -- llm_extract | parser | redrive
            source_ref  TEXT NOT NULL DEFAULT '',
            policy_json TEXT NOT NULL DEFAULT '{}',
            stats_json  TEXT NOT NULL DEFAULT '{}',
            actor       TEXT NOT NULL DEFAULT '',
            started_at  REAL NOT NULL,
            finished_at REAL,
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );

        -- 그래프에 쓰기 전의 지식 요소. fingerprint 는 (스키마, 종류, 주어, 술어, 목적어)라서
        -- 같은 사실을 다시 추출해도 한 행이고, 사람이 내린 결정이 재실행에 덮이지 않는다.
        CREATE TABLE IF NOT EXISTS triple_candidates (
            id            TEXT PRIMARY KEY,
            schema_id     TEXT NOT NULL,
            run_id        TEXT NOT NULL,
            fingerprint   TEXT NOT NULL,
            kind          TEXT NOT NULL,        -- entity | relation | property | tbox
            subject_json  TEXT NOT NULL DEFAULT '{}',
            predicate     TEXT NOT NULL DEFAULT '',
            object_json   TEXT NOT NULL DEFAULT '{}',
            value_json    TEXT NOT NULL DEFAULT 'null',
            evidence_json TEXT NOT NULL DEFAULT '[]',
            scores_json   TEXT NOT NULL DEFAULT '{}',
            s_c           REAL NOT NULL DEFAULT 0,
            reasons       TEXT NOT NULL DEFAULT '[]',
            status        TEXT NOT NULL,        -- auto_ingested | pending | approved | edited
                                                -- | rejected | dlq
            reviewer      TEXT NOT NULL DEFAULT '',
            decided_at    REAL,
            edit_json     TEXT NOT NULL DEFAULT '{}',
            created_at    REAL NOT NULL,
            updated_at    REAL NOT NULL,
            UNIQUE (schema_id, fingerprint),
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_triple_candidates_status
            ON triple_candidates(schema_id, status, s_c);

        -- 검수 결정의 이력. few-shot 예시 풀과 학습 데이터셋의 원천이다.
        CREATE TABLE IF NOT EXISTS review_feedback (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            schema_id    TEXT NOT NULL,
            candidate_id TEXT NOT NULL,
            decision     TEXT NOT NULL,         -- approve | reject | edit
            before_json  TEXT NOT NULL,
            after_json   TEXT NOT NULL DEFAULT '{}',
            reviewer     TEXT NOT NULL DEFAULT '',
            created_at   REAL NOT NULL,
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );

        -- 검증을 통과하지 못한 것. 원인 코드와 함께 남고, 규칙을 고친 뒤 Re-drive 한다.
        CREATE TABLE IF NOT EXISTS dlq_items (
            id           TEXT PRIMARY KEY,
            schema_id    TEXT NOT NULL,
            stage        TEXT NOT NULL,         -- source | extract | gate | shape | identity
                                                -- | lint | write
            source_ref   TEXT NOT NULL DEFAULT '',
            candidate_id TEXT NOT NULL DEFAULT '',
            payload_json TEXT NOT NULL DEFAULT '{}',
            reason_code  TEXT NOT NULL,
            reasons      TEXT NOT NULL DEFAULT '[]',
            detail       TEXT NOT NULL DEFAULT '',
            attempts     INTEGER NOT NULL DEFAULT 0,
            status       TEXT NOT NULL DEFAULT 'open',   -- open | redriven | discarded
            first_seen   REAL NOT NULL,
            last_attempt REAL,
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_dlq_items_status
            ON dlq_items(schema_id, status, reason_code);

        -- 원천 Expectation · 그래프 Shape 사용자 규칙 (2단계). 스키마에서 자동 생성되는
        -- 규칙은 저장하지 않는다 — 스키마가 바뀌면 같이 바뀌어야 하기 때문이다.
        CREATE TABLE IF NOT EXISTS quality_rules (
            id          TEXT PRIMARY KEY,
            schema_id   TEXT NOT NULL,
            layer       TEXT NOT NULL,          -- source | shape
            target      TEXT NOT NULL DEFAULT '',
            rule_json   TEXT NOT NULL,
            enabled     INTEGER NOT NULL DEFAULT 1,
            created_at  REAL NOT NULL,
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );

        -- 검증 실행 보고서 (원천·형상·린팅)
        CREATE TABLE IF NOT EXISTS validation_reports (
            id          TEXT PRIMARY KEY,
            schema_id   TEXT NOT NULL,
            layer       TEXT NOT NULL,          -- source | shape | lint | identity | impute
            target      TEXT NOT NULL DEFAULT '',
            report_json TEXT NOT NULL,
            created_at  REAL NOT NULL,
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );

        -- 다중 소스 충돌의 사람 선택. 그래프 값을 덮어쓰지 않고 '대표 값' 만 기록한다.
        CREATE TABLE IF NOT EXISTS identity_preferences (
            schema_id   TEXT NOT NULL,
            cluster_key TEXT NOT NULL,
            property    TEXT NOT NULL,
            value_json  TEXT NOT NULL,
            source      TEXT NOT NULL DEFAULT '',
            reviewer    TEXT NOT NULL DEFAULT '',
            created_at  REAL NOT NULL,
            PRIMARY KEY (schema_id, cluster_key, property),
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );

        -- 4단계 KGE 모델 (TransE). 스키마당 하나.
        CREATE TABLE IF NOT EXISTS kge_models (
            schema_id   TEXT PRIMARY KEY,
            model_json  TEXT NOT NULL,
            stats_json  TEXT NOT NULL DEFAULT '{}',
            trained_at  REAL NOT NULL,
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );
    """)
    conn.commit()
    _READY = True


def _ready() -> None:
    if not _READY:
        ensure_tables()


def _loads(text: str | None, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


# ── 정책 ────────────────────────────────────────────────────────────────────

def get_policy(schema_id: str) -> QualityPolicy:
    _ready()
    row = _conn().execute(
        "SELECT policy_json FROM quality_policy WHERE schema_id = ?", (schema_id,)).fetchone()
    return QualityPolicy.from_dict(_loads(row[0], {}) if row else {})


def save_policy(schema_id: str, policy: QualityPolicy) -> None:
    _ready()
    conn = _conn()
    conn.execute(
        "INSERT INTO quality_policy (schema_id, policy_json, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(schema_id) DO UPDATE SET policy_json = excluded.policy_json, "
        "updated_at = excluded.updated_at",
        (schema_id, _dumps(policy.to_dict()), time.time()),
    )
    conn.commit()


# ── 실행 ────────────────────────────────────────────────────────────────────

def start_run(schema_id: str, source_kind: str, source_ref: str, policy: QualityPolicy,
              actor: str = "") -> str:
    _ready()
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    conn = _conn()
    conn.execute(
        "INSERT INTO extraction_runs (run_id, schema_id, source_kind, source_ref, policy_json, "
        "actor, started_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (run_id, schema_id, source_kind, source_ref, _dumps(policy.to_dict()), actor, time.time()),
    )
    conn.commit()
    return run_id


def finish_run(run_id: str, stats: dict) -> None:
    conn = _conn()
    conn.execute("UPDATE extraction_runs SET stats_json = ?, finished_at = ? WHERE run_id = ?",
                 (_dumps(stats), time.time(), run_id))
    conn.commit()


def list_runs(schema_id: str, limit: int = 20) -> list[dict]:
    _ready()
    rows = _conn().execute(
        "SELECT run_id, source_kind, source_ref, stats_json, actor, started_at, finished_at "
        "FROM extraction_runs WHERE schema_id = ? ORDER BY started_at DESC LIMIT ?",
        (schema_id, limit)).fetchall()
    return [{"run_id": r[0], "source_kind": r[1], "source_ref": r[2],
             "stats": _loads(r[3], {}), "actor": r[4], "started_at": r[5],
             "finished_at": r[6]} for r in rows]


# ── 후보 ────────────────────────────────────────────────────────────────────

def _entity_key(entity: dict | None) -> str:
    entity = entity or {}
    key = (entity.get("id") or entity.get("name") or "").strip().lower()
    return f"{entity.get('class', '')}:{key}"


def fingerprint(schema_id: str, candidate: dict) -> str:
    kind = candidate.get("kind", "")
    if kind == "tbox":
        tbox = candidate.get("tbox") or {}
        basis = f"tbox|{tbox.get('kind', '')}|{tbox.get('name', '')}|" \
                f"{tbox.get('from_class', '')}|{tbox.get('to_class', '')}"
    elif kind == "identity":
        # 쌍은 순서가 없다 — (A, B) 와 (B, A) 는 같은 제안이다.
        pair = sorted([_entity_key(candidate.get("subject")), _entity_key(candidate.get("object"))])
        basis = f"identity|{pair[0]}|{pair[1]}"
    else:
        value = candidate.get("value")
        basis = "|".join([
            kind, _entity_key(candidate.get("subject")), candidate.get("predicate") or "",
            _entity_key(candidate.get("object")) if kind == "relation" else "",
            str(value).strip().lower() if kind == "property" else "",
        ])
    return hashlib.sha1(f"{schema_id}|{basis}".encode()).hexdigest()


_DECIDED = ("approved", "edited", "rejected")
_COLUMNS = ("id, schema_id, run_id, fingerprint, kind, subject_json, predicate, object_json, "
            "value_json, evidence_json, scores_json, s_c, reasons, status, reviewer, "
            "decided_at, edit_json, created_at, updated_at")


def _row_to_candidate(row) -> dict:
    return {
        "id": row[0], "schema_id": row[1], "run_id": row[2], "fingerprint": row[3],
        "kind": row[4], "subject": _loads(row[5], {}), "predicate": row[6],
        "object": _loads(row[7], {}), "value": _loads(row[8], None),
        "evidence": _loads(row[9], []), "scores": _loads(row[10], {}), "s_c": row[11],
        "reasons": _loads(row[12], []), "status": row[13], "reviewer": row[14],
        "decided_at": row[15], "edit": _loads(row[16], {}), "created_at": row[17],
        "updated_at": row[18],
    }


def get_candidate(candidate_id: str) -> dict | None:
    _ready()
    row = _conn().execute(f"SELECT {_COLUMNS} FROM triple_candidates WHERE id = ?",
                          (candidate_id,)).fetchone()
    return _row_to_candidate(row) if row else None


def get_candidate_by_fingerprint(schema_id: str, fp: str) -> dict | None:
    _ready()
    row = _conn().execute(
        f"SELECT {_COLUMNS} FROM triple_candidates WHERE schema_id = ? AND fingerprint = ?",
        (schema_id, fp)).fetchone()
    return _row_to_candidate(row) if row else None


def upsert_candidate(schema_id: str, run_id: str, candidate: dict, *, scores: dict,
                     s_c: float, reasons: list[str], status: str) -> tuple[dict, bool]:
    """후보를 저장한다. 이미 사람이 결정한 행은 바꾸지 않고 (행, False) 를 돌려준다.

    근거(evidence)는 덮지 않고 합친다 — 같은 사실이 여러 청크에서 나오면 근거가 늘어난다.
    """

    _ready()
    conn = _conn()
    fp = fingerprint(schema_id, candidate)
    existing = get_candidate_by_fingerprint(schema_id, fp)
    now = time.time()
    evidence = list(candidate.get("evidence") or [])
    if existing:
        merged = list(existing["evidence"])
        seen = {(e.get("chunk_id"), e.get("start")) for e in merged if isinstance(e, dict)}
        for item in evidence:
            if (item.get("chunk_id"), item.get("start")) not in seen:
                merged.append(item)
        if existing["status"] in _DECIDED:
            conn.execute("UPDATE triple_candidates SET evidence_json = ?, updated_at = ? "
                         "WHERE id = ?", (_dumps(merged[:20]), now, existing["id"]))
            conn.commit()
            existing["evidence"] = merged[:20]
            return existing, False
        conn.execute(
            "UPDATE triple_candidates SET run_id = ?, subject_json = ?, predicate = ?, "
            "object_json = ?, value_json = ?, evidence_json = ?, scores_json = ?, s_c = ?, "
            "reasons = ?, status = ?, updated_at = ? WHERE id = ?",
            (run_id, _dumps(candidate.get("subject") or {}), candidate.get("predicate") or "",
             _dumps(candidate.get("object") or candidate.get("tbox") or {}),
             _dumps(candidate.get("value")), _dumps(merged[:20]), _dumps(scores), s_c,
             _dumps(reasons), status, now, existing["id"]),
        )
        conn.commit()
        return get_candidate(existing["id"]), True
    cid = f"cand_{uuid.uuid4().hex[:16]}"
    conn.execute(
        f"INSERT INTO triple_candidates ({_COLUMNS}) VALUES "
        "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', NULL, '{}', ?, ?)",
        (cid, schema_id, run_id, fp, candidate.get("kind", ""),
         _dumps(candidate.get("subject") or {}), candidate.get("predicate") or "",
         _dumps(candidate.get("object") or candidate.get("tbox") or {}),
         _dumps(candidate.get("value")), _dumps(evidence[:20]), _dumps(scores), s_c,
         _dumps(reasons), status, now, now),
    )
    conn.commit()
    return get_candidate(cid), True


def set_candidate_status(candidate_id: str, status: str, *, reviewer: str = "",
                         edit: dict | None = None, decided: bool = False,
                         subject: dict | None = None, predicate: str | None = None,
                         obj: dict | None = None, value: Any = ..., reasons: list | None = None
                         ) -> None:
    conn = _conn()
    sets = ["status = ?", "updated_at = ?"]
    params: list[Any] = [status, time.time()]
    if reviewer:
        sets.append("reviewer = ?")
        params.append(reviewer)
    if decided:
        sets.append("decided_at = ?")
        params.append(time.time())
    if edit is not None:
        sets.append("edit_json = ?")
        params.append(_dumps(edit))
    if subject is not None:
        sets.append("subject_json = ?")
        params.append(_dumps(subject))
    if predicate is not None:
        sets.append("predicate = ?")
        params.append(predicate)
    if obj is not None:
        sets.append("object_json = ?")
        params.append(_dumps(obj))
    if value is not ...:
        sets.append("value_json = ?")
        params.append(_dumps(value))
    if reasons is not None:
        sets.append("reasons = ?")
        params.append(_dumps(reasons))
    params.append(candidate_id)
    conn.execute(f"UPDATE triple_candidates SET {', '.join(sets)} WHERE id = ?", params)
    conn.commit()


def list_candidates(schema_id: str, *, status: str = "", kind: str = "", limit: int = 200,
                    offset: int = 0) -> list[dict]:
    _ready()
    where = ["schema_id = ?"]
    params: list[Any] = [schema_id]
    if status:
        statuses = [s for s in status.split(",") if s]
        where.append(f"status IN ({', '.join('?' for _ in statuses)})")
        params.extend(statuses)
    if kind:
        where.append("kind = ?")
        params.append(kind)
    params.extend([limit, offset])
    # 검수 큐는 경계선(높은 점수)부터 본다 — 승인으로 빨리 소진되는 순서다.
    rows = _conn().execute(
        f"SELECT {_COLUMNS} FROM triple_candidates WHERE {' AND '.join(where)} "
        "ORDER BY s_c DESC, created_at ASC LIMIT ? OFFSET ?", params).fetchall()
    return [_row_to_candidate(r) for r in rows]


def candidate_counts(schema_id: str) -> dict[str, dict[str, int]]:
    _ready()
    rows = _conn().execute(
        "SELECT kind, status, count(*) FROM triple_candidates WHERE schema_id = ? "
        "GROUP BY kind, status", (schema_id,)).fetchall()
    out: dict[str, dict[str, int]] = {}
    for kind, status, count in rows:
        out.setdefault(kind, {})[status] = count
    return out


# ── 피드백 ──────────────────────────────────────────────────────────────────

def add_feedback(schema_id: str, candidate_id: str, decision: str, before: dict,
                 after: dict | None, reviewer: str) -> None:
    conn = _conn()
    conn.execute(
        "INSERT INTO review_feedback (schema_id, candidate_id, decision, before_json, "
        "after_json, reviewer, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (schema_id, candidate_id, decision, _dumps(before), _dumps(after or {}), reviewer,
         time.time()))
    conn.commit()


def recent_feedback(schema_id: str, limit: int = 8) -> list[dict]:
    _ready()
    rows = _conn().execute(
        "SELECT decision, before_json, after_json, created_at FROM review_feedback "
        "WHERE schema_id = ? ORDER BY id DESC LIMIT ?", (schema_id, limit)).fetchall()
    return [{"decision": r[0], "before": _loads(r[1], {}), "after": _loads(r[2], {}),
             "created_at": r[3]} for r in rows]


# ── DLQ ─────────────────────────────────────────────────────────────────────

def add_dlq(schema_id: str, *, stage: str, reason_code: str, payload: dict,
            reasons: list[str] | None = None, detail: str = "", source_ref: str = "",
            candidate_id: str = "", respect_discard: bool = False) -> str:
    """같은 후보가 다시 실패하면 새 행을 만들지 않고 시도 횟수만 올린다.

    `respect_discard` — 점검(형상·고립·충돌)은 매번 그래프 전체를 다시 훑는다. 사람이 '버리기'로
    닫은 항목을 다시 만들면 "다시 넣지 않아요" 약속이 깨진다. 이때는 아무것도 하지 않고 "" 를 돌려준다.
    """

    _ready()
    conn = _conn()
    now = time.time()
    if candidate_id and respect_discard and conn.execute(
            "SELECT 1 FROM dlq_items WHERE schema_id = ? AND candidate_id = ? "
            "AND status = 'discarded'", (schema_id, candidate_id)).fetchone():
        return ""
    if candidate_id:
        row = conn.execute(
            "SELECT id FROM dlq_items WHERE schema_id = ? AND candidate_id = ? AND status = 'open'",
            (schema_id, candidate_id)).fetchone()
        if row:
            conn.execute(
                "UPDATE dlq_items SET reason_code = ?, reasons = ?, detail = ?, payload_json = ?, "
                "last_attempt = ? WHERE id = ?",
                (reason_code, _dumps(reasons or [reason_code]), detail, _dumps(payload), now,
                 row[0]))
            conn.commit()
            return row[0]
    item_id = f"dlq_{uuid.uuid4().hex[:16]}"
    conn.execute(
        "INSERT INTO dlq_items (id, schema_id, stage, source_ref, candidate_id, payload_json, "
        "reason_code, reasons, detail, attempts, status, first_seen) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'open', ?)",
        (item_id, schema_id, stage, source_ref, candidate_id, _dumps(payload), reason_code,
         _dumps(reasons or [reason_code]), detail, now))
    conn.commit()
    return item_id


_DLQ_COLUMNS = ("id, schema_id, stage, source_ref, candidate_id, payload_json, reason_code, "
                "reasons, detail, attempts, status, first_seen, last_attempt")


def _row_to_dlq(r) -> dict:
    return {"id": r[0], "schema_id": r[1], "stage": r[2], "source_ref": r[3],
            "candidate_id": r[4], "payload": _loads(r[5], {}), "reason_code": r[6],
            "reasons": _loads(r[7], []), "detail": r[8], "attempts": r[9], "status": r[10],
            "first_seen": r[11], "last_attempt": r[12]}


def get_dlq(item_id: str) -> dict | None:
    _ready()
    row = _conn().execute(f"SELECT {_DLQ_COLUMNS} FROM dlq_items WHERE id = ?",
                          (item_id,)).fetchone()
    return _row_to_dlq(row) if row else None


def list_dlq(schema_id: str, *, status: str = "open", reason_code: str = "",
             limit: int = 200) -> list[dict]:
    _ready()
    where = ["schema_id = ?"]
    params: list[Any] = [schema_id]
    if status:
        where.append("status = ?")
        params.append(status)
    if reason_code:
        where.append("reason_code = ?")
        params.append(reason_code)
    params.append(limit)
    rows = _conn().execute(
        f"SELECT {_DLQ_COLUMNS} FROM dlq_items WHERE {' AND '.join(where)} "
        "ORDER BY first_seen DESC LIMIT ?", params).fetchall()
    return [_row_to_dlq(r) for r in rows]


def dlq_counts(schema_id: str, status: str = "open") -> dict[str, int]:
    _ready()
    rows = _conn().execute(
        "SELECT reason_code, count(*) FROM dlq_items WHERE schema_id = ? AND status = ? "
        "GROUP BY reason_code", (schema_id, status)).fetchall()
    return {r[0]: r[1] for r in rows}


def mark_dlq(item_id: str, *, status: str | None = None, attempted: bool = False,
             reason_code: str | None = None, reasons: list[str] | None = None,
             detail: str | None = None) -> None:
    conn = _conn()
    sets, params = [], []
    if status:
        sets.append("status = ?")
        params.append(status)
    if attempted:
        sets.append("attempts = attempts + 1")
        sets.append("last_attempt = ?")
        params.append(time.time())
    if reason_code:
        sets.append("reason_code = ?")
        params.append(reason_code)
    if reasons is not None:
        sets.append("reasons = ?")
        params.append(_dumps(reasons))
    if detail is not None:
        sets.append("detail = ?")
        params.append(detail)
    if not sets:
        return
    params.append(item_id)
    conn.execute(f"UPDATE dlq_items SET {', '.join(sets)} WHERE id = ?", params)
    conn.commit()


# ── 규칙 · 보고서 · 대표 값 · KGE (2~4단계) ─────────────────────────────────

def add_rule(schema_id: str, layer: str, rule: dict, target: str = "") -> str:
    _ready()
    rid = f"rule_{uuid.uuid4().hex[:12]}"
    conn = _conn()
    conn.execute("INSERT INTO quality_rules (id, schema_id, layer, target, rule_json, enabled, "
                 "created_at) VALUES (?, ?, ?, ?, ?, 1, ?)",
                 (rid, schema_id, layer, target, _dumps(rule), time.time()))
    conn.commit()
    return rid


def list_rules(schema_id: str, layer: str = "", target: str = "") -> list[dict]:
    _ready()
    where, params = ["schema_id = ?", "enabled = 1"], [schema_id]
    if layer:
        where.append("layer = ?")
        params.append(layer)
    if target:
        where.append("target = ?")
        params.append(target)
    rows = _conn().execute(f"SELECT id, layer, target, rule_json FROM quality_rules WHERE "
                           f"{' AND '.join(where)} ORDER BY created_at", params).fetchall()
    return [{"id": r[0], "layer": r[1], "target": r[2], **_loads(r[3], {})} for r in rows]


def delete_rule(rule_id: str) -> None:
    conn = _conn()
    conn.execute("DELETE FROM quality_rules WHERE id = ?", (rule_id,))
    conn.commit()


def save_report(schema_id: str, layer: str, target: str, report: dict) -> str:
    _ready()
    rid = f"rep_{uuid.uuid4().hex[:12]}"
    conn = _conn()
    conn.execute("INSERT INTO validation_reports (id, schema_id, layer, target, report_json, "
                 "created_at) VALUES (?, ?, ?, ?, ?, ?)",
                 (rid, schema_id, layer, target, _dumps(report), time.time()))
    conn.commit()
    return rid


def last_report(schema_id: str, layer: str) -> dict | None:
    _ready()
    row = _conn().execute(
        "SELECT id, report_json, created_at FROM validation_reports WHERE schema_id = ? "
        "AND layer = ? ORDER BY created_at DESC LIMIT 1", (schema_id, layer)).fetchone()
    return {"id": row[0], "report": _loads(row[1], {}), "created_at": row[2]} if row else None


def latest_reports(schema_id: str, limit: int = 20) -> list[dict]:
    _ready()
    rows = _conn().execute(
        "SELECT id, layer, target, report_json, created_at FROM validation_reports "
        "WHERE schema_id = ? ORDER BY created_at DESC LIMIT ?", (schema_id, limit)).fetchall()
    return [{"id": r[0], "layer": r[1], "target": r[2], "report": _loads(r[3], {}),
             "created_at": r[4]} for r in rows]


def set_preference(schema_id: str, cluster_key: str, prop: str, value, source: str,
                   reviewer: str) -> None:
    _ready()
    conn = _conn()
    conn.execute(
        "INSERT INTO identity_preferences (schema_id, cluster_key, property, value_json, source, "
        "reviewer, created_at) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(schema_id, cluster_key, "
        "property) DO UPDATE SET value_json = excluded.value_json, source = excluded.source, "
        "reviewer = excluded.reviewer, created_at = excluded.created_at",
        (schema_id, cluster_key, prop, _dumps(value), source, reviewer, time.time()))
    conn.commit()


def preferences(schema_id: str) -> dict[tuple[str, str], dict]:
    _ready()
    rows = _conn().execute(
        "SELECT cluster_key, property, value_json, source, reviewer FROM identity_preferences "
        "WHERE schema_id = ?", (schema_id,)).fetchall()
    return {(r[0], r[1]): {"value": _loads(r[2], None), "source": r[3], "reviewer": r[4]}
            for r in rows}


def save_kge(schema_id: str, model: dict, stats: dict) -> None:
    _ready()
    conn = _conn()
    conn.execute(
        "INSERT INTO kge_models (schema_id, model_json, stats_json, trained_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(schema_id) DO UPDATE SET model_json = excluded.model_json, "
        "stats_json = excluded.stats_json, trained_at = excluded.trained_at",
        (schema_id, json.dumps(model), _dumps(stats), time.time()))
    conn.commit()


def load_kge(schema_id: str) -> tuple[dict, dict, float] | None:
    _ready()
    row = _conn().execute("SELECT model_json, stats_json, trained_at FROM kge_models "
                          "WHERE schema_id = ?", (schema_id,)).fetchone()
    if not row:
        return None
    return _loads(row[0], {}), _loads(row[1], {}), row[2]


def find_open_dlq(schema_id: str, candidate_id: str) -> dict | None:
    _ready()
    row = _conn().execute(f"SELECT {_DLQ_COLUMNS} FROM dlq_items WHERE schema_id = ? AND "
                          "candidate_id = ? AND status = 'open'", (schema_id, candidate_id)
                          ).fetchone()
    return _row_to_dlq(row) if row else None
