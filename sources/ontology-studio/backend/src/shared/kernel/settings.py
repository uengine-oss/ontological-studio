"""Runtime settings shared across backend modules."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv


load_dotenv()


_REPO_ROOT = Path(__file__).resolve().parents[4]


@dataclass(frozen=True)
class Settings:
    """Application settings loaded from environment variables."""

    sandbox_backend: str
    agent_backend: str
    external_agent_id: str
    local_sandbox_root: str
    container_name: str
    sandbox_workdir: str
    major_model: str
    major_model_reasoning_effort: str
    minor_model: str
    minor_model_reasoning_effort: str
    ocr_model: str
    ocr_model_reasoning_effort: str
    ocr_embedding_model: str
    use_ocr_cache: bool
    openai_base_url: str
    openai_api_key: str
    backend_host: str
    backend_port: int
    neo4j_uri: str
    neo4j_user: str
    neo4j_password: str
    #: 그래프 이름. Neo4j 에서는 데이터베이스, ontological-db 에서는 **그래프**를 고른다.
    #: 비워 두면 서버 기본값을 쓴다 — 두 백엔드 모두에서 그 동작이 맞다.
    neo4j_database: str
    ollama_base_url: str
    ollama_embedding_model: str
    embedding_chunk_max_tokens: int
    mcp_transport: str
    mcp_host: str
    mcp_port: int
    mcp_max_results: int
    mcp_max_excerpt_chars: int
    mcp_allow_datasource_expansion: bool
    #: 답변 모드가 표준 MCP 표면을 경유하는가 (spec 012). 기본 켜짐. 끄면 프로세스 안의
    #: 파이썬 도구로 돌아간다 — 계약이 갈라지므로 임시 탈출구로만 쓴다.
    answer_tools_via_mcp: bool
    datasource_enabled: bool
    datafabric_base_url: str
    datafabric_timeout_seconds: int
    datafabric_catalog_ttl_seconds: int
    text2sql_base_url: str
    text2sql_timeout_seconds: int
    text2sql_react_timeout_seconds: int
    datasource_max_rows: int
    datasource_agent_row_preview: int
    datasource_nl_fallback_enabled: bool
    domain_layer_base_url: str
    domain_layer_timeout_seconds: int


def _env_bool(name: str, default: bool) -> bool:
    """Parse a boolean-like environment variable."""

    raw_value = os.environ.get(name)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


def _strip_trailing_slash(raw: str) -> str:
    """Normalize a base URL so callers can always append '/path'."""

    return raw.strip().rstrip("/")


def _text2sql_origin(raw: str) -> str:
    """Return the text2sql ORIGIN, tolerating a '/text2sql' suffix.

    The platform's shared .env already defines TEXT2SQL_BASE_URL *including*
    the router prefix (``http://host:8020/text2sql``) because other services
    append bare paths to it, while TEXT2SQL_URL/TEXT2SQL_API_URL hold the bare
    origin. We build full paths ourselves (``/text2sql/direct-sql``), so accept
    either form rather than making the operator keep a second, near-identical
    variable in sync — getting it wrong yields a 404 that looks like "the
    catalog has no columns".
    """

    base = _strip_trailing_slash(raw)
    if base.endswith("/text2sql"):
        base = base[: -len("/text2sql")]
    return base


def _origin_without_router_prefix(raw: str, prefix: str) -> str:
    """Return an ORIGIN, tolerating a router prefix already being present.

    Same hazard as `_text2sql_origin`, generalized: whether an operator writes
    ``http://host:8001`` or ``http://host:8001/whatif`` we build the full path
    ourselves, so both have to normalize to the origin. Appending blindly gives
    ``/whatif/whatif/...`` -- a 404 that surfaces as a silent fallback rather
    than an error, which is how the text2sql version of this bug hid.
    """

    base = _strip_trailing_slash(raw)
    suffix = "/" + prefix.strip("/")
    if base.endswith(suffix):
        base = base[: -len(suffix)]
    return base


def get_session_db_path() -> Path:
    """Return the SQLite file that stores conversation history and checkpoints.

    Defaults to ``<repo>/backend/data/sessions.db``, which is right for a source
    checkout and for the container image. It is wrong for a packaged desktop
    build: there the sources live inside a signed, read-only application bundle,
    so a write there either fails or invalidates the signature. ``SESSION_DB_PATH``
    lets the shell point this at the user's data directory instead.

    Resolved here rather than in each consumer: two modules open this file
    (``agent_session.service`` for the LangGraph checkpointer and
    ``agent_session.session_store`` for history), and two copies of the same
    path logic is exactly the divergence the platform contract warns about.
    """

    raw = os.environ.get("SESSION_DB_PATH", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return _REPO_ROOT / "backend" / "data" / "sessions.db"


def get_local_sandbox_root() -> Path:
    """Return the absolute host directory used by the local sandbox backend."""

    raw = os.environ.get("LOCAL_SANDBOX_ROOT", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return _REPO_ROOT / ".cache" / "sandbox"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""

    return Settings(
        sandbox_backend=os.environ.get("SANDBOX_BACKEND", "docker").strip().lower() or "docker",
        agent_backend=os.environ.get("AGENT_BACKEND", "deepagents").strip().lower() or "deepagents",
        external_agent_id=os.environ.get("EXTERNAL_AGENT_ID", "claude-code").strip() or "claude-code",
        local_sandbox_root=str(get_local_sandbox_root()),
        container_name=os.environ.get("CONTAINER_NAME", "deepagents-sandbox"),
        sandbox_workdir=os.environ.get("SANDBOX_WORKDIR", "/workspace"),
        major_model=os.environ.get("MAJOR_MODEL", "openai:gpt-5.4-2026-03-05"),
        major_model_reasoning_effort=os.environ.get(
            "MAJOR_MODEL_REASONING_EFFORT",
            "medium",
        ),
        minor_model=os.environ.get("MINOR_MODEL", "gpt-5.4-mini-2026-03-17"),
        minor_model_reasoning_effort=os.environ.get(
            "MINOR_MODEL_REASONING_EFFORT",
            "medium",
        ),
        ocr_model=os.environ.get("OCR_MODEL", "gpt-5.4-mini-2026-03-17"),
        ocr_model_reasoning_effort=os.environ.get(
            "OCR_MODEL_REASONING_EFFORT",
            "none",
        ),
        ocr_embedding_model=os.environ.get(
            "OCR_EMBEDDING_MODEL",
            "openai:text-embedding-3-small",
        ),
        use_ocr_cache=_env_bool("USE_OCR_CACHE", False),
        openai_base_url=os.environ.get("OPENAI_BASE_URL", ""),
        openai_api_key=os.environ.get("OPENAI_API_KEY", ""),
        backend_host=os.environ.get("BACKEND_HOST", "0.0.0.0"),
        backend_port=int(os.environ.get("BACKEND_PORT", "8000")),
        neo4j_uri=os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
        neo4j_user=os.environ.get("NEO4J_USER", "neo4j"),
        neo4j_password=os.environ.get("NEO4J_PASSWORD", ""),
        neo4j_database=os.environ.get("NEO4J_DATABASE", "").strip(),
        ollama_base_url=os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
        ollama_embedding_model=os.environ.get("OLLAMA_EMBEDDING_MODEL", "qwen3-embedding"),
        embedding_chunk_max_tokens=int(os.environ.get("EMBEDDING_CHUNK_MAX_TOKENS", "1000")),
        mcp_transport=os.environ.get("MCP_TRANSPORT", "stdio").strip().lower() or "stdio",
        mcp_host=os.environ.get("MCP_HOST", "0.0.0.0"),
        mcp_port=int(os.environ.get("MCP_PORT", "8100")),
        mcp_max_results=int(os.environ.get("MCP_MAX_RESULTS", "20")),
        mcp_max_excerpt_chars=int(os.environ.get("MCP_MAX_EXCERPT_CHARS", "500")),
        mcp_allow_datasource_expansion=_env_bool("MCP_ALLOW_DATASOURCE_EXPANSION", False),
        answer_tools_via_mcp=_env_bool("ANSWER_TOOLS_VIA_MCP", True),
        datasource_enabled=_env_bool("DATASOURCE_ENABLED", True),
        datafabric_base_url=_strip_trailing_slash(
            os.environ.get("DATAFABRIC_BASE_URL", "http://localhost:8004"),
        ),
        datafabric_timeout_seconds=int(os.environ.get("DATAFABRIC_TIMEOUT_SECONDS", "20")),
        datafabric_catalog_ttl_seconds=int(
            os.environ.get("DATAFABRIC_CATALOG_TTL_SECONDS", "300"),
        ),
        # 127.0.0.1 rather than localhost: localhost may resolve to ::1 first and the
        # text2sql service binds IPv4 only, which surfaces as an httpx ReadError.
        text2sql_base_url=_text2sql_origin(
            os.environ.get("TEXT2SQL_BASE_URL", "http://127.0.0.1:8020"),
        ),
        text2sql_timeout_seconds=int(os.environ.get("TEXT2SQL_TIMEOUT_SECONDS", "60")),
        text2sql_react_timeout_seconds=int(
            os.environ.get("TEXT2SQL_REACT_TIMEOUT_SECONDS", "180"),
        ),
        # MindsDB drops connections around LIMIT 1000; 500 is the safe ceiling.
        datasource_max_rows=int(os.environ.get("DATASOURCE_MAX_ROWS", "500")),
        datasource_agent_row_preview=int(os.environ.get("DATASOURCE_AGENT_ROW_PREVIEW", "30")),
        datasource_nl_fallback_enabled=_env_bool("DATASOURCE_NL_FALLBACK_ENABLED", True),
        # domain-layer hosts the statistics engine for causal discovery. Never
        # the api-gateway (9000): its 30s response timeout cuts off analyses.
        domain_layer_base_url=_origin_without_router_prefix(
            os.environ.get("DOMAIN_LAYER_URL")
            or os.environ.get("WHATIF_API_URL")
            or "http://127.0.0.1:8001",
            "whatif",
        ),
        domain_layer_timeout_seconds=int(
            os.environ.get("DOMAIN_LAYER_TIMEOUT_SECONDS", "120"),
        ),
    )
