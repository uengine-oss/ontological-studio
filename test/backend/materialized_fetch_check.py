"""`_materialized_fetch` 검사 (DB 불필요): 만들어진 Cypher 와 값, 오류 응답을 본다.

질의 함수를 가짜로 바꿔, 속성별 저장값 하나를 묻는 확인 질의에는 STORED 로 답하고 마지막 질의를 기록한다.
"""

import json
import re
import sys
from datetime import date, datetime

from neo4j.time import Date, DateTime

from backend.src.modules.ontology import tools

STORED = {
    "수량": 3.5, "번호": 7, "등록일": "2026-01-31", "지점": "본점", "일자": Date(2026, 1, 31),
    "시각": DateTime(2026, 1, 31, 9, 0, 0), "긴급": True,
}
DECLARED = {"비고"}  # 온톨로지에는 있으나 값이 있는 노드가 없는 속성
last = {}


def fake_run_query(query, params=None):
    probe = re.search(r"WHERE n\.`(.+?)` IS NOT NULL RETURN n\.`.+?` AS v LIMIT 1$", query)
    if probe:
        value = STORED.get(probe.group(1))
        return [] if value is None else [{"v": value}]
    if query.endswith("RETURN n LIMIT 1") and "WHERE" not in query:
        return [{"n": dict(STORED)}]
    last.update(query=query, params=params or {})
    return []


tools._run_query = fake_run_query
tools._declared_properties = lambda class_name: set(DECLARED)

passed = total = 0


def check(name, ok, detail=""):
    global passed, total
    total += 1
    passed += bool(ok)
    if not ok:
        print("FAIL", name, detail)


def fetch(filters=None, **kwargs):
    last.clear()
    return json.loads(tools._materialized_fetch("발주", json.dumps(filters or {}, ensure_ascii=False), 50, **kwargs))


def query_is(name, out, where, params):
    q = last.get("query", "")
    check(name, not out.get("error") and where in q and last.get("params") == params, (out, dict(last)))


def refused(name, out, *words):
    text = json.dumps(out, ensure_ascii=False)
    check(name, out.get("error") and not last and all(w in text for w in words), (out, dict(last)))


query_is("숫자 범위", fetch({"수량": {"gte": 1, "lt": 5}}), "n.`수량` >= $p0 AND n.`수량` < $p1", {"p0": 1, "p1": 5})
query_is("gt·lte", fetch({"번호": {"gt": 1, "lte": 5}}), "n.`번호` > $p0 AND n.`번호` <= $p1", {"p0": 1, "p1": 5})
query_is("숫자 문자열", fetch({"번호": {"gte": "5"}}), "n.`번호` >= $p0", {"p0": 5.0})
query_is("날짜 문자", fetch({"등록일": {"gte": "2026-01-01"}}), "n.`등록일` >= $p0", {"p0": "2026-01-01"})
query_is("날짜형", fetch({"일자": {"gte": "2026-01-01"}}), "n.`일자` >= $p0", {"p0": date(2026, 1, 1)})
query_is("시각형", fetch({"시각": {"lt": "2026-01-01T09:00:00"}}), "n.`시각` < $p0", {"p0": datetime(2026, 1, 1, 9)})
query_is("값·목록·범위 함께", fetch({"지점": "본점", "번호": [1, 2], "수량": {"gt": 0}}),
         "n.`지점` = $p0 AND n.`번호` IN $p1 AND n.`수량` > $p2", {"p0": "본점", "p1": [1, 2], "p2": 0})
query_is("값이 아직 없는 선언 속성", fetch({"비고": "x"}), "n.`비고` = $p0", {"p0": "x"})
query_is("묶음", fetch(group_by="지점, 긴급"), "RETURN n.`지점` AS `지점`, n.`긴급` AS `긴급`, count(*) AS _count LIMIT 50", {})
query_is("묶음 건수순", fetch(group_by="지점", order_by="_count", descending=True), "AS _count ORDER BY _count DESC LIMIT 50", {})
query_is("정렬", fetch(order_by="번호", descending=True), "RETURN n ORDER BY n.`번호` DESC LIMIT 50", {})

refused("없는 속성", fetch({"없음": 1}), "없음", "available_properties", "수량", "비고")
refused("없는 묶음 속성", fetch(group_by="없음"), "없음")
refused("없는 정렬 속성", fetch(order_by="없음"), "없음")
refused("미지원 연산자", fetch({"번호": {"ne": 1}}), "ne")
refused("빈 범위", fetch({"번호": {}}), "번호")
refused("범위 값 없음", fetch({"번호": {"gte": None}}), "번호")
refused("숫자 속성에 글자", fetch({"번호": {"gte": "가"}}), "숫자")
refused("문자 속성에 숫자", fetch({"등록일": {"gte": 20260101}}), "문자")
refused("날짜 형식 오류", fetch({"일자": {"gte": "어제"}}), "날짜")
refused("묶음 밖 정렬", fetch(group_by="지점", order_by="번호"), "번호")
refused("묶음 없는 _count 정렬", fetch(order_by="_count"), "group_by")

# entity_search — 에이전트 도구이자 MCP ontology_list_entities 의 criteria (0025)
def search(criteria, *limit):
    last.clear()
    return json.loads(tools.entity_search("발주", criteria, *limit))


def search_is(name, out, where, params):
    check(name, out == [] and where in last.get("query", "") and last.get("params") == params, (out, dict(last)))


search_is("검색 범위·행 수", search('{"번호": {"gte": 5}}', 21), "n.`번호` >= $p0 RETURN n LIMIT 21", {"p0": 5})
search_is("검색 기본 10건", search('{"지점": "본점"}'), "n.`지점` = $p0 RETURN n LIMIT 10", {"p0": "본점"})
search_is("쌍 표기 숫자", search("번호:5"), "n.`번호` = $p0", {"p0": 5})
search_is("이름 포함", search("볼트", 7), "n.name CONTAINS $name RETURN n LIMIT 7", {"name": "볼트"})
refused("검색 없는 속성", search('{"없음": 1}'), "없음", "available_properties")
query_is("숫자 문자열 같음", fetch({"번호": ["5", 6]}), "n.`번호` IN $p0", {"p0": [5, 6]})

print(f"{passed}/{total} passed")
sys.exit(0 if passed == total else 1)
