"""Board 의 데이터 계약. `specs/011-ontology-board/data-model.md` 의 코드 판.

경계 하나가 이 파일 전체를 관통한다 — **저장되는 것에는 질의문이 없다.** Cypher 도 SQL 도
조회 시점에 만든다. 그래야 모델이 바뀌어도 저장물이 썩지 않고, 저장물로 SQL 이 새지 않는다.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

#: 위젯 종류는 **닫힌 목록**이다. 열어 두면 매핑표와 렌더러가 조용히 갈라진다.
WidgetKind = Literal[
    "kpi", "kpi_group", "table", "bar", "bar_h", "pie", "timeseries_line",
    "box_plot", "treemap", "sunburst", "word_cloud", "heatmap", "scatter",
    "pivot_table", "geo_point", "geo_path", "geo_polygon",
]

WIDGET_KINDS: tuple[str, ...] = (
    "kpi", "kpi_group", "table", "bar", "bar_h", "pie", "timeseries_line",
    "box_plot", "treemap", "sunburst", "word_cloud", "heatmap", "scatter",
    "pivot_table", "geo_point", "geo_path", "geo_polygon",
)

Role = Literal["identifier", "temporal", "numeric", "categorical", "unknown"]

#: `map_sql_type` 의 5종 + `geojson`. 후자를 더한 이유는 SQL 타입 체계에 없기 때문이다 —
#: GeoJSON 문자열이 `string` 으로 떨어지면 O5·O6 이 영원히 발동하지 않는다.
PropType = Literal["boolean", "integer", "float", "date", "string", "geojson"]

Agg = Literal["count", "sum", "avg", "min", "max"]


class PropertyProfile(BaseModel):
    name: str
    column: str | None = None          # 물리 컬럼명. **속성명 ≠ 컬럼명**
    role: Role = "unknown"
    type: PropType | None = None
    type_source: Literal["column_map", "value_inference", "none"] = "none"
    distinct_count: int | None = None
    null_ratio: float | None = None
    min: Any = None
    max: Any = None
    avg_length: float | None = None
    geo_shape: Literal["point", "linestring", "polygon"] | None = None
    #: 위·경도 짝 판정용. 이름 패턴과 값 범위가 **함께** 맞을 때만 채워진다.
    coord_axis: Literal["lat", "lng"] | None = None
    #: 값이 문자열로 저장돼 있는데 수치로 읽히는 경우. 집계할 때 캐스팅이 필요하다 —
    #: Neo4j 의 avg() 는 문자열을 받지 못하고 타입 오류로 질의 전체를 죽인다.
    stored_as_string: bool = False
    is_reference: bool = False


class DatasourceRef(BaseModel):
    """`_datasource_refs` 한 건. "연관 위젯 추천"의 재료."""

    from_class: str | None = None
    cls: str = Field(alias="class")
    datasource: str | None = None
    schema_: str | None = Field(default=None, alias="schema")
    table: str | None = None
    via_relationship: str | None = None
    join_on: str | None = None

    model_config = {"populate_by_name": True}


class ObjectProfile(BaseModel):
    """클래스 하나의 "무엇으로 생겼는가". 매핑 엔진의 유일한 입력."""

    schema_name: str | None = None
    class_name: str
    #: 발행된 설명. 화면은 이것에서 **사람이 읽는 이름**을 뽑는다 — 클래스명만 띄우면
    #: 도메인을 아는 사람도 한 번 더 번역해서 읽어야 한다.
    description: str = ""
    binding_kind: Literal["materialized", "virtual"] = "materialized"
    instance_count: int | None = None      # 그래프 인스턴스. **가상 클래스는 언제나 0** 이다
    #: 실제 데이터 행 수. materialized 는 instance_count 와 같고, 가상 클래스는
    #: 데이터소스의 COUNT(*) 다. 가드는 이것을 본다 — instance_count 를 보면 가상
    #: 클래스가 전부 "데이터 없음"이 된다 (spec 001 SC-001: 인스턴스 0건이 정상이다).
    data_row_count: int | None = None
    native_key: list[str] = []
    source: dict | None = None             # {datasource, schema, table} — virtual 일 때만
    datasource_refs: list[DatasourceRef] = []
    properties: list[PropertyProfile] = []
    sampled_rows: int = 0
    cache_key: str = ""
    warnings: list[str] = []

    def by_role(self, role: Role) -> list[PropertyProfile]:
        return [p for p in self.properties if p.role == role]

    def get(self, name: str) -> PropertyProfile | None:
        return next((p for p in self.properties if p.name == name), None)


class Measure(BaseModel):
    property: str
    agg: Agg = "count"
    label: str | None = None


class Filter(BaseModel):
    property: str
    op: Literal["eq", "ne", "gt", "gte", "lt", "lte", "contains", "in"] = "eq"
    #: **값이 아니라 키다.** 값을 담으면 (1) 사람마다 다른 것을 보는 대시보드를 공유하게 되고
    #: (2) 값이 `Table`·`Column` 이면 Cypher 게이트가 질의를 거부한다.
    param_key: str


class Layout(BaseModel):
    x: int = 0
    y: int = 0
    w: int = 6
    h: int = 2


class WidgetSpec(BaseModel):
    # **대입할 때도 검증한다.** 패치가 `measures` 에 dict 목록을 그대로 넣으면 Pydantic v2
    # 는 기본적으로 그것을 받아들이고, 나중에 `m.property` 를 읽는 곳에서
    # `'dict' object has no attribute 'property'` 로 터진다 — 실제로 그렇게 났다.
    # 여기서 막으면 잘못된 값이 검증 오류로 바뀌어 사용자에게 사유가 보인다.
    model_config = {"validate_assignment": True}

    id: str
    schema_name: str | None = None
    class_name: str
    widget_kind: WidgetKind = "table"
    rule: str = "O10"
    reason: str = ""
    pinned: bool = False               # 사람이 정하면 자동 추천이 덮지 않는다 (FR-043)
    dimensions: list[str] = []
    measures: list[Measure] = []
    filters: list[Filter] = []
    time_grain: Literal["hour", "day", "week", "month", "quarter", "year"] | None = None
    top_n: int | None = None
    layout: Layout = Layout()
    title: str = ""
    options: dict = {}


class GlobalFilter(BaseModel):
    """대시보드 전체에 걸리는 필터.

    **어느 클래스의 어느 속성인지**를 함께 담는다. 속성 이름만으로는 어디서 온 값인지
    알 수 없고, 관계를 따라 다른 클래스로 건너갈 수도 없다.
    """

    id: str
    kind: Literal["time", "category"] = "category"
    label: str = ""
    source_class: str
    property: str
    op: Literal["eq", "gte", "lte", "between", "in", "contains"] = "eq"
    value: Any = None
    #: 고를 수 있는 값들. 서버가 채운다.
    options: list[Any] = []


class Selection(BaseModel):
    """위젯에서 클릭한 것 하나. 교차 필터의 출발점이다."""

    source_class: str
    property: str
    value: Any
    label: str = ""


class DashboardSpec(BaseModel):
    format_version: int = 1
    name: str
    description: str = ""
    model: dict = {}                   # {schema_id, schema_name}
    widgets: list[WidgetSpec] = []
    global_filters: list[GlobalFilter] = []
    params: dict[str, Any] = {}
    created_at: str = ""
    updated_at: str = ""


class QueryOutcome(BaseModel):
    """조회 결과. 저장되지 않는다."""

    columns: list[str] = []
    rows: list[dict] = []
    returned_count: int = 0
    total_count: int | None = None     # **별도 count() 의 참값**
    truncated: bool = False
    aggregation_promoted: dict | None = None
    badge: str = ""
    fallback: str | None = None        # 잘린 시계열은 "table" 로 강등된다
    #: 전역 필터·클릭 선택이 이 위젯에 걸렸는지. 안 걸린 것도 사유와 함께 담는다.
    context: list[dict] = []
    error: str | None = None
