"""Strategy 2: derive relationships from the data when no document defines them.

Foreign keys say which rows join. They do not say what moves what, and for an
analytical ontology that second question is usually the one worth answering. With
only an intent and a datasource, the data is the only thing that can answer it.

Statistics propose; a person decides. Granger tests cannot distinguish reverse
causation or a common cause, so a discovered edge is stored as a *hypothesis* and
only an approved one becomes a relationship. Re-running refreshes the numbers and
leaves the verdicts alone -- otherwise a rejected edge would return as pending on
every run, since deterministic statistics rediscover it every time.

Relationship naming keeps the two kinds apart: `REFERENCES_*` came from a foreign
key, `INFLUENCES_*` came from a test. One prefix is the whole discovery path for
"show me only what is asserted".
"""

from __future__ import annotations

import json
import logging
import re

from ...shared.kernel.settings import get_settings
from ..agent_session import session_store
from . import build_strategy, causal_client, datasource_exec, provenance, schema_ontology

logger = logging.getLogger(__name__)

STRATEGY = "causal_discovery"
INFLUENCES_PREFIX = "INFLUENCES_"

_NUMERIC_TYPES = frozenset({"integer", "float"})


def _bound_classes(schema_id: str) -> list[dict]:
    """Classes with a datasource binding, which are the only measurable ones."""

    schema = session_store.get_schema(schema_id)
    if not schema:
        return []
    out = []
    for entry in schema.get("classes") or []:
        binding = session_store.get_class_binding(schema_id, entry["class_name"])
        if binding:
            out.append({"class_name": entry["class_name"], "binding": binding})
    return out


def _candidate_variables(classes: list[dict]) -> list[dict]:
    """Numeric columns across bound classes, plus the first date column found."""

    measures: list[dict] = []
    time_column = ""
    time_table = ""
    for entry in classes:
        binding = entry["binding"]
        for item in binding.get("column_map") or []:
            column_type = str(item.get("type") or "")
            if column_type in _NUMERIC_TYPES:
                measures.append({
                    "class": entry["class_name"],
                    "field": str(item.get("property")),
                    "column": str(item.get("column")),
                    "table": binding.get("table_name", ""),
                })
            elif column_type == "date" and not time_column:
                time_column = str(item.get("column"))
                time_table = binding.get("table_name", "")
    return [{"time_column": time_column, "time_table": time_table}, *measures]


def _fetch_rows(
    datasource: str, schema: str, table: str, time_column: str,
    columns: list[str], limit: int,
) -> dict:
    """Pull the analysis frame through the existing read-only SQL path.

    No new SQL assembly path: identifiers come from the binding's column map,
    which is itself validated against the catalog, and execution goes through
    text2sql where the read-only guard and row ceiling live.
    """

    selected = ", ".join([time_column, *columns])
    sql = (
        f"SELECT {selected} FROM {schema}.{table} "
        f"ORDER BY {time_column} LIMIT {int(limit)}"
    )
    return datasource_exec.run_direct_sql(sql, datasource)


def discover(
    schema_id: str,
    datasource: str,
    schema: str,
    intent: str = "",
    target: dict | None = None,
    max_lag: int = 2,
    fdr_q: float = 0.05,
    dry_run: bool = False,
) -> dict:
    """Find candidate causal edges and store them as pending hypotheses."""

    settings = get_settings()

    try:
        catalog = schema_ontology.read_catalog(datasource, schema)
    except schema_ontology.CatalogEmpty as exc:
        return {"ok": False, "reason": "catalog_empty", "detail": str(exc),
                "edges": [], "hypotheses": [], "hypotheses_written": 0}

    # Two of the three preconditions are answerable from metadata alone, so
    # check them before pulling any rows.
    precondition = build_strategy.check_timeseries_ready(catalog, max_lag=max_lag)
    if not precondition["ready"]:
        return {
            "ok": False, "reason": precondition["reason"],
            "detail": precondition["detail"],
            "required_rows": precondition["required_rows"],
            "edges": [], "hypotheses": [], "hypotheses_written": 0,
        }

    classes = _bound_classes(schema_id)
    if len(classes) < 1:
        return {
            "ok": False, "reason": "no_bound_classes",
            "detail": (
                "데이터소스에 바인딩된 클래스가 없습니다. 전략 1 또는 3 으로 "
                "먼저 클래스를 바인딩하세요."
            ),
            "edges": [], "hypotheses": [], "hypotheses_written": 0,
        }

    head, *measures = _candidate_variables(classes)
    time_column = head["time_column"]
    time_table = head["time_table"]
    if not time_column:
        return {
            "ok": False, "reason": "no_time_column",
            "detail": "바인딩된 클래스에 시간축 컬럼이 없습니다.",
            "edges": [], "hypotheses": [], "hypotheses_written": 0,
        }
    if len(measures) < 2:
        return {
            "ok": False, "reason": "insufficient_variables",
            "detail": f"수치 변수가 {len(measures)}개입니다. 최소 2개가 필요합니다.",
            "edges": [], "hypotheses": [], "hypotheses_written": 0,
        }

    # One table at a time: joining across bindings would need a join plan this
    # feature does not own. The time axis picks the table.
    table = time_table or measures[0]["table"]
    same_table = [m for m in measures if m["table"] == table]
    if len(same_table) < 2:
        return {
            "ok": False, "reason": "insufficient_variables",
            "detail": (
                f"시간축이 있는 테이블({table})에 수치 변수가 "
                f"{len(same_table)}개입니다. 최소 2개가 필요합니다."
            ),
            "edges": [], "hypotheses": [], "hypotheses_written": 0,
        }

    limit = settings.datasource_max_rows
    fetched = _fetch_rows(
        datasource, schema, table, time_column,
        [m["column"] for m in same_table], limit,
    )
    if fetched.get("status") != "ok":
        return {
            "ok": False, "reason": "data_fetch_failed",
            "detail": str(fetched.get("error") or "데이터 조회에 실패했습니다."),
            "edges": [], "hypotheses": [], "hypotheses_written": 0,
        }

    rows = fetched.get("rows") or []
    # A statistic computed on a truncated sample is biased, so the fact travels
    # with the result rather than being dropped.
    truncated = len(rows) >= limit

    row_check = build_strategy.check_row_count(len(rows), max_lag=max_lag)
    if not row_check["ready"]:
        return {
            "ok": False, "reason": row_check["reason"],
            "detail": row_check["detail"],
            "required_rows": row_check["required_rows"],
            "actual_rows": row_check["actual_rows"],
            "truncated": truncated,
            "edges": [], "hypotheses": [], "hypotheses_written": 0,
        }

    columns = [{"name": time_column, "role": "time"}] + [
        {"name": m["column"], "role": "measure", "class": m["class"], "field": m["field"]}
        for m in same_table
    ]
    target_name = ""
    target_source = "none"
    if target and target.get("class") and target.get("field"):
        target_name = f"{target['class']}.{target['field']}"
        target_source = "explicit"
    elif intent:
        # Intent interpretation is the only place a model is involved, and its
        # result is returned so the run can be reproduced. The statistical stage
        # below never sees a model.
        target_name = _target_from_intent(intent, same_table)
        target_source = "intent" if target_name else "none"

    analysis = causal_client.analyze_matrix(
        columns=columns,
        rows=rows,
        max_lag=max_lag,
        fdr_q=fdr_q,
        target=target_name,
        truncated=truncated,
    )
    if not analysis.get("ok"):
        return {
            **analysis,
            "hypotheses": [], "hypotheses_written": 0,
            "target": target_name, "target_source": target_source,
        }

    edges = analysis.get("edges") or []
    existing = {
        (h["source_class"], h["source_field"], h["target_class"],
         h["target_field"], h["lag"]): h["decision"]
        for h in session_store.list_causal_hypotheses(schema_id)
    }
    preserved = 0
    written = 0
    if not dry_run:
        for edge in edges:
            key = (
                edge["source_class"], edge["source_field"],
                edge["target_class"], edge["target_field"], edge["lag"],
            )
            if existing.get(key) not in (None, "pending"):
                preserved += 1
            # `tests_performed` and `correction` are analysis-level, not per-edge.
            # They have to be stored with each hypothesis anyway: an adjusted
            # p-value is meaningless without knowing how many tests it was
            # corrected against, and that context is gone once the run ends.
            session_store.upsert_causal_hypothesis(schema_id, {
                **edge,
                "truncated": truncated,
                "tests_performed": analysis.get("tests_performed", 0),
                "correction": analysis.get("correction", ""),
                "significant": bool(edge.get("significant")),
            })
            written += 1

    stored = session_store.list_causal_hypotheses(schema_id) if not dry_run else []
    return {
        "ok": True,
        "target": target_name,
        "target_source": target_source,
        "rows_analyzed": analysis.get("rows_analyzed", len(rows)),
        "variables": analysis.get("variables", len(same_table)),
        "tests_performed": analysis.get("tests_performed", 0),
        "correction": analysis.get("correction", ""),
        "fdr_q": fdr_q,
        "methods_used": analysis.get("methods_used", []),
        "var_fit": analysis.get("var_fit", ""),
        "truncated": truncated,
        "table": table,
        "edges": edges,
        "hypotheses": stored or edges,
        "preserved_decisions": preserved,
        "hypotheses_written": written,
        "dry_run": bool(dry_run),
    }


def _target_from_intent(intent: str, measures: list[dict]) -> str:
    """Pick the variable the intent is about, by name overlap.

    Deliberately not a model call: a substring match is weaker but reproducible,
    and the caller can always pass `target` explicitly. Returning "" means every
    pair gets analysed, which is the honest fallback when the intent names
    nothing recognizable.
    """

    lowered = intent.lower()
    for measure in measures:
        field = measure["field"].lower()
        if field and field in lowered:
            return f"{measure['class']}.{measure['field']}"
        # Try the field's word pieces, so "수율" matches yield_rate via "yield"
        # only when the intent actually spells it.
        for piece in field.replace("-", "_").split("_"):
            if len(piece) > 3 and piece in lowered:
                return f"{measure['class']}.{measure['field']}"
    return ""


def decide(schema_id: str, decisions: list[dict]) -> dict:
    """Record human verdicts on hypotheses."""

    allowed = {"approved", "rejected", "reversed", "pending"}
    applied: list[dict] = []
    missing: list[dict] = []
    for item in decisions or []:
        decision = str(item.get("decision") or "")
        if decision not in allowed:
            missing.append({**item, "reason": "unknown_decision"})
            continue
        ok = session_store.set_causal_decision(
            schema_id,
            str(item.get("source_class") or ""),
            str(item.get("source_field") or ""),
            str(item.get("target_class") or ""),
            str(item.get("target_field") or ""),
            int(item.get("lag") or 0),
            decision,
        )
        (applied if ok else missing).append(
            item if ok else {**item, "reason": "not_found"}
        )
    return {"status": "ok", "applied": len(applied), "missing": missing}


def _relationship_name(target_class: str) -> str:
    """`MfgDaily` -> `INFLUENCES_MFG_DAILY`.

    Splits camelCase before upper-casing so word boundaries survive. Strategy 3
    names relationships from table names (`mfg_product` -> `REFERENCES_MFG_PRODUCT`)
    where the separators are already there; class names are PascalCase, so
    upper-casing naively would yield `MFGDAILY` and lose them.
    """

    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", target_class or "")
    # Keep Hangul. Strategy 1 names classes with the document's own domain terms,
    # so Korean class names are the norm rather than the exception -- stripping
    # them left every relationship called plain `INFLUENCES_`, which a real run
    # produced for `설비일일점검`. entity_matcher.tokenize keeps Hangul for the
    # same reason.
    parts = [p for p in re.split(r"[^A-Za-z0-9가-힣]+", spaced) if p]
    return INFLUENCES_PREFIX + "_".join(part.upper() for part in parts)


def apply(schema_id: str) -> dict:
    """Promote approved hypotheses to relationships. Pending ones stay put."""

    hypotheses = session_store.list_causal_hypotheses(schema_id)
    promoted: list[str] = []
    skipped_pending = 0
    skipped_rejected = 0

    for edge in hypotheses:
        decision = edge["decision"]
        if decision == "pending":
            skipped_pending += 1
            continue
        if decision == "rejected":
            skipped_rejected += 1
            continue

        source_class, source_field = edge["source_class"], edge["source_field"]
        target_class, target_field = edge["target_class"], edge["target_field"]
        if decision == "reversed":
            source_class, target_class = target_class, source_class
            source_field, target_field = target_field, source_field

        name = _relationship_name(target_class)
        properties = [{
            "name": "evidence",
            "type": "string",
            "description": (
                f"{edge['method']} lag={edge['lag']} "
                f"p_adj={edge['p_value_adjusted']}"
            ),
            # `hypothesis: true` is what keeps a statistical guess from reading
            # as a domain fact once it is in the graph.
            "hypothesis": True,
            "method": edge["method"],
            "lag": edge["lag"],
            "strength": edge["strength"],
            "p_value": edge["p_value"],
            "p_value_adjusted": edge["p_value_adjusted"],
            "direction": edge["direction"],
            "source_field": source_field,
            "target_field": target_field,
        }]
        session_store.add_relationship_to_schema(
            schema_id, name, source_class, target_class,
            (
                f"{source_class}.{source_field} → {target_class}.{target_field} "
                f"({edge['method']}, lag={edge['lag']})"
            ),
            json.dumps(properties, ensure_ascii=False),
        )
        provenance.record_relationship(
            schema_id, name, source_class, target_class,
            STRATEGY, "statistical",
            provenance.statistical_ref(
                edge["method"], edge["lag"], edge["p_value_adjusted"],
            ),
        )
        promoted.append(name)

    return {
        "status": "ok",
        "promoted": sorted(set(promoted)),
        "promoted_count": len(promoted),
        "skipped_pending": skipped_pending,
        "skipped_rejected": skipped_rejected,
    }
