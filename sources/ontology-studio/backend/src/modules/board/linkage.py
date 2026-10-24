"""클래스 사이의 조인 경로 — 전역 필터와 교차 필터가 공유하는 뼈대.

대시보드에 여러 객체가 흩어져 있을 때, 하나에서 고른 값이 나머지에 **어떻게 전달되는가**
를 푸는 것이 이 모듈이다. 두 기능이 같은 문제를 푼다:

- **전역 필터** — "기간"·"주(state)" 를 한 번 고르면 모든 위젯에 걸린다
- **교차 필터** — 지도에서 변전소 하나를 클릭하면 그 변전소의 발전량만 추이에 남는다

푸는 재료는 발행된 관계다. `_OntologyRelationship` 의 `join` 속성에
`"substation_id = substation_id"` 같은 문자열이 들어 있고(외래키에서 만들어진다), 그것이
곧 "이 값을 저쪽에서는 어느 속성으로 부르는가" 다.

**한 홉만 본다.** 두 홉을 허용하면 조인이 폭발하고, 사용자는 왜 그 위젯이 필터에 걸렸는지
설명할 수 없게 된다.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Hop:
    """`from_class.from_property` 의 값이 `to_class.to_property` 와 같다."""

    from_class: str
    from_property: str
    to_class: str
    to_property: str
    relationship: str

    def flip(self) -> "Hop":
        return Hop(self.to_class, self.to_property, self.from_class,
                   self.from_property, self.relationship)


def _parse_join(text: str) -> tuple[str, str] | None:
    """`"a = b"` → `("a", "b")`. 형식이 아니면 None."""

    if not text or "=" not in text:
        return None
    left, _, right = text.partition("=")
    left, right = left.strip(), right.strip()
    if not left or not right:
        return None
    return left, right


def build_hops(graph_map: dict) -> list[Hop]:
    """발행된 관계에서 조인 한 홉씩을 뽑는다. 양방향 모두 만든다."""

    hops: list[Hop] = []
    for rel in graph_map.get("relationships") or []:
        join = ""
        for prop in rel.get("properties") or []:
            if isinstance(prop, dict) and prop.get("name") == "join":
                join = prop.get("description") or ""
        parsed = _parse_join(join)
        if not parsed:
            continue
        left, right = parsed
        hop = Hop(rel.get("from_class") or "", left,
                  rel.get("to_class") or "", right, rel.get("name") or "")
        if not hop.from_class or not hop.to_class:
            continue
        hops.append(hop)
        hops.append(hop.flip())
    return hops


def resolve(source_class: str, source_property: str, target_class: str,
            target_properties: set[str], graph_map: dict,
            hops: list[Hop] | None = None) -> dict | None:
    """`source_class.source_property` 의 값을 `target_class` 에 걸 방법.

    셋 중 하나를 돌려준다.

    - `{"how": "same_class", "property": ...}` — 같은 클래스다
    - `{"how": "same_name", "property": ...}` — 같은 이름의 속성이 있다
    - `{"how": "join", "property": ..., "via": 관계명}` — 관계의 조인 컬럼으로 건넌다

    걸 수 없으면 None 이다. **추측해서 거는 것보다 안 거는 편이 낫다** — 엉뚱한 컬럼에
    걸린 필터는 조용히 틀린 숫자를 만든다.
    """

    if source_class == target_class:
        if source_property in target_properties:
            return {"how": "same_class", "property": source_property}
        return None

    # 같은 이름의 속성. 코드 값(state·product_id)은 스키마 전반에서 같은 이름을 쓴다.
    if source_property in target_properties:
        return {"how": "same_name", "property": source_property}

    for hop in (hops if hops is not None else build_hops(graph_map)):
        if hop.from_class != source_class or hop.to_class != target_class:
            continue
        if hop.from_property != source_property:
            continue
        if hop.to_property in target_properties:
            return {"how": "join", "property": hop.to_property,
                    "via": hop.relationship}
    return None


def applicability(source_class: str, source_property: str,
                  targets: dict[str, set[str]], graph_map: dict) -> dict[str, dict | None]:
    """대시보드의 모든 클래스에 대해 한 번에 푼다. `targets` 는 `{클래스: 속성이름들}`."""

    hops = build_hops(graph_map)
    return {
        name: resolve(source_class, source_property, name, props, graph_map, hops)
        for name, props in targets.items()
    }
