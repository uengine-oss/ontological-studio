"""클래스 하나가 "무엇으로 생겼는가" 를 알아낸다.

경로가 둘로 갈린다. 이유는 실측이다 — `graph://schema` 는 속성 **이름**만 주고 타입을
주지 않는다. 타입을 주는 `ontology_get_datasource_schema` 는 **가상 클래스 전용**이라
materialized 클래스에는 거절을 돌려준다.

    virtual      → ontology_get_datasource_schema   → column_map[].type  (선언된 타입)
    materialized → 노드를 통째로 RETURN 한 샘플      → 값에서 추론

두 번째가 constitution 원칙 0 이 `properties(n)` 대신 명시한 형태다. 그래서 이 코드는
Neo4j 와 ontological-db 양쪽에서 돈다.

**타입의 출처를 반드시 기록한다** (`type_source`). 추론인지 선언인지 구분되지 않으면
위젯이 이상할 때 원인을 짚을 수 없다.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from .mcp_client import BoardMcpClient, get_client
from .models import DatasourceRef, ObjectProfile, PropertyProfile

#: 식별자로 볼 이름 꼬리. `schema_ontology.py:40` 의 `_FK_SUFFIXES` 와 같은 목록이다.
_FK_SUFFIXES = ("_id", "_no", "_code", "_key")

_LAT_PAT = re.compile(r"(^|_)(lat|latitude|위도)($|_)", re.IGNORECASE)
_LNG_PAT = re.compile(r"(^|_)(lng|lon|long|longitude|경도)($|_)", re.IGNORECASE)

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?)?")

_GEO_TYPES = {
    "point": "point",
    "multipoint": "point",
    "linestring": "linestring",
    "multilinestring": "linestring",
    "polygon": "polygon",
    "multipolygon": "polygon",
}
_WKT_PAT = re.compile(r"^\s*(MULTI)?(POINT|LINESTRING|POLYGON)\s*[(Z]", re.IGNORECASE)


# ---------------------------------------------------------------------------
# 값에서 타입을 알아내기 (materialized 경로)
# ---------------------------------------------------------------------------

def _geo_shape_of(value: Any) -> str | None:
    """GeoJSON 이거나 WKT 이면 그 형상을 돌려준다.

    SQL 타입 체계에 없는 타입이라 값으로만 알 수 있다. 이것을 못 잡으면 GeoJSON 문자열이
    `string` 으로 떨어지고 O5·O6(선로·구역)이 영원히 발동하지 않는다.
    """

    if isinstance(value, dict):
        t = str(value.get("type", "")).lower()
        return _GEO_TYPES.get(t)
    if isinstance(value, str):
        s = value.strip()
        if s.startswith("{") and '"type"' in s:
            for key, shape in _GEO_TYPES.items():
                if f'"{key}"' in s.lower():
                    return shape
        m = _WKT_PAT.match(s)
        if m:
            return _GEO_TYPES.get(m.group(2).lower())
    return None


def _numeric_strings(vals: list[Any]) -> str | None:
    """전부 숫자로 읽히는 **문자열**이면 그 수치 타입을 돌려준다.

    실측에서 나왔다 — 그래프의 `process_time_min` 이 `"12.5"` 이고 MindsDB 의
    `utilization_rate` 가 `"0.9688"` 이다. 앞은 적재가 문자열로 했고 뒤는 DECIMAL 의
    JSON 직렬화다. 문자열로 두면 둘 다 `categorical` 이 되어 **소요시간이 범주축이 된다.**
    실제로 그렇게 나왔다.

    다만 `"01234"`(우편번호·사번) 를 정수로 만들면 앞의 0 이 사라진다. 그래서 **앞자리 0**
    이 있는 값이 하나라도 있으면 문자열로 남긴다 — 소수점이 있으면 상관없다.
    """

    if not all(isinstance(v, str) for v in vals):
        return None
    seen_dot = False
    for raw in vals:
        text = raw.strip()
        if not text:
            return None
        body = text[1:] if text[:1] in "+-" else text
        if len(body) > 1 and body[0] == "0" and not body.startswith("0."):
            return None          # 앞자리 0 은 의미를 갖는다. 건드리지 않는다
        try:
            float(text)
        except ValueError:
            return None
        if "." in text or "e" in text.lower():
            seen_dot = True
    return "float" if seen_dot else "integer"


def infer_type(values: list[Any]) -> tuple[str | None, str | None]:
    """비-null 값들에서 `(type, geo_shape)` 을 추론한다.

    spec 006 1단계의 "값 기반 추론"을 그대로 따른다 — 판정은 **전부 일치**를 요구한다.
    하나라도 어긋나면 아래 단계로 내려간다. 애매하면 `string` 이다.
    """

    vals = [v for v in values if v is not None and v != ""]
    if not vals:
        return None, None

    shapes = {_geo_shape_of(v) for v in vals}
    if len(shapes) == 1 and None not in shapes:
        return "geojson", shapes.pop()

    if all(isinstance(v, bool) for v in vals):
        return "boolean", None

    numeric_strings = _numeric_strings(vals)
    if numeric_strings:
        return numeric_strings, None
    if all(isinstance(v, int) and not isinstance(v, bool) for v in vals):
        return "integer", None
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
        return "float", None
    if all(isinstance(v, (date, datetime)) for v in vals):
        return "date", None
    if all(isinstance(v, str) and _ISO_DATE.match(v) for v in vals):
        return "date", None
    # neo4j 의 temporal 타입은 드라이버가 자기 클래스로 준다. 이름으로 잡는다.
    if all(type(v).__name__ in ("Date", "DateTime", "LocalDateTime") for v in vals):
        return "date", None
    return "string", None


def assign_role(prop: PropertyProfile, key_columns: set[str]) -> str:
    """속성의 역할. spec 006 1단계를 그대로 승계한다 — 우선순위 순으로 첫 매치."""

    name = prop.name.lower()
    if prop.type == "geojson":
        return "unknown"          # 축이 되지 않는다. O5·O6 이 geo_shape 로 직접 본다
    if prop.type == "date":
        # **006 규칙 1 에서 여기만 벗어난다.** 006 은 식별자 판정을 타입보다 앞에 뒀는데,
        # 그 규칙이 막으려던 해악은 "주문번호를 합산하는 것" — 즉 *수치* 식별자가 측정값이
        # 되는 것이다. 날짜는 애초에 측정값이 될 수 없다.
        #
        # 그대로 두면 실제로 깨진다. 일별 팩트 테이블의 복합키가 (status_date, equipment_id)
        # 인 것이 흔한데, 그러면 시간 축이 identifier 로 떨어져 O1(시계열)이 영원히 발동하지
        # 않는다. `MfgDailyEquipment` 에서 실측으로 확인했다.
        return "temporal"
    if prop.name in key_columns or prop.is_reference or name.endswith(_FK_SUFFIXES):
        # 식별자는 숫자여도 측정값이 아니다. 주문번호를 합산하면 안 된다.
        return "identifier"
    if prop.type in ("integer", "float"):
        return "numeric"
    if prop.type in ("boolean", "string"):
        return "categorical"
    return "unknown"


def _looks_like_coordinate(prop: PropertyProfile) -> str | None:
    """이름 패턴 **과** 값 범위가 함께 맞아야 좌표로 본다.

    이름만 보면 `lat_version` 같은 것이 걸리고, 범위만 보면 0~90 사이의 아무 비율이나
    위도가 된다. 둘 다 요구하는 편이 오탐이 적다.
    """

    if prop.type not in ("integer", "float"):
        return None
    lo, hi = prop.min, prop.max
    if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)):
        return None
    if _LAT_PAT.search(prop.name) and -90 <= lo and hi <= 90:
        return "lat"
    if _LNG_PAT.search(prop.name) and -180 <= lo and hi <= 180:
        return "lng"
    return None


def coerce(value: Any, ptype: str | None) -> Any:
    """선언된 타입에 맞게 값을 되돌린다.

    **실측**: MindsDB 경로의 수치가 문자열로 온다 — `utilization_rate` 가 `'0.9688'` 이다.
    DECIMAL 이 JSON 직렬화되면서 문자열이 되기 때문이다(JSON 에 십진 타입이 없으니 정밀도를
    지키려면 그것이 맞는 선택이다). 그러나 그대로 프론트에 넘기면 ECharts 가 숫자축을
    **범주축으로** 취급해 차트가 조용히 망가진다.

    재집계가 아니다. 집계는 여전히 서버가 한다 (AD-3) — 여기서는 표현 계층이 같은 값을
    같은 타입으로 되돌릴 뿐이다.
    """

    if value is None or ptype is None:
        return value
    if ptype in ("integer", "float") and isinstance(value, str):
        try:
            return int(value) if ptype == "integer" else float(value)
        except ValueError:
            return value
    if ptype == "boolean" and isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "t", "y", "yes", "1"):
            return True
        if low in ("false", "f", "n", "no", "0"):
            return False
    return value


def _stats(values: list[Any], ptype: str | None = None) -> dict:
    vals = [coerce(v, ptype) for v in values if v is not None and v != ""]
    out: dict[str, Any] = {
        "null_ratio": round(1 - len(vals) / len(values), 4) if values else None,
    }
    try:
        out["distinct_count"] = len({v if isinstance(v, (str, int, float, bool)) else str(v)
                                     for v in vals})
    except TypeError:
        out["distinct_count"] = None
    nums = [v for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if nums:
        out["min"], out["max"] = min(nums), max(nums)
    strs = [v for v in vals if isinstance(v, str)]
    if strs:
        out["avg_length"] = round(sum(len(s) for s in strs) / len(strs), 2)
    return out


# ---------------------------------------------------------------------------
# 캐시 — 키는 (schema_id, published_at)
# ---------------------------------------------------------------------------

class ProfileCache:
    """재발행이 모델 변경의 유일한 경로이므로 `published_at` 이 곧 무효화 신호다.

    TTL 을 쓰지 않는다. 두 방향으로 틀리기 때문이다 — 모델이 안 바뀌었는데 다시
    프로파일링하거나(비용), 바뀌었는데 TTL 이 남아 옛 타입을 쓴다(오류).

    남는 구멍은 **모델은 그대로인데 인스턴스가 늘어나는** 경우다. 카디널리티가 달라져도
    캐시가 산다. 그래서 수동 새로고침(`refresh=True`)을 함께 둔다.
    """

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str], ObjectProfile] = {}

    @staticmethod
    def key(schema_id: str, published_at: Any) -> str:
        return f"{schema_id}@{published_at}"

    def get(self, cache_key: str, class_name: str) -> ObjectProfile | None:
        return self._entries.get((cache_key, class_name))

    def put(self, cache_key: str, profile: ObjectProfile) -> None:
        self._entries[(cache_key, profile.class_name)] = profile

    def drop_class(self, class_name: str) -> None:
        for k in [k for k in self._entries if k[1] == class_name]:
            self._entries.pop(k, None)

    def clear(self) -> None:
        self._entries.clear()

    def __len__(self) -> int:
        return len(self._entries)


_cache = ProfileCache()


def get_cache() -> ProfileCache:
    return _cache


# ---------------------------------------------------------------------------
# 프로파일링
# ---------------------------------------------------------------------------

class AmbiguousClass(Exception):
    def __init__(self, class_name: str, schema_names: list[str]) -> None:
        super().__init__(f"'{class_name}' 이 여러 그룹에 있습니다: {', '.join(schema_names)}")
        self.class_name = class_name
        self.schema_names = schema_names


async def fetch_map(client: BoardMcpClient | None = None) -> dict:
    """`graph://schema` — 팔레트의 원천. **컬럼이 없다.**"""

    client = client or get_client()
    return await client.read_resource("graph://schema")


def _cache_key_for(graph_map: dict, schema_name: str | None) -> str:
    for m in graph_map.get("models") or []:
        if schema_name is None or m.get("name") == schema_name:
            return ProfileCache.key(str(m.get("schema_id")), m.get("published_at"))
    return "unpublished"


async def build_profile(
    class_name: str,
    schema_name: str | None = None,
    *,
    refresh: bool = False,
    client: BoardMcpClient | None = None,
    graph_map: dict | None = None,
) -> ObjectProfile:
    """클래스 하나의 `ObjectProfile`. MCP 왕복은 한 세션 안에서 묶는다."""

    client = client or get_client()
    graph_map = graph_map if graph_map is not None else await fetch_map(client)

    candidates = [c for c in (graph_map.get("classes") or [])
                  if c.get("class_name") == class_name
                  and (schema_name is None or c.get("schema_name") == schema_name)]
    if not candidates:
        raise KeyError(f"'{class_name}' 은 발행된 온톨로지에 없습니다.")
    if len(candidates) > 1:
        # 임의로 하나를 고르면 다른 테이블의 컬럼으로 위젯을 만든다.
        raise AmbiguousClass(class_name, sorted({c.get("schema_name") or "" for c in candidates}))

    entry = candidates[0]
    resolved_schema = entry.get("schema_name")
    cache_key = _cache_key_for(graph_map, resolved_schema)
    if not refresh:
        hit = _cache.get(cache_key, class_name)
        if hit is not None:
            return hit

    binding_kind = entry.get("binding_kind") or "materialized"
    profile = ObjectProfile(
        schema_name=resolved_schema,
        class_name=class_name,
        description=entry.get("description") or "",
        binding_kind=binding_kind,
        native_key=list(entry.get("native_key") or entry.get("key_columns") or []),
        source=entry.get("source"),
        cache_key=cache_key,
    )
    if entry.get("orphaned"):
        profile.warnings.append(str(entry["orphaned"]))

    async with client.session() as s:
        # 총계는 언제나 별도 count() 다. 반환 행 수는 상한에 잘려 참값이 아니다.
        count = await s.call(
            "ontology_graph_cypher",
            query=f"MATCH (n:_Entity:{class_name}) RETURN count(n) AS c",
        )
        if not count.get("error"):
            rows = count.get("rows") or []
            profile.instance_count = rows[0].get("c") if rows else 0
            if binding_kind != "virtual":
                profile.data_row_count = profile.instance_count

        if binding_kind == "virtual":
            await _profile_virtual(s, profile, resolved_schema)
        else:
            await _profile_materialized(s, profile, entry, client)

        refs = await s.call(
            "ontology_graph_cypher",
            query=f"MATCH (n:_Entity:{class_name}) RETURN n LIMIT 1",
        )
        for ref in refs.get("_datasource_refs") or []:
            try:
                profile.datasource_refs.append(DatasourceRef(**ref))
            except Exception:  # noqa: BLE001 - 계약이 넓어져도 프로파일을 죽이지 않는다
                continue

    key_cols = set(profile.native_key)
    for prop in profile.properties:
        prop.role = assign_role(prop, key_cols)
        prop.coord_axis = _looks_like_coordinate(prop)

    _cache.put(cache_key, profile)
    return profile


async def _profile_virtual(session, profile: ObjectProfile, schema_name: str | None) -> None:
    """가상 클래스 — 타입이 **선언되어** 온다. 값 추론을 우선하지 않는다 (FR-011)."""

    jit = await session.call(
        "ontology_get_datasource_schema",
        class_name=profile.class_name,
        schema_name=schema_name or "",
    )
    if jit.get("ambiguous"):
        raise AmbiguousClass(profile.class_name, list(jit.get("schema_names") or []))
    if jit.get("error"):
        profile.warnings.append(str(jit["error"]))
        return

    profile.native_key = list(jit.get("key_columns") or profile.native_key)
    for col in jit.get("columns") or []:
        profile.properties.append(PropertyProfile(
            name=col.get("property") or col.get("column") or "",
            column=col.get("column"),
            type=col.get("type") if col.get("type") in
            ("boolean", "integer", "float", "date", "string") else "string",
            type_source="column_map",
            is_reference=bool(col.get("reference")),
        ))

    # **타입은 선언에서, 통계는 표본에서.** 통계가 없으면 O2(분포)·O8(매트릭스)의
    # 카디널리티 조건을 판정할 수 없어 그 규칙들이 영원히 죽는다.
    await _sample_virtual_stats(session, profile)


async def _sample_virtual_stats(session, profile: ObjectProfile) -> None:
    """가상 클래스의 표본 통계. 타입은 건드리지 않는다 — 선언이 우선이다 (FR-011)."""

    src = profile.source or {}
    table = src.get("table")
    if not table:
        return
    schema = src.get("schema")
    qualified = f"{schema}.{table}" if schema else table
    cols = [p.column for p in profile.properties if p.column]
    if not cols:
        return

    # LIMIT 을 직접 쓰지 않는다 — 서버가 `limit` 인자로 적용한다 (도구 계약).
    select = ", ".join(cols)
    out = await session.call(
        "ontology_query_datasource_sql",
        sql=f"SELECT {select} FROM {qualified}",
        limit=200,
    )
    if out.get("error") or out.get("status") != "ok":
        if out.get("error"):
            profile.warnings.append(str(out["error"]))
        return

    rows = out.get("rows") or []
    profile.sampled_rows = len(rows)

    # 가상 클래스의 그래프 인스턴스는 언제나 0 이다(설계상). 가드가 볼 수 있는 행 수는
    # 데이터소스에만 있다.
    total = await session.call(
        "ontology_query_datasource_sql", sql=f"SELECT COUNT(*) AS c FROM {qualified}", limit=1)
    if total.get("status") == "ok" and total.get("rows"):
        raw = list(total["rows"][0].values())[0]
        try:
            profile.data_row_count = int(raw)
        except (TypeError, ValueError):
            profile.data_row_count = None

    for prop in profile.properties:
        if not prop.column:
            continue
        values = [r.get(prop.column) for r in rows]
        for key, val in _stats(values, prop.type).items():
            if key in ("distinct_count", "null_ratio", "min", "max", "avg_length"):
                setattr(prop, key, val)
        # GeoJSON 은 SQL 타입 체계에 없다. 선언이 string 이어도 값이 형상이면 잡는다.
        inferred, shape = infer_type(values)
        if inferred == "geojson":
            prop.type, prop.geo_shape = "geojson", shape
            prop.type_source = "value_inference"


async def _profile_materialized(session, profile: ObjectProfile, entry: dict,
                                client: BoardMcpClient) -> None:
    """materialized 클래스 — 노드를 통째로 RETURN 해서 값에서 추론한다 (FR-010, AD-4).

    `properties(n)` 도 동적 `n[k]` 도 쓰지 않는다. constitution 원칙 0 이 이 형태를
    명시했고, 그래야 ontological-db 에서도 돈다.
    """

    limit = client.settings.sample_limit
    sample = await session.call(
        "ontology_graph_cypher",
        query=f"MATCH (n:_Entity:{profile.class_name}) RETURN n LIMIT {int(limit)}",
    )
    if sample.get("error"):
        profile.warnings.append(str(sample["error"]))
        return

    rows = [r.get("n") or {} for r in (sample.get("rows") or [])]
    profile.sampled_rows = len(rows)

    # 이름은 지도에서 온다. 샘플이 0건이어도 속성 목록은 알 수 있다.
    names = list(entry.get("property_names") or [])
    for row in rows:
        for k in row:
            if k not in names:
                names.append(k)

    for name in names:
        values = [row.get(name) for row in rows]
        ptype, shape = infer_type(values)
        st = _stats(values, ptype) if rows else {}
        # 수치로 읽히지만 실제 저장은 문자열인 경우를 기록한다. 집계 시 캐스팅해야 한다.
        raw = [v for v in values if v is not None and v != ""]
        stored_string = bool(raw) and ptype in ("integer", "float") \
            and all(isinstance(v, str) for v in raw)
        profile.properties.append(PropertyProfile(
            name=name,
            column=name,
            type=ptype,
            type_source="value_inference" if ptype else "none",
            geo_shape=shape,
            stored_as_string=stored_string,
            **{k: v for k, v in st.items() if k in
               ("distinct_count", "null_ratio", "min", "max", "avg_length")},
        ))
