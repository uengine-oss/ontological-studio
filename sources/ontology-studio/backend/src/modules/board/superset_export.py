"""`WidgetKind` → Superset `viz_type` + `form_data`.

**Superset 은 Neo4j 를 읽지 못한다.** 그래서 materialized 위젯은 내보낼 수 없다. 조용히
빠뜨리지 않고 `excluded[]` 에 사유와 함께 낸다 — 사용자가 고른 기본 경로가 Neo4j 모드라
첫 대시보드는 대체로 통째로 제외된다. 그 사실을 숨기면 영업 자리에서 터진다.
"""

from __future__ import annotations

from .models import DashboardSpec, ObjectProfile, WidgetSpec

VIZ_TYPE = {
    "timeseries_line": "echarts_timeseries_line",
    "bar": "echarts_timeseries_bar",
    "bar_h": "echarts_timeseries_bar",
    "pie": "pie",
    "box_plot": "box_plot",
    "treemap": "treemap_v2",
    "sunburst": "sunburst_v2",
    "word_cloud": "word_cloud",
    "heatmap": "heatmap_v2",
    "scatter": "echarts_timeseries_scatter",
    "kpi": "big_number_total",
    "pivot_table": "pivot_table_v2",
    "geo_point": "deck_scatter",
    "geo_path": "deck_path",
    "geo_polygon": "deck_polygon",
    "table": "table",
    # kpi_group 은 1:1 이 아니다 — Superset 에 "여러 큰 숫자" 위젯이 없어 분해한다.
}

_AGG = {"count": "COUNT", "sum": "SUM", "avg": "AVG", "min": "MIN", "max": "MAX"}


def _column(profile: ObjectProfile | None, name: str) -> str:
    """**속성명이 아니라 컬럼명.** 온톨로지 속성은 `가동률`, 컬럼은 `utilization_rate` 다."""

    if profile:
        prop = profile.get(name)
        if prop and prop.column:
            return prop.column
    return name


def _metric(profile: ObjectProfile | None, measure) -> dict:
    return {
        "expressionType": "SIMPLE",
        "aggregate": _AGG.get(measure.agg, "AVG"),
        "column": {"column_name": _column(profile, measure.property)},
        "label": measure.label or f"{measure.agg}({measure.property})",
    }


def _form_data(widget: WidgetSpec, profile: ObjectProfile | None) -> dict:
    dims = [_column(profile, d) for d in widget.dimensions]
    metrics = [_metric(profile, m) for m in widget.measures]
    kind = widget.widget_kind
    base: dict = {"viz_type": VIZ_TYPE.get(kind, "table")}

    if kind == "timeseries_line":
        base.update(x_axis=dims[0] if dims else None, metrics=metrics,
                    groupby=dims[1:], time_grain_sqla=widget.time_grain)
    elif kind in ("bar", "bar_h"):
        base.update(x_axis=dims[0] if dims else None, metrics=metrics,
                    orientation="horizontal" if kind == "bar_h" else "vertical")
    elif kind == "pie":
        base.update(groupby=dims, metric=metrics[0] if metrics else None)
    elif kind == "box_plot":
        base.update(columns=[m["column"]["column_name"] for m in metrics], groupby=dims,
                    whiskerOptions="Tukey")
    elif kind == "treemap":
        base.update(groupby=dims, metric=metrics[0] if metrics else None)
    elif kind == "sunburst":
        base.update(columns=dims, metric=metrics[0] if metrics else None)
    elif kind == "word_cloud":
        base.update(series=dims[0] if dims else None,
                    metric=metrics[0] if metrics else None)
    elif kind == "heatmap":
        base.update(x_axis=dims[0] if dims else None,
                    groupby=dims[1] if len(dims) > 1 else None,
                    metric=metrics[0] if metrics else None)
    elif kind == "scatter":
        base.update(x_axis=dims[0] if dims else None, metrics=metrics)
    elif kind == "kpi":
        base.update(metric=metrics[0] if metrics else None, subheader=widget.reason)
    elif kind == "pivot_table":
        base.update(groupbyRows=dims[:1], groupbyColumns=dims[1:2], metrics=metrics)
    elif kind == "geo_point":
        base.update(spatial={"latCol": dims[0] if dims else None,
                             "lonCol": dims[1] if len(dims) > 1 else None,
                             "type": "latlong"},
                    point_radius_fixed={"type": "metric",
                                        "value": metrics[0] if metrics else None})
    elif kind == "geo_path":
        base.update(line_column=dims[0] if dims else None, line_type="geojson")
    elif kind == "geo_polygon":
        base.update(geojson=dims[0] if dims else None)
    else:
        base.update(groupby=dims, metrics=metrics)
    return {k: v for k, v in base.items() if v is not None}


def export(spec: DashboardSpec, profiles: dict[str, ObjectProfile],
           kinds: dict[str, str]) -> dict:
    """`kinds` 는 `{class_name: binding_kind}`. materialized 는 내보낼 수 없다."""

    import json

    charts, excluded = [], []
    for widget in spec.widgets:
        if kinds.get(widget.class_name) != "virtual":
            excluded.append({
                "widget_id": widget.id, "class_name": widget.class_name,
                "reason": "materialized_not_exportable",
                "detail": "Superset 은 Neo4j 를 읽지 못합니다. 이 위젯은 그래프에 저장된 "
                          "인스턴스를 봅니다.",
            })
            continue
        if widget.widget_kind not in VIZ_TYPE and widget.widget_kind != "kpi_group":
            excluded.append({"widget_id": widget.id, "reason": "no_superset_equivalent"})
            continue

        profile = profiles.get(widget.class_name)
        source = (profile.source if profile else None) or {}
        targets = [widget]
        if widget.widget_kind == "kpi_group":
            # 분해한다. 지표 하나마다 big_number_total 차트 하나.
            targets = [widget.model_copy(update={"widget_kind": "kpi", "measures": [m],
                                                 "id": f"{widget.id}_{i}"})
                       for i, m in enumerate(widget.measures)]

        for target in targets:
            form = _form_data(target, profile)
            label = target.measures[0].property if target.measures else ""
            charts.append({
                "slice_name": (target.title or target.class_name)
                + (f" — {label}" if len(targets) > 1 else ""),
                "viz_type": form["viz_type"],
                # Superset 안의 Dataset id 다. 우리는 Superset 의 상태를 모른다.
                "datasource_id": None,
                "datasource_type": "table",
                "source": {"datasource": source.get("datasource"),
                           "schema": source.get("schema"), "table": source.get("table")},
                "params": json.dumps(form, ensure_ascii=False),
            })
    return {"charts": charts, "excluded": excluded}
