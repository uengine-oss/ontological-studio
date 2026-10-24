"""`WidgetSpec` → Cypher(materialized) 또는 SQL(virtual).

두 규칙이 이 파일 전체를 지배한다.

1. **집계는 서버가 한다.** 행을 가져와 평균을 내지 않는다 (AD-3 · 001 FR-028). 워크스루
   시나리오 3 이 실측한 원칙 그대로다 — 3,510행을 끌어오는 대신 DB 에 GROUP BY 를 시켜
   3행을 받았다.
2. **필터 값은 언제나 `params`.** 질의문에 값을 박지 않는다. 성능 때문이 아니라 게이트
   때문이다 — 필터 값이 `Table`·`Column`·`Schema`·`DataSource` 와 같으면
   `_blocked_label_used()` 가 **문자열 비교까지** 막아서 질의가 통째로 거부된다.
   `MATCH (n) WHERE 'DataSource' IN labels(n)` 우회를 막으려고 넣은 방어인데, 평범한
   필터 값에도 걸린다.

그리고 `CALL` 을 쓰지 않는다. 게이트가 쓰기 절로 보고 거부한다 — APOC 도 서브쿼리도 없다.
"""

from __future__ import annotations

import re
from typing import Any

from .models import Filter, ObjectProfile, QueryOutcome, WidgetSpec
from .profile import coerce

#: 상한을 넘길 때 시간 입도를 이 순서로 올린다.
GRAIN_LADDER = ("hour", "day", "week", "month", "quarter", "year")

#: `toString(date)` 앞에서 잘라 쓸 길이. 주는 문자열로 자를 수 없어 월로 승격한다.
_GRAIN_PREFIX = {"year": 4, "month": 7, "day": 10, "hour": 13}

_IDENT = re.compile(r"^[A-Za-z_가-힣][A-Za-z0-9_가-힣]*$")

#: **집계하면 망가지는 위젯들.** 산점도는 점 하나하나가 관측이라 평균을 내면 점 하나가
#: 되고(실제로 55행이 1행이 됐다), 지도는 형상 그 자체가 데이터이며, 표는 원본을 보는
#: 물건이다. 이들은 투영만 하고 GROUP BY 를 걸지 않는다.
RAW_KINDS = frozenset({"table", "scatter", "geo_point", "geo_path", "geo_polygon"})


def is_raw(widget: "WidgetSpec") -> bool:
    return widget.widget_kind in RAW_KINDS


def _raw_columns(widget: "WidgetSpec", profile: "ObjectProfile") -> list[str]:
    """원시 위젯이 가져올 속성. **키를 반드시 포함한다.**

    키가 없으면 그 행이 무엇인지 알 수 없다. 지도 위젯의 차원은 위도·경도뿐이라, 키를
    빼면 점 하나를 클릭해도 "위도 34.05" 라는 선택밖에 만들 수 없다 — 그 값으로는 다른
    위젯에 아무것도 걸리지 않는다. 실제로 그렇게 났다.
    """

    names: list[str] = list(profile.native_key)
    names += list(widget.dimensions)
    names += [m.property for m in widget.measures if m.property != "*"]
    if not names:
        names = [x.name for x in profile.properties[:12]]

    out, seen = [], set()
    for name in names:
        if name in seen or profile.get(name) is None:
            continue
        seen.add(name)
        out.append(name)
    return out[:14]

_CYPHER_OPS = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}


class UnsafeIdentifier(ValueError):
    """속성·클래스 이름이 식별자 형태가 아니다. 질의를 조립하지 않는다."""


def _ident(name: str) -> str:
    """Cypher 용 식별자. 검사만 하고 그대로 쓴다."""

    if not _IDENT.match(name or ""):
        raise UnsafeIdentifier(f"식별자로 쓸 수 없는 이름입니다: {name!r}")
    return name


def _sql_ident(name: str) -> str:
    """SQL 용 식별자. **ASCII 가 아니면 큰따옴표로 감싼다.**

    `_IDENT` 가 한글을 허용하므로 속성 이름이 그대로 SQL 에 나간다. PostgreSQL 은 UTF-8
    식별자를 인용 없이도 받아 주지만 **MySQL 은 거부한다** (`Illegal character '스'`).
    그래서 PostgreSQL 데이터소스만으로 시험하는 동안에는 드러나지 않다가, MySQL 을 붙이는
    순간 위젯이 통째로 빈다 — 실제로 그렇게 났다 (WMS·CRM 을 MySQL 로 분리한 시연).

    MindsDB 는 `"..."` 와 백틱을 모두 받고 두 엔진 모두로 내려보내므로, 표준형인
    큰따옴표를 쓴다. 인용 부호가 이름 안에 들어오는 경우는 `_IDENT` 가 이미 막는다.
    """

    checked = _ident(name)
    return checked if checked.isascii() else f'"{checked}"'


def _agg_expr(agg: str, expr: str) -> str:
    if agg == "count":
        return "count(*)" if expr == "*" else f"count({expr})"
    return f"{agg}({expr})"


def _grain_expr(expr: str, grain: str | None) -> str:
    """시간 입도. `date.truncate` 를 쓰지 않는다 — ontological-db 에 없을 수 있다.

    문자열 앞자리를 자르는 편이 두 백엔드에서 모두 돌고, ISO 8601 이 사전순 = 시간순이라
    정렬도 그대로 맞는다.
    """

    if not grain or grain not in _GRAIN_PREFIX:
        return expr
    return f"substring(toString({expr}), 0, {_GRAIN_PREFIX[grain]})"


# ---------------------------------------------------------------------------
# Cypher (materialized)
# ---------------------------------------------------------------------------

def build_cypher(widget: WidgetSpec, profile: ObjectProfile,
                 params: dict[str, Any]) -> tuple[str, dict]:
    cls = _ident(widget.class_name)
    where, bound = _cypher_where(widget.filters, params)

    dims: list[str] = []
    for i, name in enumerate(widget.dimensions):
        prop = profile.get(name)
        expr = f"n.{_ident(name)}"
        if prop and prop.role == "temporal" and i == 0:
            expr = _grain_expr(expr, widget.time_grain)
        dims.append(f"{expr} AS {_ident(name)}")

    measures = []
    for m in widget.measures:
        if m.property == "*":
            expr = "*"
        else:
            expr = f"n.{_ident(m.property)}"
            prop = profile.get(m.property)
            if prop and prop.stored_as_string and m.agg in ("avg", "sum", "min", "max"):
                # Neo4j 의 avg() 는 문자열을 받지 못하고 질의 전체를 타입 오류로 죽인다.
                # 값이 수치로 읽히는데 저장이 문자열이면 여기서 되돌린다.
                expr = f"toFloat({expr})"
        measures.append(
            f"{_agg_expr(m.agg, expr)} "
            f"AS {_ident(m.label or (m.property if m.property != '*' else 'count'))}")

    if is_raw(widget) or (not dims and not measures):
        names = _raw_columns(widget, profile)
        cols = [f"n.{_ident(name)} AS {_ident(name)}" for name in names]
        return f"MATCH (n:_Entity:{cls}){where} RETURN {', '.join(cols)}", bound

    parts = [f"MATCH (n:_Entity:{cls}){where}"]
    if dims:
        parts.append("WITH " + ", ".join(dims + measures) if measures
                     else "WITH " + ", ".join(dims))
        parts.append("RETURN " + ", ".join(
            [d.split(" AS ")[-1] for d in dims] + [m.split(" AS ")[-1] for m in measures]))
        order = dims[0].split(" AS ")[-1]
        parts.append(f"ORDER BY {order}")
    else:
        parts.append("RETURN " + ", ".join(measures))
    return " ".join(parts), bound


def _cypher_where(filters: list[Filter], params: dict[str, Any]) -> tuple[str, dict]:
    clauses, bound = [], {}
    for f in filters:
        if f.param_key not in params:
            continue
        key = re.sub(r"\W", "_", f.param_key)
        prop = f"n.{_ident(f.property)}"
        if f.op == "contains":
            clauses.append(f"toLower(toString({prop})) CONTAINS toLower(${key})")
        elif f.op == "in":
            clauses.append(f"{prop} IN ${key}")
        else:
            clauses.append(f"{prop} {_CYPHER_OPS.get(f.op, '=')} ${key}")
        bound[key] = params[f.param_key]
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", bound


# ---------------------------------------------------------------------------
# SQL (virtual)
# ---------------------------------------------------------------------------

def build_sql(widget: WidgetSpec, profile: ObjectProfile, params: dict[str, Any]) -> str:
    """**속성명이 아니라 컬럼명을 쓴다** — 온톨로지 속성은 `가동률`, 컬럼은 `utilization_rate`.

    `LIMIT` 을 쓰지 않는다. 도구가 `limit` 인자로 서버측에서 적용한다.
    """

    src = profile.source or {}
    table = src.get("table")
    if not table:
        raise UnsafeIdentifier("바인딩에 테이블이 없습니다.")
    qualified = f"{src.get('schema')}.{table}" if src.get("schema") else table

    def col(prop_name: str) -> str:
        p = profile.get(prop_name)
        return _sql_ident((p.column if p and p.column else prop_name))

    dims, groups = [], []
    for i, name in enumerate(widget.dimensions):
        p = profile.get(name)
        expr = col(name)
        if p and p.role == "temporal" and i == 0 and widget.time_grain in _GRAIN_PREFIX:
            # 함정이 셋이다.
            # ① `CAST(x AS CHAR)` — PostgreSQL 에서 길이 없는 CHAR 는 **char(1)** 이라
            #    날짜가 "2" 한 글자로 잘린다.
            # ② `SUBSTRING(x FROM 1 FOR 10)` — SQL 스코프 검사기가 그 `FROM 1` 을
            #    **테이블 참조**로 읽고 "바인딩되지 않은 테이블: 1" 로 질의를 거부한다.
            # ③ `CAST(x AS VARCHAR)` — **MySQL 이 문법 오류로 거부한다**(1064). MySQL 의
            #    CAST 는 VARCHAR 를 받지 않는다. ①을 피하려 VARCHAR 를 썼더니 이번엔
            #    MySQL 에서 위젯이 통째로 비었다 — PostgreSQL 만 붙여 시험하는 동안에는
            #    드러나지 않는다.
            # 길이를 준 `CHAR(32)` 가 셋을 모두 피한다. PostgreSQL 은 뒤를 공백으로
            # 채우지만 앞에서 자르므로 결과가 같다.
            expr = (f"SUBSTRING(CAST({expr} AS CHAR(32)), 1, "
                    f"{_GRAIN_PREFIX[widget.time_grain]})")
        dims.append(f"{expr} AS {_sql_ident(name)}")
        groups.append(expr)

    measures = [
        f"{_agg_expr(m.agg, '*' if m.property == '*' else col(m.property))} "
        f"AS {_sql_ident(m.label or (m.property if m.property != '*' else 'count'))}"
        for m in widget.measures
    ]

    where = _sql_where(widget.filters, profile, params)
    if is_raw(widget) or (not dims and not measures):
        seen, cols = set(), []
        for name in _raw_columns(widget, profile):
            c = col(name)
            if c in seen:
                continue
            seen.add(c)
            cols.append(c)
        return f"SELECT {', '.join(cols)} FROM {qualified}{where}"

    select = ", ".join(dims + measures) if (dims or measures) else "*"
    sql = f"SELECT {select} FROM {qualified}{where}"
    if groups:
        sql += " GROUP BY " + ", ".join(groups) + " ORDER BY " + groups[0]
    return sql


def _sql_where(filters: list[Filter], profile: ObjectProfile,
               params: dict[str, Any]) -> str:
    """SQL 도구는 파라미터 바인딩을 받지 않는다. 값은 **타입으로 렌더**한다.

    constitution 의 SQL 규칙과 같다 — 이스케이프하지 않고 타입으로 렌더하며, 문자열에
    위험 문자가 있으면 **거부**한다. 도구 자체도 서버에서 같은 검사를 한 번 더 한다.
    """

    clauses = []
    for f in filters:
        if f.param_key not in params:
            continue
        p = profile.get(f.property)
        column = _sql_ident(p.column if p and p.column else f.property)
        value = params[f.param_key]
        rendered = _render_sql_value(value, p.type if p else None)
        if rendered is None:
            continue
        op = {"eq": "=", "ne": "<>", "gt": ">", "gte": ">=",
              "lt": "<", "lte": "<="}.get(f.op, "=")
        if f.op == "contains":
            clauses.append(f"{column} LIKE {rendered[:-1]}%'" if rendered.startswith("'")
                           else f"{column} LIKE {rendered}")
        else:
            clauses.append(f"{column} {op} {rendered}")
    return (" WHERE " + " AND ".join(clauses)) if clauses else ""


_SQL_FORBIDDEN = re.compile(r"""['"`;\\]|--|/\*|\*/|[\x00-\x1f]""")


def _render_sql_value(value: Any, ptype: str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if _SQL_FORBIDDEN.search(text):
        # 이스케이프하지 않는다. 거부한다.
        return None
    return f"'{text}'"


# ---------------------------------------------------------------------------
# 실행 — 집계 승격과 정직한 잘림 표시
# ---------------------------------------------------------------------------

def promote_grain(widget: WidgetSpec) -> WidgetSpec | None:
    """시간 입도를 한 칸 올린다. 더 올릴 곳이 없으면 None."""

    if not widget.time_grain:
        return None
    try:
        idx = GRAIN_LADDER.index(widget.time_grain)
    except ValueError:
        return None
    for nxt in GRAIN_LADDER[idx + 1:]:
        if nxt in _GRAIN_PREFIX:          # 주는 문자열 절단으로 만들 수 없다
            return widget.model_copy(update={"time_grain": nxt})
    return None


def make_badge(returned: int, total: int | None) -> str:
    if total is None or total <= returned:
        return ""
    return f"{total}건 중 {returned}건"


def normalize_rows(rows: list[dict], profile: ObjectProfile,
                   widget: WidgetSpec) -> list[dict]:
    """선언·추론된 타입으로 값을 되돌린다.

    재집계가 아니다 (AD-3). MindsDB 의 DECIMAL 이 문자열로 오고 그래프에도 수치가
    문자열로 적재된 경우가 있어, 그대로 넘기면 ECharts 가 숫자축을 범주축으로 취급한다.
    """

    # 집계된 컬럼은 **언제나 float** 이다. 원본이 integer 여도 avg() 결과는 소수이고,
    # 그것을 원본 타입으로 되돌리려 하면 `int("12.69")` 가 실패해 문자열이 그대로 남는다.
    # 실측으로 겪었다 — `affected_qty` 가 `'12.6956...'` 로 프론트까지 갔다.
    aggregated = {} if is_raw(widget) else {
        (m.label or (m.property if m.property != "*" else "count")): (
            "integer" if m.agg == "count" else "float")
        for m in widget.measures
    }
    out = []
    for row in rows:
        fixed = {}
        for key, value in row.items():
            if key in aggregated:
                ptype = aggregated[key]
            else:
                prop = profile.get(key)
                ptype = prop.type if prop else None
            fixed[key] = coerce(value, ptype)
        out.append(fixed)
    return out


def outcome_from(rows: list[dict], total: int | None, *, truncated: bool,
                 promoted: dict | None, widget: WidgetSpec) -> QueryOutcome:
    """잘린 시계열은 그리지 않는다 — 006 G3 과 같은 정신. 없는 것보다 나쁘다."""

    columns = list(rows[0].keys()) if rows else []
    fallback = None
    if truncated and widget.widget_kind == "timeseries_line":
        fallback = "table"
    return QueryOutcome(
        columns=columns,
        rows=rows,
        returned_count=len(rows),
        total_count=total,
        truncated=truncated,
        aggregation_promoted=promoted,
        badge=make_badge(len(rows), total),
        fallback=fallback,
    )
