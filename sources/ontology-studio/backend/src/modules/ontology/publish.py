"""온톨로지 모델을 그래프에 발행한다 — 런타임이 스튜디오 없이 읽을 수 있도록.

왜 필요한가
-----------
클래스·관계·바인딩·behavior 는 지금까지 스튜디오의 SQLite 에만 있었다. 그래서 MCP 런타임은
스튜디오와 같은 머신에서 같은 파일을 열어야만 온톨로지를 볼 수 있었고, 그것이 아닌 배포
형태 — 그래프 DB 하나만 있는 런타임 전용 환경 — 에서는 온톨로지가 비어 보였다.

이 모듈이 그 간극을 메운다. **읽는 쪽은 그래프만 본다** (`ontology_runtime`). 쓰는 쪽인
여기만 SQLite 를 안다.

표현은 두 층이다. 자세한 근거와 실측은 `docs/graph-schema-contract.md`.

1. **네이티브 스키마 투영** — 클래스는 라벨, 키는 제약. 인스턴스가 0건인 가상 클래스도
   제약을 선언하면 `db.labels()` / `db.schema.visualization()` 에 등재된다(실측 확인).
   앵커 노드를 만들지 않으므로 "가상 클래스의 저장 인스턴스는 0건"(spec 001 SC-001)이
   유지된다.
2. **발행 레지스트리** — `_Ontology*` 노드. `db.labels()` 는 카탈로그·text2sql·analyzer·
   domain-layer 의 라벨까지 섞어 돌려주므로 "무엇이 이 온톨로지의 클래스인가"는 라벨만으로
   판정할 수 없다. 바인딩·behavior 처럼 라벨로 표현할 수 없는 것도 여기 담긴다.

`_` 접두를 쓰는 이유: domain-layer 가 **같은 그래프에** `:OntologySchema` / `:OntologyType`
/ `:OntologyBehavior` 를 이미 쓴다 (`domain-layer/app/services/schema_store.py:345,382,645`).
접두가 없으면 서로 다른 두 온톨로지가 한 라벨에 섞인다.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any

from .tools import get_driver, session_kwargs

#: 발행 형식 버전. 런타임이 읽을 수 없는 형식을 조용히 반쯤 해석하지 않도록
#: (spec 009 FR-021), 리더가 이 값을 확인한다.
FORMAT_VERSION = 1

#: 레지스트리 라벨. 전부 `_` 접두 — 위 독스트링의 충돌 회피.
MODEL_LABEL = "_OntologyModel"
CLASS_LABEL = "_OntologyClass"
BINDING_LABEL = "_OntologyBinding"
BEHAVIOR_LABEL = "_OntologyBehavior"
RELATIONSHIP_LABEL = "_OntologyRelationship"

#: `_OntologyBehavior` 의 판별자 (metamodel-direction §3·§6). SQL behavior 는 바인딩 아래
#: `HAS_BEHAVIOR` 로, 키네틱 액션은 클래스 아래 `HAS_ACTION` 으로 매달린다 — 라벨은 같고
#: 종류는 이 값이 가른다. 판별자가 없는 옛 발행물은 `'sql'` 로 읽는다.
BEHAVIOR_TYPE_SQL = "sql"
BEHAVIOR_TYPE_ACTION = "action"
ACTION_REL = "HAS_ACTION"

REGISTRY_LABELS = (
    MODEL_LABEL,
    CLASS_LABEL,
    BINDING_LABEL,
    BEHAVIOR_LABEL,
    RELATIONSHIP_LABEL,
)

#: 발행이 만드는 제약 이름의 접두. 삭제할 때 "내가 만든 것"만 고르는 근거가 된다.
CONSTRAINT_PREFIX = "ont_pub_"

#: 라벨로 쓸 수 없는 이름을 조용히 넘기지 않기 위한 검사. 한글은 정상 값이므로 허용한다
#: (constitution — "한글 클래스명을 식별자로 변환할 때 `가-힣` 를 보존한다").
_LABEL_PATTERN = re.compile(r"^[A-Za-z_가-힣][A-Za-z0-9_가-힣]*$")


class PublishError(RuntimeError):
    """발행을 진행할 수 없다. 부분 적용 대신 멈춘다."""


def _validate_label(name: str, kind: str) -> str:
    """라벨/관계타입으로 쓸 이름을 검사한다.

    백틱으로 감싸면 대부분의 문자가 통과하지만, 백틱 자체가 들어오면 인젝션이 된다.
    이스케이프해서 통과시키는 대신 거부한다 — SQL 파라미터에 대해 constitution 이
    요구하는 것과 같은 태도다.
    """

    value = (name or "").strip()
    if not value:
        raise PublishError(f"{kind} 이름이 비어 있습니다.")
    if not _LABEL_PATTERN.match(value):
        raise PublishError(
            f"{kind} 이름 '{value}' 은 라벨로 쓸 수 없습니다. "
            "영문/한글로 시작하고 영숫자·밑줄만 포함해야 합니다."
        )
    return value


def _constraint_name(class_name: str) -> str:
    """제약 이름을 만든다.

    클래스명이 한글일 수 있고 제약 이름에는 그대로 쓰기 어려우므로 해시를 붙인다.
    같은 클래스는 항상 같은 이름을 얻어야 한다 — 그래야 재발행이 멱등이다.
    """

    digest = hashlib.sha1(class_name.encode("utf-8")).hexdigest()[:10]
    return f"{CONSTRAINT_PREFIX}{digest}"


def _json(value: Any) -> str:
    """그래프 속성에 담기 위한 직렬화.

    Neo4j 속성은 중첩 구조를 담지 못하므로 `column_map` 같은 것은 JSON 문자열로 넣는다.
    리더가 같은 규칙으로 되돌린다.
    """

    return json.dumps(value or [], ensure_ascii=False)


def _key_property(binding: dict | None, cls: dict) -> str | None:
    """제약을 걸 속성 하나를 고른다.

    복합키를 Community 에디션에서 UNIQUE 로 거는 것은 가능하지만, 목적이 '라벨을 그래프
    스키마에 등재하는 것'이므로 대표 키 하나면 충분하다. 키가 없으면 제약을 만들지 않고
    인덱스로 대신한다.
    """

    if binding:
        keys = binding.get("key_columns") or []
        if keys:
            return str(keys[0])
    keys = cls.get("key_columns") or []
    if keys:
        return str(keys[0])
    for prop in cls.get("properties") or []:
        if isinstance(prop, dict) and prop.get("name"):
            return str(prop["name"])
    return None


def _collect(schema_id: str) -> dict:
    """발행 대상을 SQLite 에서 모은다.

    담는 항목은 spec 009 FR-002 가 이미 열거한 것을 따른다 — 새로 정의하지 않는다.
    """

    from ..agent_session.session_store import (
        get_schema,
        list_actions_for_schema,
        list_behaviors_for_schema,
        list_bindings_for_schema,
    )

    schema = get_schema(schema_id)
    if not schema:
        raise PublishError(f"스키마 그룹을 찾을 수 없습니다: {schema_id}")

    bindings = {b["class_name"]: b for b in list_bindings_for_schema(schema_id)}
    behaviors: dict[str, list[dict]] = {}
    for behavior in list_behaviors_for_schema(schema_id):
        behaviors.setdefault(behavior["class_name"], []).append(behavior)
    # 키네틱 액션 (spec 014). 바인딩과 무관하다 — materialized 클래스에도 붙는다.
    actions: dict[str, list[dict]] = {}
    for action in list_actions_for_schema(schema_id):
        actions.setdefault(action["class_name"], []).append(action)

    return {
        "schema": schema,
        "bindings": bindings,
        "behaviors": behaviors,
        "actions": actions,
    }


def plan(schema_id: str) -> dict:
    """무엇이 발행될지 계산한다. 그래프를 건드리지 않는다 (spec 009 FR-008)."""

    collected = _collect(schema_id)
    schema = collected["schema"]
    bindings = collected["bindings"]
    behaviors = collected["behaviors"]
    actions = collected.get("actions") or {}

    classes = []
    for cls in schema.get("classes", []):
        name = _validate_label(cls["class_name"], "클래스")
        binding = bindings.get(name)
        classes.append({
            "class_name": name,
            "binding_kind": cls.get("binding_kind") or "materialized",
            "property_count": len(cls.get("properties") or []),
            "has_binding": binding is not None,
            "behavior_count": len(behaviors.get(name, [])),
            "action_count": len(actions.get(name, [])),
            "constraint": _constraint_name(name),
            "key_property": _key_property(binding, cls),
            "source": (
                f"{binding['datasource']}.{binding.get('source_schema') or ''}."
                f"{binding.get('table_name') or ''}"
                if binding else None
            ),
        })

    relationships = [
        {
            "name": _validate_label(rel["name"], "관계 유형"),
            "from_class": rel.get("from_class"),
            "to_class": rel.get("to_class"),
        }
        for rel in schema.get("relationships", [])
    ]

    return {
        "schema_id": schema_id,
        "schema_name": schema.get("name"),
        "format_version": FORMAT_VERSION,
        "classes": classes,
        "relationships": relationships,
        "counts": {
            "classes": len(classes),
            "virtual_classes": sum(1 for c in classes if c["binding_kind"] == "virtual"),
            "relationships": len(relationships),
            "behaviors": sum(c["behavior_count"] for c in classes),
            "actions": sum(c["action_count"] for c in classes),
        },
    }


def _existing_constraints(session) -> dict[str, str] | None:
    """발행이 만든 제약만 이름→라벨로 돌려준다.

    남의 제약(카탈로그·text2sql·analyzer)을 지우지 않기 위해 접두로 거른다
    (constitution IV — 만든 것만 지운다).

    `SHOW CONSTRAINTS` 는 Cypher 관리 명령이라 ontological-db 의 파서가 받지 않는다.
    그때는 `None` 을 돌려주고 호출부가 **정리를 건너뛴다** — 목록을 못 읽는 상태에서
    지우기를 시도하면 무엇을 지우는지 모르는 채 지우는 셈이 된다.
    """

    result: dict[str, str] = {}
    try:
        records = list(session.run(
            "SHOW CONSTRAINTS YIELD name, labelsOrTypes "
            "WHERE name STARTS WITH $prefix RETURN name, labelsOrTypes",
            {"prefix": CONSTRAINT_PREFIX},
        ))
    except Exception:  # noqa: BLE001 - 미지원 백엔드
        return None
    for record in records:
        labels = record.get("labelsOrTypes") or []
        result[record["name"]] = labels[0] if labels else ""
    return result


def _write_action(session, schema_id: str, class_name: str, action: dict) -> None:
    """키네틱 액션 하나를 계약 §1 모양 그대로 쓴다.

    `(c:_OntologyClass)-[:HAS_ACTION]->(a:_OntologyBehavior {behavior_type:'action'})`.
    JSON 값은 문자열로 직렬화한다 — `_json` 은 빈 값을 `[]` 로 쓰므로 객체인 필드
    (`parameters`·`arg_mapping`)는 빈 객체를 직접 넣는다. kinetic-action 이 `[]` 를 객체로
    읽으려다 실패하지 않게 하기 위해서다.
    """

    session.run(
        f"MATCH (m:{MODEL_LABEL} {{schema_id: $schema_id}})"
        f"-[:HAS_CLASS]->(c:{CLASS_LABEL} {{class_name: $class_name}}) "
        f"CREATE (a:{BEHAVIOR_LABEL} {{behavior_name: $behavior_name}}) "
        "SET a.behavior_type = $behavior_type, a.class_name = $class_name, "
        "    a.schema_id = $schema_id, a.description = $description, "
        "    a.parameters = $parameters, a.key_property = $key_property, "
        "    a.system = $system, a.operation_id = $operation_id, "
        "    a.arg_mapping = $arg_mapping, a.effect = $effect, "
        "    a.confirm_threshold = $confirm_threshold, a.max_targets = $max_targets, "
        "    a.policy = $policy, a.compensate = $compensate, "
        "    a.writeback_property = $writeback_property, a.version = $version, "
        "    a.steps = $steps "
        f"CREATE (c)-[:{ACTION_REL}]->(a)",
        {
            "schema_id": schema_id,
            "class_name": class_name,
            "behavior_name": action.get("action_name") or "",
            "behavior_type": BEHAVIOR_TYPE_ACTION,
            "description": action.get("description") or "",
            "parameters": (
                _json(action.get("parameters"))
                if action.get("parameters")
                else json.dumps({"type": "object", "properties": {}})
            ),
            "key_property": action.get("key_property") or "",
            "system": action.get("system") or "",
            "operation_id": action.get("operation_id") or "",
            "arg_mapping": _json(action.get("arg_mapping")) if action.get("arg_mapping") else "{}",
            "effect": action.get("effect") or "write",
            "confirm_threshold": int(action.get("confirm_threshold") or 0),
            "max_targets": int(action.get("max_targets") or 1),
            "policy": _json(action.get("policy")),
            "compensate": action.get("compensate") or "",
            "writeback_property": action.get("writeback_property") or "",
            "version": int(action.get("version") or 1),
            # 다단계(사가) 정의 (계약 §1.3). 단일 단계(구형) 정의면 **속성을 두지 않는다**
            # (null SET = 속성 없음) — 실행기는 그때 system·operation_id·arg_mapping 을
            # `main` 단계 하나로 본다. 다단계여도 위 세 값은 첫 단계로 채워 둔다(하위 호환).
            "steps": _json(action.get("steps")) if action.get("steps") else None,
        },
    )


def _write_registry(
    session, schema: dict, bindings: dict, behaviors: dict, actions: dict | None = None,
) -> None:
    """레지스트리 노드를 다시 쓴다.

    이 모델의 하위 노드만 지우고 다시 만든다. 다른 스키마 그룹과 다른 서비스의 노드는
    건드리지 않는다 (spec 009 FR-016). 액션 노드(m→c→a, 깊이 2)도 아래 정리 범위
    `[*1..3]` 안에 있으므로 재발행 때 이전 것이 남지 않는다.
    """

    schema_id = schema["id"]

    session.run(
        f"MATCH (m:{MODEL_LABEL} {{schema_id: $schema_id}}) "
        f"OPTIONAL MATCH (m)-[*1..3]->(child) "
        "WHERE any(l IN labels(child) WHERE l STARTS WITH '_Ontology') "
        "DETACH DELETE child, m",
        {"schema_id": schema_id},
    )

    session.run(
        f"MERGE (m:{MODEL_LABEL} {{schema_id: $schema_id}}) "
        "SET m.name = $name, m.description = $description, m.intent = $intent, "
        "    m.golden_questions = $golden_questions, m.golden_commands = $golden_commands, "
        "    m.format_version = $format_version, "
        "    m.published_at = $published_at",
        {
            "schema_id": schema_id,
            "name": schema.get("name") or "",
            "description": schema.get("description") or "",
            "intent": schema.get("intent") or "",
            "golden_questions": _json(schema.get("golden_questions")),
            "golden_commands": _json(schema.get("golden_commands")),
            "format_version": FORMAT_VERSION,
            "published_at": time.time(),
        },
    )

    for cls in schema.get("classes", []):
        name = cls["class_name"]
        binding = bindings.get(name)
        session.run(
            f"MATCH (m:{MODEL_LABEL} {{schema_id: $schema_id}}) "
            f"CREATE (c:{CLASS_LABEL} {{class_name: $class_name}}) "
            "SET c.description = $description, c.binding_kind = $binding_kind, "
            "    c.properties = $properties "
            "CREATE (m)-[:HAS_CLASS]->(c)",
            {
                "schema_id": schema_id,
                "class_name": name,
                "description": cls.get("description") or "",
                "binding_kind": cls.get("binding_kind") or "materialized",
                "properties": _json(cls.get("properties")),
            },
        )

        # 바인딩 검사보다 **먼저**. 액션은 materialized 클래스에도 붙으므로 아래 continue
        # 뒤에 두면 바인딩 없는 클래스의 액션이 조용히 빠진다.
        for action in (actions or {}).get(name, []):
            _write_action(session, schema_id, name, action)

        if not binding:
            continue

        # 자격증명은 어떤 형태로도 싣지 않는다 — 데이터소스는 이름으로만 지칭한다
        # (constitution V, spec 009 FR-003). 카탈로그의 :DataSource 노드가 평문
        # password 를 갖는 것과 대조된다. 발행물은 그것을 복제하지 않는다.
        session.run(
            f"MATCH (m:{MODEL_LABEL} {{schema_id: $schema_id}})"
            f"-[:HAS_CLASS]->(c:{CLASS_LABEL} {{class_name: $class_name}}) "
            f"CREATE (b:{BINDING_LABEL} {{class_name: $class_name}}) "
            "SET b.datasource = $datasource, b.source_schema = $source_schema, "
            "    b.table_name = $table_name, b.extra_tables = $extra_tables, "
            "    b.key_columns = $key_columns, b.column_map = $column_map, "
            "    b.base_conditions = $base_conditions, b.label_property = $label_property, "
            "    b.default_limit = $default_limit "
            "CREATE (c)-[:HAS_BINDING]->(b)",
            {
                "schema_id": schema_id,
                "class_name": name,
                "datasource": binding.get("datasource") or "",
                "source_schema": binding.get("source_schema") or "",
                "table_name": binding.get("table_name") or "",
                "extra_tables": _json(binding.get("extra_tables")),
                "key_columns": _json(binding.get("key_columns")),
                "column_map": _json(binding.get("column_map")),
                "base_conditions": _json(binding.get("base_conditions")),
                "label_property": binding.get("label_property") or "",
                "default_limit": int(binding.get("default_limit") or 100),
            },
        )

        for behavior in behaviors.get(name, []):
            # sql_template 은 발행물에 들어간다 — 런타임이 behavior 를 실행하려면 필요하다.
            # 대신 MCP 응답에는 나가지 않는다 (spec 001 FR-021). 그 차단은 리더가 아니라
            # MCP 어댑터가 담당한다.
            session.run(
                f"MATCH (c:{CLASS_LABEL} {{class_name: $class_name}})"
                f"<-[:HAS_CLASS]-(m:{MODEL_LABEL} {{schema_id: $schema_id}}) "
                f"MATCH (c)-[:HAS_BINDING]->(b:{BINDING_LABEL}) "
                f"CREATE (h:{BEHAVIOR_LABEL} {{behavior_name: $behavior_name}}) "
                "SET h.behavior_type = $behavior_type, "
                "    h.class_name = $class_name, h.description = $description, "
                "    h.parameters = $parameters, h.sql_template = $sql_template, "
                "    h.output_columns = $output_columns, h.result_kind = $result_kind, "
                "    h.max_rows = $max_rows, h.golden_question = $golden_question "
                "CREATE (b)-[:HAS_BEHAVIOR]->(h)",
                {
                    "schema_id": schema_id,
                    "class_name": name,
                    "behavior_name": behavior.get("behavior_name") or "",
                    "behavior_type": BEHAVIOR_TYPE_SQL,
                    "description": behavior.get("description") or "",
                    "parameters": _json(behavior.get("parameters")),
                    "sql_template": behavior.get("sql_template") or "",
                    "output_columns": _json(behavior.get("output_columns")),
                    "result_kind": behavior.get("result_kind") or "rows",
                    "max_rows": int(behavior.get("max_rows") or 200),
                    "golden_question": behavior.get("golden_question") or "",
                },
            )

    for rel in schema.get("relationships", []):
        session.run(
            f"MATCH (m:{MODEL_LABEL} {{schema_id: $schema_id}}) "
            f"CREATE (r:{RELATIONSHIP_LABEL} {{name: $name}}) "
            "SET r.from_class = $from_class, r.to_class = $to_class, "
            "    r.description = $description, r.properties = $properties "
            "CREATE (m)-[:HAS_RELATIONSHIP]->(r)",
            {
                "schema_id": schema_id,
                "name": rel["name"],
                "from_class": rel.get("from_class") or "",
                "to_class": rel.get("to_class") or "",
                "description": rel.get("description") or "",
                "properties": _json(rel.get("properties")),
            },
        )


#: 서브타입을 선언하기 위해 잠깐 만들었다 지우는 노드의 표식.
_DECLARE_MARKER = "__ontology_publish_declare"


def _declare_subtype(session, label: str) -> None:
    """클래스를 `_Entity` 의 **하위 타입**으로 선언한다.

    Neo4j 는 라벨을 자유로운 집합으로 보지만 ontological-db 에는 **진짜 타입 시스템**이
    있어서, 한 노드가 `(:_Entity:MfgProduct)` 를 함께 지려면 둘이 한 상속 사슬 위에
    있어야 한다. 그리고 순서가 중요하다 (실측):

    - `_Entity` 가 먼저 있고 클래스가 처음 등장하면 → 하위 타입으로 **자동 선언**되고
      인스턴스가 만들어진다
    - 제약이 먼저 클래스를 **루트 타입**으로 만들어 버리면 → 그 뒤로 `(:_Entity:Class)` 는
      *"no node can carry the labels … they are not on one inheritance chain"* 로
      **영구히 막힌다**

    그래서 제약보다 **먼저** 노드를 하나 만들었다 지운다. 남는 것은 타입 선언뿐이고 인스턴스
    수는 0으로 돌아온다. Neo4j 에서는 만들었다 지우는 무해한 왕복이고(라벨은 곧이어 만드는
    제약이 등재한다), 양쪽에서 같은 Cypher 가 돈다 — 저장소 분기가 아니다 (원칙 0).
    """

    session.run(f"CREATE (n:_Entity:`{label}` {{{_DECLARE_MARKER}: true}})")
    session.run(f"MATCH (n:_Entity:`{label}` {{{_DECLARE_MARKER}: true}}) DELETE n")


def _project_native_schema(session, planned: list[dict]) -> list[str]:
    """클래스를 그래프 자체의 스키마에 등재한다.

    가상 클래스는 인스턴스가 0건이라 데이터에서 유추되지 않는다. 제약을 선언하면 노드 없이도
    `db.labels()` 에 나타난다 — `docs/graph-schema-contract.md` 의 실측.
    """

    created: list[str] = []
    for entry in planned:
        label = entry["class_name"]

        # 제약보다 먼저. 순서가 뒤집히면 ontological-db 에서 이 클래스는 인스턴스를
        # 영원히 갖지 못한다 (위 `_declare_subtype` 참조).
        try:
            _declare_subtype(session, label)
        except Exception:  # noqa: BLE001 - 선언이 안 돼도 제약은 걸어 본다
            pass

        key = entry.get("key_property")
        if not key or not _LABEL_PATTERN.match(str(key)):
            # 키로 쓸 속성이 없으면 제약을 건너뛴다. materialized 클래스는 인스턴스가
            # 있으면 어차피 라벨이 보이고, 없으면 보일 것도 없다.
            continue
        name = entry["constraint"]
        session.run(
            f"CREATE CONSTRAINT {name} IF NOT EXISTS "
            f"FOR (n:`{label}`) REQUIRE n.`{key}` IS UNIQUE"
        )
        created.append(name)
    return created


def _drop_stale_constraints(session, keep: set[str]) -> list[str]:
    """이전 발행이 남긴, 이번에 쓰이지 않는 제약을 지운다.

    목록을 읽을 수 없는 백엔드에서는 아무것도 지우지 않는다. 남는 것이 있을 수는 있어도,
    무엇을 지우는지 모르는 채 지우는 것보다 낫다 (constitution IV).
    """

    existing = _existing_constraints(session)
    if existing is None:
        return []

    dropped = []
    for name in existing:
        if name not in keep:
            session.run(f"DROP CONSTRAINT {name} IF EXISTS")
            dropped.append(name)
    return dropped


def publish(schema_id: str, dry_run: bool = False) -> dict:
    """스키마 그룹을 그래프에 발행한다.

    멱등이다 — 같은 그룹을 다시 발행하면 결과 상태가 같다 (spec 009 FR-018).
    """

    planned = plan(schema_id)
    if dry_run:
        return {"status": "planned", "dry_run": True, **planned}

    collected = _collect(schema_id)
    driver = get_driver()
    with driver.session(**session_kwargs()) as session:
        _write_registry(
            session,
            collected["schema"],
            collected["bindings"],
            collected["behaviors"],
            collected.get("actions"),
        )
        created = _project_native_schema(session, planned["classes"])
        dropped = _drop_stale_constraints(session, set(created))

    # kinetic-action 에 카탈로그를 다시 읽으라고 알린다. **실패해도 발행은 성공이다** —
    # 실행기는 주기적으로도 다시 읽는다. 액션이 0개가 된 경우도 알려야 지운 것이 반영된다.
    from ..kinetic.client import refresh_catalog_quietly

    return {
        "status": "ok",
        "dry_run": False,
        **planned,
        "constraints_created": created,
        "constraints_dropped": dropped,
        "kinetic_refresh": refresh_catalog_quietly(),
    }


def unpublish(schema_id: str) -> dict:
    """발행물을 거둔다. 자기 라벨 범위만 건드린다 (constitution IV)."""

    driver = get_driver()
    with driver.session(**session_kwargs()) as session:
        classes = [
            record["class_name"]
            for record in session.run(
                f"MATCH (:{MODEL_LABEL} {{schema_id: $schema_id}})"
                f"-[:HAS_CLASS]->(c:{CLASS_LABEL}) RETURN c.class_name AS class_name",
                {"schema_id": schema_id},
            )
        ]
        session.run(
            f"MATCH (m:{MODEL_LABEL} {{schema_id: $schema_id}}) "
            "OPTIONAL MATCH (m)-[*1..3]->(child) "
            "WHERE any(l IN labels(child) WHERE l STARTS WITH '_Ontology') "
            "DETACH DELETE child, m",
            {"schema_id": schema_id},
        )
        dropped = []
        for class_name in classes:
            name = _constraint_name(class_name)
            session.run(f"DROP CONSTRAINT {name} IF EXISTS")
            dropped.append(name)

    # 거둔 모델의 액션이 실행기 카탈로그에 남지 않도록 (best-effort, 발행과 같은 규칙).
    from ..kinetic.client import refresh_catalog_quietly

    return {
        "status": "ok",
        "schema_id": schema_id,
        "constraints_dropped": dropped,
        "kinetic_refresh": refresh_catalog_quietly(),
    }
