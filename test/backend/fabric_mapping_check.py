"""발행본의 연결 정보를 패브릭에 저장한다 (ontology/fabric_mapping.py) — 조인 키의 해석 · 문서의 모양 · 다른 것만 맞추기.

`runtime/studio` 의 파이썬으로 돈다: test/backend-fabric-mapping.test.js 가 부른다. 그래프와 패브릭은 흉내 낸다.
    PYTHONPATH=runtime/studio/app runtime/studio/python/bin/python3 test/backend/fabric_mapping_check.py
"""

import json
import os
import tempfile

TMP = tempfile.TemporaryDirectory()
os.environ.update({"SESSION_DB_PATH": os.path.join(TMP.name, "sessions.db"), "NEO4J_URI": "bolt://127.0.0.1:1"})

from backend.src.modules.ontology import datafabric_client as dc, fabric_mapping as fm  # noqa: E402

results = {}


def check(name, got, want=True):
    results[name] = got == want
    print(("ok   " if got == want else "FAIL ") + name + ("" if got == want else f" — {got!r}, expected {want!r}"), flush=True)


def key(f, t, **more):
    return {"name": "join_key", "from_column": f, "to_column": t, **more}


def on(*pairs, condition="", remark=""):
    return {"on": [list(p) for p in pairs], "condition": condition, "remark": remark}


# 조인 키 — 표기는 운영 온톨로지에 실제로 있는 것들
check("열 하나", fm.joins_of([key("a", "b")]), [on(("a", "b"))])
check("복합 키", fm.joins_of([key("EQP_ID,SLOT_NO", "EQP_ID, SLOT_NO")]), [on(("EQP_ID", "EQP_ID"), ("SLOT_NO", "SLOT_NO"))])
check("출발 열 둘 중 하나", fm.joins_of([key("A_NE|Z_NE", "ne")]), [on(("A_NE", "ne")), on(("Z_NE", "ne"))])
check("도착 열 둘 중 하나", fm.joins_of([key("ref", "name|id")]), [on(("ref", "name")), on(("ref", "id"))])
check("항목 둘, 도착 열이 같으면 또는", fm.joins_of([key("A", "n"), key("Z", "n")]), [on(("A", "n")), on(("Z", "n"))])
check("항목 둘, 모두 다르면 함께", fm.joins_of([key("ne_id", "ne_id"), key("aid", "aid")]), [on(("ne_id", "ne_id"), ("aid", "aid"))])
check("대소문자만 다른 열은 같은 열", len(fm.joins_of([key("A", "n"), key("Z", "N")])), 2)
check("조건은 각자의 것", fm.joins_of([key("L", "CD", condition="G='L'"), key("I", "CD", condition="G='I'")]),
      [on(("L", "CD"), condition="G='L'"), on(("I", "CD"), condition="G='I'")])
check("함께 맞는 열의 조건은 합친다", fm.joins_of([key("a", "b", condition="x=1"), key("c", "d", condition="y=2 OR z=3")]),
      [on(("a", "b"), ("c", "d"), condition="(x=1) AND (y=2 OR z=3)")])
check("변환이 필요하면 사유를 남긴다", fm.joins_of([key("ref", "SN", transform="ref = 'L'||SN")]), [on(("ref", "SN"), remark="transform: ref = 'L'||SN")])
check("수가 다른 복합 키", fm.joins_of([key("a,b", "c")]), [on(remark="열의 수가 다름: a,b → c")])
check("짝을 정할 수 없는 목록", fm.joins_of([key("a|b", "c|d|e")]), [on(remark="열의 짝을 정할 수 없음: a|b → c|d|e")])
check("조인 키가 없음", [fm.joins_of(x) for x in ([], None, [{"name": "source"}], {"a": 1}, [key("", "b")])], [[], [], [], [], []])

# 그래프와 패브릭 흉내
graph = {"m1": 10.5, "m2": 20.25, "empty": 1.0}
bindings = [
    {"id": "m1", "name": "Port", "datasource": "net", "source_schema": "net", "table_name": "TB_PORT", "key_columns": '["EQP_ID","PORT_NO"]',
     "column_map": json.dumps([{"property": "no", "column": "PORT_NO", "type": "integer"}, {"property": "담당자", "column": "OWNER", "pii": True}, {"property": "x"}]),
     "base_conditions": '[{"column":"USE_YN","op":"=","value":"Y"}]', "label_property": "no"},
    {"id": "m1", "name": "Node", "datasource": "net", "source_schema": None, "table_name": "TB_NODE", "key_columns": '["ID"]', "column_map": "[]", "base_conditions": None, "label_property": None},
    {"id": "m1", "name": "Virtual", "datasource": "fabric:sample", "table_name": "Item", "key_columns": "[]", "column_map": "[]"},
    {"id": "m2", "name": "Rule", "datasource": "rules", "source_schema": "rules", "table_name": "rule", "key_columns": '["id"]', "column_map": "깨진 값", "base_conditions": "[]", "label_property": ""},
]
relations = [
    {"id": "m1", "name": "AT", "from_class": "Port", "to_class": "Node", "properties": json.dumps([key("EQP_ID", "ID")])},
    {"id": "m1", "name": "DOC", "from_class": "Port", "to_class": "문서", "properties": "[]"},
    {"id": "m1", "name": "OF", "from_class": "Virtual", "to_class": "Node", "properties": json.dumps([key("a", "b")])},
]


def fake_graph(cypher, params=None):
    ids = (params or {}).get("ids")
    if "DISTINCT" in cypher:
        return [{"id": b["id"], "published_at": graph[b["id"]], "datasource": b["datasource"]} for b in bindings if b["id"] in graph]
    if "HAS_BINDING" in cypher:
        return [b for b in bindings if b["id"] in ids]
    if "HAS_RELATIONSHIP" in cypher:
        return [r for r in relations if r["id"] in ids]
    return [{"id": i, "name": "온톨로지 " + i, "published_at": v} for i, v in graph.items() if i in ids]


store, calls = {"ghost": "1"}, []


def put(d):
    calls.append("put " + d["mapping"])
    store[d["mapping"]] = d["revision"]
    return {"mapping": d["mapping"], "revision": d["revision"], "issues": []}


def drop(i):
    calls.append("drop " + i)
    del store[i]


fm._graph = fake_graph
dc.is_enabled, dc.put_mapping, dc.drop_mapping = (lambda: True), put, drop
dc.list_mappings = lambda: [{"mapping": k, "revision": v} for k, v in store.items()]

doc = fm.documents(["m1"])[0]
check("문서의 머리", [doc[k] for k in ("format", "mapping", "name", "revision")], [1, "m1", "온톨로지 m1", "10.5"])
check("가상 노드에 연결된 클래스는 제외", [c["class"] for c in doc["classes"]], ["Node", "Port"])
check("클래스", doc["classes"][1], {
    "class": "Port", "datasource": "net", "schema": "net", "table": "TB_PORT", "keys": ["EQP_ID", "PORT_NO"], "label_property": "no",
    "conditions": [{"column": "USE_YN", "op": "=", "value": "Y"}],
    "properties": [{"property": "no", "column": "PORT_NO", "type": "integer", "pii": False}, {"property": "담당자", "column": "OWNER", "type": "", "pii": True}]})
check("양쪽이 테이블인 관계만", doc["relations"], [{"relation": "AT", "from": "Port", "to": "Node", "joins": [on(("EQP_ID", "ID"))]}])
check("깨진 열 목록은 빈 목록", fm.documents(["m2"])[0]["classes"][0]["properties"], [])

r = fm.sync()
check("처음: 둘을 저장하고 없는 것을 삭제", (calls[:], r["unchanged"]), (["put m1", "put m2", "drop ghost"], 0))
calls.clear(); r = fm.sync()
check("같으면 아무것도 하지 않음", (calls[:], r["unchanged"], r["stored"]), ([], 2, []))
graph["m2"] = 21.0; r = fm.sync()
check("번호가 바뀐 것만", (calls[:], store["m2"]), (["put m2"], "21.0"))
calls.clear(); fm.sync(force=["m1"])
check("발행한 자리에서는 번호가 같아도 다시", calls[:], ["put m1"])
calls.clear(); del graph["m1"]; fm.sync(force=["m1"])
check("발행을 취소한 것은 삭제", calls[:], ["drop m1"])


def down():
    raise dc.CatalogUnavailable("설치된 og_fabric 이 …")


dc.list_mappings = down
check("실패는 결과로", fm.sync_quietly(["m2"]), {"status": "error", "error": "설치된 og_fabric 이 …"})
dc.is_enabled = lambda: False
check("패브릭을 쓰지 않는 설정", fm.sync_quietly()["status"], "skipped")

print(f"{sum(results.values())}/{len(results)} passed")
raise SystemExit(0 if all(results.values()) else 1)
