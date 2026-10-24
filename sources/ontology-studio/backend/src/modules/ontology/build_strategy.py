"""Which ontology build strategy fits the inputs the user actually supplied.

Three strategies can produce an ontology, and they need different things:

    doc_reverse_bind   documents + datasource   extract entities from the
                       (strategy 1)             documents, then search the
                                                catalog backwards for the table
                                                that holds their values
    causal_discovery   intent + datasource      no document says what the model
                       (strategy 2)             is; statistics over the data
                                                propose what influences what
    catalog_schema     datasource               the tables already are the
                       (strategy 3)             model; map foreign keys straight
                                                across. Already implemented in
                                                schema_ontology.py

Adding strategies adds ways to choose wrongly, so the recommendation is part of
the feature: pick a default from the inputs, say why, and say why the others are
unavailable. It is a recommendation, not a gate -- anything in `available` can
be chosen.

Everything here is a pure function. `timeseries_ready` is computed by the caller
(see `check_timeseries_ready`) and passed in, so the decision table itself needs
no services running and is fully testable.
"""

from __future__ import annotations

from typing import Any

DOC_REVERSE_BIND = "doc_reverse_bind"
CAUSAL_DISCOVERY = "causal_discovery"
CATALOG_SCHEMA = "catalog_schema"
DOCUMENT_ONLY = "document_only"
NONE = "none"

# Mirrors causal_analysis.py: VAR needs enough observations to fit `max_lag`
# lags plus slack. Below this the existing engine only warns and carries on,
# which lets bogus edges through -- here it is a refusal instead.
_MIN_ROWS_SLACK = 10

_NUMERIC_TYPES = frozenset({"integer", "float"})


def minimum_rows(max_lag: int) -> int:
    """Rows needed before a lagged causal test means anything."""

    return max(0, int(max_lag)) * 2 + _MIN_ROWS_SLACK


def check_timeseries_ready(catalog: dict, max_lag: int = 2) -> dict:
    """Decide whether the catalog could support causal discovery at all.

    Checked against catalog metadata *before* fetching any rows, because two of
    the three preconditions (no time axis, too few numeric variables) are
    knowable for free and there is no point pulling data to discover them.

    Row count is the one precondition this cannot answer -- it needs the actual
    query -- so `rows_checked` stays False here and the orchestration re-checks
    after fetching.
    """

    tables = catalog.get("tables") or []
    time_columns: list[str] = []
    numeric_columns: list[str] = []

    for table in tables:
        for column in table.get("columns") or []:
            prop_type = column.get("type") or ""
            qualified = f"{table.get('name', '')}.{column.get('name', '')}"
            if prop_type == "date":
                time_columns.append(qualified)
            elif prop_type in _NUMERIC_TYPES:
                numeric_columns.append(qualified)

    if not time_columns:
        return {
            "ready": False,
            "reason": "no_time_column",
            "detail": (
                f"시간축 컬럼이 없습니다. 테이블 {len(tables)}개를 검사했습니다. "
                "Granger 인과 검정은 시차가 필요하므로 시간축 없이는 불가능합니다."
            ),
            "time_columns": [],
            "numeric_columns": numeric_columns,
            "required_rows": minimum_rows(max_lag),
            "rows_checked": False,
        }

    if len(numeric_columns) < 2:
        return {
            "ready": False,
            "reason": "insufficient_variables",
            "detail": (
                f"수치 변수가 {len(numeric_columns)}개입니다. 최소 2개가 필요합니다."
            ),
            "time_columns": time_columns,
            "numeric_columns": numeric_columns,
            "required_rows": minimum_rows(max_lag),
            "rows_checked": False,
        }

    return {
        "ready": True,
        "reason": "",
        "detail": "",
        "time_columns": time_columns,
        "numeric_columns": numeric_columns,
        "required_rows": minimum_rows(max_lag),
        "rows_checked": False,
    }


def check_row_count(actual_rows: int, max_lag: int = 2) -> dict:
    """The precondition that only shows up after the rows are in hand."""

    required = minimum_rows(max_lag)
    if actual_rows < required:
        return {
            "ready": False,
            "reason": "insufficient_rows",
            "detail": (
                f"행이 {actual_rows}개입니다. max_lag={max_lag} 에서는 최소 "
                f"{required}개가 필요합니다."
            ),
            "required_rows": required,
            "actual_rows": actual_rows,
        }
    return {
        "ready": True, "reason": "", "detail": "",
        "required_rows": required, "actual_rows": actual_rows,
    }


def _unavailable(
    has_documents: bool,
    has_datasource: bool,
    has_intent: bool,
    timeseries_ready: bool,
    timeseries_reason: str = "",
) -> list[dict[str, str]]:
    """Why each strategy the user cannot pick is out of reach.

    Reasons are specific because the remedies differ: a missing intent is a
    text box to fill, a missing time axis is a data problem, and an unreachable
    statistics service is a process to start. Collapsing them into "unavailable"
    would leave the user with no next step.
    """

    out: list[dict[str, str]] = []

    if not (has_documents and has_datasource):
        missing = []
        if not has_documents:
            missing.append("문서가 없습니다")
        if not has_datasource:
            missing.append("데이터소스가 없습니다")
        out.append({"strategy": DOC_REVERSE_BIND, "reason": " / ".join(missing)})

    if not (has_datasource and has_intent and timeseries_ready):
        if not has_datasource:
            reason = "데이터소스가 없습니다"
        elif not has_intent:
            reason = "인텐트가 없습니다"
        else:
            reason = timeseries_reason or "시계열 전제를 충족하지 않습니다"
        out.append({"strategy": CAUSAL_DISCOVERY, "reason": reason})

    if not has_datasource:
        out.append({"strategy": CATALOG_SCHEMA, "reason": "데이터소스가 없습니다"})

    return out


def recommend(
    has_documents: bool = False,
    has_datasource: bool = False,
    has_intent: bool = False,
    timeseries_ready: bool = False,
    timeseries_reason: str = "",
) -> dict[str, Any]:
    """Pick a strategy from the input combination. Deterministic.

    `timeseries_reason` is carried through rather than recomputed so the
    "unavailable" text can distinguish a data problem from a service problem.
    """

    has_documents = bool(has_documents)
    has_datasource = bool(has_datasource)
    has_intent = bool(has_intent)
    timeseries_ready = bool(timeseries_ready)

    if has_documents and has_datasource:
        recommended = DOC_REVERSE_BIND
        reason = (
            "문서와 데이터소스가 함께 있습니다. 문서가 정의한 엔티티에 "
            "데이터소스를 역으로 찾아 바인딩합니다."
        )
    elif has_datasource and has_intent and timeseries_ready:
        recommended = CAUSAL_DISCOVERY
        reason = (
            "문서가 없고 인텐트가 있습니다. 데이터에서 인과 구조를 발견해 "
            "가설 관계로 만듭니다."
        )
    elif has_datasource:
        recommended = CATALOG_SCHEMA
        reason = (
            "카탈로그 구조만으로 결정적으로 생성합니다. LLM 호출이 없습니다."
            if not has_intent
            else (
                "인텐트가 있으나 인과 발견의 시계열 전제를 충족하지 않습니다. "
                "카탈로그 구조로 생성합니다."
            )
        )
    elif has_documents:
        recommended = DOCUMENT_ONLY
        reason = (
            "바인딩할 데이터소스가 없습니다. 기존 문서 기반 경로로 "
            "인스턴스를 적재합니다."
        )
    else:
        recommended = NONE
        reason = "문서도 데이터소스도 없습니다. 최소한 하나가 필요합니다."

    available = []
    if has_documents and has_datasource:
        available.append(DOC_REVERSE_BIND)
    if has_datasource and has_intent and timeseries_ready:
        available.append(CAUSAL_DISCOVERY)
    if has_datasource:
        available.append(CATALOG_SCHEMA)
    if has_documents:
        available.append(DOCUMENT_ONLY)

    return {
        "inputs": {
            "has_documents": has_documents,
            "has_datasource": has_datasource,
            "has_intent": has_intent,
            "timeseries_ready": timeseries_ready,
        },
        "recommended": recommended,
        "reason": reason,
        "available": available,
        "unavailable": _unavailable(
            has_documents, has_datasource, has_intent,
            timeseries_ready, timeseries_reason,
        ),
    }
