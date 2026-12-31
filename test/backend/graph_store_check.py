"""그래프 저장소가 Neo4j 인 프로젝트 — 상위 라벨 · 노드의 클래스 · 시점 조회 거부 · 호출 제한 · 삭제 범위.

`runtime/studio` 의 파이썬으로 돈다: test/backend-graph-store.test.js 가 부른다. 데이터베이스가 필요한 검사는
NEO4J_TEST_URI(비어 있는 시험용 Neo4j — 내용을 지운다)와 NEO4J_TEST_PASSWORD 가 있을 때만 한다.
    PYTHONPATH=runtime/studio/app runtime/studio/python/bin/python3 test/backend/graph_store_check.py
"""

import json
import os
import sys
import tempfile

TMP = tempfile.TemporaryDirectory()
URI = os.environ.get("NEO4J_TEST_URI", "")
os.environ.update({
    "SESSION_DB_PATH": os.path.join(TMP.name, "sessions.db"), "GRAPH_STORE": "neo4j",
    "NEO4J_URI": URI or "bolt://127.0.0.1:1", "NEO4J_USER": "neo4j",
    "NEO4J_PASSWORD": os.environ.get("NEO4J_TEST_PASSWORD", "x"), "NEO4J_DATABASE": "neo4j",
})

from backend.src.modules.agent_session import session_store as ss  # noqa: E402
from backend.src.modules.ontology import fabric_cypher, graph_store as gs, publish, standard_profile, tools  # noqa: E402
from backend.src.modules.ontology_mcp import runtime_adapters  # noqa: E402

results = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(("ok   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)


STD = """@prefix : <http://example.org/std#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<http://example.org/std> a owl:Ontology .
:Resource a owl:Class .
:PhysicalResource a owl:Class ; rdfs:subClassOf :Resource .
:LogicalResource a owl:Class ; rdfs:subClassOf :Resource .
"""


def ontological(fn):
    os.environ["GRAPH_STORE"] = "ontological"
    try:
        return fn()
    finally:
        os.environ["GRAPH_STORE"] = "neo4j"


# ── 1. 데이터베이스 없이 ─────────────────────────────────────────────────────
sch = ss.create_schema("설비")
sid = sch["id"]
standard_profile.set_for_schema(sid, standard_profile.parse_text(STD))
ss.add_class_to_schema(sid, "Equipment", "", "[]", "PhysicalResource")
ss.add_class_to_schema(sid, "Pump", "", '[{"name": "serial_no", "type": "string", "key": true}]', "Equipment")
plainschema = ss.create_schema("일반")
ss.add_class_to_schema(plainschema["id"], "Memo", "", "[]")
gs.hierarchy()

check("상위 라벨은 넓은 것부터", gs.ancestors_of("Pump") == ["Resource", "PhysicalResource", "Equipment"], gs.ancestors_of("Pump"))
check("기준 온톨로지가 없는 스키마에는 상위 라벨이 없다", gs.ancestors_of("Memo") == [] and gs.set_ancestors("n", "Memo") == "")
check("Ontological DB 에서는 절을 붙이지 않는다", ontological(lambda: gs.set_ancestors("n", "Pump")) == "")
check("노드의 클래스는 가장 좁은 라벨", gs.class_of(["_Entity", "Resource", "Equipment", "Pump", "PhysicalResource"]) == "Pump")
check("고를 수 있는 클래스를 한정한다", gs.class_of(["Resource", "Equipment", "Pump"], {"Equipment"}) == "Equipment")
check("클래스가 없는 노드", gs.class_of(["_Entity"]) is None and gs.class_of(None) is None)

for text, refused in [
    ("MATCH (n:Pump) RETURN n.name", False),
    ("MATCH (n:Pump) RETURN apoc.text.join(collect(n.name), ',')", False),
    ("MATCH (n) WHERE n.name = 'apoc.load.json(' RETURN n", False),
    ("MATCH (n) WHERE n.path = 'C:\\\\users' RETURN n", False),
    ("RETURN apoc.cypher.runFirstColumnSingle('MATCH (n) DETACH DELETE n', {})", True),
    ("RETURN apoc . load . json('http://x')", True),
    ("RETURN `apoc`.`cypher`.runFirstColumnMany('x', {})", True),
    ("RETURN apoc.`load`.json('x')", True),
    ("\\u0043ALL apoc.load.json('x') YIELD value RETURN value", True),
]:
    check(f"호출 제한: {text[:44]}", (gs.refuse_call(text) is not None) == refused, gs.refuse_call(text))
check("호출 제한은 Neo4j 에서만", ontological(lambda: gs.refuse_call("RETURN apoc.load.json('x')")) is None)
check("쓰기 절 검사와 함께 적용", tools._is_readonly_cypher("MATCH (n) RETURN n") and not tools._is_readonly_cypher("RETURN apoc.load.json('x')"))
check("시점 조회는 오류", runtime_adapters.graph_cypher("MATCH (n:Pump) RETURN n", as_of="2026-01-01").get("error") == gs.AS_OF_UNSUPPORTED)
check("가상 노드 질의는 안내 오류", fabric_cypher.run("MATCH (n:Pump) RETURN n", "sample", 5).get("error") == gs.FABRIC_UNSUPPORTED)

# ── 2. Neo4j 에서 ────────────────────────────────────────────────────────────
if URI:
    def q(text, **p):
        with tools.get_driver().session(**tools.session_kwargs()) as s:
            return s.run(text, p).data()

    def labels(source_id):
        rows = q("MATCH (n:_Entity {_source_id: $i}) RETURN labels(n) AS l", i=source_id)
        return set(rows[0]["l"]) if rows else set()

    q("MATCH (n) DETACH DELETE n")
    q("CREATE (:Invoice {no: 1})-[:PAID_BY]->(:Person {name: '외부'})")
    q("CREATE CONSTRAINT other_app IF NOT EXISTS FOR (n:Invoice) REQUIRE n.no IS UNIQUE")
    out = json.loads(tools.batch_ingest(json.dumps({"nodes": [
        {"id": "p1", "class": "Pump", "properties": {"name": "펌프 1"}}, {"id": "e1", "class": "Equipment", "properties": {"name": "설비 1"}},
    ], "relationships": [{"from_id": "p1", "to_id": "e1", "type": "PART_OF"}]}, ensure_ascii=False), "설비"))
    check("적재한 노드가 상위 라벨을 지닌다", labels("p1") == {"_Entity", "Pump", "Equipment", "PhysicalResource", "Resource"}, (labels("p1"), out))
    check("상위 클래스로 조회하면 하위 노드가 나온다", q("MATCH (n:PhysicalResource) RETURN count(n) AS c")[0]["c"] == 2)
    json.loads(tools.batch_ingest(json.dumps({"nodes": [{"id": "m1", "class": "Memo", "properties": {"name": "메모"}}], "relationships": []}, ensure_ascii=False), "일반"))
    check("기준 온톨로지가 없는 클래스는 그대로", labels("m1") == {"_Entity", "Memo"}, labels("m1"))

    ok = json.loads(tools.schema_create_class("Equipment", schema_name="설비", parent_class="LogicalResource"))
    check("중간 클래스의 상위를 바꾸면 하위 노드까지 바뀐다", labels("p1") == {"_Entity", "Pump", "Equipment", "LogicalResource", "Resource"}, (labels("p1"), ok))

    q("CREATE (:_Entity:Pump {_source_id: 'p2', name: '직접 만든 펌프'})")
    first = publish.publish(sid)
    check("발행이 빠진 상위 라벨을 채운다", labels("p2") == {"_Entity", "Pump", "Equipment", "LogicalResource", "Resource"}, (labels("p2"), first.get("error")))
    names = lambda: {r["name"] for r in q("SHOW CONSTRAINTS YIELD name RETURN name")}  # noqa: E731
    before = {n for n in names() if n.startswith(publish.CONSTRAINT_PREFIX)}
    second = publish.publish(plainschema["id"])
    check("다른 스키마를 발행해도 앞 스키마의 제약이 남는다", before and before <= names(), (before, names(), second.get("status")))
    check("다시 발행해도 결과가 같다", publish.publish(sid).get("status") == first.get("status") and before <= names())

    from backend.src.modules.ontology_runtime import graph_schema
    rels = graph_schema.schema_api_relationships()
    check("스키마 API 가 클래스와 상위 클래스의 관계를 확인한다", {("Pump", "PART_OF", "Equipment"), ("Equipment", "PART_OF", "LogicalResource")} <= set(rels), rels)

    # 원천 테이블의 적재본 (앱의 src/main/neo4j-load.js 가 만든 것과 같은 모양)
    src = ss.create_schema("원천")
    ss.add_class_to_schema(src["id"], "Port", "", "[]")
    ss.upsert_class_binding(src["id"], "Port", "src", "port", key_columns=["ne", "aid"], column_map=[
        {"property": "ne", "column": "ne"}, {"property": "aid", "column": "aid"}, {"property": "at", "column": "at"}, {"property": "tel", "column": "tel", "pii": True}])
    ss.set_class_binding_kind(src["id"], "Port", "virtual")
    publish.publish(src["id"])
    keys = [r["properties"] for r in q("SHOW CONSTRAINTS YIELD labelsOrTypes, properties WHERE labelsOrTypes = ['Port'] RETURN properties")]
    check("복합 키 클래스의 고유 제약은 모든 키에 건다", keys == [["ne", "aid"]], keys)
    check("적재하지 않은 클래스에는 적재본이 없다", gs.loaded(ss.find_binding_for_class("Port")) is None)
    q("""CREATE (:_OntologyLoad {load: 'mark', kind: 'class', mapping: $m, name: 'Port', source: 'src..port', properties: ['ne', 'aid', 'at'],
             state: 'ready', loaded_at: '2026-01-02T00:00:00.000Z', rows: 2, read: 'source'})
         CREATE (:_Entity:Port {_source_id: 'Port:N1|1', _load: 'mark', _load_run: 1, ne: 'N1', aid: '1', at: localdatetime('2026-01-01T10:00:00')})
         CREATE (:_Entity:Port {_source_id: 'Port:N1|2', _load: 'mark', _load_run: 1, ne: 'N1', aid: '2'})
         CREATE (:_Entity:Port {_source_id: 'Port:N1|3', _load: 'mark', _load_run: 0, _load_gone: true, ne: 'N1', aid: '3'})
         CREATE (:_Entity:Port {_source_id: 'hand', ne: 'N1', aid: '9'})""", m=src["id"])
    port = ss.find_binding_for_class("Port")
    check("다른 테이블로 연결을 바꾸면 적재본이 아니다", gs.loaded(port) and gs.loaded({**port, "table_name": "other"}) is None)
    check("Ontological DB 에서는 적재본을 찾지 않는다", ontological(gs.loads) == {} and ontological(lambda: gs.not_loaded("n")) == " ")
    asked = lambda f, **k: tools._copy_answers(gs.loaded(port), port["column_map"], json.dumps(f), k.get("order_by", ""), k.get("group_by", ""))  # noqa: E731
    check("조회 위치가 원천이면 적재본을 읽지 않는다", not asked({"ne": "N1"}))
    q("MATCH (l:_OntologyLoad) SET l.read = 'copy'")
    check("적재본에 없는 속성은 원천에 묻는다", asked({"ne": "N1"}) and not asked({"tel": "1"}) and not asked({}, order_by="new"))
    got = json.loads(tools.entity_fetch("Port", json.dumps({"ne": "N1"}), order_by="aid"))
    check("적재본의 행은 원천의 행과 같은 모양이다", got.get("entities") == [
        {"ne": "N1", "aid": "1", "at": "2026-01-01 10:00:00", "_virtual_id": "Port:N1|1"}, {"ne": "N1", "aid": "2", "at": None, "_virtual_id": "Port:N1|2"}], got)
    check("적재 시각을 알린다", got.get("read_from") == "copy" and got.get("loaded_at", "").startswith("2026-01-02"), got)
    check("적재본이 아닌 노드가 있는 클래스를 고른다", gs.stored_classes(["Port", "Pump"]) == ["Port", "Pump"], gs.stored_classes(["Port", "Pump"]))
    seen = q(gs.match_stored(["Port"]) + "RETURN n._source_id AS i")
    check("적재한 행은 원천의 행으로 한 번만 보인다", [r["i"] for r in seen] == ["hand"], seen)
    q("MATCH (n:Port {_source_id: 'hand'}) DELETE n")
    q("MATCH (l:_OntologyLoad) SET l.kept = 1")
    check("모두 적재본이면 노드를 읽지 않는다", gs.stored_classes(["Port", "Pump"]) == ["Pump"] and q(gs.match_stored(["Port"]) + "RETURN n") == [])
    props = graph_schema.schema_api_properties()
    check("적재본이 있어도 다른 클래스의 속성은 노드에서 확인한다", "name" in props.get("Pump", []) and "Port" not in props, props)
    listed = next(c for c in graph_schema.list_classes("원천") if c["class_name"] == "Port")
    check("클래스 목록에 적재본이 있고 표식은 속성이 아니다", listed.get("loaded_copy", {}).get("loaded_rows") == 2 and not {*gs.LOAD_MARKS} & {*listed["property_names"]}, listed)

    with tools.get_driver().session(**tools.session_kwargs()) as s:
        node = s.run("MATCH (n:_Entity {_source_id: 'p1'}) RETURN n").single()["n"]
        check("화면에 보내는 라벨은 클래스가 먼저", gs.labels_of(node)[0] == "Pump", gs.labels_of(node))
        s.run("UNWIND range(1, 12000) AS i CREATE (:_Entity:Memo {_source_id: 'b' + i})").consume()
        n = gs.clear_studio_data(s, publish.CONSTRAINT_PREFIX)
    left = q("MATCH (n) RETURN labels(n) AS l, count(*) AS c ORDER BY c")
    check("전체 삭제는 Studio 의 노드만 지운다", sorted(r["l"][0] for r in left) == ["Invoice", "Person"], left)
    check("다른 프로그램의 관계와 제약이 남는다", q("MATCH (:Invoice)-[r:PAID_BY]->() RETURN count(r) AS c")[0]["c"] == 1 and "other_app" in names()
          and not [x for x in names() if x.startswith(publish.CONSTRAINT_PREFIX)], names())
    check("삭제한 노드 수를 알린다", n > 12000, n)
    q("MATCH (n) DETACH DELETE n")
    q("DROP CONSTRAINT other_app IF EXISTS")

bad = [k for k, v in results.items() if not v]
print(f"{len(results) - len(bad)}/{len(results)} passed")
sys.stdout.flush()
os._exit(1 if bad else 0)
