"""그래프에 발행된 온톨로지 위에서 도는 하이브리드 RAG 도구들.

`adapters.py` 와 나란히 있지만 출처가 다르다. 그쪽은 스튜디오의 SQLite 를 읽고, 여기는
`ontology_runtime` 을 통해 **그래프만** 읽는다. 그래서 이 도구들은 ontology-studio 가 떠
있지 않은 런타임 전용 환경에서도 답한다.

세 도구가 하나의 흐름을 이룬다 — 제안된 2-step JIT 스키마 전달 그대로다.

    graph://schema            어떤 클래스가 있고 어느 것이 데이터소스를 갖는지 (컬럼 없음)
    ontology_graph_cypher     토폴로지 탐색. 결과 노드에 갈 곳(_datasource_refs)을 붙여 준다
    ontology_get_datasource_schema   그 클래스 **하나**의 컬럼만
    ontology_query_datasource_sql    바인딩된 테이블 안에서 집계

왜 마지막 두 개가 따로 필요한가: 기존 `behavior_list()` 는 인자 없이 부르면 모든 가상
클래스의 모든 컬럼을 한 번에 돌려준다. 그것이 정확히 이 기능이 없애려는 스키마 과부하다.
"""

from __future__ import annotations

import json
import re

from ...shared.kernel.settings import get_settings
from ..ontology import datasource_exec
from ..ontology_runtime import graph_schema

#: Cypher 로 건드리면 안 되는 라벨.
#:
#: 온톨로지와 데이터 패브릭 카탈로그가 **같은 그래프**를 쓰고, `:DataSource` 노드는
#: `host`/`port`/`user`/`password` 를 **평문**으로 갖는다 (docs/catalog-schema.md "자격증명").
#: 기존 `_is_readonly_cypher()` 에는 라벨 허용목록이 없어서 `MATCH (d:DataSource) RETURN
#: d.password` 가 그대로 통과한다 — 스튜디오 UI 안에서는 운영자가 보는 것이지만, 외부
#: MCP 클라이언트에게는 자격증명 유출이다.
BLOCKED_LABELS = ("DataSource", "Schema", "Table", "Column")

#: 발행 레지스트리도 막는다. `sql_template` 이 여기 들어 있어서, 열어 두면 FR-021 이
#: 우회된다 — 도구로는 안 주면서 Cypher 로는 읽히는 상태가 된다.
BLOCKED_LABELS_REGISTRY = (
    "_OntologyModel",
    "_OntologyClass",
    "_OntologyBinding",
    "_OntologyBehavior",
    "_OntologyRelationship",
)

_ALL_BLOCKED = BLOCKED_LABELS + BLOCKED_LABELS_REGISTRY

_CYPHER_COMMENT_PATTERN = re.compile(r"//.*?$|/\*.*?\*/", re.MULTILINE | re.DOTALL)
_WRITE_CLAUSE_PATTERN = re.compile(
    r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|FOREACH|CALL|LOAD\s+CSV)\b",
    re.IGNORECASE,
)


def _blocked_label_used(query: str) -> str | None:
    """차단 라벨을 참조하는지 본다.

    `:Label` 형태와 `labels(n)` 문자열 비교를 모두 본다. 후자를 빼면
    `MATCH (n) WHERE 'DataSource' IN labels(n)` 로 그냥 우회된다.
    """

    stripped = _CYPHER_COMMENT_PATTERN.sub(" ", query or "")
    for label in _ALL_BLOCKED:
        if re.search(rf":\s*`?{re.escape(label)}`?\b", stripped, re.IGNORECASE):
            return label
        if re.search(rf"['\"]{re.escape(label)}['\"]", stripped, re.IGNORECASE):
            return label
    return None


def _datasource_gate() -> dict | None:
    """라이브 데이터 확장이 꺼져 있으면 그 사실을 돌려준다 (spec 001 FR-023)."""

    if not get_settings().mcp_allow_datasource_expansion:
        return {
            "error": "데이터소스 확장이 비활성화되어 있습니다 "
                     "(MCP_ALLOW_DATASOURCE_EXPANSION=false).",
            "disabled": True,
        }
    return None


#: 2-step 추론 가이드를 담은 스킬. 본문을 여기 적지 않는다 — 파이썬에 지시문을 조립하면
#: 원천이 두 벌이 되고, 한쪽에서 고친 것이 다른 쪽에 반영되지 않는다 (constitution).
PROMPT_SKILL = "ontologic-agentic-rag"


def agentic_rag_prompt() -> str:
    """스킬 파일에서 2-step 가이드를 읽어 온다. 참조 자료도 함께 실어 준다.

    참조 자료를 붙이는 이유: MCP 프롬프트를 받는 클라이언트는 스킬 폴더를 파일로 읽을 수
    없다. 본문만 주면 "references/two-step-retrieval.md 를 읽으세요"가 따라갈 수 없는
    지시가 된다.
    """

    try:
        from ..agent_session.skill_registry import load_skill

        skill = load_skill(PROMPT_SKILL)
    except Exception as exc:  # noqa: BLE001
        return (
            f"[{PROMPT_SKILL} 스킬을 읽을 수 없습니다: {exc}]\n\n"
            "graph://schema 를 먼저 읽고, 관계 탐색은 ontology_graph_cypher, "
            "데이터소스 스키마는 ontology_get_datasource_schema(class_name), "
            "집계는 ontology_query_datasource_sql 순서로 사용하세요."
        )

    parts = [skill.body]
    for name, content in sorted(skill.references.items()):
        parts.append(f"\n\n---\n\n# 참조: {name}\n\n{content}")
    return "".join(parts)


# ---------------------------------------------------------------------------
# graph://schema
# ---------------------------------------------------------------------------

def graph_schema_resource() -> dict:
    """발행된 온톨로지의 지도 — 클래스·관계와 "누가 데이터소스를 갖는가"까지.

    **컬럼을 싣지 않는다.** 여기서 토큰이 터지지 않는 것이 이 설계의 요점이고, 컬럼은
    `ontology_get_datasource_schema(class)` 로 필요할 때 한 클래스만 가져간다.
    """

    try:
        models = graph_schema.published_models()
    except Exception as exc:  # noqa: BLE001
        return {"error": f"그래프에서 온톨로지를 읽을 수 없습니다: {exc}"}

    if not models:
        # 빈 배열만 주면 "카탈로그가 비었는지 발행을 안 했는지" 구분되지 않는다.
        return {
            "models": [],
            "classes": [],
            "relationships": [],
            "note": "그래프에 발행된 온톨로지가 없습니다. Ontology Studio 에서 "
                    "POST /api/schema/{schema_id}/publish 로 발행하세요.",
        }

    try:
        classes = graph_schema.list_classes()
        relationships = graph_schema.list_relationships()
    except Exception as exc:  # noqa: BLE001
        return {"error": f"그래프에서 온톨로지를 읽을 수 없습니다: {exc}"}

    return {
        "models": models,
        "classes": classes,
        "relationships": relationships,
        "counts": {
            "classes": len(classes),
            "virtual_classes": sum(1 for c in classes if c.get("binding_kind") == "virtual"),
            "relationships": len(relationships),
        },
        "usage": "데이터성 질문은 ontology_get_datasource_schema(class_name) 로 그 클래스의 "
                 "컬럼을 먼저 확인한 뒤 ontology_query_datasource_sql 로 집계하세요.",
    }


# ---------------------------------------------------------------------------
# ontology_graph_cypher
# ---------------------------------------------------------------------------

def _datasource_refs_by_class() -> dict[str, list[dict]]:
    """클래스 → 그 클래스에서 한 홉으로 닿는 가상 클래스 목록.

    가상 클래스는 그래프에 노드가 0건이므로 관계를 따라갈 수 없다. 이어지는 유일한 방법이
    **키 값**이고, 그 키가 어느 컬럼인지는 발행된 관계의 `join` 속성에 들어 있다
    (`schema_ontology.py` 가 외래키에서 만들어 넣는다).

    이것이 제안서의 "반환 데이터에 dataSourceId 포함"에 해당한다. 이 플랫폼에서는 바인딩이
    노드가 아니라 **클래스**에 붙으므로 노드 속성으로는 성립하지 않는다.
    """

    classes = {c["class_name"]: c for c in graph_schema.list_classes()}
    refs: dict[str, list[dict]] = {}

    for rel in graph_schema.list_relationships():
        for near, far in (
            (rel.get("from_class"), rel.get("to_class")),
            (rel.get("to_class"), rel.get("from_class")),
        ):
            target = classes.get(far or "")
            if not target or target.get("binding_kind") != "virtual":
                continue
            join = ""
            for prop in rel.get("properties") or []:
                if isinstance(prop, dict) and prop.get("name") == "join":
                    join = prop.get("description") or ""
            refs.setdefault(near or "", []).append({
                "class": far,
                **(target.get("source") or {}),
                "via_relationship": rel.get("name"),
                "join_on": join,
            })

    # 자기 자신이 가상 클래스이면 그것도 단서다.
    for name, entry in classes.items():
        if entry.get("binding_kind") == "virtual":
            refs.setdefault(name, []).append({
                "class": name,
                **(entry.get("source") or {}),
                "via_relationship": None,
                "join_on": "",
            })
    return refs


def resolve_entity(text: str, class_name: str = "", limit: int = 5, context: str = "") -> dict:
    """자연어 이름 → 실제 인스턴스와 캐노니컬 키.

    그래프 탐색은 키 값에서 시작한다. 사용자가 준 것은 이름이므로 그 사이를 메운다.
    기본은 후보 생성 → 크로스 인코더 재순위 → 판정(`entity_resolution`). `ER_MODE=baseline` 이면
    예전 방식(문장 전체 부분일치 → HyDE 벡터)으로 돈다 — 적중률 비교용.
    """

    import os

    try:
        if os.environ.get("ER_MODE", "rerank").strip().lower() == "baseline":
            return graph_schema.resolve_entities(text, class_name.strip() or None, limit)
        from ..ontology_runtime import entity_resolution

        return entity_resolution.resolve(text, class_name.strip() or None, limit, context or "")
    except Exception as exc:  # noqa: BLE001
        return {"error": f"엔티티를 해소할 수 없습니다: {exc}", "matches": []}


def graph_cypher(query: str, params: str = "{}", as_of: str = "", known_at: str = "") -> dict:
    """읽기 전용 Cypher. 카탈로그·레지스트리 라벨은 막고, 결과에 갈 곳을 붙인다.

    as_of    그 날짜에 유효했던 값으로 답한다(유효 시각) — 개정 전후 조문, 만기 전후 상품.
    known_at 그 시각에 기록돼 있던 값으로 답한다(기록 시각) — 나중에 정정된 것을 정정 전대로.
    둘 다 Bolt 트랜잭션 메타데이터(validAt / systemAt)로 넘긴다. 시점 관리를 지원하지 않는
    그래프 저장소(Neo4j)는 메타데이터를 무시하므로, 그 경우 응답의 `at` 은 참고용이다.
    """

    text = (query or "").strip()
    if not text:
        return {"error": "query 가 필요합니다."}

    stripped = _CYPHER_COMMENT_PATTERN.sub(" ", text)
    if _WRITE_CLAUSE_PATTERN.search(stripped):
        return {
            "error": "읽기 전용 조회만 허용됩니다. MATCH / OPTIONAL MATCH / WHERE / "
                     "WITH / RETURN 중심의 Cypher 만 사용하세요."
        }

    blocked = _blocked_label_used(text)
    if blocked:
        return {
            "error": f"'{blocked}' 라벨은 조회할 수 없습니다. 이 라벨은 데이터 패브릭 "
                     "카탈로그와 발행 레지스트리에 속하며 접속 정보와 SQL 템플릿을 "
                     "포함합니다. 온톨로지 인스턴스(:_Entity)를 조회하세요."
        }

    try:
        parsed = json.loads(params) if params else {}
    except ValueError as exc:
        return {"error": f"params 가 올바른 JSON 이 아닙니다: {exc}"}

    settings = get_settings()
    try:
        from neo4j import READ_ACCESS

        from ..ontology.tools import (
            _try_inject_element_ids,
            get_driver,
            session_kwargs,
        )

        from neo4j import Query

        at = {k: v for k, v in (("validAt", (as_of or "").strip()), ("systemAt", (known_at or "").strip())) if v}
        driver = get_driver()
        with driver.session(**session_kwargs(default_access_mode=READ_ACCESS)) as session:
            records = list(session.run(Query(text, metadata=at) if at else text, parsed))
            # 노드를 통째로 RETURN 했는가. 아니면 궤적의 근거가 결과에 없다.
            has_node = any(
                hasattr(value, "labels") for record in records for value in record.values()
            )
            eid_rows = [] if has_node else _try_inject_element_ids(text, parsed, session)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}

    cap = settings.mcp_max_results
    truncated = len(records) > cap
    refs = _datasource_refs_by_class()

    rows = []
    for record in records[:cap]:
        row = {}
        annotations: list[dict] = []
        for key, value in record.items():
            if hasattr(value, "labels"):  # neo4j Node
                # `_element_id` 를 함께 싣는다. 이것이 없으면 답변을 만든 노드가 무엇인지
                # 클라이언트가 되짚을 수 없다 — 스튜디오의 궤적 하이라이트가 정확히 이
                # 값을 쓴다 (spec 012 FR-013). 내부 id 일 뿐 새로 드러나는 정보가 아니다;
                # `ontology_query` 의 `sources` 가 이미 같은 값을 내보낸다.
                row[key] = {"_element_id": value.element_id, **dict(value)}
                for label in value.labels:
                    if label == "_Entity":
                        continue
                    for ref in refs.get(label, []):
                        if ref not in annotations:
                            annotations.append(ref)
            elif hasattr(value, "type") and hasattr(value, "start_node"):  # Relationship
                row[key] = {"type": value.type, **dict(value)}
            else:
                row[key] = value
        if annotations:
            row["_datasource_refs"] = annotations
        rows.append(row)

    # 행 단위 주석은 **노드를 통째로 RETURN 했을 때만** 붙는다. 그런데 에이전트는 보통
    # `RETURN m.material_id AS material_id` 처럼 필요한 속성만 고른다(그게 토큰 면에서
    # 옳다). 그러면 단서가 통째로 사라진다 — 실측으로 겪었다.
    #
    # 그래서 **질의가 언급한 라벨**에서도 뽑아 응답 최상단에 싣는다. RETURN 모양과 무관하게
    # 항상 붙으므로, 이쪽이 실제로 신뢰할 수 있는 경로다.
    referenced = {
        label for label in refs
        if re.search(rf":\s*`?{re.escape(label)}`?\b", stripped)
    }
    top_refs: list[dict] = []
    for label in sorted(referenced):
        for ref in refs.get(label, []):
            entry = {"from_class": label, **ref}
            if entry not in top_refs:
                top_refs.append(entry)

    # 에이전트는 보통 `RETURN s.name, s.load_pct` 처럼 필요한 속성만 고른다(토큰 면에서
    # 옳다). 그러면 결과에 노드가 없고, 답변을 만든 노드가 무엇이었는지 되짚을 근거가
    # 사라진다 — 스튜디오의 궤적 하이라이트가 그때 조용히 비게 된다 (spec 012 FR-013).
    # 그럴 때는 같은 MATCH 를 element id 만 RETURN 하도록 다시 써서 회수한다. 내장 경로
    # (`_run_readonly_query`)가 쓰는 **같은 헬퍼**다 — 규칙을 두 벌로 만들지 않는다.
    for row, eid_row in zip(rows, eid_rows):
        eid = eid_row.get("_element_id")
        if eid and "_element_id" not in row:
            row["_element_id"] = eid

    result = {
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
        **({"note": f"상위 {cap}건만 반환했습니다."} if truncated else {}),
        **({"at": {"as_of": as_of or None, "known_at": known_at or None}} if (as_of or known_at) else {}),
    }
    if top_refs:
        result["_datasource_refs"] = top_refs
        result["_datasource_hint"] = (
            "이 질의가 다룬 클래스에서 도달 가능한 데이터소스 바인딩입니다. "
            "수치·시계열이 필요하면 ontology_get_datasource_schema(class) 로 "
            "해당 클래스의 컬럼을 먼저 받으세요."
        )
    return result


# ---------------------------------------------------------------------------
# ontology_get_datasource_schema  (JIT 핀포인트)
# ---------------------------------------------------------------------------

def get_datasource_schema(class_name: str, schema_name: str = "") -> dict:
    """클래스 **하나**의 데이터소스 스키마. 다른 클래스의 컬럼은 나가지 않는다."""

    gate = _datasource_gate()
    if gate:
        return gate

    name = (class_name or "").strip()
    if not name:
        return {"error": "class_name 이 필요합니다."}

    try:
        binding = graph_schema.get_binding(name, schema_name.strip() or None)
    except graph_schema.AmbiguousClass as exc:
        # 임의로 하나를 고르면 에이전트가 다른 테이블의 컬럼으로 SQL 을 쓴다.
        return {
            "error": str(exc),
            "ambiguous": True,
            "schema_names": exc.schema_names,
        }
    except Exception as exc:  # noqa: BLE001
        return {"error": f"그래프에서 바인딩을 읽을 수 없습니다: {exc}"}

    if not binding:
        return {
            "error": f"'{name}' 은 데이터소스에 바인딩된 클래스가 아닙니다. "
                     "graph://schema 에서 binding_kind 가 virtual 인 클래스를 고르세요."
        }

    # PII 로 표시된 컬럼은 아예 내보내지 않는다 (spec 001 FR-014).
    columns = [
        {
            "property": item.get("property"),
            "column": item.get("column"),
            "type": item.get("type"),
            "description": item.get("description") or "",
            **({"reference": True} if item.get("reference") else {}),
        }
        for item in binding.get("column_map") or []
        if isinstance(item, dict) and not item.get("pii")
    ]

    # sql_template 은 어떤 경우에도 나가지 않는다 (spec 001 FR-021). 발행물에는 들어 있고
    # 런타임이 실행에 쓰지만, 외부 표면에서는 제거한다.
    behaviors = [
        {
            "name": item.get("name"),
            "description": item.get("description") or "",
            "parameters": item.get("parameters") or [],
            "output_columns": item.get("output_columns") or [],
            "result_kind": item.get("result_kind") or "rows",
            "golden_question": item.get("golden_question") or "",
        }
        for item in binding.get("behaviors") or []
    ]

    return {
        "class_name": binding.get("class_name"),
        "description": binding.get("description") or "",
        # {datasource, schema, table} 수준만 — host·port·계정은 발행되지도 않았다.
        "source": {
            "datasource": binding.get("datasource"),
            "schema": binding.get("source_schema"),
            "table": binding.get("table_name"),
        },
        "key_columns": binding.get("key_columns") or [],
        "base_conditions": binding.get("base_conditions") or [],
        "columns": columns,
        "column_count": len(columns),
        "behaviors": behaviors,
        "usage": "SQL 에는 property 가 아니라 column 값을 쓰세요. LIMIT 은 직접 쓰지 말고 "
                 "limit 인자로 넘기세요.",
    }


# ---------------------------------------------------------------------------
# ontology_query_datasource_sql
# ---------------------------------------------------------------------------

def query_datasource_sql(sql: str, limit: int = 0) -> dict:
    """바인딩된 테이블 안에서만 도는 읽기 전용 SQL. 집계는 DB 가 한다."""

    gate = _datasource_gate()
    if gate:
        return gate

    try:
        bindings = graph_schema.all_bindings()
    except Exception as exc:  # noqa: BLE001
        return {"error": f"그래프에서 바인딩을 읽을 수 없습니다: {exc}"}

    try:
        prepared, datasource = datasource_exec.prepare_scoped_adhoc_sql(sql, bindings, limit)
    except datasource_exec.SqlBindError as exc:
        return {"error": str(exc)}

    outcome = datasource_exec.run_direct_sql(prepared, datasource)
    if outcome.get("status") != "ok":
        return {
            "error": outcome.get("error", "조회에 실패했습니다."),
            "sql": prepared,
            **({"disabled": True} if outcome.get("disabled") else {}),
        }

    cap = get_settings().datasource_agent_row_preview
    rows = outcome["rows"]
    # 직렬화 **전에** 자른다. 사후 문자열 절단은 행 중간을 잘라 깨진 JSON 을 만든다.
    truncated_for_agent = len(rows) > cap
    return {
        "status": "ok",
        "columns": outcome["columns"],
        "rows": rows[:cap],
        "row_count": outcome["row_count"],
        "truncated_for_agent": truncated_for_agent,
        "truncated": outcome.get("truncated", False),
        "sql": prepared,
        "source": {"datasource": datasource or "mindsdb"},
    }
