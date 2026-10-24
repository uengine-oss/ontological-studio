"""Deterministic ontology generation from the data catalog's table structure.

No LLM. The data catalog already holds the structure in Neo4j after metadata
extraction — tables, columns with real types, primary keys, and foreign keys
between columns. This reads that graph and maps it onto ontology classes,
properties, and relationship types by fixed rules, so the same catalog always
produces the same ontology.

This is the approach domain-layer's `SchemaExtractor` took, ported here with one
addition: every generated class is also *bound* as a virtual class, so the
ontology is queryable against live data immediately instead of needing an
ingest pass.

Two writers populate that graph with different property names, so every read
coalesces both spellings:

    data-fabric writes        text2sql writes/reads
    -----------------        ---------------------
    Column.type              Column.dtype
    Column.primary_key       Column.is_primary_key
    (:Column)-[:REFERENCES]->(:Column)   (:Table)-[:FK_TO_TABLE]->(:Table)

Use this when the tables already are the model. Use the build agent when the
model has to be inferred from documents, or when golden questions imply
structure the tables do not carry.
"""

from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger(__name__)

# Columns whose values make a good display label, in order of preference.
_LABEL_HINTS = ("name", "title", "label", "code", "description")

# Column-name suffixes that mark a reference rather than a plain attribute.
_FK_SUFFIXES = ("_id", "_no", "_code", "_key")


class CatalogEmpty(Exception):
    """The catalog holds no tables for the requested datasource/schema."""


# ---------------------------------------------------------------------------
# Type mapping
# ---------------------------------------------------------------------------

_TYPE_RULES = (
    (("bool",), "boolean"),
    (("int", "serial"), "integer"),
    (("numeric", "decimal", "float", "double", "real", "money"), "float"),
    (("timestamp", "datetime", "date", "time"), "date"),
)


def map_sql_type(sql_type: str) -> str:
    """Map a catalog column type onto the property types the UI can render."""

    text = (sql_type or "").strip().lower()
    for needles, prop_type in _TYPE_RULES:
        if any(needle in text for needle in needles):
            return prop_type
    return "string"


# ---------------------------------------------------------------------------
# Naming
# ---------------------------------------------------------------------------

def to_class_name(table: str) -> str:
    """`mfg_daily_equipment` -> `MfgDailyEquipment`.

    PascalCase because that is the convention the build agent already follows;
    a generated ontology should not look stylistically foreign next to an
    authored one.
    """

    parts = [p for p in re.split(r"[^A-Za-z0-9]+", table or "") if p]
    # An ALL-CAPS part (common in Oracle) is title-cased so word boundaries
    # survive: MFG_PRODUCT -> MfgProduct, not MFGPRODUCT. Mixed-case parts keep
    # their casing so a deliberate orderID stays OrderID.
    return "".join(
        part.capitalize() if part.isupper() else part[:1].upper() + part[1:]
        for part in parts
    ) or "Table"


def to_relationship_name(target_table: str) -> str:
    """`mfg_product` -> `REFERENCES_MFG_PRODUCT`."""

    parts = [p for p in re.split(r"[^A-Za-z0-9]+", target_table or "") if p]
    return "REFERENCES_" + "_".join(part.upper() for part in parts)


def humanize(name: str) -> str:
    """`mfg_daily_equipment` -> `Mfg daily equipment`, for descriptions."""

    text = re.sub(r"[^A-Za-z0-9]+", " ", name or "").strip()
    return text[:1].upper() + text[1:] if text else name


# ---------------------------------------------------------------------------
# Catalog reads
# ---------------------------------------------------------------------------

# COALESCE covers both writers. `datasource` and `db` likewise differ between
# them, so a table matches on either.
_TABLE_QUERY = """
MATCH (t:Table)
WHERE (t.datasource = $datasource OR t.db = $datasource)
  AND t.schema = $schema
  AND ($tables = [] OR t.name IN $tables)
OPTIONAL MATCH (t)-[:HAS_COLUMN]->(c:Column)
WITH t, c ORDER BY coalesce(c.ordinal_position, 0), c.name
RETURN t.name AS table_name,
       t.description AS table_description,
       collect({
         name: c.name,
         sql_type: coalesce(c.type, c.dtype, ''),
         nullable: coalesce(c.nullable, true),
         primary_key: coalesce(c.primary_key, c.is_primary_key, false),
         description: coalesce(c.description, '')
       }) AS columns
ORDER BY t.name
"""

# data-fabric records foreign keys column-to-column.
_FK_COLUMN_QUERY = """
MATCH (t1:Table)-[:HAS_COLUMN]->(c1:Column)-[:REFERENCES]->(c2:Column)<-[:HAS_COLUMN]-(t2:Table)
WHERE (t1.datasource = $datasource OR t1.db = $datasource)
  AND t1.schema = $schema
RETURN t1.name AS from_table, c1.name AS from_column,
       t2.name AS to_table, c2.name AS to_column
"""

# text2sql records them table-to-table.
_FK_TABLE_QUERY = """
MATCH (t1:Table)-[r:FK_TO_TABLE]->(t2:Table)
WHERE (t1.datasource = $datasource OR t1.db = $datasource)
  AND t1.schema = $schema
RETURN t1.name AS from_table,
       coalesce(r.sourceColumn, r.from_column, '') AS from_column,
       t2.name AS to_table,
       coalesce(r.targetColumn, r.to_column, '') AS to_column
"""


def _query(cypher: str, params: dict) -> list[dict]:
    from .tools import get_driver, session_kwargs
    from neo4j import READ_ACCESS

    driver = get_driver()
    with driver.session(**session_kwargs(default_access_mode=READ_ACCESS)) as session:
        return [record.data() for record in session.run(cypher, params)]


def read_catalog(datasource: str, schema: str, tables: list[str] | None = None) -> dict:
    """Read the catalog structure for one datasource/schema out of Neo4j."""

    params = {"datasource": datasource, "schema": schema, "tables": list(tables or [])}
    rows = _query(_TABLE_QUERY, params)

    catalog_tables = []
    for row in rows:
        columns = [
            {
                "name": str(column["name"]),
                "sql_type": str(column.get("sql_type") or ""),
                "type": map_sql_type(column.get("sql_type")),
                "nullable": bool(column.get("nullable", True)),
                "primary_key": bool(column.get("primary_key", False)),
                "description": str(column.get("description") or ""),
            }
            for column in (row.get("columns") or [])
            if column and column.get("name")
        ]
        if not columns:
            continue
        catalog_tables.append({
            "name": str(row["table_name"]),
            "description": str(row.get("table_description") or ""),
            "columns": columns,
            "primary_key": [c["name"] for c in columns if c["primary_key"]],
        })

    if not catalog_tables:
        raise CatalogEmpty(
            f"카탈로그에 '{datasource}' / '{schema}' 테이블이 없습니다. "
            f"데이터 패브릭에서 메타데이터 추출을 먼저 실행하세요."
        )

    known = {table["name"] for table in catalog_tables}
    foreign_keys: list[dict] = []
    seen: set[tuple] = set()
    for cypher in (_FK_COLUMN_QUERY, _FK_TABLE_QUERY):
        try:
            fk_rows = _query(cypher, params)
        except Exception as exc:  # a missing relationship type is not fatal
            logger.info("foreign-key read skipped: %s", exc)
            continue
        for row in fk_rows:
            key = (row["from_table"], row["from_column"], row["to_table"], row["to_column"])
            if key in seen:
                continue
            if row["from_table"] not in known or row["to_table"] not in known:
                continue
            seen.add(key)
            foreign_keys.append({
                "from_table": str(row["from_table"]),
                "from_column": str(row.get("from_column") or ""),
                "to_table": str(row["to_table"]),
                "to_column": str(row.get("to_column") or ""),
            })

    return {
        "datasource": datasource,
        "schema": schema,
        "tables": catalog_tables,
        "foreign_keys": foreign_keys,
    }


# ---------------------------------------------------------------------------
# Deterministic mapping
# ---------------------------------------------------------------------------

def _pick_label_column(table: dict) -> str:
    """Choose the column whose value best identifies a row to a human."""

    names = [column["name"] for column in table["columns"]]
    for hint in _LABEL_HINTS:
        for name in names:
            lowered = name.lower()
            if lowered == hint or lowered.endswith(f"_{hint}"):
                return name
    if table["primary_key"]:
        return table["primary_key"][0]
    return names[0] if names else ""


def _is_reference_column(name: str, primary_key: list[str]) -> bool:
    if name in primary_key:
        return False
    lowered = name.lower()
    return any(lowered.endswith(suffix) for suffix in _FK_SUFFIXES)


def plan(catalog: dict, include_relationships: bool = True) -> dict:
    """Turn the catalog structure into classes, bindings, and relationship types.

    Every column becomes a property. domain-layer dropped keys and `*_id`
    columns from its property list, but here the column map doubles as the
    query allowlist — dropping a column would make it unreachable at query
    time — so reference columns are marked rather than hidden.
    """

    datasource = catalog["datasource"]
    schema = catalog["schema"]
    class_by_table: dict[str, str] = {}
    classes: list[dict] = []

    for table in catalog["tables"]:
        class_name = to_class_name(table["name"])
        class_by_table[table["name"]] = class_name
        description = table["description"] or f"{humanize(table['name'])} ({schema}.{table['name']})"

        column_map = [
            {
                "property": column["name"],
                "column": column["name"],
                "type": column["type"],
                "description": column["description"],
                "reference": _is_reference_column(column["name"], table["primary_key"]),
            }
            for column in table["columns"]
        ]
        classes.append({
            "class_name": class_name,
            "description": description,
            "table": table["name"],
            "source_schema": schema,
            "datasource": datasource,
            "column_map": column_map,
            "key_columns": list(table["primary_key"]),
            "label_property": _pick_label_column(table),
            "column_count": len(column_map),
        })

    relationships: list[dict] = []
    if include_relationships:
        seen: set[tuple[str, str, str]] = set()
        for fk in catalog["foreign_keys"]:
            from_class = class_by_table.get(fk["from_table"])
            to_class = class_by_table.get(fk["to_table"])
            if not from_class or not to_class:
                continue
            name = to_relationship_name(fk["to_table"])
            key = (name, from_class, to_class)
            if key in seen:
                continue
            seen.add(key)
            relationships.append({
                "name": name,
                "from_class": from_class,
                "to_class": to_class,
                "description": (
                    f"{fk['from_table']}.{fk['from_column']} → "
                    f"{fk['to_table']}.{fk['to_column']}"
                ),
                "from_column": fk["from_column"],
                "to_column": fk["to_column"],
            })

    return {
        "datasource": datasource,
        "schema": schema,
        "classes": classes,
        "relationships": relationships,
        "counts": {
            "classes": len(classes),
            "relationships": len(relationships),
            "properties": sum(entry["column_count"] for entry in classes),
        },
    }


# ---------------------------------------------------------------------------
# Apply
# ---------------------------------------------------------------------------

def apply_plan(plan_result: dict, schema_group: str, bind: bool = True) -> dict:
    """Persist a plan: schema group, classes, virtual bindings, relationships.

    `bind=False` writes the classes and relationships but leaves them
    materialized — useful when the tables are only a starting point and the
    instances will come from somewhere else.
    """

    from ..agent_session.session_store import (
        add_class_to_schema,
        add_relationship_to_schema,
        create_schema,
        upsert_class_binding,
    )

    group = create_schema(
        schema_group,
        f"{plan_result['datasource']}.{plan_result['schema']} 테이블 구조에서 생성",
    )
    schema_id = group["id"]

    from . import provenance

    created_classes = []
    for entry in plan_result["classes"]:
        properties = [
            {
                "name": item["property"],
                "type": item["type"],
                "description": item.get("description", ""),
                "source_column": item["column"],
                "virtual": bool(bind),
                **({"reference": True} if item.get("reference") else {}),
            }
            for item in entry["column_map"]
        ]
        add_class_to_schema(
            schema_id, entry["class_name"], entry["description"],
            json.dumps(properties, ensure_ascii=False),
        )
        if bind:
            upsert_class_binding(
                schema_id,
                entry["class_name"],
                datasource=entry["datasource"],
                table_name=entry["table"],
                source_schema=entry["source_schema"],
                column_map=[
                    {key: value for key, value in item.items() if key != "reference"}
                    for item in entry["column_map"]
                ],
                key_columns=entry["key_columns"],
                label_property=entry["label_property"],
                notes="카탈로그 테이블 구조에서 자동 생성",
            )
        # Record origin so a class authored here stays distinguishable from one
        # a document or a statistical test produced. First writer wins, so
        # re-running after another strategy will not relabel anything.
        provenance.record_class(
            schema_id, entry["class_name"], "catalog_schema", "foreign_key",
            f"{entry['datasource']}.{entry['source_schema']}.{entry['table']}",
        )
        created_classes.append(entry["class_name"])

    created_relationships = []
    for rel in plan_result["relationships"]:
        add_relationship_to_schema(
            schema_id, rel["name"], rel["from_class"], rel["to_class"],
            rel["description"],
            json.dumps(
                [{
                    "name": "join",
                    "type": "string",
                    "description": f"{rel['from_column']} = {rel['to_column']}",
                }],
                ensure_ascii=False,
            ),
        )
        provenance.record_relationship(
            schema_id, rel["name"], rel["from_class"], rel["to_class"],
            "catalog_schema", "foreign_key",
            provenance.foreign_key_ref(
                rel["from_class"], rel["from_column"],
                rel["to_class"], rel["to_column"],
            ),
        )
        created_relationships.append(rel["name"])

    return {
        "status": "ok",
        "schema_group": schema_group,
        "schema_id": schema_id,
        "binding_kind": "virtual" if bind else "materialized",
        "created_classes": created_classes,
        "created_relationships": created_relationships,
        "counts": plan_result["counts"],
        **_relationship_gap(plan_result),
    }


def _relationship_gap(plan_result: dict) -> dict:
    """Flag an ontology that has classes but no relationships.

    A source DB without foreign key constraints yields classes and nothing
    joining them. Reporting that as a finished ontology hides the gap; the other
    two strategies are what fill it.
    """

    if plan_result["counts"]["relationships"] or not plan_result["counts"]["classes"]:
        return {}
    return {
        "no_relationships": True,
        "hint": (
            "카탈로그에 외래키가 없어 관계가 생성되지 않았습니다. 클래스는 "
            f"{plan_result['counts']['classes']}개 생성됐습니다. 관계는 문서 기반 "
            "역바인딩(전략 1) 또는 인과 발견(전략 2)으로 보완할 수 있습니다."
        ),
    }


def generate(
    datasource: str,
    schema: str,
    schema_group: str = "",
    tables: list[str] | None = None,
    bind: bool = True,
    include_relationships: bool = True,
    dry_run: bool = False,
) -> dict:
    """Read the catalog, map it, and (unless `dry_run`) persist the result."""

    catalog = read_catalog(datasource, schema, tables)
    plan_result = plan(catalog, include_relationships=include_relationships)

    if dry_run:
        return {"status": "ok", "dry_run": True, **plan_result}

    group = schema_group.strip() or f"{datasource}.{schema} 스키마"
    return {**apply_plan(plan_result, group, bind=bind), "dry_run": False}
