"""발행된 온톨로지를 그래프에서 읽는다. SQLite 도 스튜디오 HTTP 도 쓰지 않는다.

조회 목록은 `docs/graph-schema-contract.md` 에 고정돼 있다. 그 밖의 조회를 하지 않고,
백엔드(Neo4j / ontological-db)에 따라 분기하지도 않는다 — 바뀌는 것은 `NEO4J_URI` 뿐이다
(constitution 원칙 0).

`db.labels()` 를 클래스 목록으로 **쓰지 않는** 이유는 계약 문서에 있다. 이 그래프는
플랫폼이 공유하므로 `db.labels()` 에는 카탈로그(`Table`·`Column`)·text2sql(`RULE`·
`QUESTION`)·analyzer(`MODULE`·`FUNCTION`)·domain-layer(`OntologyType`)의 라벨이 함께 들어
있다. 권위는 발행 레지스트리(`_OntologyModel`)에 있고, 네이티브 라벨은 그것의 투영이다.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..ontology.publish import (
    BEHAVIOR_LABEL,
    BINDING_LABEL,
    CLASS_LABEL,
    CONSTRAINT_PREFIX,
    FORMAT_VERSION,
    MODEL_LABEL,
    RELATIONSHIP_LABEL,
)
from ..ontology.tools import get_driver, session_kwargs

# `publish` 에서 가져오는 것은 **라벨 상수와 형식 버전뿐**이다. 그 모듈이 SQLite 를 읽는
# 함수를 갖고 있지만 여기서는 부르지 않는다 — 이름을 두 벌로 만들면 발행과 조회가 조용히
# 어긋나기 때문에, 상수만 공유하고 동작은 공유하지 않는다.


class GraphSchemaUnavailable(RuntimeError):
    """그래프에 발행된 모델이 없거나 읽을 수 없다."""


class AmbiguousClass(LookupError):
    """같은 클래스명이 여러 발행 모델에 있어 어느 것인지 정할 수 없다."""

    def __init__(self, class_name: str, schema_names: list[str]) -> None:
        self.class_name = class_name
        self.schema_names = schema_names
        super().__init__(
            f"'{class_name}' 클래스가 여러 스키마 그룹에 있습니다: "
            f"{', '.join(schema_names)}. schema_name 을 함께 지정하세요."
        )


def _loads(value: Any, fallback: Any) -> Any:
    """발행이 JSON 문자열로 넣은 것을 되돌린다.

    Neo4j 속성은 중첩 구조를 담지 못해 `column_map` 같은 것이 문자열로 저장된다.
    깨진 값이 있으면 예외로 터뜨리지 않고 기본값을 준다 — 한 클래스의 손상이 전체 스키마
    조회를 막으면 안 된다.
    """

    if isinstance(value, (list, dict)):
        return value
    if not value:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def _read(cypher: str, params: dict | None = None) -> list[dict]:
    from neo4j import READ_ACCESS

    driver = get_driver()
    with driver.session(**session_kwargs(default_access_mode=READ_ACCESS)) as session:
        return [record.data() for record in session.run(cypher, params or {})]


def published_models() -> list[dict]:
    """발행된 스키마 그룹 목록.

    형식 버전이 이 코드가 이해하는 것보다 새로우면 그 모델을 **건너뛰지 않고 표시**한다.
    조용히 빼면 "온톨로지가 비어 있다"로 보이고, 그것이 정확히 이 기능이 고치려는 증상이다
    (spec 009 FR-021).
    """

    rows = _read(
        f"MATCH (m:{MODEL_LABEL}) "
        "RETURN m.schema_id AS schema_id, m.name AS name, m.description AS description, "
        "       m.intent AS intent, m.golden_questions AS golden_questions, "
        "       m.golden_commands AS golden_commands, "
        "       m.format_version AS format_version, m.published_at AS published_at "
        "ORDER BY m.name"
    )
    models = []
    for row in rows:
        version = int(row.get("format_version") or 0)
        entry = {
            "schema_id": row.get("schema_id"),
            "name": row.get("name") or "",
            "description": row.get("description") or "",
            "intent": row.get("intent") or "",
            "golden_questions": _loads(row.get("golden_questions"), []),
            "golden_commands": _loads(row.get("golden_commands"), []),
            "format_version": version,
            "published_at": row.get("published_at"),
        }
        if version > FORMAT_VERSION:
            entry["unsupported"] = (
                f"발행 형식 버전 {version} 은 이 런타임(최대 {FORMAT_VERSION})이 "
                "해석할 수 없습니다. 런타임을 올리세요."
            )
        models.append(entry)
    return models


def graph_labels() -> set[str]:
    """그래프 스키마에 등재된 라벨 — **두 백엔드 모두에서 동작하는 유일한 원천**.

    `db.labels()` 는 Neo4j 와 ontological-db 가 **둘 다** 구현하고, 둘 다 **인스턴스가
    0건인 클래스를 포함한다.** 도달 경로만 다르다.

    - Neo4j: 라벨에 제약·인덱스가 있으면 노드가 없어도 나온다 (실측)
    - ontological-db: `SELECT name FROM og_catalog.type` — 선언된 타입 카탈로그를 읽는다
      (`engine/src/compat/procs.rs`)

    그래서 클래스의 **존재**는 이 함수가 정한다. 키·속성·관계는 백엔드마다 지원이 갈리므로
    아래 함수들이 따로 시도하고, 안 되면 발행 레지스트리로 메운다.
    """

    try:
        return {str(row["label"]) for row in _read("CALL db.labels() YIELD label RETURN label")}
    except Exception:  # noqa: BLE001 - 프로시저가 막혀 있어도 레지스트리로 답할 수 있어야 한다
        return set()


def schema_api_keys() -> dict[str, list[str]]:
    """제약에서 클래스별 키 속성을 얻는다. **Neo4j 전용 경로다.**

    `SHOW CONSTRAINTS` 는 Cypher 관리 명령이고 ontological-db 의 파서는 이를 구현하지
    않는다(실측: `SyntaxError`). 그쪽에서는 빈 dict 가 돌아오고, 키는 발행 레지스트리의
    `key_columns` 가 대신한다 — 값은 같고 출처만 다르다.

    발행이 만든 제약은 이름이 `ont_pub_` 로 시작하므로 남의 제약과 구분된다.
    """

    classes: dict[str, list[str]] = {}
    try:
        rows = _read(
            "SHOW CONSTRAINTS YIELD name, labelsOrTypes, properties "
            "WHERE name STARTS WITH $prefix RETURN labelsOrTypes, properties",
            {"prefix": CONSTRAINT_PREFIX},
        )
    except Exception:  # noqa: BLE001 - ontological-db 는 SHOW 를 파싱하지 못한다
        return classes
    for row in rows:
        labels = row.get("labelsOrTypes") or []
        if labels:
            classes[str(labels[0])] = [str(p) for p in (row.get("properties") or [])]
    return classes


def schema_api_classes() -> dict[str, list[str]]:
    """그래프 스키마에 등재된 **온톨로지 클래스** → 키 속성.

    존재는 `db.labels()`(이식 가능), 키는 `SHOW CONSTRAINTS`(Neo4j 만) 에서 온다.

    `db.labels()` 를 그대로 클래스 목록으로 쓸 수는 없다. 같은 그래프에 카탈로그
    (`Table`·`Column`)·text2sql(`RULE`·`QUESTION`)·analyzer(`MODULE`)·domain-layer
    (`OntologyType`)의 라벨이 섞여 있기 때문이다. 그래서 **발행 레지스트리가 아는 이름과
    교집합**을 취한다 — 레지스트리는 "무엇이 내 것인가"를, 스키마 API 는 "그중 실제로
    그래프 스키마에 올라와 있는가"를 답한다.
    """

    keys = schema_api_keys()
    labels = graph_labels()
    if not labels:
        # 스키마 API 를 못 쓰는 백엔드에서는 제약 정보만으로 답한다.
        return keys

    published = _registry_class_keys()
    classes: dict[str, list[str]] = {}
    for name, key in published.items():
        if name in labels:
            classes[name] = keys.get(name) or key
    # 제약은 있는데 레지스트리에 없는 것(고아)도 스키마 API 쪽 사실이므로 남긴다.
    for name, key in keys.items():
        classes.setdefault(name, key)
    return classes


def _registry_class_keys() -> dict[str, list[str]]:
    """발행 레지스트리가 아는 클래스명 → 키 컬럼."""

    rows = _read(
        f"MATCH (:{MODEL_LABEL})-[:HAS_CLASS]->(c:{CLASS_LABEL}) "
        f"OPTIONAL MATCH (c)-[:HAS_BINDING]->(b:{BINDING_LABEL}) "
        "RETURN c.class_name AS class_name, b.key_columns AS key_columns"
    )
    result: dict[str, list[str]] = {}
    for row in rows:
        name = row.get("class_name")
        if name:
            result[str(name)] = [str(k) for k in _loads(row.get("key_columns"), [])]
    return result


def schema_api_properties() -> dict[str, list[str]]:
    """스키마 API 로 라벨별 속성을 얻는다.

    `db.schema.nodeTypeProperties()` 는 **실제 노드를 샘플링**하므로 인스턴스가 0건인 가상
    클래스는 나오지 않는다(실측: 8개 중 5개만). 그래서 이것만으로는 부족하고, 가상 클래스의
    컬럼은 발행 레지스트리가 채운다. 한계를 감추지 않고 호출부가 알도록 분리해 둔다.
    """

    props: dict[str, list[str]] = {}
    try:
        rows = _read(
            "CALL db.schema.nodeTypeProperties() YIELD nodeLabels, propertyName "
            "RETURN nodeLabels, propertyName"
        )
    except Exception:  # noqa: BLE001 - 백엔드가 이 프로시저를 막아도 조회는 계속돼야 한다
        return props
    for row in rows:
        for label in row.get("nodeLabels") or []:
            name = row.get("propertyName")
            if name:
                props.setdefault(str(label), []).append(str(name))
    return props


def schema_api_relationships() -> list[tuple[str, str, str]]:
    """스키마 API 로 (출발 라벨, 관계 타입, 도착 라벨) 을 얻는다.

    `db.schema.visualization()` 역시 인스턴스에서 유추하므로, 가상 클래스가 걸린 관계는
    나오지 않는다. 발행 레지스트리의 관계와 **합집합**으로 쓴다.
    """

    edges: list[tuple[str, str, str]] = []
    try:
        rows = _read(
            "CALL db.schema.visualization() YIELD relationships "
            "RETURN [r IN relationships | "
            "  [head(labels(startNode(r))), type(r), head(labels(endNode(r)))]] AS edges"
        )
    except Exception:  # noqa: BLE001
        return edges
    for row in rows:
        for edge in row.get("edges") or []:
            if isinstance(edge, list) and len(edge) == 3 and all(edge):
                edges.append((str(edge[0]), str(edge[1]), str(edge[2])))
    return edges


def list_classes(schema_name: str | None = None) -> list[dict]:
    """발행된 클래스와 각 클래스의 바인딩 요약.

    **클래스의 존재와 키는 그래프 스키마 API(`SHOW CONSTRAINTS`)가 권위다.** 레지스트리는
    스키마 API 가 구조적으로 담을 수 없는 것만 채운다 — 설명, 데이터소스 바인딩, 그리고
    인스턴스가 0건이라 샘플링에 잡히지 않는 가상 클래스의 속성 목록.

    `column_map` 은 **싣지 않는다.** 이 함수는 스키마 지도를 만드는 데 쓰이고, 지도에 모든
    컬럼을 실으면 그것이 바로 이 기능이 없애려는 스키마 과부하다. 컬럼은 클래스 하나를
    지목해서 `get_binding()` 으로 가져간다.
    """

    native_keys = schema_api_classes()
    native_props = schema_api_properties()

    rows = _read(
        f"MATCH (m:{MODEL_LABEL})-[:HAS_CLASS]->(c:{CLASS_LABEL}) "
        "WHERE $schema_name IS NULL OR m.name = $schema_name "
        f"OPTIONAL MATCH (c)-[:HAS_BINDING]->(b:{BINDING_LABEL}) "
        f"OPTIONAL MATCH (b)-[:HAS_BEHAVIOR]->(h:{BEHAVIOR_LABEL}) "
        "RETURN m.name AS schema_name, c.class_name AS class_name, "
        "       c.description AS description, c.binding_kind AS binding_kind, "
        "       c.properties AS properties, "
        "       b.datasource AS datasource, b.source_schema AS source_schema, "
        "       b.table_name AS table_name, b.key_columns AS key_columns, "
        "       count(h) AS behavior_count "
        "ORDER BY c.class_name",
        {"schema_name": schema_name},
    )

    classes = []
    seen: set[str] = set()
    for row in rows:
        name = row.get("class_name")
        seen.add(name)
        # 속성은 스키마 API 를 먼저 본다. 가상 클래스는 노드가 0건이라 거기 없으므로
        # 레지스트리가 채운다 — 어느 쪽에서 왔는지 `property_source` 로 밝힌다.
        sampled = sorted(set(native_props.get(name, [])))
        registry_props = [
            p.get("name")
            for p in _loads(row.get("properties"), [])
            if isinstance(p, dict) and p.get("name")
        ]
        entry = {
            "schema_name": row.get("schema_name"),
            "class_name": name,
            "description": row.get("description") or "",
            "binding_kind": row.get("binding_kind") or "materialized",
            "property_names": sampled or registry_props,
            "property_source": "graph_schema_api" if sampled else "published_registry",
            # 그래프 자체의 스키마에 등재됐는가. 키는 SHOW CONSTRAINTS 가 준 것이다.
            "native": name in native_keys,
            "native_key": native_keys.get(name, []),
            "behavior_count": int(row.get("behavior_count") or 0),
        }
        if row.get("datasource"):
            # 외부 표면에는 {datasource, schema, table} 수준만 나간다 — host·port·계정은
            # 애초에 발행되지도 않았다 (constitution V, spec 001 FR-022).
            entry["source"] = {
                "datasource": row.get("datasource"),
                "schema": row.get("source_schema") or "",
                "table": row.get("table_name") or "",
            }
            entry["key_columns"] = _loads(row.get("key_columns"), [])
        classes.append(entry)

    # 스키마 API 에는 있는데 레지스트리에 없는 클래스 — 발행이 반쯤 적용됐거나 레지스트리가
    # 지워진 경우다. 조용히 빼면 "클래스가 사라졌다"가 되고 원인을 짚을 수 없으므로 드러낸다.
    if schema_name is None:
        for name, key in sorted(native_keys.items()):
            if name in seen:
                continue
            classes.append({
                "schema_name": None,
                "class_name": name,
                "description": "",
                "binding_kind": "materialized",
                "property_names": sorted(set(native_props.get(name, []))),
                "property_source": "graph_schema_api",
                "native": True,
                "native_key": key,
                "behavior_count": 0,
                "orphaned": "그래프 스키마에는 등재돼 있으나 발행 레지스트리에 없습니다. "
                            "다시 발행하세요.",
            })

    return sorted(classes, key=lambda c: c["class_name"])


def list_relationships(schema_name: str | None = None) -> list[dict]:
    """발행된 관계 유형.

    `properties` 의 `join` 항목이 "어느 컬럼으로 이어지는가"를 담는다 — 그래프 결과에서
    데이터소스로 건너갈 때 쓰인다 (`schema_ontology.py` 가 FK 에서 만들어 넣는 값).
    """

    rows = _read(
        f"MATCH (m:{MODEL_LABEL})-[:HAS_RELATIONSHIP]->(r:{RELATIONSHIP_LABEL}) "
        "WHERE $schema_name IS NULL OR m.name = $schema_name "
        "RETURN m.name AS schema_name, r.name AS name, r.from_class AS from_class, "
        "       r.to_class AS to_class, r.description AS description, "
        "       r.properties AS properties ORDER BY r.name",
        {"schema_name": schema_name},
    )

    # 스키마 API 가 실제로 확인해 준 엣지. 인스턴스에서 유추하므로 가상 클래스가 걸린 관계는
    # 여기 없다 — 그래서 이것을 **대체가 아니라 표시**로만 쓴다.
    observed = set(schema_api_relationships())

    result = [
        {
            "schema_name": row.get("schema_name"),
            "name": row.get("name"),
            "from_class": row.get("from_class") or "",
            "to_class": row.get("to_class") or "",
            "description": row.get("description") or "",
            "properties": _loads(row.get("properties"), []),
            # 그래프에 실제 인스턴스 엣지가 있는가. 가상 클래스가 걸린 관계는 false 이며
            # 그것이 정상이다 — 키 값으로만 이어지기 때문이다.
            "observed_in_graph": (
                str(row.get("from_class") or ""),
                str(row.get("name") or ""),
                str(row.get("to_class") or ""),
            ) in observed,
        }
        for row in rows
    ]
    return result


def get_binding(class_name: str, schema_name: str | None = None) -> dict | None:
    """클래스 **하나**의 바인딩 전체 — 컬럼 매핑과 behavior 명세까지.

    JIT 핀포인트 조회의 뒷단이다. `sql_template` 을 포함해서 돌려준다 — 런타임이 behavior 를
    실행하려면 필요하다. 외부로 나가기 전에 지우는 것은 MCP 어댑터의 책임이다
    (spec 001 FR-021).

    같은 클래스명이 **여러 발행 모델에** 있으면 임의로 하나를 고르지 않고 모호하다고
    알린다. 인스턴스 노드는 클래스 라벨로 식별되므로 이름이 겹치면 서로 다른 그룹의 것이
    섞이고, 조용히 고르면 에이전트가 **다른 테이블의 컬럼으로** SQL 을 쓴다
    (spec 009 Edge Case — "대상에 같은 이름의 클래스가 다른 스키마 그룹에 존재할 때").
    """

    owners = _read(
        f"MATCH (m:{MODEL_LABEL})-[:HAS_CLASS]->(c:{CLASS_LABEL} {{class_name: $class_name}}) "
        f"-[:HAS_BINDING]->(:{BINDING_LABEL}) "
        "RETURN m.name AS schema_name ORDER BY schema_name",
        {"class_name": class_name},
    )
    names = [row["schema_name"] for row in owners]
    if schema_name is None and len(names) > 1:
        raise AmbiguousClass(class_name, names)

    rows = _read(
        f"MATCH (m:{MODEL_LABEL})-[:HAS_CLASS]->(c:{CLASS_LABEL} {{class_name: $class_name}}) "
        f"-[:HAS_BINDING]->(b:{BINDING_LABEL}) "
        "WHERE $schema_name IS NULL OR m.name = $schema_name "
        f"OPTIONAL MATCH (b)-[:HAS_BEHAVIOR]->(h:{BEHAVIOR_LABEL}) "
        "RETURN c.class_name AS class_name, c.description AS description, "
        "       b.datasource AS datasource, b.source_schema AS source_schema, "
        "       b.table_name AS table_name, b.extra_tables AS extra_tables, "
        "       b.key_columns AS key_columns, b.column_map AS column_map, "
        "       b.base_conditions AS base_conditions, b.label_property AS label_property, "
        "       b.default_limit AS default_limit, "
        "       collect({name: h.behavior_name, description: h.description, "
        "                parameters: h.parameters, sql_template: h.sql_template, "
        "                output_columns: h.output_columns, result_kind: h.result_kind, "
        "                max_rows: h.max_rows, golden_question: h.golden_question, "
        "                behavior_type: h.behavior_type}) AS behaviors",
        {"class_name": class_name, "schema_name": schema_name},
    )
    if not rows:
        return None

    row = rows[0]
    behaviors = []
    for item in row.get("behaviors") or []:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        # 판별자가 없는 옛 발행물은 SQL 이다 (계약 §1). 키네틱 액션은 `HAS_ACTION` 으로 따로
        # 매달려 이 경로에 오지 않지만, 혹시 섞여 들어와도 SQL 로 실행하지 않는다.
        if (item.get("behavior_type") or "sql") != "sql":
            continue
        behaviors.append({
            "name": item.get("name"),
            "description": item.get("description") or "",
            "parameters": _loads(item.get("parameters"), []),
            "sql_template": item.get("sql_template") or "",
            "output_columns": _loads(item.get("output_columns"), []),
            "result_kind": item.get("result_kind") or "rows",
            "max_rows": int(item.get("max_rows") or 200),
            "golden_question": item.get("golden_question") or "",
        })

    return {
        "class_name": row.get("class_name"),
        "description": row.get("description") or "",
        "datasource": row.get("datasource") or "",
        "source_schema": row.get("source_schema") or "",
        # SQLite 쪽 이름과 맞춘다 — `allowed_tables()` 등 기존 함수가 이 키를 읽는다.
        "table_name": row.get("table_name") or "",
        "extra_tables": _loads(row.get("extra_tables"), []),
        "key_columns": _loads(row.get("key_columns"), []),
        "column_map": _loads(row.get("column_map"), []),
        "base_conditions": _loads(row.get("base_conditions"), []),
        "label_property": row.get("label_property") or "",
        "default_limit": int(row.get("default_limit") or 100),
        "behaviors": behaviors,
    }


#: 라벨/속성 이름으로 안전한 형태. Cypher 에 이름을 끼워 넣기 전에 검사한다 — 백틱으로
#: 감싸도 백틱 자체가 들어오면 인젝션이 된다. 한글 속성명은 정상 값이므로 허용한다.
_NAME_PATTERN = re.compile(r"^[A-Za-z_가-힣][A-Za-z0-9_가-힣]*$")

#: 한 클래스에서 훑을 속성 수 상한. 넓은 테이블에서 OR 절이 끝없이 길어지는 것을 막는다.
_MAX_SEARCH_PROPERTIES = 24


def _searchable_properties(targets: list[str]) -> dict[str, list[str]]:
    """클래스별로 어휘 검색에 쓸 **선언된** 속성 이름."""

    result: dict[str, list[str]] = {}
    for entry in list_classes():
        name = entry.get("class_name")
        if name not in targets:
            continue
        names = [
            p for p in (entry.get("property_names") or [])
            if isinstance(p, str) and _NAME_PATTERN.match(p) and p != "embedding"
        ]
        result[name] = names[:_MAX_SEARCH_PROPERTIES]
    return result


def resolve_entities(
    text: str, class_name: str | None = None, limit: int = 5
) -> dict:
    """자연어 이름을 실제 인스턴스와 그 식별자로 해소한다 (entity resolution).

    사람은 `PROD-001` 이 아니라 "고정밀 베어링 A형" 이라고 말한다. 그 말을 캐노니컬 키로
    바꾸지 못하면 그래프 탐색을 시작할 수조차 없다.

    두 경로를 **함께** 쓴다. 하나로는 이 플랫폼의 인스턴스를 다 덮지 못하기 때문이다.

    - **벡터 검색** — 문서에서 온 엔티티에 동작한다. 임베딩 텍스트는 `name`/`title`/
      `content` 로만 만들어진다 (`embedding.node_text_for_embedding`).
    - **어휘 매칭** — 카탈로그에서 결정적으로 생성된 엔티티에 동작한다. 그쪽은 속성명이
      컬럼명(`product_name`·`material_name`)이라 `name` 이 없고, 그래서 **임베딩 텍스트가
      비어 벡터 검색으로는 영원히 찾히지 않는다.** 실측: 시드한 인스턴스 121건 중 임베딩을
      가진 것 0건.

    어느 경로로 찾았는지 `matched_by` 로 밝힌다 — 결과가 비었을 때 색인이 없는 것인지
    정말 없는 것인지 구분해야 한다.
    """

    query = (text or "").strip()
    if not query:
        return {"error": "찾을 이름(text)이 필요합니다.", "matches": []}

    published = set(schema_api_classes())
    if class_name and class_name not in published:
        return {
            "error": f"'{class_name}' 은 발행된 클래스가 아닙니다.",
            "known_classes": sorted(published),
            "matches": [],
        }
    targets = [class_name] if class_name else sorted(published)
    cap = max(1, min(int(limit or 5), 20))

    matches: list[dict] = []
    seen: set[tuple] = set()

    # 1) 어휘 매칭 — 캐노니컬 키가 목적이므로 정확/부분 일치가 가장 신뢰할 만하다.
    #
    # 두 가지를 이식성 때문에 이렇게 쓴다 (둘 다 ontological-db 에서 실측으로 깨졌다):
    #
    # - `properties(n)` 대신 노드를 **통째로** 받는다. 그쪽 Cypher 에 `properties()` 가
    #   없다. 노드를 받으면 드라이버가 클라이언트에서 속성을 푼다.
    # - `n[k]` **동적 속성 접근을 쓰지 않는다.** `keys()` 로 훑는 방식은
    #   *"cannot cast jsonb string to type integer"* 로 실패한다(인덱싱으로 해석된다).
    #   대신 **발행된 속성 이름**으로 정적 접근을 펼친다 — 어차피 온톨로지가 선언한
    #   속성만 검색 대상이어야 맞다.
    searchable = _searchable_properties(targets)
    for target in targets:
        names = searchable.get(target) or []
        if not names:
            continue
        clause = " OR ".join(
            f"toLower(toString(n.`{name}`)) CONTAINS toLower($text)" for name in names
        )
        rows = _read(
            f"MATCH (n:_Entity:`{target}`) WHERE {clause} "
            "RETURN n, elementId(n) AS _element_id LIMIT $limit",
            {"text": query, "limit": cap},
        )
        for row in rows:
            node = row.get("n") or {}
            props = {k: v for k, v in dict(node).items() if k != "embedding"}
            key = (target, json.dumps(props, sort_keys=True, default=str))
            if key in seen:
                continue
            seen.add(key)
            matches.append({
                "class_name": target,
                # 어느 노드에서 왔는지. 궤적 하이라이트가 이 값을 쓴다 (spec 012 FR-013).
                "_element_id": row.get("_element_id"),
                "properties": props,
                "matched_by": "lexical",
            })

    # 2) 벡터 검색 — 문서 기반 엔티티를 위한 보완. 색인이 없으면 조용히 건너뛴다.
    vector_note = None
    if len(matches) < cap:
        try:
            from ..ontology.embedding import hyde_embed

            vec = hyde_embed(query)
            if not all(v == 0.0 for v in vec[:10]):
                rows = _read(
                    "CALL db.index.vector.queryNodes('entity_embedding_vector', $k, $vec) "
                    "YIELD node, score "
                    "WITH node, score "
                    "WHERE any(l IN labels(node) WHERE l IN $classes) "
                    "RETURN [l IN labels(node) WHERE l <> '_Entity'][0] AS class_name, "
                    "       node, score, elementId(node) AS _element_id",
                    {"k": cap, "vec": vec, "classes": targets},
                )
                for row in rows:
                    props = {
                        k: v for k, v in dict(row.get("node") or {}).items()
                        if k != "embedding"
                    }
                    key = (row.get("class_name"), json.dumps(props, sort_keys=True, default=str))
                    if key in seen:
                        continue
                    seen.add(key)
                    matches.append({
                        "class_name": row.get("class_name"),
                        "_element_id": row.get("_element_id"),
                        "properties": props,
                        "matched_by": "vector",
                        "score": row.get("score"),
                    })
        except Exception as exc:  # noqa: BLE001 - 색인·임베딩 부재는 정상 상태다
            vector_note = f"벡터 검색을 쓸 수 없습니다: {str(exc)[:120]}"

    result = {
        "query": query,
        "matches": matches[:cap],
        "count": len(matches[:cap]),
        # 캐노니컬 키가 무엇인지 함께 준다 — 그래프 탐색에 쓸 값이 그것이다.
        "key_columns": {t: schema_api_classes().get(t, []) for t in targets},
    }
    if vector_note:
        result["note"] = vector_note
    if not matches:
        result["note"] = (
            "일치하는 인스턴스가 없습니다. 카탈로그에서 생성된 클래스는 `name` 속성이 없어 "
            "벡터 검색으로 찾히지 않으므로, 이름의 일부를 그대로 넣어 보세요."
        )
    return result


def all_bindings() -> list[dict]:
    """발행된 모든 바인딩. SQL 허용 테이블 목록을 만드는 데 쓴다 (spec 001 FR-018)."""

    rows = _read(
        f"MATCH (b:{BINDING_LABEL}) "
        "RETURN b.class_name AS class_name, b.datasource AS datasource, "
        "       b.source_schema AS source_schema, b.table_name AS table_name, "
        "       b.extra_tables AS extra_tables"
    )
    return [
        {
            "class_name": row.get("class_name"),
            "datasource": row.get("datasource") or "",
            "source_schema": row.get("source_schema") or "",
            "table_name": row.get("table_name") or "",
            "extra_tables": _loads(row.get("extra_tables"), []),
        }
        for row in rows
    ]


def native_labels() -> set[str]:
    """그래프 자체의 스키마에 등재된 라벨.

    발행이 네이티브 투영까지 마쳤는지 확인하는 용도다. 클래스 목록의 **권위는 아니다** —
    이 목록에는 다른 서비스의 라벨이 섞여 있다.
    """

    try:
        return {str(row["label"]) for row in _read("CALL db.labels() YIELD label RETURN label")}
    except Exception:  # noqa: BLE001 - 백엔드가 이 프로시저를 막아도 조회는 계속돼야 한다
        return set()
