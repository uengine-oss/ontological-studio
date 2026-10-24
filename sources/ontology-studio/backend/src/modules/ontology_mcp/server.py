"""FastMCP server assembly for the read-only ontology search tools."""

from __future__ import annotations

import json

from ...shared.kernel.settings import get_settings
from . import adapters, runtime_adapters

try:  # mcp SDK is optional at import time (only required to actually serve)
    from mcp.server.fastmcp import Context
except ImportError:  # pragma: no cover - SDK absent
    Context = None

# The complete, read-only tool surface. No write, schema-mutation, or sandbox
# tool is ever registered here — this list is the security boundary.
TOOL_NAMES = (
    "ontology_query",
    "ontology_list_entities",
    "ontology_list_schemas",
    "ontology_get_schema",
)

# Hybrid graph+datasource tools. Also strictly read-only — the boundary above
# forbids *mutation*, not reading — but they reach live production data, so they
# are registered only when `MCP_ALLOW_DATASOURCE_EXPANSION` is explicitly on
# (spec 001 FR-023). With the flag off the surface is byte-identical to before.
#
# They read the ontology from the *graph*, never from the studio's SQLite, so
# they keep answering when ontology-studio is not running.
DATASOURCE_TOOL_NAMES = (
    "ontology_resolve_entity",
    "ontology_graph_cypher",
    "ontology_get_datasource_schema",
    "ontology_query_datasource_sql",
)


def tool_names(allow_datasource_expansion: bool) -> tuple[str, ...]:
    """The tool surface for a given expansion setting."""

    if allow_datasource_expansion:
        return TOOL_NAMES + DATASOURCE_TOOL_NAMES
    return TOOL_NAMES


def _describe_args(args) -> str:
    """Compact one-line preview of a tool call's arguments."""

    if not isinstance(args, dict) or not args:
        return ""
    parts = []
    for key, value in args.items():
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        if len(text) > 60:
            text = text[:60] + "…"
        parts.append(f"{key}={text}")
    return ", ".join(parts)


def build_server():
    """Construct and return a FastMCP server with the four read-only tools."""

    from mcp.server.fastmcp import FastMCP

    import os

    from mcp.server.transport_security import TransportSecuritySettings

    # DNS 리바인딩 보호는 켠 채로 둔다. 다만 컨테이너 안의 클라이언트(Process GPT 의 mcp-hub)는
    # `host.docker.internal:8100` 으로 부르므로 그 Host 헤더를 허용해야 한다 — 허용하지 않으면
    # 421 Misdirected Request 로 연결이 끊기고, 허브에는 "서버 연결 실패"로만 보인다(실측 1168회 연속).
    extra = [h.strip() for h in os.environ.get("MCP_EXTRA_ALLOWED_HOSTS", "").split(",") if h.strip()]
    security = None
    if extra:
        hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"] + [h if ":" in h else f"{h}:*" for h in extra]
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=hosts,
            allowed_origins=[f"http://{h}" for h in hosts],
        )
    mcp = FastMCP("ontology-studio-search", transport_security=security)

    @mcp.tool()
    async def ontology_query(question: str, schema_hint: str = "", ctx: Context = None) -> dict:
        """Answer a natural-language question over the built ontology.

        Streams the Deep Agent's search progress (status, tool calls, referenced
        nodes, and answer text) as MCP log/progress notifications while it runs —
        useful because the search can take a while — then returns the final answer
        plus a ``sources`` array naming every ontology node the answer referenced
        (node id, labels, name, excerpt). Use ``schema_hint`` to steer the query.
        """

        step = 0

        async def emit(kind: str, data: dict) -> None:
            nonlocal step
            if ctx is None:
                return
            try:
                if kind == "status":
                    await ctx.info(f"⏳ {data.get('message', '')}")
                elif kind == "tool_start":
                    desc = data.get("description") or _describe_args(data.get("args"))
                    await ctx.info(f"🔧 {data.get('name', '')} — {desc}".rstrip(" —"))
                    step += 1
                    await ctx.report_progress(progress=step, total=None)
                elif kind == "tool_result":
                    content = data.get("content", "") or ""
                    await ctx.info(f"✅ {data.get('name', '')} 결과 수신 ({len(content)}자)")
                elif kind == "traversed_nodes":
                    n = len(data.get("node_ids", []) or [])
                    if n:
                        await ctx.info(f"🔗 참고 노드 {n}개 확인")
                elif kind == "assistant_delta":
                    text = data.get("text", "")
                    if text.strip():
                        await ctx.info(text)
                elif kind == "error_event":
                    await ctx.warning(f"⚠️ {data.get('message', '')}")
            except Exception:
                pass  # notifications are best-effort; never fail the tool on them

        return await adapters.ontology_query_stream(question, schema_hint, emit)

    @mcp.tool()
    def ontology_list_entities(
        class_name: str = "",
        schema_name: str = "",
        criteria: str = "",
        semantic_query: str = "",
        limit: int = 0,
    ) -> dict:
        """Retrieve a bundle (list) of entity nodes.

        Provide one selector: ``semantic_query`` (semantic search),
        ``class_name`` (+ optional ``criteria`` like ``name:foo``), or
        ``schema_name`` (all entities in a schema group). Entities carry their
        properties including ``_source_id`` provenance.
        """

        return adapters.ontology_list_entities(
            class_name=class_name or None,
            schema_name=schema_name or None,
            criteria=criteria or None,
            semantic_query=semantic_query or None,
            limit=limit or None,
        )

    @mcp.tool()
    def ontology_list_schemas() -> dict:
        """List all schema groups with their classes and entity counts."""

        return adapters.ontology_list_schemas()

    @mcp.tool()
    def ontology_get_schema(schema_name: str = "") -> dict:
        """Read the aggregated schema, or one schema group's full definition."""

        return adapters.ontology_get_schema(schema_name or None)

    # The published-ontology map is a *resource*, not a tool: it is context the
    # client reads once to orient itself, not an action. It deliberately omits
    # columns — that is what keeps this first read cheap.
    #
    # `mime_type` is declared explicitly. FastMCP defaults to `text/plain`, and
    # this returns a JSON document — a client that dispatches on mime type would
    # otherwise hand structured data to a prose path.
    @mcp.resource(
        "graph://schema",
        name="published_ontology_map",
        title="Published ontology map",
        mime_type="application/json",
    )
    def graph_schema() -> dict:
        """The published ontology: classes, relationships, and which classes are
        backed by a datasource.

        Read this first to orient yourself. Columns and SQL are deliberately
        absent — fetch one class's columns with `ontology_get_datasource_schema`
        at the moment you need them."""

        return runtime_adapters.graph_schema_resource()

    # The 2-step reasoning guide. Its text is NOT assembled here — it comes from
    # `skills/ontologic-agentic-rag/SKILL.md`, the single source both agent
    # backends already read (constitution — "프롬프트는 SKILL.md 하나가 원천이다").
    @mcp.prompt(title="Agentic RAG over graph + datasource")
    def ontologic_agentic_rag() -> str:
        """How to answer questions that need both graph topology and datasource
        numbers: resolve a name to a key, traverse the graph, fetch one class's
        schema just in time, then let the database aggregate.

        Takes no arguments — it is the standing method, not a per-question
        template. Load it once at session start."""

        return runtime_adapters.agentic_rag_prompt()

    if not get_settings().mcp_allow_datasource_expansion:
        return mcp

    @mcp.tool()
    def ontology_resolve_entity(
        text: str, class_name: str = "", limit: int = 5, context: str = ""
    ) -> dict:
        """Resolve a human name to real instances and their canonical keys.

        START HERE when the question names something in words ("고정밀 베어링 A형",
        "낙동강 유역") rather than by id. Graph traversal starts from a key value, and
        this is what turns a name into one.

        Searches graph nodes (lexical + vector) AND the source tables of virtual
        (datasource-bound) classes, then reranks every candidate with a cross-encoder
        against `text` + `context`.

        Pass `context` = the sentence of the user's question the name came from
        (e.g. "현재 시행 중인 지침 기준"). It decides between near-identical candidates
        such as two versions of the same clause.

        Read `resolution.status`: `resolved` → use matches[0]; `ambiguous` → the top
        candidates are close, ask the user or add context; `no_match` → nothing is
        confidently that thing — do not guess. Each match has `score` (0–1) and
        `retrieved_by` (lexical / vector / sql). Narrow with `class_name` when known.
        """

        return runtime_adapters.resolve_entity(text, class_name, limit, context)

    @mcp.tool()
    def ontology_graph_cypher(query: str, params: str = "{}", as_of: str = "", known_at: str = "") -> dict:
        """Traverse the ontology graph with read-only Cypher.

        Point in time: pass `as_of` (YYYY-MM-DD) to answer with what was valid
        on that date — a regulation clause before or after an amendment, a
        product before or after maturity. Pass `known_at` (timestamp) to answer
        with what had been recorded by then, before a later correction. Leave
        both empty for the current state.

        Use this for topology and relationship questions (which processes does
        this product route through, which facilities sit in this region).

        Returned nodes are annotated with `_datasource_refs`: the virtual
        classes reachable from that node's class and the column to join on. That
        is your handle for the next step — pass the class name to
        `ontology_get_datasource_schema`.

        The data-fabric catalog labels (DataSource, Schema, Table, Column) are
        not queryable here.
        """

        return runtime_adapters.graph_cypher(query, params, as_of, known_at)

    @mcp.tool()
    def ontology_get_datasource_schema(class_name: str, schema_name: str = "") -> dict:
        """Get the datasource schema for ONE class, at the moment you need it.

        Returns that class's columns, key columns, always-applied base
        conditions, and the parameterized behaviors it offers. No other class's
        schema is disclosed, and SQL templates never leave the server.

        Call this after `ontology_graph_cypher` hands you a `_datasource_refs`
        entry, before writing any SQL.

        If the same class name exists in more than one published schema group
        the call returns `ambiguous` with the candidates — pass `schema_name`
        to pick one rather than guessing.
        """

        return runtime_adapters.get_datasource_schema(class_name, schema_name)

    @mcp.tool()
    def ontology_query_datasource_sql(sql: str, limit: int = 0) -> dict:
        """Run a read-only SELECT for aggregation, ranking, and grouping.

        Write the SQL against the `column` values from
        `ontology_get_datasource_schema` — ontology property names are often not
        the physical column names.

        Only tables bound to a published class may be referenced; the datasource
        is derived from those bindings rather than chosen by you. Single
        SELECT/WITH statement, no comments. Do not write LIMIT — pass `limit`.

        Let the database aggregate. Do not pull rows back to average them
        yourself.
        """

        return runtime_adapters.query_datasource_sql(sql, limit)

    return mcp
