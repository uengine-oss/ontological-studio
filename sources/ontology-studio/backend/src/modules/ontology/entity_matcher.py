"""Find, for an entity a document defined, the catalog table that holds its rows.

This is the reverse of strategy 3. There, the table is the starting point and the
class is derived from it. Here a document already named the entity and listed its
attributes, and the question is which table -- if any -- carries those values.

Scoring uses three signals, weighted:

    column 0.6   entity properties that appear as table columns
    type   0.2   of those, how many agree on type
    name   0.2   token overlap between entity name and table name

Name similarity is the *weakest* signal on purpose. The motivating case is an
entity called "설비일일점검" and a table called `mfg_daily_equipment`: Korean
domain term, English column names, name overlap exactly zero. Only the column
names connect them. Weighting the name heavily would drop the normal case.

Nothing here calls an LLM, so the same inputs always produce the same ranking,
and ambiguous cases are handed to a person rather than guessed at.

Augmented metadata (spec 008)
-----------------------------
Identifiers do not always carry meaning. A legacy schema names its tables `TB01`
and its columns `C001`, and then every signal above reads zero -- not merely low.
Measured on the bundled legacy example: all 13 target concepts scored exactly
0.000, because `type_score` is a ratio *of matched columns* and dies with them.

What survives in such a schema is what augmentation recovers from procedure code
and data samples: a `description` on the table and on each column. So the signals
here read descriptions as well as names.

The weights and thresholds are deliberately unchanged. A new weighted term would
shift every existing score and force the whole scale to be retuned; letting the
existing signals see one more field does not. A property matching a column by its
description means the same thing as matching by name -- the evidence records
which, so a reviewer can tell them apart.
"""

from __future__ import annotations

import re
from typing import Any

WEIGHT_COLUMN = 0.6
WEIGHT_TYPE = 0.2
WEIGHT_NAME = 0.2

# A single candidate is only bound without review when it both clears the bar
# and is clearly ahead of the runner-up. Either condition failing means a person
# looks at it.
AUTO_SCORE = 0.70
AUTO_MARGIN = 0.15
REVIEW_FLOOR = 0.40

# Fraction of a table's columns an entity must account for before the wide-table
# guard starts biting. A document naming 7 properties of a 13-column table sits
# comfortably above it; a 2-property entity against 200 columns does not.
PRECISION_FLOOR = 0.30

AUTO = "auto"
NEEDS_REVIEW = "needs_review"
NO_MATCH = "no_match"
CONFLICT = "conflict"


def tokenize(name: str) -> set[str]:
    """Split an identifier into comparable lowercase tokens.

    Handles snake_case, camelCase and ALL_CAPS the same way the strategy-3
    naming code does, so `mfg_daily_equipment`, `MfgDailyEquipment` and
    `MFG_DAILY_EQUIPMENT` all yield the same tokens.
    """

    if not name:
        return set()
    # Split camelCase boundaries before splitting on separators.
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(name))
    parts = re.split(r"[^A-Za-z0-9가-힣]+", spaced)
    return {part.lower() for part in parts if part}


def _normalize_column(name: str) -> str:
    """Collapse a column/property name for equality comparison."""

    return re.sub(r"[^a-z0-9가-힣]+", "", str(name or "").lower())


# A description match needs more than one shared token before it counts. Business
# descriptions repeat filler words -- "일별", "데이터", "수량" appear across half the
# columns of a manufacturing schema -- and a single shared token would let any
# property claim any column, which inflates coverage and hands out false `auto`
# verdicts. Requiring two, or one that is the whole description, keeps the signal
# honest without demanding exact wording.
_DESCRIPTION_MIN_SHARED = 2


def _description_keys(text: str) -> set[str]:
    """Comparison keys a description offers a property name.

    Both the collapsed whole string and its token set: augmentation may write
    "순매출액" (matching the property exactly) or "일별 순매출 금액" (matching only
    by tokens), and both should connect.
    """

    text = str(text or "").strip()
    if not text:
        return set()
    keys = {_normalize_column(text)}
    keys.discard("")
    return keys


def _describes(prop_name: str, description: str) -> bool:
    """Does this description denote the same thing the property names?

    Exact collapsed equality, or enough shared tokens (see `_DESCRIPTION_MIN_SHARED`).
    """

    if not description:
        return False
    if _normalize_column(prop_name) in _description_keys(description):
        return True
    prop_tokens = tokenize(prop_name)
    desc_tokens = tokenize(description)
    if not prop_tokens or not desc_tokens:
        return False
    shared = prop_tokens & desc_tokens
    if not shared:
        return False
    # A one-token property fully covered by the description is a real match --
    # "단가" against "제품 단가" should not need a second token to exist.
    if len(prop_tokens) == 1 and prop_tokens <= desc_tokens:
        return True
    return len(shared) >= _DESCRIPTION_MIN_SHARED


def _jaccard(left: set[str], right: set[str]) -> float:
    union = left | right
    return (len(left & right) / len(union)) if union else 0.0


def _column_score(coverage: float, precision: float) -> float:
    """Coverage is the signal; precision is only a guard against wide tables.

    Coverage answers the question that matters — does this table hold the
    entity's properties. Precision exists solely to stop a 200-column table from
    matching every small entity, since it contains almost any set of names.

    Weighting the two equally (a harmonic mean) was wrong, and only running
    against the real catalog showed it. A regulation document describing
    `설비일일점검` named 7 properties; the table has 13 columns. Coverage 0.86,
    precision 0.46, all types agreeing, runner-up scoring 0.0 — unmistakably the
    right table, yet the harmonic mean dragged it to 0.56 and it landed in
    `needs_review`. Documents describe a *subset* of a table, so penalising that
    subset proportionally makes the normal case need confirmation.

    So precision is applied as a floor instead: at or above PRECISION_FLOOR it
    costs nothing, and below it the score falls off linearly. The 200-column case
    (precision 0.01) still collapses to near zero.
    """

    if coverage <= 0 or precision <= 0:
        return 0.0
    return coverage * min(1.0, precision / PRECISION_FLOOR)


def _document_term(description) -> str:
    """The business term a property's description opens with ("적합성 판정 (PASS/...)" → "적합성 판정").

    The build agent names properties in English (`suitability_result`) and keeps
    the document's own word in the description. On a legacy schema the column
    descriptions augmentation wrote are in that same business language, so the
    property *name* never meets them -- every entity scored `no_match` against a
    catalog whose descriptions plainly said "적합성 판정". The term is the bridge.
    """

    text = str(description or "").strip()
    for stop in ("(", "—", " - ", ",", ".", ":"):
        text = text.split(stop)[0]
    return text.strip()


def _property_entries(entity: dict) -> list[dict]:
    """Normalize an entity's property list.

    Accepts both the stored shape (`{"name": ..., "type": ...}`) and a plain
    list of names, so callers do not have to reshape before scoring.
    """

    entries = []
    for prop in entity.get("properties") or []:
        if isinstance(prop, str):
            entries.append({"name": prop, "type": ""})
        elif isinstance(prop, dict) and prop.get("name"):
            entries.append({
                "name": str(prop["name"]),
                "type": str(prop.get("type") or ""),
                "term": _document_term(prop.get("description")),
            })
    return entries


def score_table(entity: dict, table: dict, datasource: str, schema: str) -> dict:
    """Score one entity against one table and return the evidence with it.

    The evidence is not optional decoration: a reviewer handed a bare number has
    no way to judge it, so `matched_columns` and the unmatched remainder always
    travel with the score.
    """

    properties = _property_entries(entity)
    columns = table.get("columns") or []

    by_normalized = {}
    for column in columns:
        key = _normalize_column(column.get("name"))
        if key and key not in by_normalized:
            by_normalized[key] = column

    # A column may be claimed once. Without this, one well-described column can
    # satisfy several properties and coverage climbs past what the table holds.
    taken: set[int] = set()

    def by_description(prop_name: str):
        """First unclaimed column whose description denotes this property.

        Scanning in column order keeps the result stable for a given catalog --
        this module promises the same inputs produce the same ranking.
        """
        for index, column in enumerate(columns):
            if index in taken:
                continue
            if _describes(prop_name, str(column.get("description") or "")):
                return index, column
        return None, None

    matched_columns: list[dict] = []
    unmatched_properties: list[str] = []
    type_agreements = 0

    for prop in properties:
        matched_by = "name"
        column = by_normalized.get(_normalize_column(prop["name"]))
        if column is not None:
            try:
                taken.add(columns.index(column))
            except ValueError:  # pragma: no cover - column came from the index
                pass
        else:
            # Identifiers carry no meaning in a legacy schema; the description
            # augmentation recovered is the only thing left to match on.
            index, column = by_description(prop["name"])
            if column is None and prop.get("term"):
                index, column = by_description(prop["term"])
            if column is not None:
                taken.add(index)
                matched_by = "description"
        if column is None:
            unmatched_properties.append(prop["name"])
            continue
        # An unspecified property type cannot disagree, so treat it as agreeing
        # rather than punishing entities whose documents omitted types.
        prop_type = prop["type"]
        column_type = str(column.get("type") or "")
        type_match = (not prop_type) or (prop_type == column_type)
        if type_match:
            type_agreements += 1
        matched_columns.append({
            "property": prop["name"],
            "column": str(column.get("name")),
            "type_match": bool(type_match),
            # Which signal connected them. A reviewer judging a binding on a
            # legacy schema needs to know the link came from a description an
            # LLM wrote, not from the identifier itself.
            "matched_by": matched_by,
            "column_description": str(column.get("description") or ""),
        })

    matched = len(matched_columns)
    coverage = matched / len(properties) if properties else 0.0
    precision = matched / len(columns) if columns else 0.0
    column_score = _column_score(coverage, precision)
    type_score = (type_agreements / matched) if matched else 0.0

    entity_tokens = tokenize(entity.get("class_name") or entity.get("name") or "")
    # The table's identity is its name *and* whatever augmentation says it holds.
    # `tb06` shares nothing with "일별 매출 데이터"; the description "일별 제품별
    # 매출 실적" shares almost everything. Jaccard against the union of both would
    # be diluted by a long description, so score each and keep the stronger.
    table_tokens = tokenize(table.get("name") or "")
    description_tokens = tokenize(table.get("description") or "")
    name_score = max(
        _jaccard(entity_tokens, table_tokens),
        _jaccard(entity_tokens, description_tokens),
    )
    shared = entity_tokens & (table_tokens | description_tokens)

    score = (
        WEIGHT_COLUMN * column_score
        + WEIGHT_TYPE * type_score
        + WEIGHT_NAME * name_score
    )

    return {
        "table": str(table.get("name") or ""),
        # Name only. Host, port, user and password stay inside the fabric
        # (platform constitution principle V).
        "datasource": datasource,
        "source_schema": schema,
        "score": round(score, 4),
        "evidence": {
            "matched_columns": matched_columns,
            "unmatched_properties": unmatched_properties,
            "name_tokens_shared": sorted(shared),
            # How many of the matched columns were reached through an augmented
            # description rather than the identifier. On a legacy schema this is
            # the whole story: coverage without it would be zero.
            "matched_via_description": sum(
                1 for m in matched_columns if m["matched_by"] == "description"
            ),
            "table_description": str(table.get("description") or ""),
            "column_coverage": round(coverage, 4),
            "column_precision": round(precision, 4),
            "type_score": round(type_score, 4),
            "name_score": round(name_score, 4),
        },
    }


def score_entity(entity: dict, catalog: dict, limit: int = 5) -> list[dict]:
    """Rank catalog tables as candidates for one entity.

    Ties break on table name so repeated runs return the same order.
    """

    datasource = str(catalog.get("datasource") or "")
    schema = str(catalog.get("schema") or "")
    candidates = [
        score_table(entity, table, datasource, schema)
        for table in catalog.get("tables") or []
    ]
    candidates.sort(key=lambda c: (-c["score"], c["table"]))
    return candidates[:limit] if limit else candidates


def _verdict(candidates: list[dict]) -> str:
    if not candidates:
        return NO_MATCH
    top = candidates[0]["score"]
    if top < REVIEW_FLOOR:
        return NO_MATCH
    runner_up = candidates[1]["score"] if len(candidates) > 1 else 0.0
    if top >= AUTO_SCORE and (top - runner_up) >= AUTO_MARGIN:
        return AUTO
    return NEEDS_REVIEW


def match_all(entities: list[dict], catalog: dict, limit: int = 5) -> dict[str, Any]:
    """Score every entity, then resolve cross-entity conflicts.

    Two entities whose best match is the same table cannot both be bound to it:
    they would then denote the same population. That is reported rather than
    resolved, because which one is right is a domain question.
    """

    matches: list[dict] = []
    for entity in entities:
        name = str(entity.get("class_name") or entity.get("name") or "")
        candidates = score_entity(entity, catalog, limit=limit)
        matches.append({
            "entity": name,
            "verdict": _verdict(candidates),
            "candidates": candidates,
        })

    # A table claimed by more than one auto-grade entity is a conflict for all
    # claimants -- none of them gets bound silently.
    claimants: dict[str, list[str]] = {}
    for match in matches:
        if match["verdict"] != AUTO or not match["candidates"]:
            continue
        table = match["candidates"][0]["table"]
        claimants.setdefault(table, []).append(match["entity"])

    conflicts = []
    for table, owners in sorted(claimants.items()):
        if len(owners) < 2:
            continue
        conflicts.append({"table": table, "entities": sorted(owners)})
        for match in matches:
            if match["entity"] in owners:
                match["verdict"] = CONFLICT

    unbound_entities = sorted(
        match["entity"] for match in matches
        if match["verdict"] in (NO_MATCH, CONFLICT)
    )

    # Tables no entity claims are the data the documents did not cover -- that
    # list is the next piece of work, so it is reported rather than dropped.
    claimed = {
        match["candidates"][0]["table"]
        for match in matches
        if match["verdict"] in (AUTO, NEEDS_REVIEW) and match["candidates"]
    }
    uncovered_tables = [
        {
            "datasource": str(catalog.get("datasource") or ""),
            "schema": str(catalog.get("schema") or ""),
            "table": str(table.get("name") or ""),
        }
        for table in catalog.get("tables") or []
        if str(table.get("name") or "") not in claimed
    ]

    return {
        "matches": matches,
        "unbound_entities": unbound_entities,
        "uncovered_tables": uncovered_tables,
        "conflicts": conflicts,
        "counts": {
            "entities": len(matches),
            "auto": sum(1 for m in matches if m["verdict"] == AUTO),
            "needs_review": sum(1 for m in matches if m["verdict"] == NEEDS_REVIEW),
            "no_match": sum(1 for m in matches if m["verdict"] == NO_MATCH),
            "conflict": sum(1 for m in matches if m["verdict"] == CONFLICT),
            "uncovered_tables": len(uncovered_tables),
        },
    }
