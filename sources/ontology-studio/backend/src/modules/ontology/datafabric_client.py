"""Catalog client for registered data sources.

Reads the data fabric catalog over HTTP:

  - data-fabric (:8004) owns datasource registration, schemas, tables, samples.
  - neo4j-text2sql (:8020) is the better source for *column* detail, because
    data-fabric has no Neo4j-backed column endpoint — only a MindsDB DESCRIBE
    passthrough, which we keep as the fallback.

Ontology Studio never connects to the platform Neo4j and never holds database
credentials; it refers to a datasource by name only.

Failure policy: internal helpers raise `CatalogUnavailable`. Callers that must
not fail (agent tools, REST proxies) wrap them in `safe_call`, which converts
the exception into a degraded payload. The document-driven build flow keeps
working when the data fabric is down.
"""

from __future__ import annotations

import time
from typing import Any, Callable

import httpx

from ...shared.kernel.settings import get_settings


class CatalogUnavailable(Exception):
    """The data fabric catalog could not be reached or returned an error."""


DEGRADED_MESSAGE = "데이터 패브릭에 연결할 수 없습니다."
DISABLED_MESSAGE = "데이터소스 기능이 비활성화되어 있습니다. (DATASOURCE_ENABLED=false)"

# key -> (expires_at_monotonic, value)
_CACHE: dict[tuple, tuple[float, Any]] = {}


def clear_cache() -> None:
    """Drop every cached catalog response (used by tests and by re-extraction)."""

    _CACHE.clear()


def is_enabled() -> bool:
    """Return whether datasource-backed features are switched on."""

    return get_settings().datasource_enabled


def safe_call(fn: Callable[..., Any], *args, **kwargs) -> Any:
    """Run a catalog call, converting outages into a degraded payload.

    Returns the raw result on success, or a dict carrying `degraded: True` so
    tool and REST layers can report the outage without raising.
    """

    if not is_enabled():
        return {"error": DISABLED_MESSAGE, "degraded": True, "disabled": True}
    try:
        return fn(*args, **kwargs)
    except CatalogUnavailable as exc:
        return {"error": DEGRADED_MESSAGE, "degraded": True, "detail": str(exc)}


# ---------------------------------------------------------------------------
# HTTP plumbing
# ---------------------------------------------------------------------------

def _get_json(base_url: str, path: str, params: dict | None = None) -> Any:
    """GET a JSON document, raising CatalogUnavailable on any failure."""

    settings = get_settings()
    url = f"{base_url}{path}"
    try:
        # max_keepalive_connections=0: these services drop idle connections and a
        # reused socket surfaces as a confusing ReadError on the next call.
        with httpx.Client(
            timeout=httpx.Timeout(float(settings.datafabric_timeout_seconds), connect=3.0),
            limits=httpx.Limits(max_keepalive_connections=0),
        ) as client:
            response = client.get(url, params=params or None)
    except httpx.HTTPError as exc:
        raise CatalogUnavailable(f"{url}: {exc}") from exc
    if response.status_code >= 400:
        raise CatalogUnavailable(f"{url}: HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise CatalogUnavailable(f"{url}: 응답이 JSON이 아닙니다") from exc


def _cached(key: tuple, producer: Callable[[], Any]) -> Any:
    """Memoize a catalog read for `datafabric_catalog_ttl_seconds`.

    Only successes are cached — an outage must not be remembered, otherwise a
    transient blip would suppress the catalog for the whole TTL window.
    """

    ttl = get_settings().datafabric_catalog_ttl_seconds
    now = time.monotonic()
    hit = _CACHE.get(key)
    if hit and hit[0] > now:
        return hit[1]
    value = producer()
    _CACHE[key] = (now + ttl, value)
    return value


def _fabric_url() -> str:
    return get_settings().datafabric_base_url


def _text2sql_url() -> str:
    return get_settings().text2sql_base_url


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------

def _as_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return bool(value)


def _normalize_column(raw: dict) -> dict:
    """Flatten one column record into a single shape.

    This is the ONLY place that absorbs the known property-name drift between
    the two writers. Do not re-solve it at call sites:

        data-fabric writes      text2sql reads/writes
        ------------------      ---------------------
        type                    dtype
        primary_key             is_primary_key
        datasource              db

    Everything downstream (binding validation, property sync, the UI mapping
    grid) sees `{name, type, nullable, primary_key, description}`.
    """

    name = raw.get("name") or raw.get("column_name") or raw.get("column") or ""
    dtype = raw.get("type") or raw.get("dtype") or raw.get("data_type") or ""
    primary_key = raw.get("primary_key")
    if primary_key is None:
        primary_key = raw.get("is_primary_key")
    return {
        "name": str(name),
        "type": str(dtype),
        "nullable": _as_bool(raw.get("nullable"), True),
        "primary_key": _as_bool(primary_key, False),
        "description": str(raw.get("description") or raw.get("comment") or ""),
    }


def _normalize_datasource(raw: dict) -> dict:
    name = raw.get("name") or raw.get("datasource") or raw.get("db") or ""
    return {
        "name": str(name),
        "engine": str(raw.get("engine") or raw.get("type") or ""),
        "display_name": str(raw.get("display_name") or name),
        "database": str(raw.get("database") or raw.get("db") or ""),
    }


def _unwrap(payload: Any, *keys: str) -> list[dict]:
    """Pull a list out of a response that may be bare or wrapped in a key."""

    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in keys:
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


# ---------------------------------------------------------------------------
# Catalog reads
# ---------------------------------------------------------------------------

def list_datasources(source: str = "neo4j") -> list[dict]:
    """Return every registered datasource."""

    def produce() -> list[dict]:
        payload = _get_json(_fabric_url(), "/api/datasources", {"source": source})
        return [_normalize_datasource(item) for item in _unwrap(payload, "datasources", "items")]

    return _cached(("datasources", source), produce)


def get_datasource(name: str) -> dict:
    """Return one datasource's registration detail."""

    def produce() -> dict:
        payload = _get_json(_fabric_url(), f"/api/datasources/{name}")
        return _normalize_datasource(payload if isinstance(payload, dict) else {})

    return _cached(("datasource", name), produce)


def datasource_health(name: str) -> dict:
    """Probe one datasource's reachability. Never cached."""

    payload = _get_json(_fabric_url(), f"/api/datasources/{name}/health")
    return payload if isinstance(payload, dict) else {"status": "unknown"}


def fabric_health() -> dict:
    """Report whether the catalog itself is reachable."""

    base_url = _fabric_url()
    if not is_enabled():
        return {"available": False, "base_url": base_url, "error": DISABLED_MESSAGE}
    try:
        list_datasources()
    except CatalogUnavailable as exc:
        return {"available": False, "base_url": base_url, "error": str(exc)}
    return {"available": True, "base_url": base_url, "error": ""}


def list_source_schemas(datasource: str) -> list[dict]:
    """Return the DB schemas inside a datasource."""

    def produce() -> list[dict]:
        payload = _get_json(_fabric_url(), f"/api/datasources/{datasource}/schemas")
        return [
            {
                "name": str(item.get("name") or ""),
                "description": str(item.get("description") or ""),
                "table_count": int(item.get("table_count") or 0),
            }
            for item in _unwrap(payload, "schemas", "items")
        ]

    return _cached(("schemas", datasource), produce)


def list_tables(datasource: str, schema: str = "", source: str = "neo4j") -> list[dict]:
    """Return the tables inside a datasource (optionally one schema)."""

    def produce() -> list[dict]:
        params = {"source": source}
        if schema:
            params["schema"] = schema
        payload = _get_json(_fabric_url(), f"/api/datasources/{datasource}/tables", params)
        return [
            {
                "name": str(item.get("name") or ""),
                "schema": str(item.get("schema") or schema),
                "description": str(item.get("description") or ""),
                "column_count": int(item.get("column_count") or 0),
            }
            for item in _unwrap(payload, "tables", "items")
        ]

    return _cached(("tables", datasource, schema, source), produce)


def list_columns(datasource: str, table: str, schema: str = "") -> list[dict]:
    """Return one table's columns.

    Two-source strategy: text2sql's Neo4j-backed /meta endpoint first (richer
    descriptions, and the same graph the SQL planner sees), MindsDB DESCRIBE
    via data-fabric as the fallback.
    """

    def produce() -> list[dict]:
        # 1) text2sql /meta — note `datasource` is a REQUIRED query param there.
        try:
            params = {"datasource": datasource}
            if schema:
                params["schema"] = schema
            payload = _get_json(
                _text2sql_url(),
                f"/text2sql/meta/tables/{table}/columns",
                params,
            )
            columns = _unwrap(payload, "columns", "items")
            if columns:
                return [_normalize_column(item) for item in columns]
        except CatalogUnavailable:
            pass
        # 2) data-fabric MindsDB DESCRIBE.
        payload = _get_json(
            _fabric_url(),
            f"/api/datasources/{datasource}/tables/{table}/schema",
            {"source": "mindsdb"},
        )
        return [_normalize_column(item) for item in _unwrap(payload, "columns", "schema", "items")]

    return _cached(("columns", datasource, schema, table), produce)


def sample_rows(datasource: str, table: str, limit: int = 10) -> dict:
    """Return a handful of real rows so a mapping can be sanity-checked."""

    def produce() -> dict:
        payload = _get_json(
            _fabric_url(),
            f"/api/datasources/{datasource}/tables/{table}/sample",
            {"limit": max(1, min(int(limit), 50))},
        )
        if not isinstance(payload, dict):
            return {"columns": [], "rows": []}
        rows = payload.get("rows") or payload.get("data") or []
        columns = payload.get("columns") or []
        return {"columns": list(columns), "rows": list(rows)}

    return _cached(("sample", datasource, table, limit), produce)


def column_names(datasource: str, table: str, schema: str = "") -> set[str]:
    """Return the table's column names, or an empty set when unknown.

    Used as the allowlist for identifier parameters and binding validation.
    Callers must treat an empty set as "unverified", not as "no columns".
    """

    try:
        return {column["name"] for column in list_columns(datasource, table, schema) if column["name"]}
    except CatalogUnavailable:
        return set()
