"""Typed SQL parameter binding and execution against the data fabric.

This module is the first of three defence lines:

    [1] this binder (client side)  -> typed literal rendering, table scope, LIMIT
    [2] text2sql SQLGuard (server) -> SELECT-only, forbidden keywords, join depth
    [3] MindsDB                    -> row caps and timeouts

The binder deliberately does NOT follow the pattern used elsewhere in the
platform (`value.replace("'", "''")` then string-concatenate). Escaping is a
weak defence: it depends on getting backslashes, comment sequences and unicode
quote variants right, and one slip is an injection. Instead every parameter is
rendered *by type* — an `integer` is coerced with `int()` so injection is
structurally impossible, and a `string` carrying a quote is **rejected**, not
escaped. Values that legitimately contain a quote must opt into
`escaped_string`, which is the only place doubling happens and is greppable in
review.

Execution always goes through neo4j-text2sql, never straight to the source
database and never through api-gateway (whose 30s response timeout cuts off
long fetches).
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from typing import Any

import httpx

from ...shared.kernel.settings import get_settings

logger = logging.getLogger(__name__)


class SqlBindError(Exception):
    """A template, parameter, or value failed validation. Nothing was executed."""


BASE_FILTER_MARKER = "__base_filter__"

_PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_TABLE_REF_PATTERN = re.compile(
    r"\b(?:FROM|JOIN)\s+([`\"\w.]+)",
    re.IGNORECASE,
)

# Mirrors neo4j-text2sql's SQLGuard so the agent gets a fast local error in
# Korean instead of a confusing server-side rejection. Advisory only —
# SQLGuard remains authoritative.
_FORBIDDEN_SQL_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|GRANT|REVOKE|"
    r"REPLACE|MERGE|CALL|EXEC|EXECUTE|COPY|LOAD)\b",
    re.IGNORECASE,
)

# Characters that let a value escape its literal or start a new statement.
_DANGEROUS_CHARS = {
    "'": "작은따옴표(')",
    '"': '큰따옴표(")',
    "`": "백틱(`)",
    ";": "세미콜론(;)",
    "\\": "백슬래시(\\)",
}
_DANGEROUS_SEQUENCES = {
    "--": "SQL 주석(--)",
    "/*": "블록 주석 시작(/*)",
    "*/": "블록 주석 종료(*/)",
}

_ALLOWED_CONDITION_OPS = {
    "=", "!=", "<>", ">", ">=", "<", "<=",
    "IN", "NOT IN", "LIKE", "NOT LIKE", "BETWEEN",
    "IS NULL", "IS NOT NULL",
}
_NULLARY_CONDITION_OPS = {"IS NULL", "IS NOT NULL"}

_LIST_ELEMENT_CAP = 200
_DEFAULT_STRING_MAX_LENGTH = 200

SUPPORTED_PARAM_TYPES = {
    "integer",
    "float",
    "boolean",
    "date",
    "datetime",
    "enum",
    "identifier",
    "string",
    "escaped_string",
    "string_list",
    "integer_list",
}


# ---------------------------------------------------------------------------
# Value rendering — one function per type, no generic "escape" path
# ---------------------------------------------------------------------------

def _reject_dangerous(value: str, *, allow_single_quote: bool = False) -> None:
    """Raise if the value could break out of a SQL string literal."""

    for char, label in _DANGEROUS_CHARS.items():
        if char == "'" and allow_single_quote:
            continue
        if char in value:
            raise SqlBindError(f"값에 허용되지 않는 문자가 있습니다: {label}. 값: {value!r}")
    for sequence, label in _DANGEROUS_SEQUENCES.items():
        if sequence in value:
            raise SqlBindError(f"값에 허용되지 않는 문자열이 있습니다: {label}. 값: {value!r}")
    for char in value:
        if ord(char) < 0x20 or ord(char) == 0x7F:
            raise SqlBindError(f"값에 제어문자가 포함되어 있습니다. 값: {value!r}")


def _render_integer(value: Any) -> str:
    try:
        if isinstance(value, bool):
            raise ValueError("boolean is not an integer")
        return str(int(str(value).strip()))
    except (TypeError, ValueError) as exc:
        raise SqlBindError(f"정수로 변환할 수 없는 값입니다: {value!r}") from exc


def _render_float(value: Any) -> str:
    try:
        if isinstance(value, bool):
            raise ValueError("boolean is not a float")
        return repr(float(str(value).strip()))
    except (TypeError, ValueError) as exc:
        raise SqlBindError(f"숫자로 변환할 수 없는 값입니다: {value!r}") from exc


def _render_boolean(value: Any) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "y"}:
        return "TRUE"
    if text in {"false", "0", "no", "n"}:
        return "FALSE"
    raise SqlBindError(f"참/거짓으로 해석할 수 없는 값입니다: {value!r}")


def _render_date(value: Any) -> str:
    if isinstance(value, datetime):
        return f"'{value.date().isoformat()}'"
    if isinstance(value, date):
        return f"'{value.isoformat()}'"
    text = str(value).strip()
    try:
        parsed = date.fromisoformat(text[:10])
    except ValueError as exc:
        raise SqlBindError(f"날짜 형식(YYYY-MM-DD)이 아닙니다: {value!r}") from exc
    return f"'{parsed.isoformat()}'"


def _render_datetime(value: Any) -> str:
    if isinstance(value, datetime):
        return f"'{value.isoformat(sep=' ', timespec='seconds')}'"
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise SqlBindError(f"일시 형식(ISO 8601)이 아닙니다: {value!r}") from exc
    return f"'{parsed.isoformat(sep=' ', timespec='seconds')}'"


def _render_enum(value: Any, spec: dict) -> str:
    allowed = [str(item) for item in (spec.get("enum") or [])]
    if not allowed:
        raise SqlBindError(
            f"enum 파라미터 '{spec.get('name')}'에 허용 값 목록(enum)이 선언되지 않았습니다."
        )
    text = str(value)
    if text not in allowed:
        raise SqlBindError(
            f"허용되지 않은 값입니다: {value!r}. 허용 값: {', '.join(allowed)}"
        )
    return f"'{text}'"


def _render_identifier(value: Any, spec: dict) -> str:
    text = str(value).strip()
    if not _IDENTIFIER_PATTERN.match(text):
        raise SqlBindError(f"식별자 형식이 아닙니다(영문/숫자/밑줄만 허용): {value!r}")
    allowed = spec.get("allowed")
    if allowed and text not in {str(item) for item in allowed}:
        raise SqlBindError(
            f"허용되지 않은 컬럼입니다: {text}. 허용: {', '.join(str(a) for a in allowed)}"
        )
    return text


def _render_string(value: Any, spec: dict) -> str:
    text = str(value)
    max_length = int(spec.get("max_length") or _DEFAULT_STRING_MAX_LENGTH)
    if len(text) > max_length:
        raise SqlBindError(f"값이 최대 길이({max_length}자)를 초과했습니다.")
    _reject_dangerous(text)
    return f"'{text}'"


def _render_escaped_string(value: Any, spec: dict) -> str:
    """The ONLY place quote doubling happens — an explicit opt-in, not a default."""

    text = str(value)
    max_length = int(spec.get("max_length") or _DEFAULT_STRING_MAX_LENGTH)
    if len(text) > max_length:
        raise SqlBindError(f"값이 최대 길이({max_length}자)를 초과했습니다.")
    _reject_dangerous(text, allow_single_quote=True)
    return "'" + text.replace("'", "''") + "'"


def _render_list(value: Any, spec: dict, element_type: str) -> str:
    if isinstance(value, str):
        raise SqlBindError(f"목록 파라미터 '{spec.get('name')}'에는 배열을 전달해야 합니다.")
    try:
        items = list(value)
    except TypeError as exc:
        raise SqlBindError(f"목록으로 해석할 수 없는 값입니다: {value!r}") from exc
    if not items:
        raise SqlBindError(f"목록 파라미터 '{spec.get('name')}'가 비어 있습니다.")
    if len(items) > _LIST_ELEMENT_CAP:
        raise SqlBindError(f"목록 원소가 너무 많습니다(최대 {_LIST_ELEMENT_CAP}개).")
    element_spec = {**spec, "type": element_type}
    return ", ".join(render_value(item, element_spec) for item in items)


def render_value(value: Any, spec: dict) -> str:
    """Render one value as a SQL literal according to its declared type."""

    param_type = str(spec.get("type") or "string").strip().lower()
    if param_type not in SUPPORTED_PARAM_TYPES:
        raise SqlBindError(
            f"지원하지 않는 파라미터 타입입니다: {param_type}. "
            f"허용: {', '.join(sorted(SUPPORTED_PARAM_TYPES))}"
        )
    if value is None:
        raise SqlBindError(f"파라미터 '{spec.get('name')}'의 값이 없습니다.")

    if param_type == "integer":
        return _render_integer(value)
    if param_type == "float":
        return _render_float(value)
    if param_type == "boolean":
        return _render_boolean(value)
    if param_type == "date":
        return _render_date(value)
    if param_type == "datetime":
        return _render_datetime(value)
    if param_type == "enum":
        return _render_enum(value, spec)
    if param_type == "identifier":
        return _render_identifier(value, spec)
    if param_type == "escaped_string":
        return _render_escaped_string(value, spec)
    if param_type == "string_list":
        return _render_list(value, spec, "string")
    if param_type == "integer_list":
        return _render_list(value, spec, "integer")
    return _render_string(value, spec)


# ---------------------------------------------------------------------------
# Base conditions
# ---------------------------------------------------------------------------

def compile_base_conditions(binding: dict) -> str:
    """Compile a binding's always-on conditions into a SQL boolean expression.

    Returns `1=1` when there are none, so a template can always contain the
    marker without special-casing.
    """

    conditions = binding.get("base_conditions") or []
    if not conditions:
        return "1=1"

    parts: list[str] = []
    for condition in conditions:
        column = str(condition.get("column") or "").strip()
        if not _IDENTIFIER_PATTERN.match(column):
            raise SqlBindError(f"조회조건의 컬럼명이 올바르지 않습니다: {column!r}")
        op = str(condition.get("op") or "=").strip().upper()
        if op not in _ALLOWED_CONDITION_OPS:
            raise SqlBindError(
                f"허용되지 않은 조회조건 연산자입니다: {op}. "
                f"허용: {', '.join(sorted(_ALLOWED_CONDITION_OPS))}"
            )
        if op in _NULLARY_CONDITION_OPS:
            parts.append(f"{column} {op}")
            continue
        spec = {
            "name": f"base:{column}",
            "type": condition.get("value_type") or "string",
            "max_length": condition.get("max_length"),
            "enum": condition.get("enum"),
        }
        value = condition.get("value")
        if op in {"IN", "NOT IN"}:
            list_type = "integer_list" if spec["type"] in {"integer", "integer_list"} else "string_list"
            rendered = render_value(value, {**spec, "type": list_type})
            parts.append(f"{column} {op} ({rendered})")
        elif op == "BETWEEN":
            if not isinstance(value, (list, tuple)) or len(value) != 2:
                raise SqlBindError(f"BETWEEN 조건에는 값 2개가 필요합니다: {column}")
            low = render_value(value[0], spec)
            high = render_value(value[1], spec)
            parts.append(f"{column} BETWEEN {low} AND {high}")
        else:
            parts.append(f"{column} {op} {render_value(value, spec)}")
    return " AND ".join(parts)


# ---------------------------------------------------------------------------
# SQL inspection
# ---------------------------------------------------------------------------

def _bare_table_name(reference: str) -> str:
    """Reduce `"public"."orders"` / `public.orders` / `orders` to `orders`."""

    cleaned = reference.strip().strip("`\"")
    parts = [part.strip("`\"") for part in cleaned.split(".") if part.strip("`\"")]
    return parts[-1].lower() if parts else ""


def _extract_sql_tables(sql: str) -> set[str]:
    """Return the bare table names referenced by FROM/JOIN clauses."""

    return {
        name
        for name in (_bare_table_name(match) for match in _TABLE_REF_PATTERN.findall(sql or ""))
        if name
    }


def allowed_tables(binding: dict) -> set[str]:
    """Return every table this binding may touch, as bare lowercase names."""

    names = {str(binding.get("table_name") or "").strip().lower()}
    for extra in binding.get("extra_tables") or []:
        if isinstance(extra, dict):
            names.add(str(extra.get("table") or "").strip().lower())
        else:
            names.add(_bare_table_name(str(extra)))
    return {name for name in names if name}


def qualified_tables(binding: dict) -> list[str]:
    """Return `schema.table` strings for prompting and scope hints."""

    def qualify(schema: str, table: str) -> str:
        return f"{schema}.{table}" if schema else table

    result = [
        qualify(
            str(binding.get("source_schema") or ""),
            str(binding.get("table_name") or ""),
        )
    ]
    for extra in binding.get("extra_tables") or []:
        if isinstance(extra, dict):
            result.append(qualify(str(extra.get("schema") or ""), str(extra.get("table") or "")))
    return [item for item in result if item]


def _check_table_scope(sql: str, binding: dict) -> None:
    """Reject SQL that reaches beyond the binding's declared tables."""

    permitted = allowed_tables(binding)
    if not permitted:
        return
    referenced = _extract_sql_tables(sql)
    stray = referenced - permitted
    if stray:
        raise SqlBindError(
            f"바인딩에 선언되지 않은 테이블을 참조합니다: {', '.join(sorted(stray))}. "
            f"허용 테이블: {', '.join(sorted(permitted))}"
        )


def _precheck_sql(sql: str) -> None:
    """Fast local mirror of text2sql's SQLGuard, for a clear Korean error."""

    text = (sql or "").strip()
    if not text:
        raise SqlBindError("SQL이 비어 있습니다.")
    if _FORBIDDEN_SQL_KEYWORDS.search(text):
        raise SqlBindError("조회(SELECT) 이외의 SQL은 실행할 수 없습니다.")
    if ";" in text.rstrip().rstrip(";"):
        raise SqlBindError("여러 문장을 한 번에 실행할 수 없습니다(세미콜론).")
    if "--" in text or "/*" in text:
        raise SqlBindError("SQL 주석(-- 또는 /* */)은 사용할 수 없습니다.")
    head = text.lstrip("( \t\n").upper()
    if not (head.startswith("SELECT") or head.startswith("WITH")):
        raise SqlBindError("SQL은 SELECT 또는 WITH로 시작해야 합니다.")


# ---------------------------------------------------------------------------
# Template validation and binding
# ---------------------------------------------------------------------------

def _spec_index(parameters: list[dict]) -> dict[str, dict]:
    index: dict[str, dict] = {}
    for spec in parameters or []:
        name = str(spec.get("name") or "").strip()
        if not name:
            raise SqlBindError("파라미터에 이름이 없습니다.")
        if not _IDENTIFIER_PATTERN.match(name):
            raise SqlBindError(f"파라미터 이름 형식이 올바르지 않습니다: {name!r}")
        param_type = str(spec.get("type") or "string").strip().lower()
        if param_type not in SUPPORTED_PARAM_TYPES:
            raise SqlBindError(
                f"지원하지 않는 파라미터 타입입니다: {param_type} (파라미터 '{name}')"
            )
        index[name] = spec
    return index


def validate_sql_template(sql_template: str, parameters: list[dict], binding: dict) -> None:
    """Static checks a behavior template must pass before it can be stored."""

    template = (sql_template or "").strip()
    if not template:
        raise SqlBindError("SQL 템플릿이 비어 있습니다.")
    if re.search(r"\bLIMIT\b", template, re.IGNORECASE):
        raise SqlBindError(
            "SQL 템플릿에 LIMIT을 넣을 수 없습니다. 행 수 상한은 시스템이 자동으로 적용합니다."
        )
    if ";" in template:
        raise SqlBindError("SQL 템플릿에 세미콜론(;)을 사용할 수 없습니다.")
    if "--" in template or "/*" in template:
        raise SqlBindError("SQL 템플릿에 주석(-- 또는 /* */)을 사용할 수 없습니다.")
    if _FORBIDDEN_SQL_KEYWORDS.search(template):
        raise SqlBindError("SQL 템플릿은 조회(SELECT)만 포함할 수 있습니다.")

    specs = _spec_index(parameters)
    placeholders = set(_PLACEHOLDER_PATTERN.findall(template))
    unknown = placeholders - set(specs) - {BASE_FILTER_MARKER}
    if unknown:
        raise SqlBindError(
            f"선언되지 않은 파라미터가 템플릿에 있습니다: {', '.join(sorted(unknown))}"
        )

    if (binding.get("base_conditions") or []) and BASE_FILTER_MARKER not in placeholders:
        raise SqlBindError(
            "이 클래스에는 기본 조회조건이 있으므로 SQL 템플릿의 WHERE 절에 "
            "{{__base_filter__}} 마커를 포함해야 합니다."
        )

    _check_table_scope(template, binding)


def bind_sql_template(
    sql_template: str,
    parameters: list[dict],
    args: dict,
    binding: dict,
    limit: int = 0,
    max_rows: int = 0,
) -> str:
    """Render a behavior template into executable SQL.

    The caller never controls LIMIT: the effective cap is the minimum of the
    requested limit, the behavior's own `max_rows`, and `DATASOURCE_MAX_ROWS`.
    """

    specs = _spec_index(parameters)
    args = args or {}
    base_filter = compile_base_conditions(binding)

    def substitute(match: re.Match) -> str:
        name = match.group(1)
        if name == BASE_FILTER_MARKER:
            return base_filter
        spec = specs.get(name)
        if spec is None:
            raise SqlBindError(f"선언되지 않은 파라미터입니다: {name}")
        if name in args and args[name] is not None:
            return render_value(args[name], spec)
        if "default" in spec and spec.get("default") is not None:
            return render_value(spec["default"], spec)
        if spec.get("required", True):
            raise SqlBindError(f"필수 파라미터 값이 없습니다: {name}")
        raise SqlBindError(f"파라미터 '{name}'의 값 또는 기본값이 필요합니다.")

    sql = _PLACEHOLDER_PATTERN.sub(substitute, sql_template or "")

    # Re-check scope at bind time: the binding may have been narrowed after the
    # behavior was created.
    _check_table_scope(sql, binding)
    _precheck_sql(sql)

    return f"{sql.rstrip().rstrip(';')} LIMIT {effective_limit(limit, max_rows)}"


def effective_limit(requested: int = 0, max_rows: int = 0) -> int:
    """Return the row cap actually applied: min(requested, max_rows, global)."""

    ceiling = get_settings().datasource_max_rows
    candidates = [ceiling]
    if max_rows and max_rows > 0:
        candidates.append(int(max_rows))
    if requested and requested > 0:
        candidates.append(int(requested))
    return max(1, min(candidates))


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

def _rows_to_dicts(columns: list, rows: list) -> list[dict]:
    """Zip text2sql's 2D row array into dictionaries keyed by column name."""

    names = [str(column) for column in columns or []]
    result: list[dict] = []
    for row in rows or []:
        if isinstance(row, dict):
            result.append(dict(row))
        elif isinstance(row, (list, tuple)):
            result.append({
                names[index] if index < len(names) else f"col{index}": value
                for index, value in enumerate(row)
            })
    return result


def run_direct_sql(sql: str, datasource: str, max_seconds: int = 0) -> dict:
    """Execute read-only SQL through neo4j-text2sql.

    text2sql owns the DB credentials, enforces SELECT-only via SQLGuard, and
    handles the MindsDB passthrough dialect. We never touch the source DB.
    """

    settings = get_settings()
    if not settings.datasource_enabled:
        return {
            "status": "error",
            "error": "데이터소스 기능이 비활성화되어 있습니다. (DATASOURCE_ENABLED=false)",
            "disabled": True,
            "columns": [],
            "rows": [],
            "row_count": 0,
            "sql": sql,
        }

    timeout_seconds = max_seconds or settings.text2sql_timeout_seconds
    payload = {
        "sql": sql,
        "datasource": datasource,
        "max_sql_seconds": int(timeout_seconds),
        "format_with_ai": False,
    }
    url = f"{settings.text2sql_base_url}/text2sql/direct-sql"

    try:
        with httpx.Client(
            timeout=httpx.Timeout(float(settings.text2sql_timeout_seconds), connect=5.0),
            limits=httpx.Limits(max_keepalive_connections=0),
        ) as client:
            response = client.post(url, json=payload)
    except httpx.HTTPError as exc:
        logger.warning("direct-sql transport failure: %s", exc)
        return {
            "status": "error",
            "error": f"데이터소스 실행 서비스에 연결할 수 없습니다: {exc}",
            "columns": [],
            "rows": [],
            "row_count": 0,
            "sql": sql,
        }

    if response.status_code >= 400:
        return {
            "status": "error",
            "error": f"실행 실패 (HTTP {response.status_code})",
            "columns": [],
            "rows": [],
            "row_count": 0,
            "sql": sql,
        }

    try:
        body = response.json()
    except ValueError:
        return {
            "status": "error",
            "error": "실행 결과를 해석할 수 없습니다.",
            "columns": [],
            "rows": [],
            "row_count": 0,
            "sql": sql,
        }

    if str(body.get("status") or "").lower() not in {"success", "ok"}:
        return {
            "status": "error",
            "error": str(body.get("error_message") or body.get("error") or "알 수 없는 실행 오류"),
            "columns": [],
            "rows": [],
            "row_count": 0,
            "sql": sql,
        }

    columns = list(body.get("columns") or [])
    rows = _rows_to_dicts(columns, body.get("rows") or [])
    row_count = int(body.get("row_count") or len(rows))
    elapsed_ms = int(body.get("execution_time_ms") or 0)
    if elapsed_ms > 20_000:
        logger.warning("slow datasource query (%dms) on %s: %s", elapsed_ms, datasource, sql)
    logger.info("datasource query on %s returned %d rows: %s", datasource, row_count, sql)

    return {
        "status": "ok",
        "columns": columns,
        "rows": rows,
        "row_count": row_count,
        "elapsed_ms": elapsed_ms,
        "truncated": row_count >= settings.datasource_max_rows,
        "sql": sql,
    }


def prepare_adhoc_sql(sql: str, limit: int = 0) -> str:
    """Validate agent-authored SQL and cap its row count.

    The guards are the same ones a behavior template passes (`_precheck_sql`):
    SELECT/WITH only, one statement, no comments. There is no binding to scope
    against here — this path is datasource-scoped by design — so the read-only
    guard plus the row cap are the whole contract.

    LIMIT is appended rather than trusted from the caller: an agent that writes
    its own SQL would otherwise be the only query path that can return the
    entire table into a context window.
    """

    text = (sql or "").strip().rstrip(";").strip()
    _precheck_sql(text)
    if re.search(r"\bLIMIT\b", text, re.IGNORECASE):
        raise SqlBindError(
            "SQL에 LIMIT을 직접 쓰지 마세요. 행 수 상한은 limit 인자로 전달하면 "
            "시스템이 적용합니다."
        )
    return f"{text} LIMIT {effective_limit(limit)}"


#: `WITH name AS (` / `, name AS (` — CTE 이름을 걷어낸다. 이것을 하지 않으면
#: `_extract_sql_tables()` 가 CTE 이름을 테이블로 오인해 "바인딩에 없는 테이블"로 거부한다.
_CTE_NAME_PATTERN = re.compile(
    r"(?:\bWITH\b|,)\s*(?:RECURSIVE\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*(?:\([^)]*\))?\s+AS\s*\(",
    re.IGNORECASE,
)


def _cte_names(sql: str) -> set[str]:
    return {name.lower() for name in _CTE_NAME_PATTERN.findall(sql or "")}


def scope_from_bindings(bindings: list[dict]) -> dict:
    """여러 바인딩을 하나의 합성 바인딩으로 합친다.

    `allowed_tables()` 는 바인딩 하나를 받도록 만들어져 있다. 온톨로지 전체를 스코프로 쓸
    때는 모든 바인딩의 합집합이 필요하므로, 새 검사기를 쓰는 대신 같은 함수가 받아들이는
    모양으로 합쳐서 넘긴다 — 허용 규칙이 두 벌이 되지 않게 한다.
    """

    extra: list[dict] = []
    for binding in bindings:
        table = str(binding.get("table_name") or "").strip()
        if table:
            extra.append({"schema": binding.get("source_schema") or "", "table": table})
        for item in binding.get("extra_tables") or []:
            if isinstance(item, dict):
                extra.append(item)
            else:
                extra.append({"schema": "", "table": str(item)})
    return {"table_name": "", "extra_tables": extra}


def datasource_for_tables(sql: str, bindings: list[dict]) -> str:
    """SQL 이 건드리는 테이블에서 데이터소스를 도출한다.

    호출자가 데이터소스를 고르게 두지 않는 이유: 그러면 바인딩되지 않은 소스로 질의를
    돌릴 수 있고, 테이블 허용목록이 있으나 마나가 된다. 여러 소스가 섞이면 MindsDB 가
    페더레이션해야 하므로 빈 문자열(= mindsdb 직접)을 돌려준다.
    """

    referenced = _extract_sql_tables(sql) - _cte_names(sql)
    sources = {
        str(binding.get("datasource") or "")
        for binding in bindings
        if str(binding.get("table_name") or "").strip().lower() in referenced
    }
    sources.discard("")
    if len(sources) == 1:
        only = sources.pop()
        # MindsDB 뷰에 바인딩된 클래스는 이미 해소돼 있어 소스 라우팅이 필요 없다.
        return "" if only == "mindsdb" else only
    return ""


def prepare_scoped_adhoc_sql(sql: str, bindings: list[dict], limit: int = 0) -> tuple[str, str]:
    """온톨로지에 바인딩된 테이블만 참조하는지 검사하고 실행 준비를 마친다.

    `prepare_adhoc_sql()` 은 독스트링이 밝히듯 "scope 할 바인딩이 없다"는 전제로 만들어져
    테이블 검사를 하지 않는다. 스튜디오 UI 안에서는 그것이 의도였지만, 외부 MCP 클라이언트에
    같은 경로를 열어 주면 카탈로그의 아무 테이블이나 읽을 수 있게 되어 spec 001 FR-018 과
    "필요한 것만 노출한다"는 이 기능의 목적이 함께 깨진다.

    돌려주는 것은 (실행할 SQL, 데이터소스 이름).
    """

    if not bindings:
        raise SqlBindError(
            "발행된 데이터소스 바인딩이 없습니다. 온톨로지를 그래프에 발행한 뒤에 "
            "SQL 조회를 사용할 수 있습니다."
        )

    text = (sql or "").strip().rstrip(";").strip()
    _precheck_sql(text)
    if re.search(r"\bLIMIT\b", text, re.IGNORECASE):
        raise SqlBindError(
            "SQL에 LIMIT을 직접 쓰지 마세요. 행 수 상한은 limit 인자로 전달하면 "
            "시스템이 적용합니다."
        )

    scope = scope_from_bindings(bindings)
    permitted = allowed_tables(scope)
    referenced = _extract_sql_tables(text) - _cte_names(text)
    stray = referenced - permitted
    if stray:
        raise SqlBindError(
            f"온톨로지에 바인딩되지 않은 테이블을 참조합니다: {', '.join(sorted(stray))}. "
            f"허용 테이블: {', '.join(sorted(permitted))}"
        )

    return f"{text} LIMIT {effective_limit(limit)}", datasource_for_tables(text, bindings)


def run_mindsdb_statement(statement: str) -> dict:
    """Execute a non-SELECT MindsDB statement (CREATE/DROP VIEW) via data-fabric.

    text2sql is a read-only surface — its SQLGuard rejects DDL by design, and it
    should stay that way. data-fabric already owns MindsDB write access
    (`POST /api/query`), so view management goes through it rather than
    loosening the query path.
    """

    settings = get_settings()
    if not settings.datasource_enabled:
        return {
            "status": "error",
            "error": "데이터소스 기능이 비활성화되어 있습니다. (DATASOURCE_ENABLED=false)",
            "disabled": True,
        }

    url = f"{settings.datafabric_base_url}/api/query"
    try:
        with httpx.Client(
            timeout=httpx.Timeout(float(settings.datafabric_timeout_seconds), connect=5.0),
            limits=httpx.Limits(max_keepalive_connections=0),
        ) as client:
            response = client.post(url, json={"query": statement})
    except httpx.HTTPError as exc:
        logger.warning("mindsdb statement transport failure: %s", exc)
        return {
            "status": "error",
            "error": f"데이터 패브릭에 연결할 수 없습니다: {exc}",
        }

    if response.status_code >= 400:
        return {"status": "error", "error": f"실행 실패 (HTTP {response.status_code})"}

    try:
        body = response.json()
    except ValueError:
        return {"status": "error", "error": "실행 결과를 해석할 수 없습니다."}

    if body.get("error") or str(body.get("type") or "").lower() == "error":
        return {"status": "error", "error": str(body.get("error") or "알 수 없는 실행 오류")}

    logger.info("mindsdb statement ok: %s", statement)
    return {"status": "ok", "statement": statement}
