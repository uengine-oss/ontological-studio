"""2단계 — 원천 정형 계층 검증 (Great Expectations 식 규칙).

그래프로 승격하기 **전에** 원천 테이블을 본다. 규칙 형식은 Great Expectations 의 이름을 따르되
의존성을 들이지 않는다 — 필요한 것은 결측 비율·범위·고유성·허용 목록·외래 키 다섯 가지다.

| type | 인자 | 실패 코드 |
|---|---|---|
| not_null | column, max_ratio(기본 0) | SRC_NULL_RATIO |
| between  | column, min, max            | SRC_RANGE |
| unique   | column                      | SRC_UNIQUE |
| in_set   | column, values              | SRC_IN_SET |
| fk       | column, ref.values 또는 ref.class+ref.property (그래프) | SRC_FK |

severity:
- `block` — 규칙이 실패하면 **테이블 전체** 적재를 멈춘다(보고서의 "파이프라인 즉각 중단").
- `row`   — 실패한 행만 격리하고 나머지는 진행한다.

두 실행 경로:
- `evaluate_rows` — 업로드된 정형 파일(CSV)을 파이썬에서 직접 검사한다.
- `compile_sql`  — 바인딩된 원천 테이블은 집계 SQL 로 바꿔 기존 실행 경로
  (`datasource_exec.run_direct_sql`, text2sql 경유)로 돌린다. 원천 DB 에 직접 붙지 않는다.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from . import codes

TYPES = {"not_null": codes.SRC_NULL_RATIO, "between": codes.SRC_RANGE,
         "unique": codes.SRC_UNIQUE, "in_set": codes.SRC_IN_SET, "fk": codes.SRC_FK}
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class RuleError(ValueError):
    pass


def validate_rule(rule: dict) -> dict:
    kind = rule.get("type")
    if kind not in TYPES:
        raise RuleError(f"알 수 없는 규칙: {kind} (허용: {sorted(TYPES)})")
    if not rule.get("column"):
        raise RuleError("column 이 필요합니다")
    if rule.get("severity", "row") not in ("row", "block"):
        raise RuleError("severity 는 row | block 입니다")
    if kind == "between" and rule.get("min") is None and rule.get("max") is None:
        raise RuleError("between 은 min 또는 max 가 필요합니다")
    if kind == "in_set" and not isinstance(rule.get("values"), list):
        raise RuleError("in_set 은 values 목록이 필요합니다")
    if kind == "fk" and not (rule.get("ref") or {}).get("values") and \
            not (rule.get("ref") or {}).get("class"):
        raise RuleError("fk 는 ref.values 또는 ref.class/ref.property 가 필요합니다")
    return {**rule, "severity": rule.get("severity", "row")}


def _empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _number(value: Any) -> float | None:
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def evaluate_rows(rows: list[dict], rules: list[dict], *,
                  fk_values: Callable[[dict], set[str]] | None = None) -> dict:
    """행 목록에 규칙을 적용한다. 순수 함수(외래 키의 참조 집합만 호출자가 준다)."""

    total = len(rows)
    results = []
    failing_rows: dict[int, list[str]] = {}
    blocked = False
    for raw in rules:
        rule = validate_rule(raw)
        column, kind = rule["column"], rule["type"]
        bad: list[int] = []
        observed: Any = None
        threshold: Any = None
        if kind == "not_null":
            bad = [i for i, row in enumerate(rows) if _empty(row.get(column))]
            observed = round(len(bad) / total, 4) if total else 0.0
            threshold = float(rule.get("max_ratio", 0.0))
            passed = observed <= threshold
        elif kind == "between":
            lo, hi = rule.get("min"), rule.get("max")
            for i, row in enumerate(rows):
                if _empty(row.get(column)):
                    continue
                n = _number(row.get(column))
                if n is None or (lo is not None and n < lo) or (hi is not None and n > hi):
                    bad.append(i)
            observed, threshold = len(bad), f"[{lo}, {hi}]"
            passed = not bad
        elif kind == "unique":
            seen: dict[str, int] = {}
            for i, row in enumerate(rows):
                value = row.get(column)
                if _empty(value):
                    continue
                key = str(value).strip()
                if key in seen:
                    bad.extend([seen[key], i] if seen[key] not in bad else [i])
                else:
                    seen[key] = i
            bad = sorted(set(bad))
            observed, threshold = len(bad), "중복 0"
            passed = not bad
        elif kind == "in_set":
            allowed = {str(v) for v in rule["values"]}
            bad = [i for i, row in enumerate(rows)
                   if not _empty(row.get(column)) and str(row.get(column)).strip() not in allowed]
            observed, threshold = len(bad), sorted(allowed)
            passed = not bad
        else:  # fk
            ref = rule.get("ref") or {}
            allowed = {str(v) for v in ref.get("values") or []}
            if ref.get("class") and fk_values:
                allowed |= fk_values(ref)
            bad = [i for i, row in enumerate(rows)
                   if not _empty(row.get(column)) and str(row.get(column)).strip() not in allowed]
            observed, threshold = len(bad), (f"{ref.get('class')}.{ref.get('property')}"
                                             if ref.get("class") else f"{len(allowed)}개 값")
            passed = not bad
        code = TYPES[kind]
        if not passed and rule["severity"] == "block":
            blocked = True
        if not passed and rule["severity"] == "row":
            for i in bad:
                failing_rows.setdefault(i, []).append(code)
        results.append({"type": kind, "column": column, "severity": rule["severity"],
                        "code": code, "passed": passed, "observed": observed,
                        "threshold": threshold, "failing_rows": bad[:50],
                        "failing_count": len(bad)})
    return {"rows": total, "rules": results, "blocked": blocked,
            "failing_rows": {str(k): v for k, v in failing_rows.items()},
            "passed_rows": total - len(failing_rows) if not blocked else 0}


# ── 바인딩된 원천 테이블 — 집계 SQL ─────────────────────────────────────────

def _ident(name: str) -> str:
    if not _IDENT.match(name or ""):
        raise RuleError(f"식별자로 쓸 수 없습니다: {name!r}")
    return name


def _literal(value: Any) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return repr(value)
    text = str(value)
    if any(ch in text for ch in ("'", ";", "\\")) or "--" in text:
        raise RuleError(f"허용하지 않는 값: {text!r}")
    return f"'{text}'"


def compile_sql(rule: dict, table: str) -> str:
    """규칙 하나를 `SELECT total, bad` 집계 SQL 로. 값은 이스케이프하지 않고 거부한다
    (constitution — SQL 파라미터는 타입으로 렌더하고 위험한 값은 거부)."""

    rule = validate_rule(rule)
    col = _ident(rule["column"])
    tbl = ".".join(_ident(part) for part in table.split("."))
    kind = rule["type"]
    if kind == "not_null":
        bad = f"SUM(CASE WHEN {col} IS NULL THEN 1 ELSE 0 END)"
    elif kind == "between":
        conds = []
        if rule.get("min") is not None:
            conds.append(f"{col} < {_literal(rule['min'])}")
        if rule.get("max") is not None:
            conds.append(f"{col} > {_literal(rule['max'])}")
        bad = f"SUM(CASE WHEN {' OR '.join(conds)} THEN 1 ELSE 0 END)"
    elif kind == "unique":
        bad = f"COUNT({col}) - COUNT(DISTINCT {col})"
    elif kind == "in_set":
        values = ", ".join(_literal(v) for v in rule["values"])
        bad = f"SUM(CASE WHEN {col} IS NOT NULL AND {col} NOT IN ({values}) THEN 1 ELSE 0 END)"
    else:
        ref = rule.get("ref") or {}
        if not ref.get("table") or not ref.get("column"):
            raise RuleError("원천 테이블의 fk 는 ref.table / ref.column 이 필요합니다")
        rt = ".".join(_ident(part) for part in ref["table"].split("."))
        rc = _ident(ref["column"])
        return (f"SELECT COUNT(*) AS total, SUM(CASE WHEN s.{col} IS NOT NULL AND r.{rc} IS NULL "
                f"THEN 1 ELSE 0 END) AS bad FROM {tbl} s LEFT JOIN {rt} r ON s.{col} = r.{rc}")
    return f"SELECT COUNT(*) AS total, {bad} AS bad FROM {tbl}"


def evaluate_table(datasource: str, table: str, rules: list[dict], *,
                   run_sql: Callable[[str, str], dict] | None = None) -> dict:
    """바인딩된 원천 테이블을 집계 SQL 로 검사한다. 행 단위 격리는 하지 않는다 — 원천에서
    실패 행을 꺼내 오는 것은 이 계층의 일이 아니다. 실패하면 보고서와 함께 적재를 막는다."""

    if run_sql is None:
        from ..ontology.datasource_exec import run_direct_sql as run_sql
    results, blocked = [], False
    for raw in rules:
        rule = validate_rule(raw)
        sql = compile_sql(rule, table)
        out = run_sql(sql, datasource)
        if out.get("status") != "ok" or not out.get("rows"):
            results.append({**rule, "code": TYPES[rule["type"]], "passed": False,
                            "error": out.get("error") or "실행 실패", "sql": sql})
            blocked = True
            continue
        row = out["rows"][0]
        total, bad = int(row.get("total") or 0), int(row.get("bad") or 0)
        if rule["type"] == "not_null":
            observed = round(bad / total, 4) if total else 0.0
            passed = observed <= float(rule.get("max_ratio", 0.0))
        else:
            observed, passed = bad, bad == 0
        blocked |= not passed
        results.append({"type": rule["type"], "column": rule["column"], "code": TYPES[rule["type"]],
                        "severity": "block", "passed": passed, "observed": observed,
                        "rows": total, "sql": sql})
    return {"datasource": datasource, "table": table, "rules": results, "blocked": blocked}
