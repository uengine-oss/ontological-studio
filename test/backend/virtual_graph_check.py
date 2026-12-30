"""엔티티 그래프에 보이는 가상 클래스의 관계 (ontology/virtual_graph.py) — 조인 키에 적힌 대로만 잇는다.

`runtime/studio` 의 파이썬으로 돈다: test/backend-virtual-graph.test.js 가 부른다. 세션 저장소와 원천은 흉내 낸다.
    PYTHONPATH=runtime/studio/app runtime/studio/python/bin/python3 test/backend/virtual_graph_check.py
"""

import os
import tempfile

TMP = tempfile.TemporaryDirectory()
os.environ.update({"SESSION_DB_PATH": os.path.join(TMP.name, "sessions.db"), "NEO4J_URI": "bolt://127.0.0.1:1"})

from backend.src.modules.agent_session import session_store as store  # noqa: E402
from backend.src.modules.ontology import virtual_graph as vg  # noqa: E402

results = {}


def check(name, got, want=True):
    results[name] = got == want
    print(("ok   " if got == want else "FAIL ") + name + ("" if got == want else f" — {got!r}, expected {want!r}"), flush=True)


def key(f, t, **more):
    return {"name": "join_key", "from_column": f, "to_column": t, **more}


# 원천: 클래스 → 행. 첫 열이 키다. 속성 이름은 열 이름과 다르게 한다(p_<열>)
TABLES = {
    "Hit": [{"id": 1, "div": "CB", "ref": "7"}, {"id": 2, "div": "NE", "ref": "7"}, {"id": 3, "div": None, "ref": "8"}],
    "Cable": [{"sn": 7, "a": "N1", "z": "N2", "up": 8, "grp": "X"}, {"sn": 8, "a": "N1", "z": "N1", "up": None, "grp": "Y"}],
    "Node": [{"ne": "N1", "grp": "X"}, {"ne": "N2", "grp": "Y"}],
    "Alarm": [{"no": 1, "ne": "N1", "aid": "1"}, {"no": 2, "ne": "N2", "aid": "2"}],
    "Port": [{"pid": 10, "ne": "N1", "aid": "1"}, {"pid": 11, "ne": "N1", "aid": "2"}, {"pid": 12, "ne": "N2", "aid": "2"}, {"pid": 13, "ne": "N2", "aid": "9"}],
}
SECRET = {("Node", "secret")}
fetched = []


def binding(c):
    cols = list(TABLES[c][0]) + [col for k, col in SECRET if k == c]
    return {"class_name": c, "key_columns": [cols[0]],
            "column_map": [{"column": x, "property": "p_" + x, "type": "string", "pii": (c, x) in SECRET} for x in cols]}


def fetch(c, b, filters, limit):
    fetched.append((c, filters, limit))
    out = []
    for r in TABLES[c]:
        e = {"p_" + k: v for k, v in r.items()}
        if all(str(e[p]) in map(str, v if isinstance(v, list) else [v]) for p, v in filters.items()):
            out.append({**e, "_virtual_id": f"{c}:{next(iter(r.values()))}"})
    return out[:limit]


relations = []
vg._fetch = fetch
store.list_schemas = lambda: [{"id": "s"}]
store.get_schema = lambda i: {"id": i}
store.get_schema_by_name = lambda n: {"id": "s"}
store.find_schemas_for_class = lambda c: [{"id": "s"}]
store.list_bindings_for_schema = lambda i: [binding(c) for c in TABLES]
store.find_binding_for_class = lambda c: binding(c)
store.list_relationships_for_schema = lambda i: relations


def view(f, t, *keys, cls=""):
    """이 관계 하나만 있을 때의 (선, 표시하지 않은 이유, 노드)."""
    relations[:] = [{"name": "R", "from_class": f, "to_class": t, "properties": list(keys)}]
    fetched.clear()
    g = vg.virtual_graph(cls, "")
    return (sorted((e["from"], e["to"]) for e in g["edges"]), [(x["reason"], x["detail"]) for x in g.get("excluded", [])],
            {n["id"] for n in g["nodes"]})


def edges(*a, **k):
    return view(*a, **k)[0]


check("열 하나", edges("Hit", "Cable", key("ref", "sn")), [("Hit:1", "Cable:7"), ("Hit:2", "Cable:7"), ("Hit:3", "Cable:8")])
check("추가 조건 — 출발 쪽 열", edges("Hit", "Cable", key("ref", "sn", condition="div='CB'")), [("Hit:1", "Cable:7")])
check("추가 조건 — 도착 쪽 열", edges("Cable", "Node", key("a", "ne", condition="ne = 'N2' AND grp IS NOT NULL")), [])
check("추가 조건 — IS NOT NULL", edges("Hit", "Cable", key("ref", "sn", condition="div IS NOT NULL")), [("Hit:1", "Cable:7"), ("Hit:2", "Cable:7")])
check("추가 조건 — 값이 없는 행은 <> 에도 맞지 않는다", edges("Hit", "Cable", key("ref", "sn", condition="div <> 'NE'")), [("Hit:1", "Cable:7")])
check("추가 조건 — 숫자", edges("Hit", "Cable", key("ref", "sn", condition="(id=2)")), [("Hit:2", "Cable:7")])
check("같은 클래스 사이의 조건은 조인 열이 있는 쪽", edges("Cable", "Cable", key("up", "sn", condition="up IS NOT NULL")), [("Cable:7", "Cable:8")])
check("복합 키 — A,B", edges("Alarm", "Port", key("ne,aid", "ne,aid")), [("Alarm:1", "Port:10"), ("Alarm:2", "Port:12")])
check("복합 키 — 항목 둘", edges("Alarm", "Port", key("ne", "ne"), {**key("aid", "aid"), "name": "join_key_2"}), [("Alarm:1", "Port:10"), ("Alarm:2", "Port:12")])
BOTH = [("Cable:7", "Node:N1"), ("Cable:7", "Node:N2"), ("Cable:8", "Node:N1")]
check("또는 — A|B, 양쪽 끝이 같은 행은 선 하나", edges("Cable", "Node", key("a|z", "ne")), BOTH)
check("또는 — 항목 둘", edges("Cable", "Node", key("a", "ne"), {**key("z", "ne"), "name": "join_key_2"}), BOTH)

# 판정할 수 없는 조인은 선을 그리지 않고 이유를 알린다
check("변환", view("Hit", "Cable", key("ref", "sn", transform="'L'||sn"))[:2], ([], [("unclear", "transform: 'L'||sn")]))
check("다른 테이블을 거침", view("Hit", "Cable", key("id", "sn", via="m(id, sn)"))[:2], ([], [("unclear", "via: m(id, sn)")]))
for c in ("div='CB' OR id=1", "NOT (div='CB')", "nothing='1'", "div='CB' AND", "lower(div)='cb'", "div='CB' -- x"):
    check(f"알 수 없는 조건 {c}", view("Hit", "Cable", key("ref", "sn", condition=c))[:2], ([], [("condition", c)]))
check("양쪽에 있는 열의 조건은 알 수 없다", view("Cable", "Node", key("a", "ne", condition="grp='X'"))[:2], ([], [("condition", "grp='X'")]))
check("개인정보 열로는 잇지 않는다", view("Cable", "Node", key("a", "secret"))[:2], ([], [("column", "Node.secret")]))
check("조인 키가 없음", view("Hit", "Cable")[:2], ([], [("no_join", "")]))
check("「또는」 중 하나만 판정할 수 있으면 그것만", view("Cable", "Node", key("a", "ne"), {**key("z", "ne", transform="x"), "name": "join_key_2"})[:2],
      ([("Cable:7", "Node:N1"), ("Cable:8", "Node:N1")], [("unclear", "transform: x")]))

# 클래스 하나를 선택하면 이어지는 행만 더한다
got = view("Alarm", "Port", key("ne,aid", "ne,aid"), cls="Alarm")
check("선택 — 이어지지 않는 행은 더하지 않는다", got[2], {"Alarm:1", "Alarm:2", "Port:10", "Port:12"})
check("선택 — 반대 방향", view("Hit", "Cable", key("ref", "sn", condition="div='CB'"), cls="Cable")[::2], ([("Hit:1", "Cable:7")], {"Cable:7", "Cable:8", "Hit:1"}))
check("선택 — 같다는 조건은 원천에 보낸다", fetched[-1][:2], ("Hit", {"p_ref": [7, 8], "p_div": "CB"}))
check("선택 — 다른 클래스의 관계는 이유를 알리지 않는다", view("Hit", "Cable", cls="Port")[1], [])
check("limit 0", vg.virtual_graph("", "", 0)["nodes"], [])

# 화면이 부르는 API 를 거쳐도 선과 이유가 그대로 나온다
from contextlib import nullcontext  # noqa: E402
import asyncio  # noqa: E402

from backend.src.modules.ontology import api  # noqa: E402


class Driver:
    def session(self, **_):
        return nullcontext(type("S", (), {"run": lambda *_: []})())


api.get_driver = Driver
relations[:] = [{"name": "R", "from_class": "Alarm", "to_class": "Port", "properties": [key("ne,aid", "ne,aid")]},
                {"name": "V", "from_class": "Hit", "to_class": "Cable", "properties": [key("id", "sn", via="m")]}]
got = asyncio.run(api.get_graph("", "", 100))
check("GET /api/graph", (len(got["edges"]), got.get("excluded"), got.get("error")),
      (2, [{"relation": "V", "from": "Hit", "to": "Cable", "reason": "unclear", "detail": "via: m"}], None))

ok = sum(results.values())
print(f"{ok}/{len(results)} passed")
raise SystemExit(ok != len(results))
