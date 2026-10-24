"""Where each ontology element came from.

Three strategies can author the same ontology, and one of them (causal
discovery) produces relationships that are statistical guesses rather than
facts. Without a record of origin there is no way to tell those apart after the
fact, and no way to answer "why is this relationship here" a week later.

Storage is the studio's own SQLite, not the shared Neo4j graph: the ontology
state already lives there, and writing new properties into the shared graph
would add a second writer and a new property-name divergence -- the exact
failure the platform constitution warns about (principle III).
"""

from __future__ import annotations

from typing import Any

from ..agent_session import session_store

# An element is one of these three things. `property` and `relationship` keys
# are composite so they stay unique within a schema.
ELEMENT_KINDS = frozenset({"class", "property", "relationship"})

# Which build strategy authored the element.
STRATEGIES = frozenset({
    "doc_reverse_bind",   # documents extracted, then bound back to a table
    "causal_discovery",   # statistics over the data
    "catalog_schema",     # foreign keys, straight mapping
    "manual",             # a person
})

# What the claim rests on. This is the field that separates an asserted
# relationship from a hypothesised one.
EVIDENCE_KINDS = frozenset({"document", "foreign_key", "statistical", "human"})


class ProvenanceError(ValueError):
    """An element was recorded with a strategy or evidence kind we do not know."""


def property_key(class_name: str, property_name: str) -> str:
    return f"{class_name}.{property_name}"


def relationship_key(name: str, from_class: str, to_class: str) -> str:
    return f"{name}:{from_class}:{to_class}"


def document_ref(document_id: str, chunk_ref: str = "", page: Any = "") -> str:
    """Point back into the source document.

    `chunk_ref` and `page` come straight from the document indexing service's
    search hits, so no new locator format is invented here.
    """

    ref = str(document_id or "")
    if chunk_ref:
        ref += f"#{chunk_ref}"
    if page not in ("", None):
        ref += f"@{page}"
    return ref


def foreign_key_ref(
    from_table: str, from_column: str, to_table: str, to_column: str,
) -> str:
    return f"{from_table}.{from_column}->{to_table}.{to_column}"


def statistical_ref(method: str, lag: Any, p_value_adjusted: Any) -> str:
    """Carry the numbers that decide whether the claim survives scrutiny."""

    return f"{method}/lag={lag}/p_adj={p_value_adjusted}"


def record(
    schema_id: str,
    element_kind: str,
    element_key: str,
    strategy: str,
    evidence_kind: str,
    evidence_ref: str = "",
) -> None:
    """Record one element's origin. First writer wins.

    Raises rather than silently storing an unknown value: a typo in `strategy`
    would otherwise create a category nobody queries for, and the element would
    look unattributed.
    """

    if element_kind not in ELEMENT_KINDS:
        raise ProvenanceError(
            f"알 수 없는 element_kind: {element_kind!r} "
            f"(허용: {sorted(ELEMENT_KINDS)})"
        )
    if strategy not in STRATEGIES:
        raise ProvenanceError(
            f"알 수 없는 strategy: {strategy!r} (허용: {sorted(STRATEGIES)})"
        )
    if evidence_kind not in EVIDENCE_KINDS:
        raise ProvenanceError(
            f"알 수 없는 evidence_kind: {evidence_kind!r} "
            f"(허용: {sorted(EVIDENCE_KINDS)})"
        )
    if not element_key:
        raise ProvenanceError("element_key 가 비어 있습니다")

    session_store.upsert_provenance(
        schema_id=schema_id,
        element_kind=element_kind,
        element_key=element_key,
        strategy=strategy,
        evidence_kind=evidence_kind,
        evidence_ref=evidence_ref,
    )


def record_class(
    schema_id: str, class_name: str, strategy: str, evidence_kind: str,
    evidence_ref: str = "",
) -> None:
    record(schema_id, "class", class_name, strategy, evidence_kind, evidence_ref)


def record_relationship(
    schema_id: str, name: str, from_class: str, to_class: str,
    strategy: str, evidence_kind: str, evidence_ref: str = "",
) -> None:
    record(
        schema_id, "relationship", relationship_key(name, from_class, to_class),
        strategy, evidence_kind, evidence_ref,
    )


def listing(schema_id: str, element_kind: str = "") -> list[dict]:
    """Return provenance rows for a schema."""

    return session_store.list_provenance(schema_id, element_kind)


def coverage(schema_id: str) -> dict:
    """How much of the ontology has a recorded origin, grouped by strategy.

    Used by the sequential-application check: every element should be
    attributable to exactly one strategy (spec SC-011).
    """

    rows = listing(schema_id)
    by_strategy: dict[str, int] = {}
    by_evidence: dict[str, int] = {}
    for row in rows:
        by_strategy[row["strategy"]] = by_strategy.get(row["strategy"], 0) + 1
        by_evidence[row["evidence_kind"]] = by_evidence.get(row["evidence_kind"], 0) + 1
    return {
        "total": len(rows),
        "by_strategy": by_strategy,
        "by_evidence_kind": by_evidence,
    }
