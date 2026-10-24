"""HTTP API for data-source-backed virtual classes.

Lives on its own router, mounted BEFORE the ontology router, because
`DELETE /api/schema/classes/{class_name:path}` in that router is greedy and
would otherwise swallow `/api/schema/classes/{name}/binding`.

Every route hands the synchronous client layer to a worker thread: a datasource
fetch can legitimately take tens of seconds and must not block the event loop.
"""

from __future__ import annotations

import json

import anyio.to_thread
from fastapi import APIRouter
from pydantic import BaseModel

from . import build_strategy, causal_client, causal_ontology, datafabric_client
from . import datasource_exec, doc_ontology, publish, schema_ontology
from .tools import (
    behavior_create,
    behavior_delete,
    behavior_invoke,
    behavior_list,
    class_bind_datasource,
    class_binding_get,
    class_unbind_datasource,
    entity_fetch,
)

router = APIRouter(tags=["datasource"])

# ---------------------------------------------------------------------------
# Data source catalog proxy
#
# The UI never talks to data-fabric (:8004) directly — one base URL, no extra
# CORS setup, and the outage story lives in one place. The catalog client is
# synchronous (the agent tool layer is), so every route hands it to a worker
# thread rather than blocking the event loop for up to `datafabric_timeout`.
# ---------------------------------------------------------------------------

@router.get("/api/datasources/health")
async def datasource_catalog_health():
    """Report whether the data fabric catalog is reachable."""

    return await anyio.to_thread.run_sync(datafabric_client.fabric_health)


@router.get("/api/datasources")
async def list_datasources_endpoint(source: str = "neo4j", refresh: bool = False):
    """List every registered datasource.

    `refresh=true` drops the catalog cache first. Without it a datasource
    registered in data-fabric stays invisible here for up to the cache TTL,
    which reads as "registration did not work".
    """

    if refresh:
        await anyio.to_thread.run_sync(datafabric_client.clear_cache)
    result = await anyio.to_thread.run_sync(
        lambda: datafabric_client.safe_call(datafabric_client.list_datasources, source)
    )
    if isinstance(result, dict):
        return {"datasources": [], "count": 0, **result}
    return {"datasources": result, "count": len(result)}


@router.get("/api/datasources/{name}/schemas")
async def list_datasource_schemas_endpoint(name: str):
    """List the DB schemas inside one datasource."""

    result = await anyio.to_thread.run_sync(
        lambda: datafabric_client.safe_call(datafabric_client.list_source_schemas, name)
    )
    if isinstance(result, dict):
        return {"schemas": [], **result}
    return {"schemas": result}


@router.get("/api/datasources/{name}/tables")
async def list_datasource_tables_endpoint(name: str, schema: str = "", source: str = "neo4j"):
    """List the tables inside one datasource (optionally scoped to a schema)."""

    result = await anyio.to_thread.run_sync(
        lambda: datafabric_client.safe_call(datafabric_client.list_tables, name, schema, source)
    )
    if isinstance(result, dict):
        return {"tables": [], **result}
    return {"tables": result}


@router.get("/api/datasources/{name}/tables/{table}/columns")
async def list_datasource_columns_endpoint(name: str, table: str, schema: str = ""):
    """List one table's columns, normalized to a single shape."""

    result = await anyio.to_thread.run_sync(
        lambda: datafabric_client.safe_call(datafabric_client.list_columns, name, table, schema)
    )
    if isinstance(result, dict):
        return {"columns": [], **result}
    return {"columns": result}


@router.get("/api/datasources/{name}/tables/{table}/sample")
async def sample_datasource_rows_endpoint(name: str, table: str, limit: int = 10):
    """Return a few real rows so a column mapping can be sanity-checked."""

    result = await anyio.to_thread.run_sync(
        lambda: datafabric_client.safe_call(datafabric_client.sample_rows, name, table, limit)
    )
    if isinstance(result, dict) and result.get("degraded"):
        return {"columns": [], "rows": [], **result}
    return result


# ---------------------------------------------------------------------------
# Class <-> datasource binding
# ---------------------------------------------------------------------------

class BindingBody(BaseModel):
    """A class's datasource binding.

    Note the field is `source_schema`, not `schema`: `schema` shadows
    `BaseModel.schema()`, and the codebase already uses `schema_name` for the
    *ontology* group, so the DB schema needs its own unambiguous name.
    """

    datasource: str
    table: str
    source_schema: str = ""
    schema_name: str = ""
    column_map: list[dict] = []
    key_columns: list[str] = []
    base_conditions: list[dict] = []
    label_property: str = ""
    extra_tables: list[dict] = []
    default_limit: int = 100
    notes: str = ""


@router.get("/api/schema/classes/{class_name}/binding")
async def get_class_binding_endpoint(class_name: str):
    """Return a class's binding and behaviors, including SQL templates."""

    return json.loads(class_binding_get(class_name))


@router.put("/api/schema/classes/{class_name}/binding")
async def put_class_binding(class_name: str, body: BindingBody):
    """Bind a class to a datasource table, making it virtual."""

    result = await anyio.to_thread.run_sync(
        lambda: class_bind_datasource(
            class_name,
            body.datasource,
            body.table,
            schema_name=body.schema_name,
            source_schema=body.source_schema,
            column_map=json.dumps(body.column_map, ensure_ascii=False),
            key_columns=json.dumps(body.key_columns, ensure_ascii=False),
            base_conditions=json.dumps(body.base_conditions, ensure_ascii=False),
            label_property=body.label_property,
            extra_tables=json.dumps(body.extra_tables, ensure_ascii=False),
            default_limit=body.default_limit,
            notes=body.notes,
        )
    )
    return json.loads(result)


@router.delete("/api/schema/classes/{class_name}/binding")
async def delete_class_binding_endpoint(class_name: str, schema_name: str = ""):
    """Unbind a class; it reverts to materialized and loses its behaviors."""

    return json.loads(class_unbind_datasource(class_name, schema_name))


@router.get("/api/schema/classes/{class_name}/binding/validate")
async def validate_class_binding(class_name: str):
    """Diff a binding against the live source table to surface schema drift.

    A source table can change under a binding at any time; behaviors then fail
    with raw SQL errors. This turns that into an explicit, inspectable diff.
    """

    from ..agent_session.session_store import find_binding_for_class

    binding = await anyio.to_thread.run_sync(find_binding_for_class, class_name)
    if not binding:
        return {"class": class_name, "bound": False, "error": "바인딩이 없습니다."}

    def diff():
        try:
            columns = datafabric_client.list_columns(
                binding["datasource"], binding["table_name"], binding["source_schema"]
            )
        except datafabric_client.CatalogUnavailable as exc:
            return {
                "class": class_name,
                "bound": True,
                "degraded": True,
                "error": datafabric_client.DEGRADED_MESSAGE,
                "detail": str(exc),
            }
        live = {column["name"]: column for column in columns}
        mapped = {
            str(item.get("column") or ""): item for item in binding.get("column_map") or []
        }
        type_changes = [
            {
                "column": name,
                "declared": str(item.get("type") or ""),
                "current": live[name]["type"],
            }
            for name, item in mapped.items()
            if name in live and item.get("type") and str(item["type"]) != live[name]["type"]
        ]
        return {
            "class": class_name,
            "bound": True,
            "datasource": binding["datasource"],
            "table": binding["table_name"],
            "missing_columns": sorted(set(mapped) - set(live)),
            "new_columns": sorted(set(live) - set(mapped)),
            "type_changes": type_changes,
        }

    return await anyio.to_thread.run_sync(diff)


# ---------------------------------------------------------------------------
# Behaviors — definition, preview, and invocation
# ---------------------------------------------------------------------------

class BehaviorBody(BaseModel):
    sql_template: str
    description: str = ""
    parameters: list[dict] = []
    output_columns: list[dict] = []
    result_kind: str = "rows"
    max_rows: int = 200
    golden_question: str = ""
    schema_name: str = ""


class BehaviorPreviewBody(BehaviorBody):
    """A behavior definition plus the arguments to try it with, saving nothing."""

    behavior_name: str = "preview"
    arguments: dict = {}
    limit: int = 0


class BehaviorInvokeBody(BaseModel):
    arguments: dict = {}
    limit: int = 0


class VirtualFetchBody(BaseModel):
    filters: dict = {}
    limit: int = 50


@router.get("/api/schema/classes/{class_name}/behaviors")
async def list_behaviors_endpoint(class_name: str):
    """List one class's behaviors (no SQL templates)."""

    return json.loads(behavior_list(class_name))


@router.put("/api/schema/classes/{class_name}/behaviors/{behavior_name}")
async def put_behavior(class_name: str, behavior_name: str, body: BehaviorBody):
    """Create or replace a behavior. Smoke-run before it is saved."""

    result = await anyio.to_thread.run_sync(
        lambda: behavior_create(
            class_name,
            behavior_name,
            description=body.description,
            sql_template=body.sql_template,
            parameters=json.dumps(body.parameters, ensure_ascii=False),
            output_columns=json.dumps(body.output_columns, ensure_ascii=False),
            result_kind=body.result_kind,
            max_rows=body.max_rows,
            golden_question=body.golden_question,
            schema_name=body.schema_name,
        )
    )
    return json.loads(result)


@router.delete("/api/schema/classes/{class_name}/behaviors/{behavior_name}")
async def delete_behavior_endpoint(class_name: str, behavior_name: str, schema_name: str = ""):
    """Delete one behavior."""

    return json.loads(behavior_delete(class_name, behavior_name, schema_name))


@router.post("/api/schema/classes/{class_name}/behaviors/{behavior_name}/invoke")
async def invoke_behavior(class_name: str, behavior_name: str, body: BehaviorInvokeBody):
    """Run a stored behavior. Unlike the agent tool, the UI gets every row."""

    result = await anyio.to_thread.run_sync(
        lambda: behavior_invoke(
            class_name, behavior_name,
            json.dumps(body.arguments, ensure_ascii=False),
            body.limit,
        )
    )
    return json.loads(result)


@router.post("/api/schema/classes/{class_name}/behaviors/preview")
async def preview_behavior(class_name: str, body: BehaviorPreviewBody):
    """Bind and execute a candidate template WITHOUT saving it.

    This is what makes the behavior editor usable: the author sees the exact
    SQL that will run and the rows it returns before committing.
    """

    from ..agent_session.session_store import find_binding_for_class

    def run():
        binding = find_binding_for_class(class_name)
        if not binding:
            return {"error": f"클래스 '{class_name}'에 데이터소스 바인딩이 없습니다."}
        try:
            datasource_exec.validate_sql_template(body.sql_template, body.parameters, binding)
            sql = datasource_exec.bind_sql_template(
                body.sql_template,
                body.parameters,
                body.arguments,
                binding,
                limit=body.limit or binding.get("default_limit") or 0,
                max_rows=body.max_rows,
            )
        except datasource_exec.SqlBindError as exc:
            return {"error": str(exc)}
        outcome = datasource_exec.run_direct_sql(sql, binding["datasource"])
        if outcome.get("status") != "ok":
            return {"error": outcome.get("error", "실행에 실패했습니다."), "sql": sql}
        return {
            "status": "ok",
            "sql": sql,
            "columns": outcome["columns"],
            "rows": outcome["rows"],
            "row_count": outcome["row_count"],
            "elapsed_ms": outcome["elapsed_ms"],
            "truncated": outcome["truncated"],
        }

    return await anyio.to_thread.run_sync(run)


@router.post("/api/schema/classes/{class_name}/fetch")
async def fetch_virtual_entities(class_name: str, body: VirtualFetchBody):
    """Fetch instances of a class by property filters (virtual or materialized)."""

    result = await anyio.to_thread.run_sync(
        lambda: entity_fetch(
            class_name, json.dumps(body.filters, ensure_ascii=False), body.limit
        )
    )
    return json.loads(result)


# ---------------------------------------------------------------------------
# Deterministic generation from the catalog's table structure (no LLM)
# ---------------------------------------------------------------------------

class SchemaOntologyBody(BaseModel):
    datasource: str
    source_schema: str
    schema_name: str = ""
    tables: list[str] = []
    bind: bool = True
    include_relationships: bool = True
    dry_run: bool = False


@router.post("/api/schema/generate-from-catalog")
async def generate_from_catalog(body: SchemaOntologyBody):
    """Generate an ontology from registered table structure, deterministically.

    `dry_run=true` returns the full plan without writing, so the UI can show
    exactly which classes and relationships would appear before committing.
    """

    def run():
        try:
            return schema_ontology.generate(
                body.datasource,
                body.source_schema,
                schema_group=body.schema_name,
                tables=body.tables,
                bind=body.bind,
                include_relationships=body.include_relationships,
                dry_run=body.dry_run,
            )
        except schema_ontology.CatalogEmpty as exc:
            return {"error": str(exc), "catalog_empty": True}
        except Exception as exc:  # pragma: no cover - passthrough error handling
            return {"error": str(exc)}

    return await anyio.to_thread.run_sync(run)


# ---------------------------------------------------------------------------
# Build strategy selection
# ---------------------------------------------------------------------------

@router.get("/api/build-strategy/recommend")
async def recommend_build_strategy(
    has_documents: bool = False,
    datasource: str = "",
    schema: str = "",
    intent: str = "",
    max_lag: int = 2,
):
    """Recommend a strategy from what the user actually supplied.

    A recommendation, not a gate: everything in `available` can still be chosen.
    Unavailable strategies carry a specific reason, because the remedies differ —
    filling in an intent, finding more data, and starting a service are three
    different actions.
    """

    def run():
        timeseries_ready = False
        timeseries_reason = ""

        if datasource and schema:
            # Causal discovery needs the statistics service, so an unreachable
            # domain-layer is reported as its own reason rather than being
            # blamed on the data.
            stats = causal_client.health()
            if not stats.get("available"):
                timeseries_reason = "통계 서비스에 연결할 수 없습니다"
            else:
                try:
                    catalog = schema_ontology.read_catalog(datasource, schema)
                except schema_ontology.CatalogEmpty as exc:
                    timeseries_reason = str(exc)
                except Exception as exc:
                    # A catalog outage must not break strategy selection.
                    timeseries_reason = f"카탈로그를 읽을 수 없습니다: {exc}"
                else:
                    check = build_strategy.check_timeseries_ready(
                        catalog, max_lag=max_lag,
                    )
                    timeseries_ready = check["ready"]
                    timeseries_reason = check["detail"]

        return build_strategy.recommend(
            has_documents=has_documents,
            has_datasource=bool(datasource),
            has_intent=bool(intent.strip()),
            timeseries_ready=timeseries_ready,
            timeseries_reason=timeseries_reason,
        )

    return await anyio.to_thread.run_sync(run)


# ---------------------------------------------------------------------------
# Strategy 1 — document entities bound back to catalog tables
# ---------------------------------------------------------------------------

class ReverseBindPreviewBody(BaseModel):
    datasource: str
    # `source_schema` is the DB schema, matching SchemaOntologyBody above.
    # `schema_name` already means the ontology group name in this file.
    source_schema: str = ""
    limit: int = 5


class ReverseBindApplyBody(BaseModel):
    datasource: str
    source_schema: str = ""
    bindings: list[dict] = []
    include_auto: bool = True
    document_refs: dict = {}


@router.post("/api/schema/{schema_id}/reverse-bind/preview")
async def reverse_bind_preview(schema_id: str, body: ReverseBindPreviewBody):
    """Score every entity against the catalog. Writes nothing."""

    def run():
        return doc_ontology.preview(
            schema_id, body.datasource, body.source_schema, limit=body.limit,
        )

    return await anyio.to_thread.run_sync(run)


@router.post("/api/schema/{schema_id}/reverse-bind/apply")
async def reverse_bind_apply(schema_id: str, body: ReverseBindApplyBody):
    """Bind confirmed entities. Ambiguous ones are skipped, not guessed."""

    def run():
        return doc_ontology.apply(
            schema_id, body.datasource, body.source_schema,
            bindings=body.bindings,
            include_auto=body.include_auto,
            document_refs=body.document_refs,
        )

    return await anyio.to_thread.run_sync(run)


# ---------------------------------------------------------------------------
# Strategy 2 — causal discovery
# ---------------------------------------------------------------------------

class CausalDiscoverBody(BaseModel):
    datasource: str
    source_schema: str = ""
    intent: str = ""
    target: dict | None = None
    max_lag: int = 2
    fdr_q: float = 0.05
    dry_run: bool = False


class CausalDecideBody(BaseModel):
    decisions: list[dict] = []


@router.post("/api/schema/{schema_id}/causal/discover")
async def causal_discover(schema_id: str, body: CausalDiscoverBody):
    """Discover candidate causal edges and store them as pending hypotheses.

    A precondition shortfall returns `ok: false` with an empty edge list. That is
    a verdict, not an error — producing edges from too few rows would present
    noise as a finding.
    """

    def run():
        return causal_ontology.discover(
            schema_id, body.datasource, body.source_schema,
            intent=body.intent, target=body.target,
            max_lag=body.max_lag, fdr_q=body.fdr_q, dry_run=body.dry_run,
        )

    return await anyio.to_thread.run_sync(run)


@router.post("/api/schema/{schema_id}/causal/decide")
async def causal_decide(schema_id: str, body: CausalDecideBody):
    """Record human verdicts. Statistics cannot settle direction on their own."""

    def run():
        return causal_ontology.decide(schema_id, body.decisions)

    return await anyio.to_thread.run_sync(run)


@router.get("/api/schema/{schema_id}/causal/hypotheses")
async def causal_hypotheses(schema_id: str, decision: str = ""):
    """List stored hypotheses, optionally filtered to one decision state."""

    def run():
        from ..agent_session import session_store

        return {
            "hypotheses": session_store.list_causal_hypotheses(schema_id, decision),
        }

    return await anyio.to_thread.run_sync(run)


@router.post("/api/schema/{schema_id}/causal/apply")
async def causal_apply(schema_id: str):
    """Promote approved hypotheses to `INFLUENCES_*` relationships."""

    def run():
        return causal_ontology.apply(schema_id)

    return await anyio.to_thread.run_sync(run)


@router.post("/api/schema/{schema_id}/publish")
async def publish_schema(schema_id: str, dry_run: bool = False):
    """Publish an ontology model into the graph so a runtime can read it.

    Until this runs, the model lives only in the studio's SQLite and an MCP
    client pointed at the graph sees an empty ontology. `dry_run=true` reports
    what would be written without touching the graph.
    """

    def run():
        try:
            return publish.publish(schema_id, dry_run=dry_run)
        except publish.PublishError as exc:
            return {"error": str(exc)}
        except Exception as exc:  # pragma: no cover - passthrough error handling
            return {"error": str(exc)}

    return await anyio.to_thread.run_sync(run)


@router.delete("/api/schema/{schema_id}/publish")
async def unpublish_schema(schema_id: str):
    """Withdraw a published model. Touches only its own labels."""

    def run():
        try:
            return publish.unpublish(schema_id)
        except Exception as exc:  # pragma: no cover - passthrough error handling
            return {"error": str(exc)}

    return await anyio.to_thread.run_sync(run)
