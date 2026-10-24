"""SQLite-backed session store for persisting conversation history."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from ...shared.kernel.settings import get_session_db_path


_DB_PATH = get_session_db_path()
_local = threading.local()


def _get_conn() -> sqlite3.Connection:
    """Return a thread-local SQLite connection (created lazily)."""

    conn = getattr(_local, "conn", None)
    if conn is None:
        _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(_DB_PATH), check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        _local.conn = conn
    return conn


def init_db() -> None:
    """Create tables if they don't exist."""

    conn = _get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            id          TEXT PRIMARY KEY,
            title       TEXT NOT NULL DEFAULT '',
            mode        TEXT NOT NULL DEFAULT '',
            schema_name TEXT NOT NULL DEFAULT '',
            created_at  REAL NOT NULL,
            updated_at  REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS messages (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id  TEXT NOT NULL,
            mode        TEXT NOT NULL,
            role        TEXT NOT NULL,
            content     TEXT NOT NULL,
            metadata    TEXT NOT NULL DEFAULT '{}',
            created_at  REAL NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_messages_session_mode
            ON messages(session_id, mode, id);

        CREATE TABLE IF NOT EXISTS build_context (
            session_id  TEXT PRIMARY KEY,
            context_json TEXT NOT NULL DEFAULT '{}',
            updated_at  REAL NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS frontend_state (
            session_id  TEXT NOT NULL,
            mode        TEXT NOT NULL,
            state_json  TEXT NOT NULL DEFAULT '[]',
            updated_at  REAL NOT NULL,
            PRIMARY KEY (session_id, mode),
            FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
        );
    """)
    # Migrate: add mode column if missing (existing DBs)
    try:
        conn.execute("SELECT mode FROM sessions LIMIT 1")
    except sqlite3.OperationalError:
        conn.execute("ALTER TABLE sessions ADD COLUMN mode TEXT NOT NULL DEFAULT ''")
    # Migrate: add schema_name column if missing
    try:
        conn.execute("SELECT schema_name FROM sessions LIMIT 1")
    except sqlite3.OperationalError:
        conn.execute("ALTER TABLE sessions ADD COLUMN schema_name TEXT NOT NULL DEFAULT ''")
    conn.commit()
    # Ensure ontology schema tables exist
    _ensure_schema_tables()


# ---------------------------------------------------------------------------
# Session CRUD
# ---------------------------------------------------------------------------

def list_sessions(mode_filter: str = "") -> list[dict[str, Any]]:
    """Return all sessions ordered by most recent first, optionally filtered by mode."""

    conn = _get_conn()
    if mode_filter:
        rows = conn.execute(
            "SELECT id, title, mode, schema_name, created_at, updated_at FROM sessions "
            "WHERE mode = ? ORDER BY updated_at DESC",
            (mode_filter,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, title, mode, schema_name, created_at, updated_at FROM sessions ORDER BY updated_at DESC"
        ).fetchall()
    return [
        {"id": r[0], "title": r[1], "mode": r[2], "schema_name": r[3], "created_at": r[4], "updated_at": r[5]}
        for r in rows
    ]


def get_session(session_id: str) -> dict[str, Any] | None:
    """Return a single session metadata or None."""

    conn = _get_conn()
    row = conn.execute(
        "SELECT id, title, mode, schema_name, created_at, updated_at FROM sessions WHERE id = ?",
        (session_id,),
    ).fetchone()
    if row is None:
        return None
    return {"id": row[0], "title": row[1], "mode": row[2], "schema_name": row[3], "created_at": row[4], "updated_at": row[5]}


def ensure_session(session_id: str, title: str = "", mode: str = "", schema_name: str = "") -> dict[str, Any]:
    """Create session if it doesn't exist; return session metadata."""

    existing = get_session(session_id)
    if existing:
        return existing
    now = time.time()
    conn = _get_conn()
    conn.execute(
        "INSERT INTO sessions (id, title, mode, schema_name, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        (session_id, title, mode, schema_name, now, now),
    )
    conn.commit()
    return {"id": session_id, "title": title, "mode": mode, "schema_name": schema_name, "created_at": now, "updated_at": now}


def update_session_title(session_id: str, title: str) -> None:
    """Update the title of an existing session."""

    conn = _get_conn()
    conn.execute(
        "UPDATE sessions SET title = ?, updated_at = ? WHERE id = ?",
        (title, time.time(), session_id),
    )
    conn.commit()


def update_session_schema_name(session_id: str, schema_name: str) -> None:
    """Update the schema_name of an existing session."""

    conn = _get_conn()
    conn.execute(
        "UPDATE sessions SET schema_name = ?, updated_at = ? WHERE id = ?",
        (schema_name, time.time(), session_id),
    )
    conn.commit()


def touch_session(session_id: str) -> None:
    """Bump updated_at timestamp."""

    conn = _get_conn()
    conn.execute(
        "UPDATE sessions SET updated_at = ? WHERE id = ?",
        (time.time(), session_id),
    )
    conn.commit()


def delete_session(session_id: str) -> None:
    """Delete a session and all its messages (CASCADE)."""

    conn = _get_conn()
    conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    conn.commit()


# ---------------------------------------------------------------------------
# Message persistence
# ---------------------------------------------------------------------------

def _serialize_message(msg: Any) -> dict[str, Any]:
    """Convert a LangChain message to a serializable dict."""

    if isinstance(msg, HumanMessage):
        return {"role": "human", "content": msg.content, "metadata": {}}
    elif isinstance(msg, AIMessage):
        meta: dict[str, Any] = {}
        if msg.tool_calls:
            meta["tool_calls"] = msg.tool_calls
        return {"role": "ai", "content": msg.content, "metadata": meta}
    elif isinstance(msg, ToolMessage):
        return {
            "role": "tool",
            "content": msg.content if isinstance(msg.content, str) else str(msg.content),
            "metadata": {
                "tool_call_id": msg.tool_call_id,
                "name": msg.name or "",
            },
        }
    # Fallback
    return {
        "role": "unknown",
        "content": str(getattr(msg, "content", "")),
        "metadata": {},
    }


def _deserialize_message(row: dict[str, Any]) -> Any:
    """Reconstruct a LangChain message from stored data."""

    role = row["role"]
    content = row["content"]
    meta = row.get("metadata", {})

    if role == "human":
        return HumanMessage(content=content)
    elif role == "ai":
        tool_calls = meta.get("tool_calls", [])
        return AIMessage(content=content, tool_calls=tool_calls)
    elif role == "tool":
        return ToolMessage(
            content=content,
            tool_call_id=meta.get("tool_call_id", ""),
            name=meta.get("name", ""),
        )
    # Fallback: treat as human
    return HumanMessage(content=content)


def save_messages(session_id: str, mode: str, messages: list) -> None:
    """Replace all messages for a session+mode with the given list."""

    conn = _get_conn()
    conn.execute(
        "DELETE FROM messages WHERE session_id = ? AND mode = ?",
        (session_id, mode),
    )
    now = time.time()
    rows = []
    for msg in messages:
        serialized = _serialize_message(msg)
        rows.append((
            session_id,
            mode,
            serialized["role"],
            serialized["content"],
            json.dumps(serialized["metadata"], ensure_ascii=False),
            now,
        ))
    if rows:
        conn.executemany(
            "INSERT INTO messages (session_id, mode, role, content, metadata, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
    conn.execute(
        "UPDATE sessions SET updated_at = ? WHERE id = ?",
        (now, session_id),
    )
    conn.commit()


def load_messages(session_id: str, mode: str) -> list:
    """Load all messages for a session+mode, ordered by insertion order."""

    conn = _get_conn()
    rows = conn.execute(
        "SELECT role, content, metadata FROM messages "
        "WHERE session_id = ? AND mode = ? ORDER BY id",
        (session_id, mode),
    ).fetchall()
    result = []
    for role, content, metadata_str in rows:
        meta = json.loads(metadata_str) if metadata_str else {}
        result.append(_deserialize_message({"role": role, "content": content, "metadata": meta}))
    return result


def append_message(session_id: str, mode: str, msg: Any) -> None:
    """Append a single message (used during streaming for incremental saves)."""

    conn = _get_conn()
    serialized = _serialize_message(msg)
    now = time.time()
    conn.execute(
        "INSERT INTO messages (session_id, mode, role, content, metadata, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            session_id,
            mode,
            serialized["role"],
            serialized["content"],
            json.dumps(serialized["metadata"], ensure_ascii=False),
            now,
        ),
    )
    conn.execute(
        "UPDATE sessions SET updated_at = ? WHERE id = ?",
        (now, session_id),
    )
    conn.commit()


def delete_session_messages(session_id: str) -> None:
    """Delete all messages for a session (both modes)."""

    conn = _get_conn()
    conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
    conn.execute("DELETE FROM frontend_state WHERE session_id = ?", (session_id,))
    conn.commit()


# ---------------------------------------------------------------------------
# Frontend state persistence
# ---------------------------------------------------------------------------

def save_frontend_state(session_id: str, mode: str, state_json: str) -> None:
    """Save (upsert) serialised frontend messages for a session+mode."""

    conn = _get_conn()
    now = time.time()
    conn.execute(
        "INSERT INTO frontend_state (session_id, mode, state_json, updated_at) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT(session_id, mode) DO UPDATE SET state_json = excluded.state_json, "
        "updated_at = excluded.updated_at",
        (session_id, mode, state_json, now),
    )
    conn.execute(
        "UPDATE sessions SET updated_at = ? WHERE id = ?",
        (now, session_id),
    )
    conn.commit()


def load_frontend_state(session_id: str, mode: str) -> str | None:
    """Load serialised frontend messages for a session+mode, or None."""

    conn = _get_conn()
    row = conn.execute(
        "SELECT state_json FROM frontend_state WHERE session_id = ? AND mode = ?",
        (session_id, mode),
    ).fetchone()
    return row[0] if row else None


# ---------------------------------------------------------------------------
# Build context persistence (for resuming interrupted builds)
# ---------------------------------------------------------------------------

def save_build_context(session_id: str, context_json: str) -> None:
    """Save (upsert) build context for a session."""

    conn = _get_conn()
    now = time.time()
    conn.execute(
        "INSERT INTO build_context (session_id, context_json, updated_at) "
        "VALUES (?, ?, ?) "
        "ON CONFLICT(session_id) DO UPDATE SET context_json = excluded.context_json, "
        "updated_at = excluded.updated_at",
        (session_id, context_json, now),
    )
    conn.commit()


def load_build_context(session_id: str) -> str | None:
    """Load saved build context for a session, or None."""

    conn = _get_conn()
    row = conn.execute(
        "SELECT context_json FROM build_context WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    return row[0] if row else None


# ---------------------------------------------------------------------------
# Ontology Schema persistence (survives Neo4j resets)
# ---------------------------------------------------------------------------

def _ensure_schema_tables() -> None:
    """Create ontology schema tables if they don't exist."""

    conn = _get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS ontology_schemas (
            id          TEXT PRIMARY KEY,
            name        TEXT NOT NULL UNIQUE,
            description TEXT NOT NULL DEFAULT '',
            intent      TEXT NOT NULL DEFAULT '',
            golden_questions TEXT NOT NULL DEFAULT '[]',
            created_at  REAL NOT NULL,
            updated_at  REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS schema_classes (
            schema_id   TEXT NOT NULL,
            class_name  TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            properties  TEXT NOT NULL DEFAULT '[]',
            created_at  REAL NOT NULL,
            PRIMARY KEY (schema_id, class_name),
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS schema_relationships (
            schema_id   TEXT NOT NULL,
            name        TEXT NOT NULL,
            from_class  TEXT NOT NULL,
            to_class    TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            properties  TEXT NOT NULL DEFAULT '[]',
            created_at  REAL NOT NULL,
            PRIMARY KEY (schema_id, name, from_class, to_class),
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );

        -- A class bound to a table in the data fabric. Its instances are never
        -- stored in Neo4j; behaviors below expand into SQL at query time.
        CREATE TABLE IF NOT EXISTS class_datasource_bindings (
            schema_id       TEXT NOT NULL,
            class_name      TEXT NOT NULL,
            datasource      TEXT NOT NULL,
            source_schema   TEXT NOT NULL DEFAULT '',
            table_name      TEXT NOT NULL,
            extra_tables    TEXT NOT NULL DEFAULT '[]',
            key_columns     TEXT NOT NULL DEFAULT '[]',
            column_map      TEXT NOT NULL DEFAULT '[]',
            base_conditions TEXT NOT NULL DEFAULT '[]',
            label_property  TEXT NOT NULL DEFAULT '',
            default_limit   INTEGER NOT NULL DEFAULT 100,
            notes           TEXT NOT NULL DEFAULT '',
            created_at      REAL NOT NULL,
            updated_at      REAL NOT NULL,
            PRIMARY KEY (schema_id, class_name),
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );

        -- A named, parameterized query a virtual class can perform on itself.
        CREATE TABLE IF NOT EXISTS class_behaviors (
            schema_id        TEXT NOT NULL,
            class_name       TEXT NOT NULL,
            behavior_name    TEXT NOT NULL,
            description      TEXT NOT NULL DEFAULT '',
            parameters       TEXT NOT NULL DEFAULT '[]',
            sql_template     TEXT NOT NULL,
            output_columns   TEXT NOT NULL DEFAULT '[]',
            result_kind      TEXT NOT NULL DEFAULT 'rows',
            max_rows         INTEGER NOT NULL DEFAULT 200,
            golden_question  TEXT NOT NULL DEFAULT '',
            verified_at      REAL,
            verify_row_count INTEGER NOT NULL DEFAULT -1,
            created_at       REAL NOT NULL,
            updated_at       REAL NOT NULL,
            -- 판별자. 지금 이 표의 행은 전부 파라미터 SQL 이다. 키네틱 액션은 아래
            -- class_actions 에 따로 두지만, 발행물은 같은 라벨(_OntologyBehavior)을 쓰므로
            -- 두 번째 종류가 생기기 전에 넣어 소급 해석을 막는다 (metamodel-direction §3·§6).
            behavior_type    TEXT NOT NULL DEFAULT 'sql',
            PRIMARY KEY (schema_id, class_name, behavior_name),
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );

        -- 키네틱 액션 (spec 014). 클래스 인스턴스에 대해 외부 시스템의 operation 을
        -- 부르는 선언. 실행은 kinetic-action 이 하고, 여기는 정의의 원천이다.
        -- JSON 값(parameters·arg_mapping·policy)은 문자열로 둔다 — 발행 모듈과 같은 관례.
        CREATE TABLE IF NOT EXISTS class_actions (
            schema_id          TEXT NOT NULL,
            class_name         TEXT NOT NULL,
            action_name        TEXT NOT NULL,
            description        TEXT NOT NULL DEFAULT '',
            parameters         TEXT NOT NULL DEFAULT '{}',
            key_property       TEXT NOT NULL DEFAULT '',
            system             TEXT NOT NULL,
            operation_id       TEXT NOT NULL,
            arg_mapping        TEXT NOT NULL DEFAULT '{}',
            effect             TEXT NOT NULL DEFAULT 'write',
            confirm_threshold  INTEGER NOT NULL DEFAULT 0,
            max_targets        INTEGER NOT NULL DEFAULT 50,
            policy             TEXT NOT NULL DEFAULT '[]',
            compensate         TEXT NOT NULL DEFAULT '',
            writeback_property TEXT NOT NULL DEFAULT '',
            version            INTEGER NOT NULL DEFAULT 1,
            created_at         REAL NOT NULL,
            updated_at         REAL NOT NULL,
            PRIMARY KEY (schema_id, class_name, action_name),
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );

        -- Where each ontology element came from. Without this there is no way
        -- to tell a statistically guessed relationship from a foreign key one
        -- after the fact, and no way to know which strategy authored a class.
        CREATE TABLE IF NOT EXISTS element_provenance (
            schema_id     TEXT NOT NULL,
            element_kind  TEXT NOT NULL,   -- class | property | relationship
            element_key   TEXT NOT NULL,   -- ClassName | Class.prop | Rel:from:to
            strategy      TEXT NOT NULL,   -- doc_reverse_bind | causal_discovery
                                           -- | catalog_schema | manual
            evidence_kind TEXT NOT NULL,   -- document | foreign_key | statistical | human
            evidence_ref  TEXT NOT NULL DEFAULT '',
            created_at    REAL NOT NULL,
            PRIMARY KEY (schema_id, element_kind, element_key),
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );

        -- A statistically discovered edge awaiting human judgement. Statistics
        -- cannot tell reverse causation from causation, so these are hypotheses
        -- until someone decides; only approved/reversed ones become relations.
        CREATE TABLE IF NOT EXISTS causal_hypotheses (
            schema_id        TEXT NOT NULL,
            source_class     TEXT NOT NULL,
            source_field     TEXT NOT NULL,
            target_class     TEXT NOT NULL,
            target_field     TEXT NOT NULL,
            lag              INTEGER NOT NULL DEFAULT 0,
            method           TEXT NOT NULL DEFAULT 'correlation',
            strength         REAL NOT NULL DEFAULT 0.0,
            p_value          REAL NOT NULL DEFAULT 1.0,
            p_value_adjusted REAL NOT NULL DEFAULT 1.0,
            tests_performed  INTEGER NOT NULL DEFAULT 0,
            correction       TEXT NOT NULL DEFAULT '',
            direction        TEXT NOT NULL DEFAULT 'positive',
            truncated        INTEGER NOT NULL DEFAULT 0,
            -- Whether the edge survived FDR correction. Stored rather than
            -- derived: a reviewer opens these rows long after the run, and the
            -- threshold they were judged against is not on the row.
            significant      INTEGER NOT NULL DEFAULT 0,
            decision         TEXT NOT NULL DEFAULT 'pending',
            decided_at       REAL,
            created_at       REAL NOT NULL,
            updated_at       REAL NOT NULL,
            -- lag is part of the key: the same pair significant at different
            -- lags are different hypotheses, not one row to overwrite.
            PRIMARY KEY (schema_id, source_class, source_field,
                         target_class, target_field, lag),
            FOREIGN KEY (schema_id) REFERENCES ontology_schemas(id) ON DELETE CASCADE
        );
    """)
    # Migrate: add intent/golden_questions columns if missing
    try:
        conn.execute("SELECT intent FROM ontology_schemas LIMIT 1")
    except Exception:
        conn.execute("ALTER TABLE ontology_schemas ADD COLUMN intent TEXT NOT NULL DEFAULT ''")
        conn.execute("ALTER TABLE ontology_schemas ADD COLUMN golden_questions TEXT NOT NULL DEFAULT '[]'")
    # Migrate: mark how a class gets its instances. The default keeps every
    # pre-existing class behaving exactly as before.
    try:
        conn.execute("SELECT significant FROM causal_hypotheses LIMIT 1")
    except Exception:
        conn.execute(
            "ALTER TABLE causal_hypotheses ADD COLUMN significant "
            "INTEGER NOT NULL DEFAULT 0"
        )
    try:
        conn.execute("SELECT binding_kind FROM schema_classes LIMIT 1")
    except Exception:
        conn.execute(
            "ALTER TABLE schema_classes ADD COLUMN binding_kind TEXT NOT NULL "
            "DEFAULT 'materialized'"
        )
    # Migrate: 골든 커맨드 (spec 014) — 골든 퀘스천과 같은 모양의 JSON 배열. 기존 스키마는 빈 배열.
    try:
        conn.execute("SELECT golden_commands FROM ontology_schemas LIMIT 1")
    except Exception:
        conn.execute(
            "ALTER TABLE ontology_schemas ADD COLUMN golden_commands TEXT NOT NULL DEFAULT '[]'"
        )
    # Migrate: 다단계 액션(사가)과 골든 커맨드 검증 기록 (spec 014 §1.3). 기존 행은 steps
    # 가 비어 단일 단계(구형) 정의로 읽힌다 — 소급 해석이 없다.
    for column, ddl in (
        ("steps", "TEXT NOT NULL DEFAULT '[]'"),
        ("golden_command", "TEXT NOT NULL DEFAULT ''"),
        ("verified_at", "REAL"),
        ("verify_summary", "TEXT NOT NULL DEFAULT ''"),
    ):
        try:
            conn.execute(f"SELECT {column} FROM class_actions LIMIT 1")
        except Exception:
            conn.execute(f"ALTER TABLE class_actions ADD COLUMN {column} {ddl}")
    # Migrate: behavior 판별자 (spec 014). 기존 행은 전부 SQL behavior 이므로 기본값 'sql'
    # 이 곧 정답이다 — 소급 해석이 생기지 않는다.
    try:
        conn.execute("SELECT behavior_type FROM class_behaviors LIMIT 1")
    except Exception:
        conn.execute(
            "ALTER TABLE class_behaviors ADD COLUMN behavior_type TEXT NOT NULL "
            "DEFAULT 'sql'"
        )
    conn.commit()


import uuid as _uuid


def _golden_commands(schema_id: str) -> list:
    """골든 커맨드. 별도 조회로 둔다 — 기존 SELECT 의 열 위치를 건드리지 않으려고."""

    row = _get_conn().execute(
        "SELECT golden_commands FROM ontology_schemas WHERE id = ?", (schema_id,)
    ).fetchone()
    return _json_load(row[0] if row else None, [])


def create_schema(name: str, description: str = "", intent: str = "", golden_questions: str = "[]") -> dict[str, Any]:
    """Create or return an ontology schema group."""

    _ensure_schema_tables()
    conn = _get_conn()
    # Check if already exists
    row = conn.execute(
        "SELECT id, name, description, intent, golden_questions, created_at, updated_at "
        "FROM ontology_schemas WHERE name = ?",
        (name,),
    ).fetchone()
    if row:
        return {"id": row[0], "name": row[1], "description": row[2],
                "intent": row[3], "golden_questions": json.loads(row[4]) if row[4] else [],
                "golden_commands": _golden_commands(row[0]),
                "created_at": row[5], "updated_at": row[6]}
    schema_id = _uuid.uuid4().hex[:12]
    now = time.time()
    conn.execute(
        "INSERT INTO ontology_schemas (id, name, description, intent, golden_questions, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (schema_id, name, description, intent, golden_questions, now, now),
    )
    conn.commit()
    return {"id": schema_id, "name": name, "description": description,
            "intent": intent, "golden_questions": json.loads(golden_questions) if golden_questions else [],
            "golden_commands": [],
            "created_at": now, "updated_at": now}


def update_schema_brief(
    schema_id: str, intent: str, golden_questions: str, golden_commands: str | None = None
) -> None:
    """Update the intent and golden questions (and, when given, golden commands) for a schema.

    `golden_commands` 를 주지 않으면 건드리지 않는다 — 골든 커맨드를 모르는 옛 호출부가
    값을 지우지 않게.
    """

    _ensure_schema_tables()
    conn = _get_conn()
    now = time.time()
    conn.execute(
        "UPDATE ontology_schemas SET intent = ?, golden_questions = ?, updated_at = ? WHERE id = ?",
        (intent, golden_questions, now, schema_id),
    )
    if golden_commands is not None:
        conn.execute(
            "UPDATE ontology_schemas SET golden_commands = ? WHERE id = ?",
            (golden_commands, schema_id),
        )
    conn.commit()


def list_schemas() -> list[dict[str, Any]]:
    """Return all ontology schemas with their class lists."""

    _ensure_schema_tables()
    conn = _get_conn()
    schemas = conn.execute(
        "SELECT id, name, description, intent, golden_questions, created_at, updated_at "
        "FROM ontology_schemas ORDER BY updated_at DESC"
    ).fetchall()
    result = []
    for s in schemas:
        classes = conn.execute(
            "SELECT class_name, description, properties, binding_kind "
        "FROM schema_classes WHERE schema_id = ?",
            (s[0],),
        ).fetchall()
        rels = conn.execute(
            "SELECT name, from_class, to_class, description, properties "
            "FROM schema_relationships WHERE schema_id = ?",
            (s[0],),
        ).fetchall()
        result.append({
            "id": s[0], "name": s[1], "description": s[2],
            "intent": s[3] or "", "golden_questions": json.loads(s[4]) if s[4] else [],
            "golden_commands": _golden_commands(s[0]),
            "created_at": s[5], "updated_at": s[6],
            "classes": [
                {"class_name": c[0], "description": c[1],
                 "properties": json.loads(c[2]) if c[2] else [],
                 "binding_kind": c[3] or "materialized"}
                for c in classes
            ],
            "relationships": [
                {"name": r[0], "from_class": r[1], "to_class": r[2],
                 "description": r[3], "properties": json.loads(r[4]) if r[4] else []}
                for r in rels
            ],
        })
    return result


def get_schema(schema_id: str) -> dict[str, Any] | None:
    """Return a single ontology schema with classes and relationships."""

    _ensure_schema_tables()
    conn = _get_conn()
    row = conn.execute(
        "SELECT id, name, description, intent, golden_questions, created_at, updated_at "
        "FROM ontology_schemas WHERE id = ?",
        (schema_id,),
    ).fetchone()
    if not row:
        return None
    classes = conn.execute(
        "SELECT class_name, description, properties, binding_kind "
        "FROM schema_classes WHERE schema_id = ?",
        (schema_id,),
    ).fetchall()
    rels = conn.execute(
        "SELECT name, from_class, to_class, description, properties "
        "FROM schema_relationships WHERE schema_id = ?",
        (schema_id,),
    ).fetchall()
    return {
        "id": row[0], "name": row[1], "description": row[2],
        "intent": row[3] or "", "golden_questions": json.loads(row[4]) if row[4] else [],
        "golden_commands": _golden_commands(row[0]),
        "created_at": row[5], "updated_at": row[6],
        "classes": [
            {"class_name": c[0], "description": c[1],
             "properties": json.loads(c[2]) if c[2] else [],
             "binding_kind": c[3] or "materialized"}
            for c in classes
        ],
        "relationships": [
            {"name": r[0], "from_class": r[1], "to_class": r[2],
             "description": r[3], "properties": json.loads(r[4]) if r[4] else []}
            for r in rels
        ],
    }


def get_schema_by_name(name: str) -> dict[str, Any] | None:
    """Return a schema by name (exact match first, then partial/LIKE fallback)."""

    _ensure_schema_tables()
    conn = _get_conn()
    # Exact match
    row = conn.execute(
        "SELECT id FROM ontology_schemas WHERE name = ?", (name,),
    ).fetchone()
    if not row:
        # Partial match: schema name contains the query or query contains schema name
        row = conn.execute(
            "SELECT id FROM ontology_schemas WHERE name LIKE ? ORDER BY updated_at DESC LIMIT 1",
            (f"%{name}%",),
        ).fetchone()
    if not row:
        return None
    return get_schema(row[0])


def delete_schema(schema_id: str) -> None:
    """Delete an ontology schema and its class/relationship metadata (CASCADE)."""

    conn = _get_conn()
    conn.execute("DELETE FROM ontology_schemas WHERE id = ?", (schema_id,))
    conn.commit()


def add_class_to_schema(
    schema_id: str, class_name: str,
    description: str = "", properties_json: str = "[]",
) -> None:
    """Add or update a class in a schema."""

    _ensure_schema_tables()
    conn = _get_conn()
    now = time.time()
    conn.execute(
        "INSERT INTO schema_classes (schema_id, class_name, description, properties, created_at) "
        "VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(schema_id, class_name) DO UPDATE SET "
        "description = excluded.description, properties = excluded.properties",
        (schema_id, class_name, description, properties_json, now),
    )
    conn.execute(
        "UPDATE ontology_schemas SET updated_at = ? WHERE id = ?",
        (now, schema_id),
    )
    conn.commit()


def remove_class_from_schema(schema_id: str, class_name: str) -> None:
    """Remove a class from a schema."""

    conn = _get_conn()
    conn.execute(
        "DELETE FROM schema_classes WHERE schema_id = ? AND class_name = ?",
        (schema_id, class_name),
    )
    conn.commit()


def list_classes_for_schema(schema_id: str) -> list[dict[str, Any]]:
    """Return all classes belonging to a schema."""

    _ensure_schema_tables()
    conn = _get_conn()
    rows = conn.execute(
        "SELECT class_name, description, properties, binding_kind "
        "FROM schema_classes WHERE schema_id = ?",
        (schema_id,),
    ).fetchall()
    return [
        {"class_name": r[0], "description": r[1],
         "properties": json.loads(r[2]) if r[2] else [],
         "binding_kind": r[3] or "materialized"}
        for r in rows
    ]


def find_schemas_for_class(class_name: str) -> list[dict[str, Any]]:
    """Find all schemas that contain a given class name (for merge detection)."""

    _ensure_schema_tables()
    conn = _get_conn()
    rows = conn.execute(
        "SELECT s.id, s.name, s.description "
        "FROM ontology_schemas s "
        "JOIN schema_classes sc ON s.id = sc.schema_id "
        "WHERE sc.class_name = ?",
        (class_name,),
    ).fetchall()
    return [{"id": r[0], "name": r[1], "description": r[2]} for r in rows]


def add_relationship_to_schema(
    schema_id: str, name: str, from_class: str, to_class: str,
    description: str = "", properties_json: str = "[]",
) -> None:
    """Add or update a relationship type in a schema."""

    _ensure_schema_tables()
    conn = _get_conn()
    now = time.time()
    conn.execute(
        "INSERT INTO schema_relationships "
        "(schema_id, name, from_class, to_class, description, properties, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(schema_id, name, from_class, to_class) DO UPDATE SET "
        "description = excluded.description, properties = excluded.properties",
        (schema_id, name, from_class, to_class, description, properties_json, now),
    )
    conn.execute(
        "UPDATE ontology_schemas SET updated_at = ? WHERE id = ?",
        (now, schema_id),
    )
    conn.commit()


def remove_class_from_all_schemas(class_name: str) -> None:
    """Remove a class from every schema that contains it.

    Also drops any datasource binding and behaviors, so a deleted class cannot
    leave orphaned rows that would resurface if the name is reused.
    """

    _ensure_schema_tables()
    conn = _get_conn()
    conn.execute("DELETE FROM class_behaviors WHERE class_name = ?", (class_name,))
    conn.execute("DELETE FROM class_actions WHERE class_name = ?", (class_name,))
    conn.execute("DELETE FROM class_datasource_bindings WHERE class_name = ?", (class_name,))
    conn.execute("DELETE FROM schema_classes WHERE class_name = ?", (class_name,))
    conn.commit()


def rename_class_in_all_schemas(old_name: str, new_name: str) -> None:
    """Rename a class across all schemas and update relationship references."""

    _ensure_schema_tables()
    conn = _get_conn()
    now = time.time()
    conn.execute(
        "UPDATE schema_classes SET class_name = ? WHERE class_name = ?",
        (new_name, old_name),
    )
    conn.execute(
        "UPDATE schema_relationships SET from_class = ? WHERE from_class = ?",
        (new_name, old_name),
    )
    conn.execute(
        "UPDATE schema_relationships SET to_class = ? WHERE to_class = ?",
        (new_name, old_name),
    )
    # Follow the rename into the datasource binding and its behaviors, otherwise
    # the class would silently lose its data access.
    conn.execute(
        "UPDATE class_datasource_bindings SET class_name = ? WHERE class_name = ?",
        (new_name, old_name),
    )
    conn.execute(
        "UPDATE class_behaviors SET class_name = ? WHERE class_name = ?",
        (new_name, old_name),
    )
    # 액션도 클래스를 따라간다 — 안 그러면 이름을 바꾼 클래스가 조용히 액션을 잃는다.
    conn.execute(
        "UPDATE class_actions SET class_name = ? WHERE class_name = ?",
        (new_name, old_name),
    )
    # Update timestamps of affected schemas
    schema_ids = conn.execute(
        "SELECT DISTINCT schema_id FROM schema_classes WHERE class_name = ?",
        (new_name,),
    ).fetchall()
    for (sid,) in schema_ids:
        conn.execute(
            "UPDATE ontology_schemas SET updated_at = ? WHERE id = ?",
            (now, sid),
        )
    conn.commit()


def remove_relationship_from_all_schemas(
    name: str, from_class: str, to_class: str,
) -> None:
    """Remove a relationship type from every schema that contains it."""

    _ensure_schema_tables()
    conn = _get_conn()
    conn.execute(
        "DELETE FROM schema_relationships WHERE name = ? AND from_class = ? AND to_class = ?",
        (name, from_class, to_class),
    )
    conn.commit()


def list_relationships_for_schema(schema_id: str) -> list[dict[str, Any]]:
    """Return all relationship types belonging to a schema."""

    _ensure_schema_tables()
    conn = _get_conn()
    rows = conn.execute(
        "SELECT name, from_class, to_class, description, properties "
        "FROM schema_relationships WHERE schema_id = ?",
        (schema_id,),
    ).fetchall()
    return [
        {"name": r[0], "from_class": r[1], "to_class": r[2],
         "description": r[3], "properties": json.loads(r[4]) if r[4] else []}
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Data source bindings and behaviors
#
# A `virtual` class is bound to a table in the data fabric and stores NO
# instances in Neo4j. `class_datasource_bindings` holds how to reach the table
# (column mapping, identity columns, always-on conditions); `class_behaviors`
# holds the named parameterized queries that expand at query time.
# ---------------------------------------------------------------------------

def _json_dump(value: Any, fallback: str) -> str:
    """Accept either an already-encoded JSON string or a Python structure."""

    if value is None:
        return fallback
    if isinstance(value, str):
        return value or fallback
    return json.dumps(value, ensure_ascii=False)


def _json_load(raw: Any, fallback):
    try:
        return json.loads(raw) if raw else fallback
    except (TypeError, ValueError):
        return fallback


_BINDING_COLUMNS = (
    "schema_id, class_name, datasource, source_schema, table_name, extra_tables, "
    "key_columns, column_map, base_conditions, label_property, default_limit, notes, "
    "created_at, updated_at"
)


def _binding_row_to_dict(row) -> dict[str, Any]:
    return {
        "schema_id": row[0],
        "class_name": row[1],
        "datasource": row[2],
        "source_schema": row[3],
        "table_name": row[4],
        "extra_tables": _json_load(row[5], []),
        "key_columns": _json_load(row[6], []),
        "column_map": _json_load(row[7], []),
        "base_conditions": _json_load(row[8], []),
        "label_property": row[9],
        "default_limit": row[10],
        "notes": row[11],
        "created_at": row[12],
        "updated_at": row[13],
    }


def set_class_binding_kind(schema_id: str, class_name: str, binding_kind: str) -> None:
    """Mark a class as 'materialized' or 'virtual'."""

    _ensure_schema_tables()
    conn = _get_conn()
    conn.execute(
        "UPDATE schema_classes SET binding_kind = ? WHERE schema_id = ? AND class_name = ?",
        (binding_kind, schema_id, class_name),
    )
    conn.commit()


def upsert_class_binding(
    schema_id: str,
    class_name: str,
    datasource: str,
    table_name: str,
    source_schema: str = "",
    extra_tables: Any = None,
    key_columns: Any = None,
    column_map: Any = None,
    base_conditions: Any = None,
    label_property: str = "",
    default_limit: int = 100,
    notes: str = "",
) -> dict[str, Any]:
    """Create or replace a class's datasource binding and mark it virtual."""

    _ensure_schema_tables()
    conn = _get_conn()
    now = time.time()
    conn.execute(
        f"INSERT INTO class_datasource_bindings ({_BINDING_COLUMNS}) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(schema_id, class_name) DO UPDATE SET "
        "datasource = excluded.datasource, source_schema = excluded.source_schema, "
        "table_name = excluded.table_name, extra_tables = excluded.extra_tables, "
        "key_columns = excluded.key_columns, column_map = excluded.column_map, "
        "base_conditions = excluded.base_conditions, label_property = excluded.label_property, "
        "default_limit = excluded.default_limit, notes = excluded.notes, "
        "updated_at = excluded.updated_at",
        (
            schema_id, class_name, datasource, source_schema, table_name,
            _json_dump(extra_tables, "[]"),
            _json_dump(key_columns, "[]"),
            _json_dump(column_map, "[]"),
            _json_dump(base_conditions, "[]"),
            label_property, int(default_limit or 100), notes, now, now,
        ),
    )
    conn.execute(
        "UPDATE schema_classes SET binding_kind = 'virtual' "
        "WHERE schema_id = ? AND class_name = ?",
        (schema_id, class_name),
    )
    conn.execute("UPDATE ontology_schemas SET updated_at = ? WHERE id = ?", (now, schema_id))
    conn.commit()
    return get_class_binding(schema_id, class_name) or {}


def get_class_binding(schema_id: str, class_name: str) -> dict[str, Any] | None:
    """Return one class's binding, or None when it is not bound."""

    _ensure_schema_tables()
    conn = _get_conn()
    row = conn.execute(
        f"SELECT {_BINDING_COLUMNS} FROM class_datasource_bindings "
        "WHERE schema_id = ? AND class_name = ?",
        (schema_id, class_name),
    ).fetchone()
    return _binding_row_to_dict(row) if row else None


def find_binding_for_class(class_name: str) -> dict[str, Any] | None:
    """Find a class's binding across every schema group.

    Mirrors `find_schemas_for_class`: callers usually know the class name but
    not which group it belongs to. Most recently updated group wins.
    """

    _ensure_schema_tables()
    conn = _get_conn()
    row = conn.execute(
        f"SELECT {', '.join('b.' + c.strip() for c in _BINDING_COLUMNS.split(','))} "
        "FROM class_datasource_bindings b "
        "JOIN ontology_schemas s ON s.id = b.schema_id "
        "WHERE b.class_name = ? ORDER BY s.updated_at DESC LIMIT 1",
        (class_name,),
    ).fetchone()
    return _binding_row_to_dict(row) if row else None


def list_bindings_for_schema(schema_id: str) -> list[dict[str, Any]]:
    """Return every binding inside one schema group."""

    _ensure_schema_tables()
    conn = _get_conn()
    rows = conn.execute(
        f"SELECT {_BINDING_COLUMNS} FROM class_datasource_bindings WHERE schema_id = ?",
        (schema_id,),
    ).fetchall()
    return [_binding_row_to_dict(row) for row in rows]


def list_all_bindings() -> list[dict[str, Any]]:
    """Return every binding across all schema groups."""

    _ensure_schema_tables()
    conn = _get_conn()
    rows = conn.execute(
        f"SELECT {_BINDING_COLUMNS} FROM class_datasource_bindings"
    ).fetchall()
    return [_binding_row_to_dict(row) for row in rows]


def delete_class_binding(schema_id: str, class_name: str) -> None:
    """Drop a binding and its behaviors; the class reverts to materialized."""

    _ensure_schema_tables()
    conn = _get_conn()
    conn.execute(
        "DELETE FROM class_behaviors WHERE schema_id = ? AND class_name = ?",
        (schema_id, class_name),
    )
    conn.execute(
        "DELETE FROM class_datasource_bindings WHERE schema_id = ? AND class_name = ?",
        (schema_id, class_name),
    )
    conn.execute(
        "UPDATE schema_classes SET binding_kind = 'materialized' "
        "WHERE schema_id = ? AND class_name = ?",
        (schema_id, class_name),
    )
    conn.commit()


def remove_binding_from_all_schemas(class_name: str) -> None:
    """Drop a class's bindings and behaviors everywhere (class deletion path)."""

    _ensure_schema_tables()
    conn = _get_conn()
    conn.execute("DELETE FROM class_behaviors WHERE class_name = ?", (class_name,))
    conn.execute("DELETE FROM class_datasource_bindings WHERE class_name = ?", (class_name,))
    conn.commit()


def rename_class_bindings(old_name: str, new_name: str) -> None:
    """Follow a class rename into its bindings and behaviors."""

    _ensure_schema_tables()
    conn = _get_conn()
    conn.execute(
        "UPDATE class_datasource_bindings SET class_name = ? WHERE class_name = ?",
        (new_name, old_name),
    )
    conn.execute(
        "UPDATE class_behaviors SET class_name = ? WHERE class_name = ?",
        (new_name, old_name),
    )
    conn.commit()


_BEHAVIOR_COLUMNS = (
    "schema_id, class_name, behavior_name, description, parameters, sql_template, "
    "output_columns, result_kind, max_rows, golden_question, verified_at, "
    "verify_row_count, created_at, updated_at, behavior_type"
)


def _behavior_row_to_dict(row) -> dict[str, Any]:
    return {
        "schema_id": row[0],
        "class_name": row[1],
        "behavior_name": row[2],
        "description": row[3],
        "parameters": _json_load(row[4], []),
        "sql_template": row[5],
        "output_columns": _json_load(row[6], []),
        "result_kind": row[7],
        "max_rows": row[8],
        "golden_question": row[9],
        "verified_at": row[10],
        "verify_row_count": row[11],
        "created_at": row[12],
        "updated_at": row[13],
        # 없으면 'sql' 로 읽는다 (계약 §1) — 이 표의 행은 전부 SQL behavior 다.
        "behavior_type": row[14] or "sql",
    }


def upsert_class_behavior(
    schema_id: str,
    class_name: str,
    behavior_name: str,
    sql_template: str,
    description: str = "",
    parameters: Any = None,
    output_columns: Any = None,
    result_kind: str = "rows",
    max_rows: int = 200,
    golden_question: str = "",
) -> dict[str, Any]:
    """Create or replace one named behavior on a virtual class."""

    _ensure_schema_tables()
    conn = _get_conn()
    now = time.time()
    conn.execute(
        f"INSERT INTO class_behaviors ({_BEHAVIOR_COLUMNS}) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(schema_id, class_name, behavior_name) DO UPDATE SET "
        "description = excluded.description, parameters = excluded.parameters, "
        "sql_template = excluded.sql_template, output_columns = excluded.output_columns, "
        "result_kind = excluded.result_kind, max_rows = excluded.max_rows, "
        "golden_question = excluded.golden_question, updated_at = excluded.updated_at",
        (
            schema_id, class_name, behavior_name, description,
            _json_dump(parameters, "[]"), sql_template,
            _json_dump(output_columns, "[]"), result_kind, int(max_rows or 200),
            golden_question, None, -1, now, now, "sql",
        ),
    )
    conn.execute("UPDATE ontology_schemas SET updated_at = ? WHERE id = ?", (now, schema_id))
    conn.commit()
    return get_behavior(schema_id, class_name, behavior_name) or {}


def get_behavior(schema_id: str, class_name: str, behavior_name: str) -> dict[str, Any] | None:
    """Return one behavior definition, including its SQL template."""

    _ensure_schema_tables()
    conn = _get_conn()
    row = conn.execute(
        f"SELECT {_BEHAVIOR_COLUMNS} FROM class_behaviors "
        "WHERE schema_id = ? AND class_name = ? AND behavior_name = ?",
        (schema_id, class_name, behavior_name),
    ).fetchone()
    return _behavior_row_to_dict(row) if row else None


def find_behavior_for_class(class_name: str, behavior_name: str) -> dict[str, Any] | None:
    """Find a behavior by class + name across every schema group."""

    _ensure_schema_tables()
    conn = _get_conn()
    row = conn.execute(
        f"SELECT {', '.join('b.' + c.strip() for c in _BEHAVIOR_COLUMNS.split(','))} "
        "FROM class_behaviors b JOIN ontology_schemas s ON s.id = b.schema_id "
        "WHERE b.class_name = ? AND b.behavior_name = ? ORDER BY s.updated_at DESC LIMIT 1",
        (class_name, behavior_name),
    ).fetchone()
    return _behavior_row_to_dict(row) if row else None


def list_behaviors_for_class(schema_id: str, class_name: str) -> list[dict[str, Any]]:
    """Return every behavior on one class, ordered by name."""

    _ensure_schema_tables()
    conn = _get_conn()
    rows = conn.execute(
        f"SELECT {_BEHAVIOR_COLUMNS} FROM class_behaviors "
        "WHERE schema_id = ? AND class_name = ? ORDER BY behavior_name",
        (schema_id, class_name),
    ).fetchall()
    return [_behavior_row_to_dict(row) for row in rows]


def list_behaviors_for_schema(schema_id: str) -> list[dict[str, Any]]:
    """Return every behavior inside one schema group."""

    _ensure_schema_tables()
    conn = _get_conn()
    rows = conn.execute(
        f"SELECT {_BEHAVIOR_COLUMNS} FROM class_behaviors WHERE schema_id = ? "
        "ORDER BY class_name, behavior_name",
        (schema_id,),
    ).fetchall()
    return [_behavior_row_to_dict(row) for row in rows]


def delete_behavior(schema_id: str, class_name: str, behavior_name: str) -> None:
    """Delete one behavior."""

    _ensure_schema_tables()
    conn = _get_conn()
    conn.execute(
        "DELETE FROM class_behaviors "
        "WHERE schema_id = ? AND class_name = ? AND behavior_name = ?",
        (schema_id, class_name, behavior_name),
    )
    conn.commit()


def mark_behavior_verified(
    schema_id: str, class_name: str, behavior_name: str, row_count: int,
) -> None:
    """Record that a behavior actually returned rows, and how many.

    This is what makes schema drift visible: a behavior verified against real
    data at build time but failing later means the source table changed.
    """

    _ensure_schema_tables()
    conn = _get_conn()
    conn.execute(
        "UPDATE class_behaviors SET verified_at = ?, verify_row_count = ? "
        "WHERE schema_id = ? AND class_name = ? AND behavior_name = ?",
        (time.time(), int(row_count), schema_id, class_name, behavior_name),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Kinetic actions (spec 014)
#
# 클래스 인스턴스에 대해 외부 시스템 operation 을 부르는 선언. 검증은
# `kinetic.definition.validate_action` 한 곳에서 한다 — 도구·REST·이 함수가 모두 그것을
# 거치므로 느슨한 입구가 생기지 않는다. 실행은 kinetic-action 이 그래프 발행물을 읽고 한다.
# ---------------------------------------------------------------------------

_ACTION_COLUMNS = (
    "schema_id, class_name, action_name, description, parameters, key_property, "
    "system, operation_id, arg_mapping, effect, confirm_threshold, max_targets, "
    "policy, compensate, writeback_property, version, created_at, updated_at, "
    "steps, golden_command, verified_at, verify_summary"
)


def _action_row_to_dict(row) -> dict[str, Any]:
    return {
        "schema_id": row[0],
        "class_name": row[1],
        "action_name": row[2],
        "description": row[3],
        "parameters": _json_load(row[4], {"type": "object", "properties": {}}),
        "key_property": row[5],
        "system": row[6],
        "operation_id": row[7],
        "arg_mapping": _json_load(row[8], {}),
        "effect": row[9],
        "confirm_threshold": row[10],
        "max_targets": row[11],
        "policy": _json_load(row[12], []),
        "compensate": row[13],
        "writeback_property": row[14],
        "version": row[15],
        "created_at": row[16],
        "updated_at": row[17],
        "steps": _json_load(row[18], []),
        "golden_command": row[19] or "",
        "verified_at": row[20],
        "verify_summary": _json_load(row[21], {}) if row[21] else {},
    }


def default_action_key_property(schema_id: str, class_name: str) -> str:
    """액션 대상 인스턴스를 식별할 속성. 정의에서 비워 두면 이것을 쓴다.

    순서: 클래스 속성 중 `key: true` → 바인딩의 첫 키 컬럼이 매핑된 **속성명** → 빈 문자열
    (계약 §1 — 비면 kinetic-action 이 `elementId(n)` 을 쓴다).

    발행의 `_key_property` 는 키가 없을 때 첫 속성으로 떨어지는데, 그것은 "라벨을 그래프
    스키마에 등재하기 위한" 대표값이지 정체성이 아니다. 대상을 잘못 짚는 액션은 조회
    결과가 틀린 것보다 훨씬 비싸므로 여기서는 그 폴백을 쓰지 않는다.
    """

    _ensure_schema_tables()
    conn = _get_conn()
    row = conn.execute(
        "SELECT properties FROM schema_classes WHERE schema_id = ? AND class_name = ?",
        (schema_id, class_name),
    ).fetchone()
    for prop in _json_load(row[0] if row else None, []):
        if isinstance(prop, dict) and prop.get("key") and prop.get("name"):
            return str(prop["name"])
    binding = get_class_binding(schema_id, class_name)
    if binding:
        keys = binding.get("key_columns") or []
        if keys:
            column = str(keys[0])
            for mapping in binding.get("column_map") or []:
                if isinstance(mapping, dict) and mapping.get("column") == column:
                    return str(mapping.get("property") or column)
            return column
    return ""


def upsert_class_action(
    schema_id: str,
    class_name: str,
    action_name: str,
    *,
    system: str = "",
    operation_id: str = "",
    description: str = "",
    parameters: Any = None,
    key_property: str = "",
    arg_mapping: Any = None,
    effect: str = "write",
    confirm_threshold: Any = 0,
    max_targets: Any = 50,
    policy: Any = None,
    compensate: str = "",
    writeback_property: str = "",
    steps: Any = None,
    golden_command: str | None = None,
) -> dict[str, Any]:
    """액션을 만들거나 고친다. 고칠 때마다 `version` 이 1 오른다.

    정의가 바뀌면 골든 커맨드 검증 기록(`verified_at`)은 지운다 — 고친 정의는 다시 확인해야
    한다. `golden_command` 를 주지 않으면 기존 값을 둔다.

    검증을 통과하지 못하면 `ActionDefinitionError` 를 던지고 아무것도 쓰지 않는다.
    """

    from ..kinetic.definition import validate_action

    clean = validate_action(
        action_name=action_name,
        system=system,
        operation_id=operation_id,
        description=description,
        parameters=parameters,
        key_property=key_property,
        arg_mapping=arg_mapping,
        effect=effect,
        confirm_threshold=confirm_threshold,
        max_targets=max_targets,
        policy=policy,
        compensate=compensate,
        writeback_property=writeback_property,
        steps=steps,
    )
    if not clean["key_property"]:
        clean["key_property"] = default_action_key_property(schema_id, class_name)

    _ensure_schema_tables()
    conn = _get_conn()
    now = time.time()
    conn.execute(
        f"INSERT INTO class_actions ({_ACTION_COLUMNS}) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, NULL, '') "
        "ON CONFLICT(schema_id, class_name, action_name) DO UPDATE SET "
        "description = excluded.description, parameters = excluded.parameters, "
        "key_property = excluded.key_property, system = excluded.system, "
        "operation_id = excluded.operation_id, arg_mapping = excluded.arg_mapping, "
        "effect = excluded.effect, confirm_threshold = excluded.confirm_threshold, "
        "max_targets = excluded.max_targets, policy = excluded.policy, "
        "compensate = excluded.compensate, "
        "writeback_property = excluded.writeback_property, "
        "steps = excluded.steps, "
        + ("golden_command = excluded.golden_command, " if golden_command is not None else "")
        + "verified_at = NULL, verify_summary = '', "
        "version = class_actions.version + 1, updated_at = excluded.updated_at",
        (
            schema_id, class_name, clean["action_name"], clean["description"],
            json.dumps(clean["parameters"], ensure_ascii=False),
            clean["key_property"], clean["system"], clean["operation_id"],
            json.dumps(clean["arg_mapping"], ensure_ascii=False),
            clean["effect"], clean["confirm_threshold"], clean["max_targets"],
            json.dumps(clean["policy"], ensure_ascii=False),
            clean["compensate"], clean["writeback_property"], now, now,
            json.dumps(clean["steps"], ensure_ascii=False),
            (golden_command or "").strip(),
        ),
    )
    conn.execute("UPDATE ontology_schemas SET updated_at = ? WHERE id = ?", (now, schema_id))
    conn.commit()
    return get_class_action(schema_id, class_name, clean["action_name"]) or {}


def get_class_action(schema_id: str, class_name: str, action_name: str) -> dict[str, Any] | None:
    """액션 하나."""

    _ensure_schema_tables()
    conn = _get_conn()
    row = conn.execute(
        f"SELECT {_ACTION_COLUMNS} FROM class_actions "
        "WHERE schema_id = ? AND class_name = ? AND action_name = ?",
        (schema_id, class_name, action_name),
    ).fetchone()
    return _action_row_to_dict(row) if row else None


def list_actions_for_class(schema_id: str, class_name: str) -> list[dict[str, Any]]:
    """한 클래스의 액션, 이름순."""

    _ensure_schema_tables()
    conn = _get_conn()
    rows = conn.execute(
        f"SELECT {_ACTION_COLUMNS} FROM class_actions "
        "WHERE schema_id = ? AND class_name = ? ORDER BY action_name",
        (schema_id, class_name),
    ).fetchall()
    return [_action_row_to_dict(row) for row in rows]


def list_actions_for_schema(schema_id: str) -> list[dict[str, Any]]:
    """스키마 그룹 안의 모든 액션 (발행이 쓴다)."""

    _ensure_schema_tables()
    conn = _get_conn()
    rows = conn.execute(
        f"SELECT {_ACTION_COLUMNS} FROM class_actions WHERE schema_id = ? "
        "ORDER BY class_name, action_name",
        (schema_id,),
    ).fetchall()
    return [_action_row_to_dict(row) for row in rows]


def list_all_actions() -> list[dict[str, Any]]:
    """모든 스키마 그룹의 액션."""

    _ensure_schema_tables()
    conn = _get_conn()
    rows = conn.execute(
        f"SELECT {_ACTION_COLUMNS} FROM class_actions ORDER BY class_name, action_name"
    ).fetchall()
    return [_action_row_to_dict(row) for row in rows]


def mark_action_verified(
    schema_id: str, class_name: str, action_name: str, summary: dict[str, Any]
) -> None:
    """골든 커맨드 dry-run 이 통과했다는 기록 — `mark_behavior_verified` 와 같은 역할.

    `summary` 는 plan 요약(plan id·허용/거부 수·승인 필요 여부)이다. 정의가 고쳐지면
    `upsert_class_action` 이 이 기록을 지운다.
    """

    _ensure_schema_tables()
    conn = _get_conn()
    conn.execute(
        "UPDATE class_actions SET verified_at = ?, verify_summary = ? "
        "WHERE schema_id = ? AND class_name = ? AND action_name = ?",
        (time.time(), json.dumps(summary, ensure_ascii=False, default=str),
         schema_id, class_name, action_name),
    )
    conn.commit()


def delete_class_action(schema_id: str, class_name: str, action_name: str) -> bool:
    """액션 하나를 지운다. 지운 행이 있었는지 돌려준다."""

    _ensure_schema_tables()
    conn = _get_conn()
    cursor = conn.execute(
        "DELETE FROM class_actions "
        "WHERE schema_id = ? AND class_name = ? AND action_name = ?",
        (schema_id, class_name, action_name),
    )
    conn.commit()
    return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# Element provenance
# ---------------------------------------------------------------------------

_PROVENANCE_COLUMNS = (
    "schema_id, element_kind, element_key, strategy, evidence_kind, "
    "evidence_ref, created_at"
)


def upsert_provenance(
    schema_id: str,
    element_kind: str,
    element_key: str,
    strategy: str,
    evidence_kind: str,
    evidence_ref: str = "",
) -> None:
    """Record where an ontology element came from.

    First writer wins. When strategies are applied in sequence the second one
    must not relabel what the first authored -- otherwise a class created from
    a document would end up attributed to whichever strategy ran last.
    """

    _ensure_schema_tables()
    conn = _get_conn()
    conn.execute(
        f"INSERT INTO element_provenance ({_PROVENANCE_COLUMNS}) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(schema_id, element_kind, element_key) DO NOTHING",
        (
            schema_id, element_kind, element_key, strategy, evidence_kind,
            evidence_ref, time.time(),
        ),
    )
    conn.commit()


def list_provenance(schema_id: str, element_kind: str = "") -> list[dict[str, Any]]:
    """Return provenance rows for a schema, optionally one kind only."""

    _ensure_schema_tables()
    conn = _get_conn()
    sql = f"SELECT {_PROVENANCE_COLUMNS} FROM element_provenance WHERE schema_id = ?"
    params: list[Any] = [schema_id]
    if element_kind:
        sql += " AND element_kind = ?"
        params.append(element_kind)
    sql += " ORDER BY element_kind, element_key"
    return [
        {
            "schema_id": row[0], "element_kind": row[1], "element_key": row[2],
            "strategy": row[3], "evidence_kind": row[4], "evidence_ref": row[5],
            "created_at": row[6],
        }
        for row in conn.execute(sql, tuple(params))
    ]


# ---------------------------------------------------------------------------
# Causal hypotheses
# ---------------------------------------------------------------------------

_HYPOTHESIS_KEY = (
    "schema_id, source_class, source_field, target_class, target_field, lag"
)
_HYPOTHESIS_COLUMNS = (
    f"{_HYPOTHESIS_KEY}, method, strength, p_value, p_value_adjusted, "
    "tests_performed, correction, direction, truncated, significant, "
    "decision, decided_at, "
    "created_at, updated_at"
)


def upsert_causal_hypothesis(schema_id: str, edge: dict[str, Any]) -> None:
    """Store or refresh a discovered edge, preserving any human decision.

    Re-running discovery on the same data yields the same edges by design, so
    the statistics are updated but `decision`/`decided_at` are deliberately NOT
    in the UPDATE list. Without that, a rejected edge would come back as
    pending on every run.
    """

    _ensure_schema_tables()
    conn = _get_conn()
    now = time.time()
    conn.execute(
        f"INSERT INTO causal_hypotheses ({_HYPOTHESIS_COLUMNS}) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
        f"ON CONFLICT({_HYPOTHESIS_KEY}) DO UPDATE SET "
        "method = excluded.method, strength = excluded.strength, "
        "p_value = excluded.p_value, p_value_adjusted = excluded.p_value_adjusted, "
        "tests_performed = excluded.tests_performed, "
        "correction = excluded.correction, direction = excluded.direction, "
        "truncated = excluded.truncated, significant = excluded.significant, "
        "updated_at = excluded.updated_at",
        (
            schema_id,
            str(edge.get("source_class", "")), str(edge.get("source_field", "")),
            str(edge.get("target_class", "")), str(edge.get("target_field", "")),
            int(edge.get("lag", 0) or 0),
            str(edge.get("method", "correlation")),
            float(edge.get("strength", 0.0) or 0.0),
            float(edge.get("p_value", 1.0) if edge.get("p_value") is not None else 1.0),
            float(
                edge.get("p_value_adjusted", 1.0)
                if edge.get("p_value_adjusted") is not None else 1.0
            ),
            int(edge.get("tests_performed", 0) or 0),
            str(edge.get("correction", "")),
            str(edge.get("direction", "positive")),
            1 if edge.get("truncated") else 0,
            1 if edge.get("significant") else 0,
            "pending", None, now, now,
        ),
    )
    conn.commit()


def list_causal_hypotheses(
    schema_id: str, decision: str = "",
) -> list[dict[str, Any]]:
    """Return stored hypotheses, optionally filtered to one decision state."""

    _ensure_schema_tables()
    conn = _get_conn()
    sql = f"SELECT {_HYPOTHESIS_COLUMNS} FROM causal_hypotheses WHERE schema_id = ?"
    params: list[Any] = [schema_id]
    if decision:
        sql += " AND decision = ?"
        params.append(decision)
    # Deterministic order so two runs compare equal (spec SC-007).
    sql += (
        " ORDER BY strength DESC, source_class, source_field, "
        "target_class, target_field, lag"
    )
    return [
        {
            "schema_id": row[0],
            "source_class": row[1], "source_field": row[2],
            "target_class": row[3], "target_field": row[4],
            "lag": row[5], "method": row[6], "strength": row[7],
            "p_value": row[8], "p_value_adjusted": row[9],
            "tests_performed": row[10], "correction": row[11],
            "direction": row[12], "truncated": bool(row[13]),
            "significant": bool(row[14]),
            "decision": row[15], "decided_at": row[16],
            "created_at": row[17], "updated_at": row[18],
        }
        for row in conn.execute(sql, tuple(params))
    ]


def set_causal_decision(
    schema_id: str,
    source_class: str,
    source_field: str,
    target_class: str,
    target_field: str,
    lag: int,
    decision: str,
) -> bool:
    """Record a human verdict on one hypothesis. Returns whether a row matched."""

    _ensure_schema_tables()
    conn = _get_conn()
    cursor = conn.execute(
        "UPDATE causal_hypotheses SET decision = ?, decided_at = ?, updated_at = ? "
        "WHERE schema_id = ? AND source_class = ? AND source_field = ? "
        "AND target_class = ? AND target_field = ? AND lag = ?",
        (
            decision, time.time(), time.time(), schema_id,
            source_class, source_field, target_class, target_field, int(lag),
        ),
    )
    conn.commit()
    return cursor.rowcount > 0
