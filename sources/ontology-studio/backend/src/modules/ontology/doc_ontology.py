"""Strategy 1: bind the entities a document defined to the tables holding their rows.

The document path and the datasource path both already existed, but nothing
joined them: uploading a specification *and* a datasource produced two unrelated
piles of classes. This is the missing step.

Deliberately not a new document parser. The existing indexing pipeline extracts
entities, and when no datasource is selected it never touches the catalog -- so
extraction is already blind to the data, which is what keeps the two kinds of
evidence separable afterwards. What this adds is the reverse search: given an
entity, which table holds its values.

Ambiguity is handed back rather than resolved. An entity whose best candidate is
weak, or tied, or contested by another entity, is reported for review; binding it
on a guess would silently make a class mean the wrong population.
"""

from __future__ import annotations

import logging

from ..agent_session import session_store
from . import entity_matcher, provenance, schema_ontology

logger = logging.getLogger(__name__)

STRATEGY = "doc_reverse_bind"


def _entities(schema_id: str) -> list[dict]:
    """Classes in this schema, in the shape the matcher scores."""

    schema = session_store.get_schema(schema_id)
    if not schema:
        return []
    return [
        {
            "class_name": entry["class_name"],
            "description": entry.get("description", ""),
            "properties": entry.get("properties") or [],
            "binding_kind": entry.get("binding_kind", "materialized"),
        }
        for entry in schema.get("classes") or []
    ]


def preview(schema_id: str, datasource: str, schema: str, limit: int = 5) -> dict:
    """Score every entity against the catalog. Writes nothing."""

    entities = _entities(schema_id)
    if not entities:
        return {
            "status": "error",
            "error": (
                "이 스키마에 클래스가 없습니다. 문서 기반 구축을 먼저 실행하세요."
            ),
            "matches": [], "unbound_entities": [], "uncovered_tables": [],
            "conflicts": [],
        }

    try:
        # Reuse the strategy-3 reader rather than writing new Cypher: it already
        # filters by datasource and coalesces both property spellings, and those
        # rules should live in exactly one place.
        catalog = schema_ontology.read_catalog(datasource, schema)
    except schema_ontology.CatalogEmpty as exc:
        return {
            "status": "error", "error": str(exc),
            "matches": [], "unbound_entities": [e["class_name"] for e in entities],
            "uncovered_tables": [], "conflicts": [],
        }

    report = entity_matcher.match_all(entities, catalog, limit=limit)
    return {"status": "ok", "dry_run": True, "datasource": datasource,
            "schema": schema, **report}


def _column_map(entity: dict, candidate: dict, catalog_table: dict) -> list[dict]:
    """Column map for the binding, keeping both names.

    The document term is what a user types in a question; the column name is
    where the query has to land. Dropping either breaks one of the two.
    """

    types = {
        str(column.get("name")): str(column.get("type") or "string")
        for column in catalog_table.get("columns") or []
    }
    return [
        {
            "property": matched["property"],
            "column": matched["column"],
            "type": types.get(matched["column"], "string"),
        }
        for matched in candidate["evidence"]["matched_columns"]
    ]


def _find_table(catalog: dict, table_name: str) -> dict | None:
    for table in catalog.get("tables") or []:
        if str(table.get("name")) == table_name:
            return table
    return None


def apply(
    schema_id: str,
    datasource: str,
    schema: str,
    bindings: list[dict] | None = None,
    include_auto: bool = True,
    document_refs: dict | None = None,
) -> dict:
    """Bind confirmed entities to their tables.

    `bindings` is the only way a `needs_review` or `conflict` entity gets bound:
    a person naming it explicitly. `include_auto` covers the unambiguous ones.
    """

    entities = _entities(schema_id)
    if not entities:
        return {"status": "error", "error": "이 스키마에 클래스가 없습니다.",
                "bound": [], "skipped": [], "unbound_entities": []}

    try:
        catalog = schema_ontology.read_catalog(datasource, schema)
    except schema_ontology.CatalogEmpty as exc:
        return {"status": "error", "error": str(exc),
                "bound": [], "skipped": [], "unbound_entities": []}

    report = entity_matcher.match_all(entities, catalog)
    confirmed = {
        str(item.get("entity")): str(item.get("table"))
        for item in bindings or []
        if item.get("entity") and item.get("table")
    }
    entity_by_name = {e["class_name"]: e for e in entities}

    bound: list[dict] = []
    skipped: list[dict] = []

    for match in report["matches"]:
        name = match["entity"]
        verdict = match["verdict"]
        candidates = match["candidates"]

        if name in confirmed:
            table_name = confirmed[name]
            candidate = next(
                (c for c in candidates if c["table"] == table_name), None,
            )
            if candidate is None:
                # Confirmed against a table that is not a candidate at all --
                # scored so evidence still travels with the binding.
                catalog_table = _find_table(catalog, table_name)
                if catalog_table is None:
                    skipped.append({
                        "entity": name, "reason": "table_not_in_catalog",
                        "table": table_name,
                    })
                    continue
                candidate = entity_matcher.score_table(
                    entity_by_name[name], catalog_table, datasource, schema,
                )
        elif verdict == entity_matcher.AUTO and include_auto:
            candidate = candidates[0]
        else:
            # needs_review / conflict / no_match without explicit confirmation.
            skipped.append({"entity": name, "reason": verdict})
            continue

        catalog_table = _find_table(catalog, candidate["table"])
        if catalog_table is None:
            skipped.append({"entity": name, "reason": "table_not_in_catalog",
                            "table": candidate["table"]})
            continue

        column_map = _column_map(entity_by_name[name], candidate, catalog_table)
        if not column_map:
            # Binding with no mapped columns would be unreachable at query time.
            skipped.append({"entity": name, "reason": "no_mapped_columns"})
            continue

        session_store.upsert_class_binding(
            schema_id,
            name,
            datasource=datasource,
            table_name=candidate["table"],
            source_schema=schema,
            column_map=column_map,
            key_columns=list(catalog_table.get("primary_key") or []),
            label_property=column_map[0]["property"],
            notes="문서 엔티티 역바인딩",
        )
        ref = (document_refs or {}).get(name, "")
        provenance.record_class(
            schema_id, name, STRATEGY, "document", ref,
        )
        for item in column_map:
            provenance.record(
                schema_id, "property",
                provenance.property_key(name, item["property"]),
                STRATEGY, "document", ref,
            )
        bound.append({
            "entity": name, "table": candidate["table"],
            "score": candidate["score"], "columns": len(column_map),
        })

    return {
        "status": "ok",
        "dry_run": False,
        "datasource": datasource,
        "schema": schema,
        "bound": bound,
        "skipped": skipped,
        # Entities with no table stay in the ontology. If data availability
        # pruned the domain, the ontology would describe the database rather
        # than the domain.
        "unbound_entities": report["unbound_entities"],
        "uncovered_tables": report["uncovered_tables"],
        "conflicts": report["conflicts"],
        "counts": {
            "bound": len(bound),
            "skipped": len(skipped),
            "unbound": len(report["unbound_entities"]),
            "uncovered_tables": len(report["uncovered_tables"]),
        },
    }
