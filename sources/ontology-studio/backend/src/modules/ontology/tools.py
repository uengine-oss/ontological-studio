"""Neo4j-backed ontology tools and repository helpers."""

from __future__ import annotations

import json
import re
from typing import Any

from neo4j import GraphDatabase, READ_ACCESS

from ...shared.kernel.settings import get_settings

_driver = None
_READONLY_CYPHER_FORBIDDEN = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|FOREACH|CALL)\b|LOAD\s+CSV",
    re.IGNORECASE,
)
_CYPHER_COMMENT_PATTERN = re.compile(r"//.*?$|/\*.*?\*/", re.MULTILINE | re.DOTALL)


def get_driver():
    """Return a singleton Neo4j driver."""

    global _driver
    if _driver is None:
        settings = get_settings()
        _driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
        )
    return _driver


def session_kwargs(**extra) -> dict:
    """Session arguments, including the graph to open.

    `NEO4J_DATABASE` selects a database on Neo4j and a **graph** on
    ontological-db — the same knob, two names for the same idea, which is why it
    needs no storage branching (constitution 원칙 0). It was previously never
    passed, so on ontological-db every session landed on the server's default
    graph and there was no way to reach any other one.

    Left empty the driver uses the server default, which is the right behaviour
    on both backends — and is what a Neo4j Community install wants, since it has
    exactly one database.
    """

    database = get_settings().neo4j_database
    return {**extra, **({"database": database} if database else {})}


def _run_query(query: str, params: dict | None = None) -> list[dict]:
    """Execute a Cypher query and return row dictionaries."""

    driver = get_driver()
    with driver.session(**session_kwargs()) as session:
        result = session.run(query, params or {})
        return [record.data() for record in result]


def _run_readonly_query(query: str, params: dict | None = None) -> list[dict]:
    """Execute a read-only Cypher query and return row dictionaries.

    Automatically injects ``_element_id`` for any returned Node values
    so that downstream graph visualisation can highlight them.
    If no full Node is returned, attempts to inject elementId via query rewrite.
    """

    from neo4j.graph import Node

    driver = get_driver()
    with driver.session(**session_kwargs(default_access_mode=READ_ACCESS)) as session:
        result = session.run(query, params or {})
        rows = []
        has_node_obj = False
        for record in result:
            row = record.data()
            for _key, val in record.items():
                if isinstance(val, Node):
                    row["_element_id"] = val.element_id
                    has_node_obj = True
                    break
            rows.append(row)

        # If no Node objects in results but query MATCHes nodes,
        # inject elementId by rewriting the RETURN clause
        if rows and not has_node_obj and "_element_id" not in rows[0]:
            eid_rows = _try_inject_element_ids(query, params, session)
            if eid_rows and len(eid_rows) == len(rows):
                for row, eid_row in zip(rows, eid_rows):
                    if "_element_id" in eid_row:
                        row["_element_id"] = eid_row["_element_id"]
            elif eid_rows:
                # Length mismatch - just use eid_rows to build a lookup
                for eid_row in eid_rows:
                    eid = eid_row.get("_element_id")
                    if eid:
                        # Attach to first row without element_id
                        for row in rows:
                            if "_element_id" not in row:
                                row["_element_id"] = eid
                                break

        return rows


#: 원래 투영을 그대로 둘 수 없게 만드는 것들. 여기에 걸리면 회수 자체를 포기한다 —
#: 틀린 노드를 하이라이트하느니 하이라이트하지 않는 편이 낫다.
_NO_INJECT_PATTERN = re.compile(
    r"\bDISTINCT\b|\bRETURN\s+\*|\b(count|sum|avg|min|max|collect|percentile\w*|stDev\w*)\s*\(",
    re.IGNORECASE,
)


def _try_inject_element_ids(
    query: str, params: dict | None, session
) -> list[dict]:
    """Run a companion query that adds elementId to each matched node.

    **원래 투영을 지우지 않고 앞에 덧붙인다.** 예전에는 `RETURN` 뒤를 통째로 버리고
    `RETURN elementId(n)` 만 남겼는데, 그러면 `ORDER BY load DESC` 처럼 투영 별칭을 쓰는
    정렬이 함께 사라진다. 결과 행 수는 같고 순서만 달라지므로, 호출자는 그것을 눈치채지
    못하고 **엉뚱한 노드를 하이라이트한다** (spec 012 에서 실측으로 잡았다).

    투영을 유지하면 별칭이 그대로 살아 ORDER BY / SKIP / LIMIT 이 원래대로 걸린다. 대신
    투영을 건드리면 의미가 바뀌는 질의(DISTINCT·집계·`RETURN *`)는 회수를 포기한다.
    """

    if _NO_INJECT_PATTERN.search(query):
        return []

    # Find the first node variable in MATCH clause (e.g. MATCH (n:...) )
    match = re.search(r"MATCH\s*\((\w+)", query, re.IGNORECASE)
    if not match:
        return []
    node_var = match.group(1)

    return_idx = re.search(r"\bRETURN\b", query, re.IGNORECASE)
    if not return_idx:
        return []

    prefix = query[:return_idx.start()]
    rest = query[return_idx.end():].strip()
    if not rest:
        return []
    companion = f"{prefix} RETURN elementId({node_var}) AS _element_id, {rest}"

    try:
        result = session.run(companion, params or {})
        return [record.data() for record in result]
    except Exception:
        return []


def _node_to_dict(node) -> dict:
    """Convert a Neo4j node into a serializable dictionary."""

    if node is None:
        return {}
    if isinstance(node, dict):
        return dict(node)
    if not hasattr(node, "element_id"):
        try:
            return dict(node)
        except Exception:
            return {"value": node}
    return {"id": node.element_id, "labels": list(node.labels), **dict(node)}


_MAX_TOOL_RESULT_CHARS = 3000  # max chars for serialized tool results


def _serialize_rows(rows: list[dict], max_chars: int = _MAX_TOOL_RESULT_CHARS) -> str:
    """Serialize Neo4j rows into JSON-friendly dictionaries, truncating if needed."""

    serialized = []
    for row in rows:
        serialized_row = {}
        for key, value in row.items():
            if hasattr(value, "element_id"):
                serialized_row[key] = _node_to_dict(value)
            elif hasattr(value, "type"):
                serialized_row[key] = {"type": value.type, **dict(value)}
            else:
                serialized_row[key] = value
        serialized.append(serialized_row)
    result = json.dumps(serialized, ensure_ascii=False, default=str)
    if len(result) > max_chars:
        return result[:max_chars] + '..."truncated"]'
    return result


def _is_readonly_cypher(query: str) -> bool:
    """Return True when the Cypher query avoids mutating clauses."""

    sanitized = re.sub(_CYPHER_COMMENT_PATTERN, " ", query or "")
    return _READONLY_CYPHER_FORBIDDEN.search(sanitized) is None


def neo4j_cypher(query: str, params: str = "{}") -> str:
    """Execute an arbitrary Cypher query against Neo4j."""

    try:
        parsed_params = json.loads(params) if params else {}
        rows = _run_query(query, parsed_params)
        return _serialize_rows(rows)
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def neo4j_cypher_readonly(query: str, params: str = "{}") -> str:
    """Execute a read-only Cypher query against Neo4j."""

    try:
        if not query.strip():
            return json.dumps({"error": "query is required"}, ensure_ascii=False)
        if not _is_readonly_cypher(query):
            return json.dumps(
                {
                    "error": (
                        "읽기 전용 조회만 허용됩니다. "
                        "MATCH, OPTIONAL MATCH, WHERE, WITH, RETURN 중심의 Cypher만 사용하세요."
                    )
                },
                ensure_ascii=False,
            )
        parsed_params = json.loads(params) if params else {}
        rows = _run_readonly_query(query, parsed_params)
        return _serialize_rows(rows)
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def schema_create_class(
    name: str,
    description: str = "",
    properties: str = "[]",
    schema_name: str = "",
) -> str:
    """Create or update an ontology class in SQLite (source of truth). schema_name is required."""

    from ..agent_session.session_store import (
        add_class_to_schema,
        find_schemas_for_class,
        get_schema_by_name,
    )

    try:
        props = json.loads(properties) if properties else []
        result: dict[str, Any] = {"status": "ok", "class": {"name": name, "description": description}}

        # SQLite is the source of truth for schema definitions
        if schema_name:
            schema = get_schema_by_name(schema_name)
            if schema:
                # Check for merge: does this class exist in other schemas?
                existing_schemas = find_schemas_for_class(name)
                other_schemas = [s for s in existing_schemas if s["name"] != schema_name]
                if other_schemas:
                    result["merge_warning"] = (
                        f"클래스 '{name}'이(가) 이미 스키마 "
                        f"'{', '.join(s['name'] for s in other_schemas)}'에 존재합니다. "
                        f"병합되었습니다."
                    )
                add_class_to_schema(
                    schema["id"], name, description,
                    json.dumps(props, ensure_ascii=False),
                )
            else:
                result["warning"] = f"스키마 '{schema_name}'을(를) 찾을 수 없습니다."

        return json.dumps(result, ensure_ascii=False, default=str)
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def schema_create_relationship_type(
    name: str,
    from_class: str,
    to_class: str,
    description: str = "",
    properties: str = "[]",
    schema_name: str = "",
) -> str:
    """Define an ontology relationship type in SQLite (source of truth)."""

    from ..agent_session.session_store import (
        add_relationship_to_schema,
        get_schema_by_name,
    )

    try:
        props = json.loads(properties) if properties else []
        result: dict[str, Any] = {
            "status": "ok",
            "relationship_type": {"name": name, "from_class": from_class, "to_class": to_class},
        }

        # SQLite is the source of truth
        if schema_name:
            schema = get_schema_by_name(schema_name)
            if schema:
                add_relationship_to_schema(
                    schema["id"], name, from_class, to_class,
                    description, json.dumps(props, ensure_ascii=False),
                )
            else:
                result["warning"] = f"스키마 '{schema_name}'을(를) 찾을 수 없습니다."

        return json.dumps(result, ensure_ascii=False, default=str)
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def schema_delete_class(name: str) -> str:
    """Delete an ontology class from SQLite and its entity instances from Neo4j."""

    from ..agent_session.session_store import remove_class_from_all_schemas

    try:
        # Delete entity instances from Neo4j
        count_rows = _run_readonly_query(
            f"MATCH (n:_Entity:{name}) RETURN count(n) AS cnt",
            {},
        )
        entity_count = count_rows[0]["cnt"] if count_rows else 0
        if entity_count > 0:
            _run_query(f"MATCH (n:_Entity:{name}) DETACH DELETE n", {})

        # Remove from SQLite (source of truth)
        remove_class_from_all_schemas(name)
        return json.dumps(
            {"status": "ok", "deleted": name, "entities_deleted": entity_count},
            ensure_ascii=False,
        )
    except Exception as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def schema_delete_relationship_type(
    name: str, from_class: str, to_class: str,
) -> str:
    """Delete an ontology relationship type from SQLite."""

    from ..agent_session.session_store import remove_relationship_from_all_schemas

    try:
        remove_relationship_from_all_schemas(name, from_class, to_class)
        return json.dumps({"status": "ok", "deleted": name}, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def _public_binding(binding: dict) -> dict:
    """Summarize a binding for the schema surface.

    Deliberately omits nothing sensitive on its own — but see `_public_behavior`:
    the SQL template never travels with the schema.
    """

    return {
        "datasource": binding.get("datasource", ""),
        "schema": binding.get("source_schema", ""),
        "table": binding.get("table_name", ""),
        "key_columns": binding.get("key_columns", []),
        "base_conditions": binding.get("base_conditions", []),
        "label_property": binding.get("label_property", ""),
    }


def _public_behavior(behavior: dict) -> dict:
    """Summarize a behavior WITHOUT its SQL template.

    Two reasons the template is withheld here: it would bloat every agent's
    context on a routine schema read, and `schema_get()` also feeds the MCP
    server, where internal SQL should not reach external clients. Callers that
    genuinely need the template use `class_binding_get`.
    """

    return {
        "name": behavior.get("behavior_name", ""),
        "description": behavior.get("description", ""),
        "parameters": behavior.get("parameters", []),
        "output_columns": behavior.get("output_columns", []),
        "result_kind": behavior.get("result_kind", "rows"),
        "verified_at": behavior.get("verified_at"),
        "golden_question": behavior.get("golden_question", ""),
    }


def schema_get() -> str:
    """Return the full ontology schema from SQLite (source of truth)."""

    from ..agent_session.session_store import (
        list_behaviors_for_schema as _list_behaviors_for_schema,
        list_bindings_for_schema as _list_bindings_for_schema,
        list_schemas as _list_schemas,
    )

    try:
        sqlite_schemas = _list_schemas()

        # Aggregate all unique classes and relationships across all schemas
        seen_classes: dict[str, dict] = {}
        seen_rels: set[tuple] = set()
        all_relationships: list[dict] = []

        for schema in sqlite_schemas:
            bindings = {
                binding["class_name"]: binding
                for binding in _list_bindings_for_schema(schema["id"])
            }
            behaviors: dict[str, list[dict]] = {}
            for behavior in _list_behaviors_for_schema(schema["id"]):
                behaviors.setdefault(behavior["class_name"], []).append(behavior)

            for cls in schema.get("classes", []):
                name = cls["class_name"]
                binding = bindings.get(name)
                # A class name can appear in several groups. Prefer the bound
                # entry, otherwise a materialized homonym would shadow it and
                # the answer agent would never learn the class can fetch data.
                if name in seen_classes and not (
                    binding and seen_classes[name].get("binding_kind") != "virtual"
                ):
                    continue
                entry = {
                    "name": name,
                    "description": cls.get("description", ""),
                    "properties": cls.get("properties", []),
                    "binding_kind": cls.get("binding_kind") or "materialized",
                }
                if binding:
                    entry["binding_kind"] = "virtual"
                    entry["binding"] = _public_binding(binding)
                    entry["behaviors"] = [
                        _public_behavior(behavior) for behavior in behaviors.get(name, [])
                    ]
                seen_classes[name] = entry
            for rel in schema.get("relationships", []):
                key = (rel["name"], rel["from_class"], rel["to_class"])
                if key not in seen_rels:
                    seen_rels.add(key)
                    all_relationships.append({
                        "name": rel["name"],
                        "from_class": rel["from_class"],
                        "to_class": rel["to_class"],
                        "description": rel.get("description", ""),
                        "properties": rel.get("properties", []),
                    })

        schema_classes = sorted(seen_classes.values(), key=lambda c: c["name"])
        all_relationships.sort(key=lambda r: r["name"])

        return json.dumps(
            {
                "classes": schema_classes,
                "relationships": all_relationships,
                "schemas": [
                    {"name": s["name"], "description": s["description"],
                     "class_names": [c["class_name"] for c in s.get("classes", [])]}
                    for s in sqlite_schemas
                ],
            },
            ensure_ascii=False,
            default=str,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps(
            {"classes": [], "relationships": [], "schemas": [], "error": str(exc)},
            ensure_ascii=False,
        )


def entity_search(class_name: str, search_criteria: str) -> str:
    """Search existing entities by class and property filters."""

    try:
        raw_criteria = (search_criteria or "").strip()
        use_contains_for_name = False
        if not raw_criteria:
            return json.dumps([], ensure_ascii=False)

        try:
            criteria = json.loads(raw_criteria)
        except json.JSONDecodeError:
            parsed_pairs = {}
            for part in raw_criteria.split(","):
                if ":" not in part:
                    continue
                key, value = part.split(":", maxsplit=1)
                key = key.strip().strip("\"'")
                value = value.strip().strip("\"'")
                if key and value:
                    parsed_pairs[key] = value
            if parsed_pairs:
                criteria = parsed_pairs
            else:
                criteria = {"name": raw_criteria}
                use_contains_for_name = True

        if not criteria:
            return json.dumps([], ensure_ascii=False)

        conditions = []
        for key in criteria:
            if use_contains_for_name and key == "name":
                conditions.append(f"n.{key} CONTAINS ${key}")
            else:
                conditions.append(f"n.{key} = ${key}")
        query = f"""
        MATCH (n:_Entity:{class_name})
        WHERE {' AND '.join(conditions)}
        RETURN n
        LIMIT 10
        """
        rows = _run_query(query, criteria)
        entities = []
        for row in rows:
            node = row["n"]
            entities.append(_node_to_dict(node))
        return json.dumps(entities, ensure_ascii=False, default=str)
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def entity_create(
    class_name: str,
    properties: str,
    match_keys: str = "[]",
) -> str:
    """Create or merge an entity instance."""

    try:
        props = json.loads(properties) if properties else {}
        keys = json.loads(match_keys) if match_keys else []

        merge_props = {key: props.get(key) for key in keys if key in props}
        if not merge_props:
            return json.dumps(
                {
                    "error": "match_keys에 해당하는 속성이 없습니다. "
                    "중복 방지를 위해 최소 1개 이상의 키를 지정하세요."
                },
                ensure_ascii=False,
            )

        set_clause = ", ".join(f"n.{key} = ${key}" for key in props.keys())
        merge_clause = ", ".join(f"{key}: $merge_{key}" for key in merge_props.keys())

        query = f"""
        MERGE (n:_Entity:{class_name} {{ {merge_clause} }})
        ON CREATE SET n.created_at = datetime()
        SET {set_clause},
            n.updated_at = datetime()
        RETURN n
        """

        params: dict[str, Any] = dict(props)
        params.update({f"merge_{key}": value for key, value in merge_props.items()})

        rows = _run_query(query, params)
        if rows:
            node = rows[0]["n"]
            return json.dumps(
                {"status": "ok", "entity": _node_to_dict(node)},
                ensure_ascii=False,
                default=str,
            )
        return json.dumps({"status": "ok"}, ensure_ascii=False)
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def relationship_create(
    from_entity_id: str,
    to_entity_id: str,
    relationship_type: str,
    properties: str = "{}",
) -> str:
    """Create a relationship between two entities."""

    try:
        props = json.loads(properties) if properties else {}
        set_props = ""
        if props:
            assignments = [f"r.{key} = ${key}" for key in props.keys()]
            set_props = ", " + ", ".join(assignments)

        query = f"""
        MATCH (from_n:_Entity) WHERE elementId(from_n) = $from_entity_id
        MATCH (to_n:_Entity) WHERE elementId(to_n) = $to_entity_id
        MERGE (from_n)-[r:{relationship_type}]->(to_n)
        ON CREATE SET r.created_at = datetime()
        SET r.updated_at = datetime(){set_props}
        RETURN from_n, r, to_n
        """
        params = {
            "from_entity_id": from_entity_id,
            "to_entity_id": to_entity_id,
            **props,
        }

        rows = _run_query(query, params)
        if rows:
            rel = rows[0]["r"]
            return json.dumps(
                {"status": "ok", "relationship": {"type": rel.type, **dict(rel)}},
                ensure_ascii=False,
                default=str,
            )
        return json.dumps({"status": "ok"}, ensure_ascii=False)
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def batch_ingest(nodes_json: str, schema_name: str = "") -> str:
    """Batch-ingest nodes and relationships from a parsed JSON file path or JSON string. If schema_name is provided, registers used classes in that SQLite schema group."""

    import os
    from pathlib import Path

    try:
        data_str = nodes_json.strip()

        # If it looks like a file path, read from sandbox or local
        if not data_str.startswith("{") and not data_str.startswith("["):
            file_path = Path(data_str)
            if file_path.exists():
                data_str = file_path.read_text(encoding="utf-8")
            elif data_str.startswith("/workspace/"):
                from ...shared.sandbox import get_sandbox_backend
                download = get_sandbox_backend().download_files([data_str])[0]
                if download.error or download.content is None:
                    return json.dumps({"error": f"파일을 읽을 수 없습니다: {data_str}"}, ensure_ascii=False)
                data_str = download.content.decode("utf-8")
            else:
                return json.dumps({"error": f"파일을 찾을 수 없습니다: {data_str}"}, ensure_ascii=False)

        data = json.loads(data_str)
        nodes = data.get("nodes", [])
        relationships = data.get("relationships", [])

        node_count = 0
        rel_count = 0
        errors = []

        # 구조 위반(식별자 결측·끝점 없는 관계·선언된 관계의 정의역/공역 위반)은 쓰지 않고
        # DLQ 로 격리한다 (spec 013, quality/parser_screen.py).
        screened = None
        from ..quality import parser_screen

        if parser_screen.enabled():
            from ..agent_session.session_store import get_schema_by_name

            screened = parser_screen.screen(
                nodes, relationships,
                get_schema_by_name(schema_name) if schema_name else None,
                existing_ids=_existing_source_ids,
                source_ref=f"batch_ingest:{schema_name or '-'}",
            )
            nodes, relationships = screened["nodes"], screened["relationships"]

        # Ingest nodes
        for node in nodes:
            node_id = node.get("id", "")
            class_name = node.get("class", "")
            props = node.get("properties", {})
            parent_id = node.get("parent_id")

            if not class_name:
                errors.append(f"노드에 class가 없습니다: {node_id}")
                continue

            # Truncate content fields
            for key in list(props.keys()):
                if isinstance(props[key], str) and len(props[key]) > 2000:
                    props[key] = props[key][:2000] + "..."

            props["_source_id"] = node_id
            if parent_id:
                props["_parent_source_id"] = parent_id

            merge_clause = "_source_id: $_source_id"
            set_parts = ", ".join(f"n.{k} = ${k}" for k in props.keys())

            query = f"""
            MERGE (n:_Entity:{class_name} {{ {merge_clause} }})
            ON CREATE SET n.created_at = datetime()
            SET {set_parts}, n.updated_at = datetime()
            RETURN n
            """
            try:
                _run_query(query, props)
                node_count += 1
            except Exception as exc:
                errors.append(f"노드 {node_id}: {exc}")

        # Ingest parent-child CONTAINS relationships
        for node in nodes:
            parent_id = node.get("parent_id")
            if not parent_id:
                continue
            try:
                _run_query(
                    """
                    MATCH (parent:_Entity {_source_id: $parent_id})
                    MATCH (child:_Entity {_source_id: $child_id})
                    MERGE (parent)-[r:CONTAINS]->(child)
                    ON CREATE SET r.created_at = datetime()
                    SET r.updated_at = datetime()
                    """,
                    {"parent_id": parent_id, "child_id": node["id"]},
                )
                rel_count += 1
            except Exception as exc:
                errors.append(f"CONTAINS {parent_id}->{node['id']}: {exc}")

        # Ingest explicit relationships
        for rel in relationships:
            from_id = rel.get("from_id", "")
            to_id = rel.get("to_id", "")
            rel_type = rel.get("type", "RELATED_TO")
            rel_props = rel.get("properties", {})

            set_clause = ""
            if rel_props:
                assignments = [f"r.{k} = ${k}" for k in rel_props.keys()]
                set_clause = ", " + ", ".join(assignments)

            try:
                _run_query(
                    f"""
                    MATCH (a:_Entity {{_source_id: $from_id}})
                    MATCH (b:_Entity {{_source_id: $to_id}})
                    MERGE (a)-[r:{rel_type}]->(b)
                    ON CREATE SET r.created_at = datetime()
                    SET r.updated_at = datetime(){set_clause}
                    """,
                    {"from_id": from_id, "to_id": to_id, **rel_props},
                )
                rel_count += 1
            except Exception as exc:
                errors.append(f"관계 {from_id}-[{rel_type}]->{to_id}: {exc}")

        # Embed nodes and create vector index
        embed_count = 0
        try:
            embed_count = _embed_entity_nodes()
        except Exception as embed_exc:
            errors.append(f"임베딩: {embed_exc}")

        # Register used classes in SQLite schema group
        if schema_name:
            from ..agent_session.session_store import (
                add_class_to_schema,
                get_schema_by_name,
            )
            schema = get_schema_by_name(schema_name)
            if schema:
                used_classes = {n.get("class", "") for n in nodes if n.get("class")}
                for cls_name in used_classes:
                    add_class_to_schema(schema["id"], cls_name)

        result = {
            "status": "ok",
            "nodes_created": node_count,
            "relationships_created": rel_count,
            "nodes_embedded": embed_count,
        }
        if screened and screened["rejected"]:
            result["quarantined"] = {
                "count": screened["rejected"],
                "by_reason": screened["by_reason"],
                "samples": screened["rejected_samples"],
                "note": "DLQ 로 격리됐습니다. 원인을 고친 뒤 품질 화면에서 재처리하세요.",
            }
        if errors:
            result["errors"] = errors[:20]  # limit error output
        return json.dumps(result, ensure_ascii=False, default=str)
    except Exception as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def _existing_source_ids(ids: list[str]) -> set[str]:
    """이번 묶음 밖에서 참조된 노드가 그래프에 이미 있는지."""

    rows = _run_query(
        "MATCH (n:_Entity) WHERE n._source_id IN $ids RETURN n._source_id AS id",
        {"ids": ids},
    )
    return {row["id"] for row in rows}


def _embed_entity_nodes(batch_size: int = 20) -> int:
    """Embed all _Entity nodes that don't have an embedding yet."""

    from .embedding import embed_texts, node_text_for_embedding

    # Get nodes without embeddings
    rows = _run_query("""
        MATCH (n:_Entity) WHERE n.embedding IS NULL
        RETURN elementId(n) AS eid,
               n.name AS name, n.title AS title,
               substring(toString(n.content), 0, 1500) AS content
        LIMIT 500
    """)
    if not rows:
        return 0

    # Build texts and embed in batches
    total_embedded = 0
    for i in range(0, len(rows), batch_size):
        batch = rows[i:i + batch_size]
        texts = []
        for row in batch:
            parts = []
            if row.get("name"):
                parts.append(str(row["name"]))
            if row.get("title"):
                parts.append(str(row["title"]))
            if row.get("content"):
                parts.append(str(row["content"]))
            texts.append(" ".join(parts) if parts else " ")

        vectors = embed_texts(texts)

        for row, vec in zip(batch, vectors):
            if not vec or all(v == 0.0 for v in vec[:10]):
                continue
            _run_query(
                "MATCH (n:_Entity) WHERE elementId(n) = $eid SET n.embedding = $vec",
                {"eid": row["eid"], "vec": vec},
            )
            total_embedded += 1

    # Create vector index if not exists
    if total_embedded > 0:
        try:
            _run_query(f"""
                CREATE VECTOR INDEX entity_embedding_vector IF NOT EXISTS
                FOR (n:_Entity) ON (n.embedding)
                OPTIONS {{indexConfig: {{
                    `vector.dimensions`: {len(vectors[0])},
                    `vector.similarity_function`: 'cosine'
                }}}}
            """)
        except Exception:
            pass  # index may already exist with different config

    return total_embedded


def _virtual_class_stats() -> list[dict]:
    """Summarize datasource-bound classes for graph statistics."""

    try:
        from ..agent_session.session_store import list_all_bindings, list_behaviors_for_class

        return [
            {
                "class": binding["class_name"],
                "datasource": binding["datasource"],
                "table": binding["table_name"],
                "behaviors": len(
                    list_behaviors_for_class(binding["schema_id"], binding["class_name"])
                ),
            }
            for binding in list_all_bindings()
        ]
    except Exception:  # pragma: no cover - stats must never break the caller
        return []


def graph_stats() -> str:
    """Return graph-wide statistics: node counts by class, relationship counts by type."""

    try:
        node_stats = _run_readonly_query("""
            MATCH (n:_Entity)
            WITH [l IN labels(n) WHERE l <> '_Entity'] AS entity_labels
            UNWIND entity_labels AS label
            RETURN label AS class, count(*) AS count
            ORDER BY count DESC
        """)
        rel_stats = _run_readonly_query("""
            MATCH (:_Entity)-[r]->(:_Entity)
            RETURN type(r) AS type, count(*) AS count
            ORDER BY count DESC
        """)
        total_nodes = _run_readonly_query("MATCH (n:_Entity) RETURN count(n) AS total")
        total_rels = _run_readonly_query("MATCH (:_Entity)-[r]->(:_Entity) RETURN count(r) AS total")

        return json.dumps({
            "total_nodes": total_nodes[0]["total"] if total_nodes else 0,
            "total_relationships": total_rels[0]["total"] if total_rels else 0,
            "nodes_by_class": [{"class": r["class"], "count": r["count"]} for r in node_stats],
            "relationships_by_type": [{"type": r["type"], "count": r["count"]} for r in rel_stats],
            # Virtual classes hold no Neo4j nodes by design, so they are absent
            # from every count above. Reporting them separately stops a reader
            # from concluding the class simply has no data.
            "virtual_classes": _virtual_class_stats(),
        }, ensure_ascii=False)
    except Exception as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def schema_group_create(name: str, description: str = "") -> str:
    """Create an ontology schema group in SQLite. Returns the schema metadata."""

    from ..agent_session.session_store import create_schema

    try:
        schema = create_schema(name, description)
        return json.dumps({"status": "ok", "schema": schema}, ensure_ascii=False, default=str)
    except Exception as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def schema_group_list() -> str:
    """List all ontology schema groups with their classes and entity counts from Neo4j."""

    from ..agent_session.session_store import list_schemas as _list_schemas

    try:
        sqlite_schemas = _list_schemas()
        # Enrich with Neo4j entity counts per class
        for schema in sqlite_schemas:
            total_entities = 0
            for cls in schema.get("classes", []):
                try:
                    rows = _run_readonly_query(
                        f"MATCH (n:_Entity:{cls['class_name']}) RETURN count(n) AS cnt"
                    )
                    cnt = rows[0]["cnt"] if rows else 0
                    cls["entity_count"] = cnt
                    total_entities += cnt
                except Exception:
                    cls["entity_count"] = 0
            schema["total_entity_count"] = total_entities
        return json.dumps({"schemas": sqlite_schemas}, ensure_ascii=False, default=str)
    except Exception as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def vector_search(query: str, top_k: int = 3) -> str:
    """Search entity nodes by semantic similarity using HyDE vector embeddings."""

    from .embedding import hyde_embed

    try:
        query_vec = hyde_embed(query)
        if all(v == 0.0 for v in query_vec[:10]):
            return json.dumps({"error": "임베딩 생성 실패"}, ensure_ascii=False)

        rows = _run_readonly_query(
            """
            CALL db.index.vector.queryNodes('entity_embedding_vector', $top_k, $embedding)
            YIELD node, score
            RETURN elementId(node) AS node_id,
                   [l IN labels(node) WHERE l <> '_Entity'] AS classes,
                   node.title AS title,
                   node.name AS name,
                   node.number AS number,
                   substring(toString(node.content), 0, 500) AS content_preview,
                   score
            """,
            {"top_k": top_k, "embedding": query_vec},
        )
        return _serialize_rows(rows, max_chars=2000)
    except Exception as exc:
        error_msg = str(exc)
        if "no such index" in error_msg.lower() or "index not found" in error_msg.lower():
            return json.dumps({"error": "벡터 인덱스가 아직 생성되지 않았습니다. 먼저 온톨로지를 구축하세요."}, ensure_ascii=False)
        return json.dumps({"error": error_msg}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Data source catalog tools (build mode)
#
# These let the build agent ground an ontology in real tables and real values
# instead of guessing a schema. They are read-only: nothing here writes to
# Neo4j, SQLite, or the source database.
# ---------------------------------------------------------------------------

_SAMPLE_ROW_LIMIT = 5
_SAMPLE_CELL_CHARS = 80


def _truncate_cell(value: Any) -> Any:
    """Shorten a sample value so a catalog preview stays small in agent context."""

    if isinstance(value, str) and len(value) > _SAMPLE_CELL_CHARS:
        return value[:_SAMPLE_CELL_CHARS] + "…"
    return value


def _sample_as_dicts(sample: dict) -> list[dict]:
    """Zip a `{columns, rows}` sample into row dictionaries, truncating cells."""

    columns = [str(column) for column in sample.get("columns") or []]
    rows: list[dict] = []
    for raw_row in (sample.get("rows") or [])[:_SAMPLE_ROW_LIMIT]:
        if isinstance(raw_row, dict):
            rows.append({key: _truncate_cell(value) for key, value in raw_row.items()})
        elif isinstance(raw_row, (list, tuple)):
            rows.append({
                columns[index] if index < len(columns) else f"col{index}": _truncate_cell(value)
                for index, value in enumerate(raw_row)
            })
    return rows


def datasource_list() -> str:
    """List the datasources registered in the data fabric.

    Returns JSON: {"datasources": [{name, engine, display_name, database}], "count": n}
    or {"error": ..., "degraded": true} when the catalog is unreachable.
    """

    from . import datafabric_client

    result = datafabric_client.safe_call(datafabric_client.list_datasources)
    if isinstance(result, dict):
        return json.dumps(result, ensure_ascii=False)
    return json.dumps({"datasources": result, "count": len(result)}, ensure_ascii=False)


def datasource_describe(datasource: str, schema: str = "", table: str = "") -> str:
    """Describe a datasource at one of three levels.

    - datasource only        -> its DB schemas
    - datasource + schema    -> that schema's tables
    - datasource + table     -> that table's columns plus a few real sample rows

    One tool rather than three keeps the build agent's tool list small.
    """

    from . import datafabric_client

    if not datasource:
        return json.dumps({"error": "datasource 이름이 필요합니다."}, ensure_ascii=False)

    if table:
        columns = datafabric_client.safe_call(
            datafabric_client.list_columns, datasource, table, schema
        )
        if isinstance(columns, dict):
            return json.dumps(columns, ensure_ascii=False)
        sample = datafabric_client.safe_call(
            datafabric_client.sample_rows, datasource, table, _SAMPLE_ROW_LIMIT
        )
        sample_rows = [] if isinstance(sample, dict) and sample.get("degraded") else _sample_as_dicts(sample)
        return json.dumps(
            {
                "datasource": datasource,
                "schema": schema,
                "table": table,
                "columns": columns,
                "sample_rows": sample_rows,
                "sample_row_count": len(sample_rows),
            },
            ensure_ascii=False,
            default=str,
        )

    if schema:
        tables = datafabric_client.safe_call(
            datafabric_client.list_tables, datasource, schema
        )
        if isinstance(tables, dict):
            return json.dumps(tables, ensure_ascii=False)
        return json.dumps(
            {"datasource": datasource, "schema": schema, "tables": tables, "count": len(tables)},
            ensure_ascii=False,
        )

    schemas = datafabric_client.safe_call(datafabric_client.list_source_schemas, datasource)
    if isinstance(schemas, dict):
        return json.dumps(schemas, ensure_ascii=False)
    return json.dumps(
        {"datasource": datasource, "schemas": schemas, "count": len(schemas)},
        ensure_ascii=False,
    )


def datasource_query_preview(datasource: str, sql: str, limit: int = 20) -> str:
    """Run an ad-hoc read-only SELECT against a datasource to check real values.

    Build mode only. Use this to confirm a candidate 조회조건 actually matches
    rows *before* freezing it into a binding, a behavior, or a view — one whose
    conditions return nothing is a silent failure at answer time.

    Name a `datasource` and the query runs against that source. Leave it EMPTY to
    run against MindsDB itself, which is how you test a query that spans more
    than one datasource (`ds1.schema.table` JOIN `ds2.table`) or reads an
    existing view — neither of which belongs to any single source.

    LIMIT is forced to at most 50; the caller cannot widen it.
    """

    from . import datasource_exec

    try:
        datasource_exec._precheck_sql(sql)
    except datasource_exec.SqlBindError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)

    capped = min(max(int(limit or 20), 1), 50)
    statement = sql.rstrip().rstrip(";")
    if not re.search(r"\bLIMIT\b", statement, re.IGNORECASE):
        statement = f"{statement} LIMIT {capped}"

    result = datasource_exec.run_direct_sql(statement, datasource)
    if result.get("status") != "ok":
        return json.dumps(
            {"error": result.get("error", "실행에 실패했습니다."), "sql": statement},
            ensure_ascii=False,
        )
    rows = result["rows"][:capped]
    return json.dumps(
        {
            "columns": result["columns"],
            "rows": rows,
            "row_count": result["row_count"],
            "elapsed_ms": result["elapsed_ms"],
            "sql": statement,
        },
        ensure_ascii=False,
        default=str,
    )


# ---------------------------------------------------------------------------
# Class <-> datasource binding
#
# A bound class is `virtual`: its rows stay in the source system and are
# fetched at query time. Nothing here writes an instance to Neo4j.
# ---------------------------------------------------------------------------

_SQL_TYPE_TO_PROP_TYPE = (
    (("bool",), "boolean"),
    (("int", "serial"), "integer"),
    (("numeric", "decimal", "float", "double", "real", "money"), "float"),
    (("timestamp", "datetime", "date", "time"), "date"),
)


def _sql_type_to_prop_type(sql_type: str) -> str:
    """Map a source column type onto the ontology property types the UI knows.

    The frontend only offers string|integer|float|boolean|date|list, so an
    unmapped source type degrades to `string` rather than producing a property
    the schema editor cannot render.
    """

    text = (sql_type or "").strip().lower()
    for needles, prop_type in _SQL_TYPE_TO_PROP_TYPE:
        if any(needle in text for needle in needles):
            return prop_type
    return "string"


def _resolve_binding_schema(class_name: str, schema_name: str):
    """Resolve (schema_id, error_payload) for a binding operation."""

    from ..agent_session.session_store import (
        find_binding_for_class,
        find_schemas_for_class,
        get_schema_by_name,
    )

    if schema_name:
        schema = get_schema_by_name(schema_name)
        if not schema:
            return None, {"warning": f"스키마 '{schema_name}'을(를) 찾을 수 없습니다."}
        return schema["id"], None

    existing = find_binding_for_class(class_name)
    if existing:
        return existing["schema_id"], None
    groups = find_schemas_for_class(class_name)
    if not groups:
        return None, {
            "error": f"클래스 '{class_name}'을(를) 어떤 스키마에서도 찾을 수 없습니다. "
                     f"schema_name을 지정하세요."
        }
    return groups[0]["id"], None


def _properties_from_column_map(column_map: list[dict], columns_by_name: dict) -> list[dict]:
    """Derive ontology properties from the column mapping.

    Virtual classes still need real properties so the schema panel and the
    graph view stay meaningful; they are just derived rather than authored.
    """

    properties = []
    for mapping in column_map:
        column = str(mapping.get("column") or "")
        prop_name = str(mapping.get("property") or column)
        declared = str(mapping.get("type") or "")
        source_type = declared or str((columns_by_name.get(column) or {}).get("type") or "")
        properties.append({
            "name": prop_name,
            "type": declared if declared in {
                "string", "integer", "float", "boolean", "date", "list",
            } else _sql_type_to_prop_type(source_type),
            "description": str(mapping.get("description") or ""),
            "source_column": column,
            "virtual": True,
            **({"pii": True} if mapping.get("pii") else {}),
        })
    return properties


def class_bind_datasource(
    class_name: str,
    datasource: str,
    table: str,
    schema_name: str = "",
    source_schema: str = "",
    column_map: str = "[]",
    key_columns: str = "[]",
    base_conditions: str = "[]",
    label_property: str = "",
    extra_tables: str = "[]",
    default_limit: int = 100,
    notes: str = "",
) -> str:
    """Bind an ontology class to a table in the data fabric.

    The class becomes `virtual`: no instances are ingested into Neo4j, and it
    obtains its data through behaviors at query time instead.

    `column_map` is a JSON array of {property, column, type?, description?, pii?}.
    It doubles as the column allowlist — anything not mapped cannot be reached
    through `entity_fetch`. Mark sensitive columns with `"pii": true` to keep
    them out of results entirely.

    `base_conditions` is a JSON array of {column, op, value, value_type?} applied
    to every behavior via the {{__base_filter__}} marker.
    """

    from ..agent_session.session_store import (
        add_class_to_schema,
        get_schema,
        upsert_class_binding,
    )
    from . import datafabric_client

    try:
        if not class_name or not datasource or not table:
            return json.dumps(
                {"error": "class_name, datasource, table는 모두 필요합니다."}, ensure_ascii=False
            )

        mapping = json.loads(column_map) if column_map else []
        keys = json.loads(key_columns) if key_columns else []
        conditions = json.loads(base_conditions) if base_conditions else []
        joins = json.loads(extra_tables) if extra_tables else []

        schema_id, error = _resolve_binding_schema(class_name, schema_name)
        if error:
            return json.dumps(error, ensure_ascii=False)

        # Verify against the real catalog when we can reach it. A catalog
        # outage must not block binding — it just downgrades confidence.
        catalog_verified = False
        columns_by_name: dict[str, dict] = {}
        try:
            columns = datafabric_client.list_columns(datasource, table, source_schema)
            columns_by_name = {column["name"]: column for column in columns}
            catalog_verified = bool(columns_by_name)
        except datafabric_client.CatalogUnavailable:
            catalog_verified = False

        if catalog_verified:
            unknown = sorted(
                {
                    str(item.get("column") or "")
                    for item in mapping
                    if str(item.get("column") or "") not in columns_by_name
                }
            )
            if unknown:
                return json.dumps(
                    {
                        "error": f"테이블 '{table}'에 없는 컬럼을 매핑했습니다.",
                        "unknown_columns": unknown,
                        "available_columns": sorted(columns_by_name),
                    },
                    ensure_ascii=False,
                )

        upsert_class_binding(
            schema_id,
            class_name,
            datasource=datasource,
            table_name=table,
            source_schema=source_schema,
            extra_tables=joins,
            key_columns=keys,
            column_map=mapping,
            base_conditions=conditions,
            label_property=label_property,
            default_limit=default_limit,
            notes=notes,
        )

        # Keep the class's declared properties in step with the mapping so the
        # schema panel and graph keep showing something meaningful.
        properties = _properties_from_column_map(mapping, columns_by_name)
        if properties:
            schema = get_schema(schema_id) or {}
            description = next(
                (
                    cls.get("description", "")
                    for cls in schema.get("classes", [])
                    if cls["class_name"] == class_name
                ),
                "",
            )
            add_class_to_schema(
                schema_id, class_name, description,
                json.dumps(properties, ensure_ascii=False),
            )

        return json.dumps(
            {
                "status": "ok",
                "class": class_name,
                "binding_kind": "virtual",
                "bound": {
                    "datasource": datasource,
                    "source_schema": source_schema,
                    "table": table,
                },
                "properties_synced": len(properties),
                "catalog_verified": catalog_verified,
                "note": "가상 클래스입니다. 인스턴스를 Neo4j에 적재하지 마세요. "
                        "behavior_create로 조회 행위를 정의하세요.",
            },
            ensure_ascii=False,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def class_unbind_datasource(class_name: str, schema_name: str = "") -> str:
    """Remove a class's datasource binding and every behavior it carried."""

    from ..agent_session.session_store import delete_class_binding

    try:
        schema_id, error = _resolve_binding_schema(class_name, schema_name)
        if error:
            return json.dumps(error, ensure_ascii=False)
        delete_class_binding(schema_id, class_name)
        return json.dumps(
            {"status": "ok", "class": class_name, "binding_kind": "materialized"},
            ensure_ascii=False,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def class_binding_get(class_name: str) -> str:
    """Return a class's full binding, including each behavior's SQL template.

    Build mode only — this is the one surface that exposes SQL, so the answer
    agent and MCP clients never see it.
    """

    from ..agent_session.session_store import find_binding_for_class, list_behaviors_for_class

    try:
        binding = find_binding_for_class(class_name)
        if not binding:
            return json.dumps(
                {
                    "class": class_name,
                    "binding_kind": "materialized",
                    "note": f"클래스 '{class_name}'에 데이터소스 바인딩이 없습니다.",
                },
                ensure_ascii=False,
            )
        behaviors = list_behaviors_for_class(binding["schema_id"], class_name)
        return json.dumps(
            {
                "class": class_name,
                "binding_kind": "virtual",
                "binding": {
                    key: value
                    for key, value in binding.items()
                    if key not in {"schema_id", "created_at", "updated_at"}
                },
                "behaviors": [
                    {
                        "name": behavior["behavior_name"],
                        "description": behavior["description"],
                        "parameters": behavior["parameters"],
                        "sql_template": behavior["sql_template"],
                        "output_columns": behavior["output_columns"],
                        "result_kind": behavior["result_kind"],
                        "max_rows": behavior["max_rows"],
                        "golden_question": behavior["golden_question"],
                        "verified_at": behavior["verified_at"],
                        "verify_row_count": behavior["verify_row_count"],
                    }
                    for behavior in behaviors
                ],
            },
            ensure_ascii=False,
            default=str,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Behaviors — how a virtual class fetches its own data
#
# A behavior is a named, parameterized query owned by a class. At build time it
# is authored against a golden question and smoke-run against real data; at
# query time it expands into SQL. This is what "the entity has a behavior
# rather than stored property values" means concretely.
# ---------------------------------------------------------------------------

_BEHAVIOR_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,63}$")


def _binding_or_error(class_name: str, schema_name: str = ""):
    """Return (binding, error_payload). A behavior needs a bound class."""

    from ..agent_session.session_store import find_binding_for_class, get_class_binding

    if schema_name:
        schema_id, error = _resolve_binding_schema(class_name, schema_name)
        if error:
            return None, error
        binding = get_class_binding(schema_id, class_name)
    else:
        binding = find_binding_for_class(class_name)
    if not binding:
        return None, {
            "error": f"클래스 '{class_name}'에 데이터소스 바인딩이 없습니다. "
                     f"먼저 class_bind_datasource를 호출하세요."
        }
    return binding, None


def behavior_create(
    class_name: str,
    behavior_name: str,
    description: str = "",
    sql_template: str = "",
    parameters: str = "[]",
    output_columns: str = "[]",
    result_kind: str = "rows",
    max_rows: int = 200,
    golden_question: str = "",
    schema_name: str = "",
) -> str:
    """Define a named, parameterized query a virtual class can perform on itself.

    Author one behavior per golden question the class must answer.

    Template rules:
      - Use {{param}} placeholders; every one must be declared in `parameters`.
      - Do NOT write LIMIT — the row cap is applied by the system.
      - If the binding has base conditions, the WHERE clause MUST contain the
        literal marker {{__base_filter__}}.
      - Only the bound table and its declared extra_tables may be referenced.

    `parameters` is a JSON array of
    {name, type, required?, default?, description?, enum?, max_length?}.
    Types: integer, float, boolean, date, datetime, enum, identifier, string,
    escaped_string, string_list, integer_list. Prefer `enum` for categorical
    values and `integer`/`date` over `string` wherever possible — those are
    validated by construction.

    The behavior is smoke-run with each parameter's default before being saved;
    a template that fails is reported and NOT persisted.
    """

    from ..agent_session.session_store import mark_behavior_verified, upsert_class_behavior
    from . import datasource_exec

    try:
        if not _BEHAVIOR_NAME_PATTERN.match(behavior_name or ""):
            return json.dumps(
                {
                    "error": "behavior 이름은 소문자로 시작하고 소문자/숫자/밑줄만 사용해 "
                             "3~64자여야 합니다.",
                    "behavior_name": behavior_name,
                },
                ensure_ascii=False,
            )

        binding, error = _binding_or_error(class_name, schema_name)
        if error:
            return json.dumps(error, ensure_ascii=False)

        params = json.loads(parameters) if parameters else []
        outputs = json.loads(output_columns) if output_columns else []

        try:
            datasource_exec.validate_sql_template(sql_template, params, binding)
        except datasource_exec.SqlBindError as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

        # Smoke test: bind with defaults and actually run it, capped at one row.
        # A behavior that cannot execute is worse than no behavior — it fails at
        # answer time, where there is no one to fix it.
        smoke_status = "skipped"
        sample_columns: list = []
        missing_defaults = [
            spec.get("name")
            for spec in params
            if spec.get("required", True) and spec.get("default") is None
        ]
        if not missing_defaults:
            try:
                smoke_sql = datasource_exec.bind_sql_template(
                    sql_template, params, {}, binding, limit=1, max_rows=1
                )
            except datasource_exec.SqlBindError as exc:
                return json.dumps({"error": str(exc)}, ensure_ascii=False)
            outcome = datasource_exec.run_direct_sql(smoke_sql, binding["datasource"])
            if outcome.get("status") != "ok":
                return json.dumps(
                    {
                        "error": "SQL 검증 실패",
                        "detail": outcome.get("error", ""),
                        "sql": smoke_sql,
                    },
                    ensure_ascii=False,
                )
            smoke_status = "passed"
            sample_columns = outcome.get("columns", [])

        upsert_class_behavior(
            binding["schema_id"], class_name, behavior_name,
            sql_template=sql_template,
            description=description,
            parameters=params,
            output_columns=outputs,
            result_kind=result_kind or "rows",
            max_rows=max_rows,
            golden_question=golden_question,
        )
        if smoke_status == "passed":
            mark_behavior_verified(binding["schema_id"], class_name, behavior_name, 0)

        return json.dumps(
            {
                "status": "ok",
                "behavior": {
                    "class": class_name,
                    "name": behavior_name,
                    "description": description,
                    "parameters": params,
                    "output_columns": outputs,
                    "result_kind": result_kind or "rows",
                    "golden_question": golden_question,
                },
                "smoke_test": smoke_status,
                "sample_columns": sample_columns,
            },
            ensure_ascii=False,
            default=str,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def behavior_delete(class_name: str, behavior_name: str, schema_name: str = "") -> str:
    """Delete one behavior from a virtual class."""

    from ..agent_session.session_store import delete_behavior

    try:
        binding, error = _binding_or_error(class_name, schema_name)
        if error:
            return json.dumps(error, ensure_ascii=False)
        delete_behavior(binding["schema_id"], class_name, behavior_name)
        return json.dumps(
            {"status": "ok", "deleted": f"{class_name}.{behavior_name}"}, ensure_ascii=False
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def behavior_list(class_name: str = "") -> str:
    """List the virtual classes and the behaviors each one offers.

    With no argument this is the capability catalog: virtual classes have no
    Neo4j nodes and therefore cannot be reached by vector search, so this is
    the only way to discover that a question can be answered from live data.

    Each property reports the physical `column` behind it. Ontology properties
    here are routinely Korean while the columns are not, and an agent writing
    its own SQL has to use the column — guessing from the property name produces
    `Illegal character` and costs a retry. Naming both removes the guess.

    SQL templates are not included.
    """

    from ..agent_session.session_store import list_all_bindings, list_behaviors_for_class

    try:
        bindings = list_all_bindings()
        if class_name:
            bindings = [b for b in bindings if b["class_name"] == class_name]

        entries = []
        for binding in bindings:
            behaviors = list_behaviors_for_class(binding["schema_id"], binding["class_name"])
            entries.append({
                "class": binding["class_name"],
                "datasource": binding["datasource"],
                "schema": binding["source_schema"],
                "table": binding["table_name"],
                "properties": [
                    {
                        "property": m.get("property"),
                        "column": m.get("column"),
                        "type": m.get("type"),
                    }
                    for m in binding.get("column_map") or []
                    if not m.get("pii")
                ],
                "behaviors": [_public_behavior(behavior) for behavior in behaviors],
            })
        return json.dumps(
            {"virtual_classes": entries, "count": len(entries)},
            ensure_ascii=False,
            default=str,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 키네틱 액션 (spec 014) — 정의만 한다. 실행은 kinetic-action, 승인은 사람이 화면에서.
# ---------------------------------------------------------------------------

def _resolve_class_schema(class_name: str, schema_name: str = ""):
    """(schema_id, error_payload). 액션은 바인딩이 없는 클래스에도 붙는다."""

    from ..agent_session.session_store import find_schemas_for_class, get_schema_by_name

    if schema_name:
        schema = get_schema_by_name(schema_name)
        if not schema:
            return None, {"error": f"스키마 '{schema_name}'을(를) 찾을 수 없습니다."}
        if not any(c.get("class_name") == class_name for c in schema.get("classes", [])):
            return None, {
                "error": f"스키마 '{schema['name']}' 에 클래스 '{class_name}' 이(가) 없습니다."
            }
        return schema["id"], None
    groups = find_schemas_for_class(class_name)
    if not groups:
        return None, {
            "error": f"클래스 '{class_name}'을(를) 어떤 스키마에서도 찾을 수 없습니다. "
                     f"먼저 클래스를 만들거나 schema_name을 지정하세요."
        }
    return groups[0]["id"], None


def _public_action(action: dict) -> dict:
    """에이전트·화면에 보이는 형태. 저장소 내부 필드(schema_id·시각)는 뺀다."""

    return {
        "class": action.get("class_name"),
        "name": action.get("action_name"),
        "description": action.get("description") or "",
        "parameters": action.get("parameters") or {},
        "key_property": action.get("key_property") or "",
        "system": action.get("system") or "",
        "operation_id": action.get("operation_id") or "",
        "arg_mapping": action.get("arg_mapping") or {},
        "effect": action.get("effect") or "write",
        "confirm_threshold": action.get("confirm_threshold"),
        "max_targets": action.get("max_targets"),
        "policy": action.get("policy") or [],
        "compensate": action.get("compensate") or "",
        "writeback_property": action.get("writeback_property") or "",
        "steps": action.get("steps") or [],
        "golden_command": action.get("golden_command") or "",
        "verified_at": action.get("verified_at"),
        "verify_summary": action.get("verify_summary") or {},
        "version": action.get("version"),
    }


def _check_operation(system: str, operation_id: str) -> str:
    """서비스 레지스트리에 그 operation 이 있는지 **가능하면** 확인한다.

    kinetic-action 이 내려가 있어도 정의는 저장한다 — 정의는 스튜디오의 것이고 실행기의
    가용성에 묶이지 않는다. 대신 경고를 돌려줘서 에이전트가 사용자에게 전할 수 있게 한다.
    닿았는데 operation 이 없으면 빈 문자열이 아니라 `"missing"` 을 돌려준다.
    """

    from ..kinetic import client as kinetic_client

    try:
        operations = kinetic_client.list_operations(system)
    except kinetic_client.KineticError as exc:
        if exc.status == 404:
            return "missing_system"
        return f"unverified: {exc.message}"
    ids = {str(op.get("operation_id")) for op in operations or [] if isinstance(op, dict)}
    return "" if operation_id in ids else "missing"


def action_create(
    class_name: str,
    action_name: str,
    system: str = "",
    operation_id: str = "",
    description: str = "",
    parameters: str = "{}",
    arg_mapping: str = "{}",
    effect: str = "write",
    key_property: str = "",
    confirm_threshold: int = 0,
    max_targets: int = 50,
    policy: str = "[]",
    compensate: str = "",
    writeback_property: str = "",
    schema_name: str = "",
    steps: str = "",
    golden_command: str = "",
) -> str:
    """클래스 인스턴스에 대해 외부 시스템 operation 을 부르는 **키네틱 액션**을 정의한다.

    정의만 한다 — 실행하지 않는다. 그래프에 발행(publish)해야 kinetic-action 이 쓴다.
    같은 이름으로 다시 부르면 고치고 version 이 오른다.

    - `system` / `operation_id`: 서비스 레지스트리의 시스템 이름과 그 OpenAPI operationId.
    - `parameters`: 호출 파라미터의 JSON Schema 객체.
      예: {"type":"object","properties":{"reason":{"type":"string"}},"required":["reason"]}
    - `arg_mapping`: operation 인자 ← 값 표현식. 키는 path.<이름> · query.<이름> ·
      header.<이름> · body.<점 경로>. 값은 $this.<속성> · $this.$key · $params.<이름> ·
      $actor.<클레임> · $run.id · $plan.id · 리터럴 문자열 · {"$literal": <JSON 값>}.
      예: {"path.code": "$this.code", "body.status": "MAINTENANCE", "body.reason": "$params.reason"}
    - `effect`: read | write.
    - `key_property`: 대상 인스턴스를 식별하는 속성. 비우면 클래스 키를 쓴다.
    - `confirm_threshold`: 허용 대상 수가 이 값을 **넘으면** 사람 승인 필요. 0 = 항상 승인.
    - `max_targets`: 대상 상한. 넘으면 plan 이 거부된다.
    - `policy`: 규칙 JSON 배열 [{"roles":[...], "when":"<CEL>", "description":"..."}].
      규칙은 OR 이고, **규칙이 없으면 아무도 실행할 수 없다**(기본 거부).
      when 의 변수: actor · target · params · now. 예: "target.plant == actor.plant"
    - `compensate`: 되돌리는 액션 이름(메타데이터). `writeback_property`: 성공 시 대상에
      기록할 속성(빈 값이면 기록 안 함).
    - `steps`: **다단계(사가) 정의** JSON 배열. 주면 system·operation_id·arg_mapping 대신
      이것이 원천이다(첫 단계 값이 하위 호환용으로 채워진다). 단계:
      {"name":"mes","title":"…","system":"mock-mes","operation_id":"setEquipmentStatus",
       "arg_mapping":{…},"compensation":{"system":"mock-mes","operation_id":"…","arg_mapping":{…}}}
      name 은 영문 소문자 slug, 액션 안에서 유일. compensation 은 선택(없으면 되돌리지 않음).
      단계 i 가 실패하면 앞 단계들의 보상이 역순으로 자동 호출된다. 보상 매핑 값에는
      $before.<속성>(실행 직전 값 — 상태 복원), $steps.<단계>.response.<경로>(앞 단계가 만든
      리소스 id), $cancel.reason(취소 사유)을 쓸 수 있다. 전진 매핑의 $steps 는 앞 단계만.
    - `golden_command`: 이 액션이 실현하는 골든 커맨드 원문(있으면). 검증은 action_dry_run.
    """

    from ..agent_session.session_store import upsert_class_action
    from ..kinetic.definition import ActionDefinitionError

    try:
        schema_id, error = _resolve_class_schema(class_name, schema_name)
        if error:
            return json.dumps(error, ensure_ascii=False)
        try:
            saved = upsert_class_action(
                schema_id,
                class_name,
                action_name,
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
                steps=steps or None,
                golden_command=golden_command or None,
            )
        except ActionDefinitionError as exc:
            return json.dumps({"error": str(exc), "action_name": action_name}, ensure_ascii=False)

        warnings = []
        calls = [(saved["system"], saved["operation_id"], "")]
        if saved.get("steps"):
            calls = []
            for step in saved["steps"]:
                calls.append((step["system"], step["operation_id"], f"단계 {step['name']}: "))
                comp = step.get("compensation")
                if comp:
                    calls.append(
                        (comp["system"], comp["operation_id"], f"단계 {step['name']} 보상: ")
                    )
        checked: dict[tuple[str, str], str] = {}
        for system_name, op_id, label in calls:
            key = (system_name, op_id)
            if key not in checked:
                checked[key] = _check_operation(system_name, op_id)
            check = checked[key]
            if check == "missing_system":
                warnings.append(f"{label}서비스 레지스트리에 시스템 '{system_name}' 이(가) 없습니다.")
            elif check == "missing":
                warnings.append(
                    f"{label}시스템 '{system_name}' 에 operation '{op_id}' 이(가) 없습니다."
                )
            elif check:
                warnings.append(
                    f"{label}operation 을 확인하지 못했습니다 ({check[len('unverified: '):]})."
                )
        missing_comp = [s["name"] for s in saved.get("steps") or [] if not s.get("compensation")]
        if len(saved.get("steps") or []) > 1 and missing_comp:
            warnings.append(
                "보상이 없는 단계가 있습니다 — 뒤 단계가 실패하거나 취소해도 되돌리지 않습니다: "
                + ", ".join(missing_comp)
            )
        if not saved.get("policy"):
            warnings.append("policy 규칙이 없어 아무도 이 액션을 실행할 수 없습니다(기본 거부).")

        return json.dumps(
            {
                "status": "ok",
                "action": _public_action(saved),
                "warnings": warnings,
                "next": "그래프에 발행해야 kinetic-action 이 이 정의를 씁니다.",
            },
            ensure_ascii=False,
            default=str,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def action_list(class_name: str = "") -> str:
    """정의된 키네틱 액션 목록. `class_name` 을 주면 그 클래스만.

    스튜디오 저장소의 **정의**다 — 호출자가 실제로 쓸 수 있는지(정책)는 kinetic-action 이
    판정한다. 발행 전 정의도 여기 보인다.
    """

    from ..agent_session.session_store import list_all_actions

    try:
        actions = list_all_actions()
        if class_name:
            actions = [a for a in actions if a["class_name"] == class_name]
        return json.dumps(
            {"actions": [_public_action(a) for a in actions], "count": len(actions)},
            ensure_ascii=False,
            default=str,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def action_delete(class_name: str, action_name: str, schema_name: str = "") -> str:
    """키네틱 액션 정의 하나를 지운다. 다음 발행에서 그래프에서도 사라진다."""

    from ..agent_session.session_store import delete_class_action

    try:
        schema_id, error = _resolve_class_schema(class_name, schema_name)
        if error:
            return json.dumps(error, ensure_ascii=False)
        if not delete_class_action(schema_id, class_name, action_name):
            return json.dumps(
                {"error": f"액션 '{class_name}.{action_name}' 이(가) 없습니다."}, ensure_ascii=False
            )
        return json.dumps(
            {"status": "ok", "deleted": f"{class_name}.{action_name}"}, ensure_ascii=False
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 서비스 레지스트리 탐색 · 골든 커맨드 검증 (spec 014) — 빌드 모드
#
# 레지스트리는 kinetic-action 의 것이다. 여기서는 **읽기만** 한다 (등록·수정은 사람이
# 「시스템 등록」 화면에서, kinetic_admin 역할로). dry-run 은 plan 을 만들 뿐 실행하지 않는다 —
# 빌드 모드에는 실행 도구가 없다.
# ---------------------------------------------------------------------------

def schema_publish(schema_name: str) -> str:
    """스키마 그룹을 그래프에 **발행**한다 — 스튜디오 「발행」 버튼과 같은 일.

    발행해야 질의 MCP·kinetic-action 이 그 정의(클래스·behavior·액션)를 쓴다. 다시 발행하면
    그래프의 레지스트리를 현재 정의로 덮어쓴다(멱등). 골든 커맨드 dry-run 전에 부른다.
    인스턴스 데이터는 건드리지 않는다.
    """

    from ..agent_session.session_store import list_schemas
    from . import publish as _publish

    try:
        match = next((s for s in list_schemas() if s["name"] == schema_name), None)
        if not match:
            return json.dumps({"error": f"스키마 그룹 '{schema_name}' 이(가) 없습니다."}, ensure_ascii=False)
        result = _publish.publish(match["id"])
        return json.dumps({"status": "ok", "schema": schema_name, "result": result},
                          ensure_ascii=False, default=str)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"error": f"발행 실패: {exc}"}, ensure_ascii=False)


def system_list() -> str:
    """서비스 레지스트리에 등록된 시스템(마이크로서비스) 목록 — 읽기 전용.

    각 항목: name · description · base_url · operations_count · route. 골든 커맨드를 액션으로
    옮길 때 어느 시스템이 무엇을 하는지 여기서 시작한다. 다음은 system_operations(name).
    """

    from ..kinetic import client as kinetic_client

    try:
        systems = kinetic_client.list_systems()
    except kinetic_client.KineticError as exc:
        return json.dumps(
            {"error": exc.message, "code": exc.code,
             "hint": "kinetic-action 이 떠 있는지, 시스템이 「시스템 등록」에서 등록됐는지 확인하세요."},
            ensure_ascii=False,
        )
    keep = ("name", "description", "base_url", "operations_count", "route", "health_path")
    rows = [
        {k: s.get(k) for k in keep if k in s} for s in systems or [] if isinstance(s, dict)
    ]
    return json.dumps({"systems": rows, "count": len(rows)}, ensure_ascii=False, default=str)


def system_operations(system: str) -> str:
    """한 시스템의 API(operation) 목록 — 읽기 전용.

    각 항목: operation_id · method · path · summary · parameters([{name, in, required, schema}])
    · request_body_schema · source. 액션 단계의 arg_mapping 키는 여기서 나온다
    (path.<이름> · query.<이름> · header.<이름> · body.<속성>). 보상 단계는 **같은 시스템의**
    취소·되돌리기·복원 operation(cancel*/revert*/restore*, 또는 상태를 다시 쓰는 같은 operation)
    에서 고른다.
    """

    from ..kinetic import client as kinetic_client

    try:
        operations = kinetic_client.list_operations(system)
    except kinetic_client.KineticError as exc:
        return json.dumps({"error": exc.message, "code": exc.code, "system": system}, ensure_ascii=False)
    return json.dumps(
        {"system": system, "operations": operations or [], "count": len(operations or [])},
        ensure_ascii=False,
        default=str,
    )


#: system_query 가 LLM 에게 보여 주는 행 수·글자 수 상한. 전체는 save_path 파일로.
SYSTEM_QUERY_MAX_ROWS = 200
SYSTEM_QUERY_MAX_CHARS = 60000
_SYSTEM_QUERY_SAVE_PREFIX = "/workspace/output/"


def _json_object_arg(value: Any, what: str) -> dict:
    if value in (None, ""):
        return {}
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError as exc:
            raise ValueError(f"{what} 가 올바른 JSON 이 아닙니다: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{what} 는 JSON 객체여야 합니다.")
    return value


def _rows_of(data: Any) -> tuple[list | None, str]:
    """응답에서 행 배열을 찾는다 — 배열 자체, 또는 페이지 봉투(`content`·`items`·`data` 등) 안의 배열."""

    if isinstance(data, list):
        return data, ""
    if isinstance(data, dict):
        for key in ("content", "items", "data", "rows", "records", "results", "list"):
            if isinstance(data.get(key), list):
                return data[key], key
        lists = [k for k, v in data.items() if isinstance(v, list)]
        if len(lists) == 1:
            return data[lists[0]], lists[0]
    return None, ""


def _shrink_rows(rows: list) -> tuple[list, int]:
    """앞에서부터 SYSTEM_QUERY_MAX_ROWS 행, 그래도 길면 글자 상한에 맞을 때까지 줄인다."""

    shown = rows[:SYSTEM_QUERY_MAX_ROWS]
    while len(shown) > 1 and len(json.dumps(shown, ensure_ascii=False, default=str)) > SYSTEM_QUERY_MAX_CHARS:
        shown = shown[: max(1, len(shown) // 2)]
    return shown, len(shown)


def system_query(
    system: str,
    operation_id: str,
    path_params: str = "",
    query: str = "",
    save_path: str = "",
) -> str:
    """등록된 시스템의 **조회(GET) API** 를 바로 불러 현재 데이터를 읽는다 — 읽기 전용.

    용도: 등록 시스템(예: PriMES 기준정보 고객·품목·BOM, 설비, 금형 조회)에서 **온톨로지
    인스턴스를 직접 적재**한다. 순서: system_operations 로 GET 목록 operation 을 고른다 →
    이 도구로 읽는다 → 필드를 클래스 속성에 매핑해 batch_ingest(그래프 실체화)한다.
    숫자는 숫자 타입 그대로 두고, 시스템 레코드의 `id` 는 속성(예 `id`)으로 남긴다 — 액션이
    path 인자에 `$this.id` 를 쓴다.

    - `operation_id`: 그 시스템의 GET operation (GET 이 아니면 not_readonly 로 거절된다 —
      쓰기는 오직 액션).
    - `path_params` · `query`: JSON 객체 문자열. 예 `{"id": 3}` · `{"page": 0, "size": 500}`.
    - 결과: `{ok, http_status, total_rows, shown_rows, rows | data, truncated, ...}`. 행이 많으면
      앞 200행(글자 상한 안)만 보여 준다. `save_path`(/workspace/output/…json)를 주면 **전체
      응답**을 그 파일로 저장한다 — 큰 목록은 저장 → execute 의 파이썬으로 변환 → batch_ingest
      (파일 경로)로 적재한다. 시스템에 실행기가 상한(500)을 두므로 `truncated` 가 참이면 페이지를 나눈다.
    """

    from ..kinetic import client as kinetic_client

    try:
        path_value = _json_object_arg(path_params, "path_params")
        query_value = _json_object_arg(query, "query")
    except ValueError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)
    save_path = (save_path or "").strip()
    if save_path and (
        not save_path.startswith(_SYSTEM_QUERY_SAVE_PREFIX) or ".." in save_path
    ):
        return json.dumps(
            {"error": f"save_path 는 {_SYSTEM_QUERY_SAVE_PREFIX} 아래 경로여야 합니다."},
            ensure_ascii=False,
        )
    try:
        result = kinetic_client.query_system(system, operation_id, path_value, query_value)
    except kinetic_client.KineticError as exc:
        hint = ""
        if exc.code == "not_readonly":
            hint = "GET operation 만 조회할 수 있습니다 — system_operations 에서 method 가 GET 인 것을 고르세요."
        elif exc.code == "not_found":
            hint = "시스템·operation 이름을 system_list · system_operations 로 확인하세요."
        return json.dumps(
            {"error": exc.message, "code": exc.code, "system": system,
             "operation_id": operation_id, "hint": hint},
            ensure_ascii=False,
        )
    result = result if isinstance(result, dict) else {"data": result}
    data = result.get("data")
    out: dict[str, Any] = {
        "system": system,
        "operation_id": operation_id,
        "ok": result.get("ok", True),
        "http_status": result.get("http_status"),
        "latency_ms": result.get("latency_ms"),
        # 실행기 쪽 상한(KINETIC_QUERY_MAX_ITEMS)에 걸려 잘렸는지 — 참이면 페이지를 나눠 다시 부른다.
        "truncated_by_system": bool(result.get("truncated")),
    }
    if save_path:
        try:
            from ...shared.sandbox import get_sandbox_backend

            get_sandbox_backend().write(
                save_path, json.dumps(data, ensure_ascii=False, default=str)
            )
            out["saved_to"] = save_path
        except Exception as exc:  # noqa: BLE001 - 저장 실패해도 조회 결과는 돌려준다
            out["save_error"] = str(exc)
    rows, envelope = _rows_of(data)
    if rows is not None:
        shown, count = _shrink_rows(rows)
        out["total_rows"] = len(rows)
        out["shown_rows"] = count
        out["truncated"] = count < len(rows)
        if envelope:
            out["envelope_key"] = envelope
            out["envelope"] = {
                k: v for k, v in data.items() if k != envelope and not isinstance(v, (list, dict))
            }
        if rows and isinstance(rows[0], dict):
            out["fields"] = sorted({k for r in shown if isinstance(r, dict) for k in r})
        out["rows"] = shown
        if out["truncated"]:
            out["note"] = (
                f"{len(rows)}행 중 앞 {count}행만 보여 줍니다. 전체 적재는 save_path 로 저장한 뒤 "
                "파이썬으로 변환해 batch_ingest(파일 경로)하세요."
            )
    else:
        text = json.dumps(data, ensure_ascii=False, default=str)
        if len(text) > SYSTEM_QUERY_MAX_CHARS:
            out["data_text"] = text[:SYSTEM_QUERY_MAX_CHARS]
            out["truncated"] = True
        else:
            out["data"] = data
            out["truncated"] = False
    return json.dumps(out, ensure_ascii=False, default=str)


def _plan_summary(plan: dict) -> dict:
    allowed = plan.get("allowed") or []
    denied = plan.get("denied") or []
    return {
        "plan_id": plan.get("id"),
        "status": plan.get("status"),
        "requires_approval": bool(plan.get("requires_approval")),
        "allowed": len(allowed),
        "denied": len(denied),
        "allowed_keys": [str(t.get("key")) for t in allowed[:10] if isinstance(t, dict)],
        "denied_reasons": sorted(
            {str(t.get("reason")) for t in denied if isinstance(t, dict) and t.get("reason")}
        )[:5],
        "preview_calls": len(plan.get("preview") or []),
    }


def action_dry_run(
    class_name: str,
    action_name: str,
    where: str = "[]",
    params: str = "{}",
    schema_name: str = "",
) -> str:
    """골든 커맨드를 **dry-run plan** 으로 검증한다. 아무것도 실행하지 않는다.

    액션이 **발행된 뒤**에만 된다 — kinetic-action 은 그래프의 발행물을 읽는다(먼저
    schema_publish). 판정 주체는 채팅 에이전트의 신원(KINETIC_AGENT_TOKEN)이다 — 그 액션을
    실제로 부를 주체의 정책으로 봐야 검증이 의미가 있다. `where` 는
    구조화 필터 JSON 배열([{"prop":"temp","op":">","value":80}]), `params` 는 파라미터 JSON
    객체. plan 이 만들어지면(허용 대상이 0건이어도 오류가 아니면) 정의에 검증 기록
    (verified_at · plan 요약)을 남긴다 — 빌드 보고서의 골든 커맨드 검증 근거다.
    허용 0건이면 조건·정책·인스턴스를 다시 보라는 뜻이다.
    """

    from ..agent_session.session_store import get_class_action, mark_action_verified
    from ..kinetic import client as kinetic_client

    try:
        schema_id, error = _resolve_class_schema(class_name, schema_name)
        if error:
            return json.dumps(error, ensure_ascii=False)
        if not get_class_action(schema_id, class_name, action_name):
            return json.dumps(
                {"error": f"액션 '{class_name}.{action_name}' 이(가) 정의돼 있지 않습니다."},
                ensure_ascii=False,
            )
        try:
            where_value = json.loads(where) if isinstance(where, str) and where.strip() else (where or [])
            params_value = json.loads(params) if isinstance(params, str) and params.strip() else (params or {})
        except ValueError as exc:
            return json.dumps({"error": f"where/params 가 올바른 JSON 이 아닙니다: {exc}"}, ensure_ascii=False)
        try:
            plan = kinetic_client.create_plan(
                class_name, action_name, where_value, params_value,
                token=kinetic_client.agent_token(),
            )
        except kinetic_client.KineticError as exc:
            hint = ""
            if exc.code == "not_found":
                hint = "실행기가 이 액션을 모릅니다 — 스키마를 발행(publish)했는지 확인하세요."
            return json.dumps(
                {"error": exc.message, "code": exc.code, "hint": hint, "verified": False},
                ensure_ascii=False,
            )
        summary = _plan_summary(plan if isinstance(plan, dict) else {})
        summary["where"] = where_value
        summary["params"] = params_value
        verified = summary["allowed"] > 0
        if verified:
            mark_action_verified(schema_id, class_name, action_name, summary)
        return json.dumps(
            {
                "status": "ok",
                "verified": verified,
                "summary": summary,
                "note": (
                    "dry-run 만 했습니다 — 실행·승인은 하지 않습니다."
                    if verified
                    else "허용 대상이 0건입니다 — 조건(where)·정책·인스턴스를 확인하세요. 검증 기록을 남기지 않았습니다."
                ),
            },
            ensure_ascii=False,
            default=str,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def _agent_row_preview(rows: list[dict]) -> tuple[list[dict], bool]:
    """Cap rows BEFORE serialization.

    `_serialize_rows` truncates the encoded string mid-structure, producing
    invalid JSON. Data source results must never take that path.
    """

    cap = get_settings().datasource_agent_row_preview
    if len(rows) <= cap:
        return rows, False
    return rows[:cap], True


def behavior_invoke(
    class_name: str,
    behavior_name: str,
    arguments: str = "{}",
    limit: int = 0,
) -> str:
    """Run one of a virtual class's behaviors — the query-time expansion.

    The behavior's SQL template is bound with `arguments` (a JSON object keyed
    by parameter name) and executed against the source system. Nothing is
    written to Neo4j.

    `row_count` is the true count; `rows` may be a capped preview, in which case
    `truncated_for_agent` is true.
    """

    from ..agent_session.session_store import find_behavior_for_class, mark_behavior_verified
    from . import datasource_exec

    try:
        binding, error = _binding_or_error(class_name)
        if error:
            return json.dumps(error, ensure_ascii=False)
        behavior = find_behavior_for_class(class_name, behavior_name)
        if not behavior:
            return json.dumps(
                {
                    "error": f"'{class_name}' 클래스에 '{behavior_name}' behavior가 없습니다.",
                    "hint": "behavior_list로 사용 가능한 behavior를 확인하세요.",
                },
                ensure_ascii=False,
            )

        args = json.loads(arguments) if arguments else {}
        try:
            sql = datasource_exec.bind_sql_template(
                behavior["sql_template"],
                behavior["parameters"],
                args,
                binding,
                limit=limit or binding.get("default_limit") or 0,
                max_rows=behavior.get("max_rows") or 0,
            )
        except datasource_exec.SqlBindError as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

        outcome = datasource_exec.run_direct_sql(sql, binding["datasource"])
        if outcome.get("status") != "ok":
            # Surface the raw error: schema drift must read as a failure, not
            # as "there is no data".
            return json.dumps(
                {
                    "error": outcome.get("error", "실행에 실패했습니다."),
                    "class": class_name,
                    "behavior": behavior_name,
                    "sql": sql,
                    "hint": "데이터소스 스키마가 변경되었을 수 있습니다. "
                            "바인딩 검증(binding/validate)을 확인하세요.",
                },
                ensure_ascii=False,
            )

        mark_behavior_verified(
            binding["schema_id"], class_name, behavior_name, outcome["row_count"]
        )
        rows, truncated_for_agent = _agent_row_preview(outcome["rows"])
        return json.dumps(
            {
                "status": "ok",
                "class": class_name,
                "behavior": behavior_name,
                "arguments": args,
                "sql": sql,
                "columns": outcome["columns"],
                "rows": rows,
                "row_count": outcome["row_count"],
                "truncated": outcome["truncated"],
                "truncated_for_agent": truncated_for_agent,
                "elapsed_ms": outcome["elapsed_ms"],
                "source": {
                    "datasource": binding["datasource"],
                    "schema": binding["source_schema"],
                    "table": binding["table_name"],
                },
            },
            ensure_ascii=False,
            default=str,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def entity_fetch(class_name: str, filters: str = "{}", limit: int = 50) -> str:
    """Fetch instances of a class — one verb for both kinds of class.

    For a materialized class this searches Neo4j. For a virtual class it builds
    a scoped SELECT against the bound table and executes it, returning rows
    re-keyed to ontology property names plus a synthetic `_virtual_id` built
    from the key columns (usable for citation and for joining to graph results).

    `filters` is a JSON object keyed by ONTOLOGY PROPERTY NAME. The column map
    is the allowlist: an unmapped property is rejected, and columns marked
    `pii` are never returned.
    """

    from ..agent_session.session_store import find_binding_for_class
    from . import datasource_exec

    try:
        binding = find_binding_for_class(class_name)
        if not binding:
            # Materialized class — delegate so the caller need not branch.
            raw = entity_search(class_name=class_name, criteria=filters or "{}", limit=limit)
            try:
                entities = json.loads(raw)
            except (TypeError, ValueError):
                entities = []
            return json.dumps(
                {
                    "status": "ok",
                    "class": class_name,
                    "binding_kind": "materialized",
                    "entities": entities if isinstance(entities, list) else [],
                    "count": len(entities) if isinstance(entities, list) else 0,
                },
                ensure_ascii=False,
                default=str,
            )

        column_map = binding.get("column_map") or []
        by_property = {str(m.get("property") or m.get("column")): m for m in column_map}
        visible = [m for m in column_map if not m.get("pii")]
        if not visible:
            return json.dumps(
                {"error": f"클래스 '{class_name}'에 조회 가능한 컬럼 매핑이 없습니다."},
                ensure_ascii=False,
            )

        parsed_filters = json.loads(filters) if filters else {}
        unknown = [key for key in parsed_filters if key not in by_property]
        if unknown:
            return json.dumps(
                {
                    "error": f"매핑되지 않은 속성으로는 조회할 수 없습니다: {', '.join(unknown)}",
                    "available_properties": sorted(by_property),
                },
                ensure_ascii=False,
            )

        key_columns = [str(c) for c in binding.get("key_columns") or []]
        select_columns = sorted(
            {str(m.get("column")) for m in visible} | set(key_columns)
        )
        table = binding["table_name"]
        qualified = (
            f"{binding['source_schema']}.{table}" if binding.get("source_schema") else table
        )

        # Placeholder names are positional, NOT derived from the property name.
        # Ontology properties are routinely Korean here, and the SQL identifier
        # rule (`^[A-Za-z_]\w*$`) rejects those — deriving the name would fail
        # every filtered fetch on a Korean-named property. The name is internal
        # to the template binding, so position carries it just as well.
        params: list[dict] = []
        conditions: list[str] = []
        arguments: dict[str, Any] = {}
        for index, (key, value) in enumerate(parsed_filters.items()):
            mapping = by_property[key]
            placeholder = f"f_{index}"
            params.append({
                "name": placeholder,
                "type": mapping.get("type") or "string",
                "required": True,
            })
            conditions.append(f"{mapping['column']} = {{{{{placeholder}}}}}")
            arguments[placeholder] = value
        if binding.get("base_conditions"):
            conditions.append("{{__base_filter__}}")

        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        template = f"SELECT {', '.join(select_columns)} FROM {qualified}{where}"

        try:
            sql = datasource_exec.bind_sql_template(
                template,
                params,
                arguments,
                binding,
                limit=limit or binding.get("default_limit") or 0,
                max_rows=0,
            )
        except datasource_exec.SqlBindError as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

        outcome = datasource_exec.run_direct_sql(sql, binding["datasource"])
        if outcome.get("status") != "ok":
            return json.dumps(
                {"error": outcome.get("error", "조회에 실패했습니다."), "sql": sql},
                ensure_ascii=False,
            )

        property_by_column = {str(m["column"]): str(m.get("property") or m["column"]) for m in visible}
        entities = []
        for row in outcome["rows"]:
            entity = {
                property_by_column[column]: value
                for column, value in row.items()
                if column in property_by_column
            }
            if key_columns:
                identity = "|".join(str(row.get(column, "")) for column in key_columns)
                entity["_virtual_id"] = f"{class_name}:{identity}"
            entities.append(entity)

        preview, truncated_for_agent = _agent_row_preview(entities)
        return json.dumps(
            {
                "status": "ok",
                "class": class_name,
                "binding_kind": "virtual",
                "entities": preview,
                "count": len(preview),
                "row_count": outcome["row_count"],
                "truncated_for_agent": truncated_for_agent,
                "sql": sql,
                "source": {
                    "datasource": binding["datasource"],
                    "schema": binding["source_schema"],
                    "table": table,
                },
            },
            ensure_ascii=False,
            default=str,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def datasource_sql_query(sql: str, datasource: str = "", limit: int = 0) -> str:
    """Run a read-only SELECT you wrote yourself against a datasource or view.

    Use this for aggregation, ranking, and grouping — the questions
    `entity_fetch` cannot express because it only builds a flat scoped SELECT.

    Write the SQL against what `schema_get` already told you: a virtual class
    reports the `datasource`, `schema`, and `table` it is bound to. That is
    meant to be enough. If a class is bound to a MindsDB view, the join was
    settled at build time and a plain SELECT over the view is the whole query —
    do not go looking for the underlying physical tables.

    `datasource` names a registered datasource and makes the query run against
    that source. Leave it EMPTY for a MindsDB view (`mindsdb.<view>`), which is
    already resolved and needs no source routing.

    Read-only is enforced: SELECT or WITH, a single statement, no comments. Do
    not write LIMIT — pass `limit` and the row cap is applied for you.
    """

    from . import datasource_exec

    try:
        prepared = datasource_exec.prepare_adhoc_sql(sql, limit)
    except datasource_exec.SqlBindError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)

    try:
        outcome = datasource_exec.run_direct_sql(prepared, datasource)
        if outcome.get("status") != "ok":
            return json.dumps(
                {
                    "error": outcome.get("error", "조회에 실패했습니다."),
                    "sql": prepared,
                    **({"disabled": True} if outcome.get("disabled") else {}),
                },
                ensure_ascii=False,
            )

        rows, truncated_for_agent = _agent_row_preview(outcome["rows"])
        return json.dumps(
            {
                "status": "ok",
                "columns": outcome["columns"],
                "rows": rows,
                "row_count": outcome["row_count"],
                "truncated_for_agent": truncated_for_agent,
                "sql": prepared,
                "source": {"datasource": datasource or "mindsdb"},
            },
            ensure_ascii=False,
            default=str,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def datasource_view_create(
    view_name: str,
    select_sql: str,
    datasource: str = "",
    replace: bool = False,
) -> str:
    """Freeze a physical join into a MindsDB view, so queries need only the ontology.

    This is where the mapping work belongs. A class whose concept spans several
    physical tables should not push that join onto every question asked later:
    resolve it once here, bind the class to the resulting view, and the answer
    side can then serve the class with a plain SELECT over one name.

    There are two modes, and which one applies is decided by how many
    datasources the concept spans:

    - ONE datasource: pass `datasource`. The SQL is written in that source's own
      dialect and wrapped in MindsDB passthrough form, so the source executes the
      join natively and its SQL features and identifier casing survive.
    - MORE THAN ONE datasource: leave `datasource` EMPTY and address each table
      fully (`ds1.schema.table` JOIN `ds2.table`). MindsDB federates the join
      itself. Passthrough cannot be used here — it targets a single external
      database, so naming one source would put the other's tables out of reach.

    Leave `datasource` empty as well when the SQL reads existing MindsDB objects,
    such as a view built over other views.

    Test `select_sql` with `datasource_query_preview` before calling this. A view
    is a stored definition; a wrong one keeps answering wrongly.

    `replace=True` drops an existing view of the same name first — the rebuild
    path. Views are created in the `mindsdb` project, so the bound class refers
    to datasource `mindsdb`, schema `mindsdb`, table `<view_name>`.
    """

    from . import datasource_exec

    try:
        name = (view_name or "").strip()
        if not datasource_exec._IDENTIFIER_PATTERN.match(name):
            return json.dumps(
                {"error": f"뷰 이름 형식이 올바르지 않습니다: {name!r}"}, ensure_ascii=False
            )

        inner = (select_sql or "").strip().rstrip(";").strip()
        try:
            datasource_exec._precheck_sql(inner)
        except datasource_exec.SqlBindError as exc:
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

        source = (datasource or "").strip()
        body = f"SELECT * FROM `{source}` (\n{inner}\n)" if source else inner

        if replace:
            # Best effort: a missing view is the normal case on first build.
            datasource_exec.run_mindsdb_statement(f"DROP VIEW mindsdb.{name}")

        outcome = datasource_exec.run_mindsdb_statement(
            f"CREATE VIEW mindsdb.{name} AS (\n{body}\n)"
        )
        if outcome.get("status") != "ok":
            return json.dumps(
                {
                    "error": outcome.get("error", "뷰 생성에 실패했습니다."),
                    **({"disabled": True} if outcome.get("disabled") else {}),
                },
                ensure_ascii=False,
            )

        # Prove the view resolves before reporting success — a view over a bad
        # join is accepted at CREATE time and only fails when first read.
        probe = datasource_exec.run_direct_sql(f"SELECT * FROM mindsdb.{name} LIMIT 1", "")
        if probe.get("status") != "ok":
            return json.dumps(
                {
                    "status": "created_but_unreadable",
                    "view": name,
                    "error": f"뷰는 만들어졌지만 조회에 실패했습니다: {probe.get('error')}",
                    "hint": "select_sql 을 고쳐 replace=true 로 다시 만드세요.",
                },
                ensure_ascii=False,
            )

        return json.dumps(
            {
                "status": "ok",
                "view": name,
                "columns": probe.get("columns", []),
                "bind_as": {
                    "datasource": "mindsdb",
                    "schema": "mindsdb",
                    "table": name,
                },
                "note": "class_bind_datasource 로 클래스를 이 뷰에 바인딩하세요.",
            },
            ensure_ascii=False,
            default=str,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def datasource_view_drop(view_name: str) -> str:
    """Drop a MindsDB view created by `datasource_view_create`."""

    from . import datasource_exec

    try:
        name = (view_name or "").strip()
        if not datasource_exec._IDENTIFIER_PATTERN.match(name):
            return json.dumps(
                {"error": f"뷰 이름 형식이 올바르지 않습니다: {name!r}"}, ensure_ascii=False
            )
        outcome = datasource_exec.run_mindsdb_statement(f"DROP VIEW mindsdb.{name}")
        if outcome.get("status") != "ok":
            return json.dumps(
                {"error": outcome.get("error", "뷰 삭제에 실패했습니다.")}, ensure_ascii=False
            )
        return json.dumps({"status": "ok", "view": name}, ensure_ascii=False)
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def schema_ontology_generate(
    datasource: str,
    schema: str,
    schema_name: str = "",
    tables: str = "[]",
    bind: bool = True,
    include_relationships: bool = True,
    dry_run: bool = False,
) -> str:
    """Build an ontology straight from the catalog's table structure. No LLM.

    Use this when the registered tables already ARE the model — every table
    becomes a class, every column a property, every foreign key a relationship
    type — and the generated classes are bound as virtual, so the result is
    queryable immediately without any ingestion.

    Prefer this over designing a schema yourself when the golden questions can
    be answered by the tables as they stand. Design a schema when the questions
    need concepts the tables do not carry, or when documents are the source.

    Set dry_run=true first to see what would be created; nothing is written and
    the response lists the classes, properties, and relationships.

    `tables` is a JSON array to restrict the scope; empty means every table in
    the schema. `bind=false` creates the classes without datasource bindings.
    """

    from . import schema_ontology

    try:
        if not datasource or not schema:
            return json.dumps(
                {"error": "datasource 와 schema 는 모두 필요합니다."}, ensure_ascii=False
            )
        selected = json.loads(tables) if tables else []
        result = schema_ontology.generate(
            datasource,
            schema,
            schema_group=schema_name,
            tables=selected,
            bind=bool(bind),
            include_relationships=bool(include_relationships),
            dry_run=bool(dry_run),
        )
        if result.get("dry_run"):
            # Keep the preview compact: the agent needs the shape, not every column.
            return json.dumps(
                {
                    "status": "ok",
                    "dry_run": True,
                    "counts": result["counts"],
                    "classes": [
                        {
                            "class_name": entry["class_name"],
                            "table": entry["table"],
                            "properties": entry["column_count"],
                            "key_columns": entry["key_columns"],
                        }
                        for entry in result["classes"]
                    ],
                    "relationships": [
                        {"name": r["name"], "from_class": r["from_class"], "to_class": r["to_class"]}
                        for r in result["relationships"]
                    ],
                },
                ensure_ascii=False,
            )
        return json.dumps(result, ensure_ascii=False, default=str)
    except schema_ontology.CatalogEmpty as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Build strategy selection and the two non-catalog strategies
#
# `causal_apply` is deliberately NOT exposed as an agent tool. Promoting a
# statistical hypothesis to a relationship is a human judgement (statistics
# cannot separate reverse causation from causation), and withholding the tool
# enforces that structurally rather than by prompt instruction — the same reason
# `datasource_sql_query` is absent from the build tool list: build mode settles
# the physical mapping and verifies it, and ad-hoc SQL would let it skip that.
# ---------------------------------------------------------------------------

def build_strategy_recommend(
    has_documents: bool = False,
    datasource: str = "",
    schema: str = "",
    intent: str = "",
    max_lag: int = 2,
) -> str:
    """Recommend which ontology build strategy fits the available inputs.

    Three strategies exist and they need different things:

      doc_reverse_bind   documents + datasource — extract entities from the
                         documents, then search the catalog backwards for the
                         table holding their values
      causal_discovery   intent + datasource with a time axis — derive what
                         influences what from the data
      catalog_schema     datasource alone — map the table structure straight
                         across, no LLM

    Call this before choosing an approach. The result names a recommendation and,
    for each strategy you cannot use, why. A recommendation is not a gate:
    anything in `available` is a valid choice.
    """

    from . import build_strategy, causal_client, schema_ontology

    try:
        timeseries_ready = False
        timeseries_reason = ""
        if datasource and schema:
            stats = causal_client.health()
            if not stats.get("available"):
                timeseries_reason = "통계 서비스에 연결할 수 없습니다"
            else:
                try:
                    catalog = schema_ontology.read_catalog(datasource, schema)
                except schema_ontology.CatalogEmpty as exc:
                    timeseries_reason = str(exc)
                else:
                    check = build_strategy.check_timeseries_ready(
                        catalog, max_lag=int(max_lag),
                    )
                    timeseries_ready = check["ready"]
                    timeseries_reason = check["detail"]

        return json.dumps(
            build_strategy.recommend(
                has_documents=bool(has_documents),
                has_datasource=bool(datasource),
                has_intent=bool((intent or "").strip()),
                timeseries_ready=timeseries_ready,
                timeseries_reason=timeseries_reason,
            ),
            ensure_ascii=False,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def reverse_bind_preview(
    schema_name: str, datasource: str, schema: str, limit: int = 3,
) -> str:
    """Score this schema's classes against catalog tables. Writes nothing.

    Use after building classes from documents, when a datasource is also
    available: it finds which table holds each entity's rows, ranked with the
    evidence behind each candidate (which columns matched, which did not).

    A `needs_review` or `conflict` verdict means the match is ambiguous — report
    it to the user rather than picking one. Only `auto` verdicts are safe to
    apply without confirmation.
    """

    from ..agent_session.session_store import get_schema_by_name
    from . import doc_ontology

    try:
        group = get_schema_by_name(schema_name)
        if not group:
            return json.dumps(
                {"error": f"스키마 '{schema_name}' 를 찾을 수 없습니다."},
                ensure_ascii=False,
            )
        report = doc_ontology.preview(
            group["id"], datasource, schema, limit=int(limit),
        )
        if report.get("status") != "ok":
            return json.dumps(report, ensure_ascii=False)
        # Keep the payload compact: the agent needs verdicts and the top
        # candidate's evidence, not every scored table.
        return json.dumps(
            {
                "status": "ok",
                "counts": report["counts"],
                "matches": [
                    {
                        "entity": m["entity"],
                        "verdict": m["verdict"],
                        "top": (
                            {
                                "table": m["candidates"][0]["table"],
                                "score": m["candidates"][0]["score"],
                                "matched_columns": [
                                    c["column"] for c in
                                    m["candidates"][0]["evidence"]["matched_columns"]
                                ],
                                "unmatched_properties":
                                    m["candidates"][0]["evidence"]["unmatched_properties"],
                            }
                            if m["candidates"] else None
                        ),
                    }
                    for m in report["matches"]
                ],
                "unbound_entities": report["unbound_entities"],
                "uncovered_tables": [t["table"] for t in report["uncovered_tables"]],
                "conflicts": report["conflicts"],
            },
            ensure_ascii=False,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def reverse_bind_apply(
    schema_name: str,
    datasource: str,
    schema: str,
    bindings: str = "[]",
    include_auto: bool = True,
) -> str:
    """Bind entities to their tables after previewing.

    `bindings` is a JSON array of `{"entity": ..., "table": ...}` and is the only
    way an ambiguous match gets bound — pass it only for choices the user
    confirmed. `include_auto=true` applies the unambiguous matches.

    Entities with no matching table are left unbound rather than deleted: the
    document defined them, and data availability does not get to prune the domain.
    """

    from ..agent_session.session_store import get_schema_by_name
    from . import doc_ontology

    try:
        group = get_schema_by_name(schema_name)
        if not group:
            return json.dumps(
                {"error": f"스키마 '{schema_name}' 를 찾을 수 없습니다."},
                ensure_ascii=False,
            )
        confirmed = json.loads(bindings) if bindings else []
        result = doc_ontology.apply(
            group["id"], datasource, schema,
            bindings=confirmed, include_auto=bool(include_auto),
        )
        return json.dumps(result, ensure_ascii=False, default=str)
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)


def causal_discover(
    schema_name: str,
    datasource: str,
    schema: str,
    intent: str = "",
    max_lag: int = 2,
    dry_run: bool = True,
) -> str:
    """Discover candidate causal edges from the data and store them as hypotheses.

    Use when no document defines the model and the question is what influences
    what. Requires a time axis, at least two numeric variables, and enough rows
    (max_lag * 2 + 10); short of any of those it returns zero edges and says
    which precondition failed — that is a verdict, not an error.

    Every edge is a HYPOTHESIS with a method, lag, strength and FDR-adjusted
    p-value. Statistics cannot rule out reverse causation or a common cause, so
    report the edges to the user for approval; they do not become relationships
    until a person decides. You cannot promote them yourself.
    """

    from ..agent_session.session_store import get_schema_by_name
    from . import causal_ontology

    try:
        group = get_schema_by_name(schema_name)
        if not group:
            return json.dumps(
                {"error": f"스키마 '{schema_name}' 를 찾을 수 없습니다."},
                ensure_ascii=False,
            )
        result = causal_ontology.discover(
            group["id"], datasource, schema,
            intent=intent, max_lag=int(max_lag), dry_run=bool(dry_run),
        )
        if not result.get("ok"):
            return json.dumps(result, ensure_ascii=False, default=str)
        return json.dumps(
            {
                "ok": True,
                "target": result.get("target", ""),
                "target_source": result.get("target_source", ""),
                "table": result.get("table", ""),
                "rows_analyzed": result.get("rows_analyzed", 0),
                "tests_performed": result.get("tests_performed", 0),
                "correction": result.get("correction", ""),
                "truncated": result.get("truncated", False),
                "dry_run": result.get("dry_run", True),
                "preserved_decisions": result.get("preserved_decisions", 0),
                "hypotheses": [
                    {
                        "source": f"{e['source_class']}.{e['source_field']}",
                        "target": f"{e['target_class']}.{e['target_field']}",
                        "method": e["method"], "lag": e["lag"],
                        "strength": e["strength"],
                        "p_value_adjusted": e.get("p_value_adjusted"),
                        "significant": e.get("significant"),
                        "direction": e["direction"],
                    }
                    for e in (result.get("edges") or [])[:20]
                ],
            },
            ensure_ascii=False, default=str,
        )
    except Exception as exc:  # pragma: no cover - passthrough error handling
        return json.dumps({"error": str(exc)}, ensure_ascii=False)
