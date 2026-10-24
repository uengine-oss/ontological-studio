"""객체 유형 판정 → 위젯. **결정적이다** — LLM 에 위젯을 묻지 않는다.

spec 006 이 정한 것을 다시 정의하지 않는다. 속성 역할 판정(`profile.assign_role`)과
가드의 정신은 006 의 것이고, 여기서는 그 위에 **객체 유형 축**(O1~O10)과 공간·계층·텍스트
위젯을 더한다.

판정 근거(`rule`, `reason`)를 반드시 함께 낸다. 디버깅용이 아니라 **사용자용**이다 —
자동으로 뜬 위젯은 왜 그 모양인지 말할 수 있어야 신뢰된다 (006 4단계).
"""

from __future__ import annotations

import uuid

from .models import Layout, Measure, ObjectProfile, PropertyProfile, WidgetSpec

#: 하나의 규칙 판정 결과.
Verdict = tuple[str, str, str, dict]      # (widget_kind, rule, reason, fields)

MAX_CATEGORY = 25          # 006 R8 — 막대 25개를 넘으면 라벨이 겹쳐 못 읽는다
MAX_SERIES = 8             # 006 R4 — 8 초과는 선이 엉킨다
MAX_MATRIX = 15            # 006 R9 — 15×15 = 225 셀이 판독 한계
TEXT_LONG = 40             # 자유 텍스트로 볼 평균 길이


class Guard(Exception):
    """가드에 걸려 위젯을 만들지 않는다."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------
# 2단계 — 가드 (규칙 판정 이전)
# ---------------------------------------------------------------------------

def check_guards(profile: ObjectProfile, *, expansion_enabled: bool = True) -> None:
    """006 의 G1~G6 정신을 승계하고 G7·G8 을 더한다."""

    # G8 — 가상 클래스인데 데이터소스 확장이 꺼져 있다. 빈 차트로 두지 않는다.
    if profile.binding_kind == "virtual" and not expansion_enabled:
        raise Guard("G8", "데이터소스 확장이 꺼져 있어 이 클래스의 데이터를 읽을 수 없습니다 "
                          "(MCP_ALLOW_DATASOURCE_EXPANSION=false).")

    rows = profile.data_row_count
    # G2 — 빈 축은 "데이터가 0" 으로 오독된다.
    if rows == 0:
        raise Guard("G2", "이 클래스에는 아직 데이터가 없습니다.")

    # G5 — 컬럼이 지나치게 많으면 브라우저를 지킨다.
    if len(profile.properties) > 30:
        raise Guard("G5", f"속성이 {len(profile.properties)}개로 너무 많습니다.")

    # **G6 를 하드 가드로 두지 않는다.** 006 의 G6("수치 0개면 차트 없음")은 채팅 답변에
    # 딸린 차트 얘기였다. 대시보드에서는 "차트 없음"이 곧 "위젯 없음"이 되어 사용자가
    # 자재 목록 같은 것을 아예 못 올린다. 규칙표가 자연스럽게 O10(표)로 떨어지게 둔다
    # — FR-023 이 요구하는 폴백이 정확히 그것이다.


# ---------------------------------------------------------------------------
# 도우미
# ---------------------------------------------------------------------------

def _geo_props(p: ObjectProfile, shape: str | None = None) -> list[PropertyProfile]:
    return [x for x in p.properties
            if x.geo_shape and x.type == "geojson" and (shape is None or x.geo_shape == shape)]


def _text_props(p: ObjectProfile) -> list[PropertyProfile]:
    return [x for x in p.by_role("categorical")
            if (x.avg_length or 0) > TEXT_LONG]


def _coords(p: ObjectProfile) -> tuple[PropertyProfile | None, PropertyProfile | None]:
    lat = next((x for x in p.properties if x.coord_axis == "lat"), None)
    lng = next((x for x in p.properties if x.coord_axis == "lng"), None)
    return lat, lng


def _k(prop: PropertyProfile) -> int:
    return prop.distinct_count if prop.distinct_count is not None else 10 ** 9


def _categoricals(p: ObjectProfile) -> list[PropertyProfile]:
    """자유 텍스트를 뺀 범주 속성. 카디널리티 오름차순."""

    text = {x.name for x in _text_props(p)}
    rows = p.sampled_rows or p.data_row_count or 0
    cats = []
    for x in p.by_role("categorical"):
        if x.name in text:
            continue
        # 고유값이 1개면 축이 되지 못한다 — 막대 하나는 비교 대상이 없다.
        if _k(x) < 2:
            continue
        # 행마다 값이 다르면 그것은 범주가 아니라 **이름표**다. `product_name` 을
        # 히트맵 축에 올리면 10×3 격자에 셀마다 값 하나가 들어가 아무것도 못 읽는다.
        if rows >= 5 and _k(x) >= rows * 0.9:
            continue
        cats.append(x)
    return sorted(cats, key=_k)


def _compatible_scale(nums: list[PropertyProfile], limit: int = 3) -> list[PropertyProfile]:
    """한 축에 같이 올려도 읽히는 지표만 고른다.

    실측에서 `unit_cost`(16만) 와 `lead_time_days`(10) 가 한 막대 차트에 올라가
    작은 쪽이 바닥에 붙어 보이지 않았다. 006 R2 가 KPI 묶음에 대해 적은 것과 같은
    이유다 — *"단위가 서로 다를 수 있으므로 한 축에 올리지 않는다."*

    첫 지표의 크기를 기준으로 100배 안쪽만 남긴다. 사용자가 인스펙터에서 더할 수 있다.
    """

    if not nums:
        return []
    def scale(x: PropertyProfile) -> float:
        top = max(abs(x.min or 0), abs(x.max or 0))
        return top if top > 0 else 1.0

    head = scale(nums[0])
    out = [nums[0]]
    for cand in nums[1:]:
        ratio = max(scale(cand) / head, head / scale(cand))
        if ratio <= 100:
            out.append(cand)
        if len(out) >= limit:
            break
    return out


def _default_measure(p: ObjectProfile) -> Measure:
    nums = p.by_role("numeric")
    return Measure(property=nums[0].name, agg="avg") if nums else Measure(property="*", agg="count")


# ---------------------------------------------------------------------------
# 3단계 — 객체 유형표. 위에서부터 첫 번째로 맞는 것 하나.
# ---------------------------------------------------------------------------

#: 시계열로 보려면 시간 점이 최소 이만큼은 있어야 한다. 3점짜리 "추이"는 추이가 아니다.
MIN_TIME_POINTS = 5


def _observation_axis(p: ObjectProfile) -> PropertyProfile | None:
    """시간 속성 중 **관측의 축**인 것. 없으면 None.

    이 판별이 없으면 자동 매핑이 바보가 된다. 마스터 테이블은 거의 언제나 `created_date`
    를 갖는데, 그것 때문에 제품 마스터·공정 마스터가 전부 "시계열"이 되어 버린다.
    실제로 그렇게 나왔다 — 9개 클래스 중 7개가 O1 로 떨어졌다.

    가르는 신호는 **시간이 식별의 일부인가** 다. 일별 팩트 테이블의 키는
    `(status_date, equipment_id)` 처럼 시간을 포함한다 — 같은 설비가 날짜마다 다시
    관측되기 때문이다. 마스터의 키는 `product_id` 뿐이고 날짜는 딸린 속성이다.

    키에 없더라도 시간 점이 충분히 많으면(≥ MIN_TIME_POINTS) 추이로 본다 — 로그성
    테이블은 키가 대리키 하나인 경우가 있다.
    """

    keys = set(p.native_key)
    temporal = p.by_role("temporal")
    in_key = [t for t in temporal if t.name in keys]
    if in_key:
        return in_key[0]
    rich = [t for t in temporal if _k(t) >= MIN_TIME_POINTS]
    return rich[0] if rich else None


def _o1(p: ObjectProfile) -> Verdict | None:
    """시계열 관측 — 관측 축이 되는 시간 + 수치 1 이상 + 행 3 이상."""

    axis = _observation_axis(p)
    t = [axis] if axis else []
    n = p.by_role("numeric")
    if len(t) >= 1 and n and (p.data_row_count or 0) >= 3:
        cats = _categoricals(p)
        series = cats[0] if cats and _k(cats[0]) <= MAX_SERIES else None
        why = ("키의 일부라 관측 축입니다" if t[0].name in set(p.native_key)
               else f"서로 다른 시점이 {_k(t[0])}개라 추이가 그려집니다")
        return ("timeseries_line", "O1",
                f"'{t[0].name}' 이 {why}. 수치 {len(n)}개의 추이를 봅니다."
                + (f" '{series.name}' 별로 나눕니다." if series else ""),
                {"dimensions": [t[0].name] + ([series.name] if series else []),
                 "measures": [Measure(property=x.name, agg="avg")
                              for x in _compatible_scale(n)],
                 "time_grain": "day"})
    return None


def _o2(p: ObjectProfile) -> Verdict | None:
    """분포·상태 — 범주 1 + 수치 1, 값이 범주 수보다 충분히 흩어져 있을 때."""

    cats, nums = _categoricals(p), p.by_role("numeric")
    if len(cats) >= 1 and len(nums) == 1:
        c, n = cats[0], nums[0]
        if _k(c) <= MAX_CATEGORY and _k(n) >= 4 * max(_k(c), 1):
            return ("box_plot", "O2",
                    f"'{n.name}' 의 값이 {_k(n)}가지로 '{c.name}'({_k(c)}종)보다 충분히 흩어져 "
                    "있어 분포와 이상치를 봅니다.",
                    {"dimensions": [c.name], "measures": [Measure(property=n.name, agg="avg")]})
    return None


def _o3(p: ObjectProfile, self_ref: bool = False) -> Verdict | None:
    """계층 자산 — 범주 2개 이상이 카디널리티 단조 증가, 또는 자기참조 관계."""

    cats = _categoricals(p)
    if len(cats) >= 2:
        ks = [_k(c) for c in cats]
        monotonic = all(a < b for a, b in zip(ks, ks[1:])) and ks[-1] < 10 ** 9
        if monotonic or self_ref:
            levels = cats[:4]
            product = 1
            for c in levels:
                product *= max(_k(c), 1)
            if product <= 400:
                return ("treemap", "O3",
                        "범주 " + " > ".join(f"{c.name}({_k(c)})" for c in levels)
                        + " 가 계층을 이룹니다. 카디널리티 오름차순으로 묶습니다.",
                        {"dimensions": [c.name for c in levels],
                         "measures": [_default_measure(p)]})
    return None


def _o4(p: ObjectProfile) -> Verdict | None:
    lat, lng = _coords(p)
    if lat and lng:
        return ("geo_point", "O4",
                f"위도 '{lat.name}' · 경도 '{lng.name}' 가 있어 지도 위 점으로 봅니다.",
                {"dimensions": [lat.name, lng.name], "measures": [_default_measure(p)]})
    return None


def _o5(p: ObjectProfile) -> Verdict | None:
    line = _geo_props(p, "linestring")
    if line:
        return ("geo_path", "O5",
                f"'{line[0].name}' 이 경로 형상(LineString)이라 지도 위 선으로 봅니다.",
                {"dimensions": [line[0].name], "measures": [_default_measure(p)]})
    return None


def _o6(p: ObjectProfile) -> Verdict | None:
    poly = _geo_props(p, "polygon")
    if poly:
        return ("geo_polygon", "O6",
                f"'{poly[0].name}' 이 면 형상(Polygon)이라 지도 위 구역으로 봅니다.",
                {"dimensions": [poly[0].name], "measures": [_default_measure(p)]})
    return None


def _o7(p: ObjectProfile) -> Verdict | None:
    """비정형 텍스트 — 평균 길이가 길고 고유값이 행 수에 가깝다."""

    texts = _text_props(p)
    if not texts:
        return None
    t = max(texts, key=lambda x: x.avg_length or 0)
    rows = p.sampled_rows or p.data_row_count or 0
    if rows and _k(t) >= rows * 0.6:
        return ("word_cloud", "O7",
                f"'{t.name}' 은 평균 {t.avg_length}자이고 값이 거의 모두 달라 자유 텍스트로 "
                "봅니다. 빈출 키워드를 셉니다.",
                {"dimensions": [t.name], "measures": [Measure(property="*", agg="count")]})
    return None


def _o8(p: ObjectProfile) -> Verdict | None:
    """매트릭스 — 범주 2개(각 15 이하) + 수치 1."""

    cats, nums = _categoricals(p), p.by_role("numeric")
    small = [c for c in cats if _k(c) <= MAX_MATRIX]
    if len(small) >= 2 and len(nums) >= 1:
        a, b = small[0], small[1]
        return ("heatmap", "O8",
                f"'{a.name}'({_k(a)}) × '{b.name}'({_k(b)}) 교차에 '{nums[0].name}' 를 올립니다.",
                {"dimensions": [a.name, b.name],
                 "measures": [Measure(property=nums[0].name, agg="avg")]})
    return None


def _o9(p: ObjectProfile) -> Verdict | None:
    """단일 지표 — 행 1개. 점 하나에는 축이 필요 없다 (006 R1·R2)."""

    nums = p.by_role("numeric")
    if p.data_row_count == 1 and 1 <= len(nums) <= 6 and not _categoricals(p) \
            and not p.by_role("temporal"):
        kind = "kpi" if len(nums) == 1 else "kpi_group"
        return (kind, "O9", "행이 하나뿐이라 축 없이 숫자로 봅니다.",
                {"dimensions": [], "measures": [Measure(property=x.name, agg="avg") for x in nums]})
    return None


# ---------------------------------------------------------------------------
# R 티어 — 006 의 결과 형태 규칙. O 규칙이 하나도 안 맞을 때 그 다음으로 본다.
#
# 두 표는 경쟁하지 않는다. O 는 **객체(클래스)** 축이고 R 은 **결과(행)** 축이다.
# 범주 하나에 수치 하나를 얹는 것 같은 흔한 모양은 객체 유형이랄 것이 없고, 006 이 이미
# 규칙을 정해 뒀다. 다시 정의하지 않고 그 판단을 그대로 쓴다.
# ---------------------------------------------------------------------------

_RATIO_HINTS = ("ratio", "rate", "pct", "percent", "비율", "비중", "점유")
_COUNT_HINTS = ("cnt", "count", "건수", "수량")


def _is_proportional(prop: PropertyProfile) -> bool:
    """006 의 비율성 판정 3조건. **애매하면 bar** — 파이를 잘못 쓰는 비용이 더 크다."""

    name = prop.name.lower()
    if any(h in name for h in _RATIO_HINTS):
        return True
    lo, hi = prop.min, prop.max
    if isinstance(lo, (int, float)) and lo >= 0 and any(h in name for h in _COUNT_HINTS):
        return True
    del hi
    return False


def _r6_r7(p: ObjectProfile) -> Verdict | None:
    """범주 × 수치 — 006 R6(bar) · R7(pie). 가장 흔한 모양이다."""

    cats, nums = _categoricals(p), p.by_role("numeric")
    if not cats or not nums:
        return None
    c = cats[0]
    if not (2 <= _k(c) <= MAX_CATEGORY):
        return None
    picked = _compatible_scale(nums)
    measures = [Measure(property=x.name, agg="avg") for x in picked]

    # 파이는 부분-전체 관계에만 정당하다. 조각 7개를 넘으면 각도 비교가 불가능하다.
    if len(picked) == 1 and _k(c) <= 7 and _is_proportional(nums[0]) \
            and isinstance(nums[0].min, (int, float)) and nums[0].min >= 0:
        return ("pie", "R7",
                f"'{nums[0].name}' 이 비율성이고 '{c.name}' 이 {_k(c)}종이라 부분-전체로 봅니다.",
                {"dimensions": [c.name], "measures": measures})

    kind = "bar_h" if _k(c) > 12 else "bar"
    why = "라벨이 많아 가로 막대로 봅니다" if kind == "bar_h" else "막대로 비교합니다"
    return (kind, "R6",
            f"'{c.name}'({_k(c)}종) 별로 " + ", ".join(f"'{x.name}'" for x in picked)
            + f" 를 {why}.",
            {"dimensions": [c.name], "measures": measures})


def _r10_r11(p: ObjectProfile) -> Verdict | None:
    """수치 2개의 관계 — 006 R10(scatter) · R11(범주별 색)."""

    nums, cats = p.by_role("numeric"), _categoricals(p)
    rows = p.data_row_count or 0
    if len(nums) >= 2 and rows >= 10:
        group = cats[0] if cats and _k(cats[0]) <= MAX_SERIES else None
        return ("scatter", "R11" if group else "R10",
                f"'{nums[0].name}' 과 '{nums[1].name}' 의 관계를 봅니다."
                + (f" '{group.name}' 별로 색을 나눕니다." if group else ""),
                {"dimensions": ([group.name] if group else []),
                 "measures": [Measure(property=nums[0].name, agg="avg"),
                              Measure(property=nums[1].name, agg="avg")]})
    return None


def _o10(p: ObjectProfile) -> Verdict:
    """폴백. **억지로 그리지 않는다.**"""

    return ("table", "O10",
            "어느 규칙에도 맞지 않아 표로 봅니다. 억지로 차트를 그리지 않습니다.",
            {"dimensions": [x.name for x in p.properties[:8]], "measures": []})


#: 순서가 곧 우선순위다. 위에서부터 첫 번째로 맞는 것 하나.
#:
#: **가장 구체적인 신호가 먼저다.** 스펙 표는 O1~O10 순으로 적었지만 실측에서 그 순서가
#: 틀렸다 — 변전소(위·경도 + 준공일)가 O1 로 떨어져 "준공일 추이" 가 되고, 송전선로
#: (LineString + 전압)가 O3 트리맵이 됐다. 지도로 봐야 할 것이 지도로 안 나온다.
#:
#: 형상 컬럼(GeoJSON LineString·Polygon)은 **렌더링이 하나뿐**이라 가장 구체적이고,
#: 위·경도 쌍이 그 다음이다. "날짜 컬럼이 있다"는 그보다 약한 신호다 — 마스터 테이블도
#: 준공일·등록일을 갖는다. 그래서 공간 → 시간 → 계층·분포 순으로 본다.
#:
#: 뒤로 밀린 규칙은 **보조 위젯으로 함께 추천**되므로 사라지지 않는다.
RULES = (_o5, _o6, _o4, _o1, _o2, _o3, _o7, _o8, _o9, _r6_r7, _r10_r11)


def recommend(profile: ObjectProfile, *, self_ref: bool = False,
              expansion_enabled: bool = True) -> tuple[WidgetSpec, list[WidgetSpec]]:
    """주 위젯 하나와 보조 위젯들. 결정적이다 — 같은 프로파일은 같은 결과.

    한 클래스가 둘 이상의 객체 유형을 만족하면 나머지를 보조로 낸다 (FR-024). 보고서 §5-1 의
    *"box_plot 보조 차트 병렬 자동 추천"* 이 여기서 나온다.
    """

    check_guards(profile, expansion_enabled=expansion_enabled)

    verdicts: list[Verdict] = []
    for rule in RULES:
        got = rule(profile, self_ref) if rule is _o3 else rule(profile)
        if got:
            verdicts.append(got)
    if not verdicts:
        verdicts = [_o10(profile)]

    primary = _to_spec(profile, verdicts[0])
    secondary = [_to_spec(profile, v) for v in verdicts[1:]]
    return primary, secondary


def _to_spec(profile: ObjectProfile, verdict: Verdict) -> WidgetSpec:
    kind, rule, reason, fields = verdict
    return WidgetSpec(
        id=f"w_{uuid.uuid4().hex[:8]}",
        schema_name=profile.schema_name,
        class_name=profile.class_name,
        widget_kind=kind,
        rule=rule,
        reason=reason,
        dimensions=list(fields.get("dimensions") or []),
        measures=list(fields.get("measures") or []),
        time_grain=fields.get("time_grain"),
        top_n=fields.get("top_n"),
        title=f"{profile.class_name}",
        # 12칸 격자의 절반. 프론트가 두 개씩 나란히 놓는다.
        layout=Layout(w=6, h=2),
    )
