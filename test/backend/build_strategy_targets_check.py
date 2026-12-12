"""구축 브리프 「권장 전략」 — 고른 데이터소스 여러 개를 모두 본다(patches/studio-backend/0018).

`runtime/studio` 의 파이썬으로 돈다(데이터베이스 · 통계 서비스 불필요 — 둘 다 흉내): test/backend-build-strategy.test.js 가 부른다.
    PYTHONPATH=runtime/studio/app runtime/studio/python/bin/python3 test/backend/build_strategy_targets_check.py
"""

import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient

import json

from backend.src.modules.ontology import build_strategy, causal_client, datasource_api, schema_ontology, tools

results = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(("ok   " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)


# ── 1. 짝 맞추기 ──────────────────────────────────────────────────────────────
t = build_strategy.pair_targets(["ora_toe", "up_plan", "", "ora_toe"], ["ora_toe", "", "x"])
check("datasource[i] 와 schema[i] 를 짝짓고 빈 이름 · 겹침은 뺀다",
      [(x["datasource"], x["schema"]) for x in t] == [("ora_toe", "ora_toe"), ("up_plan", "")], t)
t = build_strategy.pair_targets(["a", "a"], ["", "s1"])
check("같은 데이터소스가 스키마와 함께 있으면 스키마 없는 항목은 뺀다", [(x["datasource"], x["schema"]) for x in t] == [("a", "s1")], t)
check("데이터소스 이름은 고른 순서대로 한 번씩",
      build_strategy.datasource_names(build_strategy.pair_targets(["b", "a", "b"], ["s", "", "t"])) == ["b", "a"])
check("까닭이 하나면 그대로", build_strategy.join_reasons([("a.s", "시간축 컬럼이 없습니다.")]) == "시간축 컬럼이 없습니다.")
j = build_strategy.join_reasons([("a.s", "r1"), ("b.t", "r2"), ("c.u", "")])
check("여러 개면 한 줄 요약(스키마별 까닭은 따로 돌려줌)", j == "고른 스키마 2개 가운데 시계열 전제를 충족하는 것이 없습니다", j)

# ── 2. HTTP — /api/build-strategy/recommend ───────────────────────────────────
app = FastAPI()
app.include_router(datasource_api.router)
client = TestClient(app)
LAB = ["ora_org", "ora_toe", "ora_quota", "ora_code", "ora_hist", "up_plan", "up_budget", "my_pers", "my_eapv"]


def ask(ds, schemas=None, docs=False, intent=""):
    params = [("has_documents", str(docs).lower()), ("intent", intent)]
    for i, d in enumerate(ds):
        params.append(("datasource", d))
        params.append(("schema", (schemas or [""] * len(ds))[i]))
    r = client.get("/api/build-strategy/recommend", params=params)
    assert r.status_code == 200, r.text
    return r.json()


health = {"available": False}
causal_client.health = lambda: health
catalogs = {}
read_calls = []


def read_catalog(ds, schema):
    read_calls.append((ds, schema))
    if (ds, schema) not in catalogs:
        raise schema_ontology.CatalogEmpty(f"{ds}.{schema} 에 테이블이 없습니다")
    return catalogs[(ds, schema)]


schema_ontology.read_catalog = read_catalog

r = ask(LAB, docs=True)
check("문서 + 데이터소스 9개(스키마 칩 없이) → 역바인딩 권장", r["recommended"] == "doc_reverse_bind", r["recommended"])
check("문서 + 데이터소스 9개 — 「바인딩할 데이터소스가 없습니다」가 아니다", "데이터소스가 없습니다" not in r["reason"], r["reason"])
check("응답이 본 데이터소스 9개를 고른 순서대로 돌려준다", r["inputs"]["datasources"] == LAB, r["inputs"]["datasources"])
r = ask(LAB)
check("데이터소스만 9개 → 테이블 구조 매핑 권장", r["recommended"] == "catalog_schema", r["recommended"])
r = ask([], docs=True)
check("문서만 → 예전처럼 문서 기반(바인딩할 데이터소스 없음)", r["recommended"] == "document_only" and "데이터소스가 없습니다" in r["reason"], r["reason"])

# 예전 화면처럼 한 쌍만 보내도 같은 답(하위 호환)
r1 = client.get("/api/build-strategy/recommend", params={"datasource": "ora_toe", "schema": "ora_toe", "has_documents": "true"}).json()
check("datasource=…&schema=… 한 쌍(예전 요청)도 그대로", r1["recommended"] == "doc_reverse_bind" and r1["inputs"]["datasources"] == ["ora_toe"], r1)

# 통계 서비스가 있으면 고른 스키마를 차례로 — 첫째가 아니라 시계열이 되는 것을 찾는다
health = {"available": True}
ts = {"tables": [{"name": "tb09", "columns": [{"name": "base_date", "type": "date"}, {"name": "q", "type": "integer"}, {"name": "c", "type": "float"}]}]}
notime = {"tables": [{"name": "tb01", "columns": [{"name": "unit", "type": "string"}]}]}
catalogs = {("ora_org", "ora_org"): notime, ("ora_quota", "ora_quota"): ts}
read_calls.clear()
r = ask(["ora_org", "ora_quota", "my_pers"], ["ora_org", "ora_quota", ""], intent="정원 충족률이 무엇에 따라 바뀌는지")
check("둘째 스키마가 시계열이면 인과 발견 권장(첫째만 보지 않는다)", r["recommended"] == "causal_discovery", r["recommended"])
check("시계열을 찾으면 더 읽지 않는다", read_calls == [("ora_org", "ora_org"), ("ora_quota", "ora_quota")], read_calls)
catalogs = {("ora_org", "ora_org"): notime}
r = ask(["ora_org", "ora_toe"], ["ora_org", "ora_toe"], intent="x")
why = next((u["reason"] for u in r["unavailable"] if u["strategy"] == "causal_discovery"), "")
checks = r["inputs"]["timeseries_checks"]
check("어느 스키마도 안 되면 요약 한 줄 + 스키마마다 까닭",
      why == "고른 스키마 2개 가운데 시계열 전제를 충족하는 것이 없습니다"
      and [(c["datasource"], c["ready"]) for c in checks] == [("ora_org", False), ("ora_toe", False)]
      and checks[0]["reason"].startswith("시간축 컬럼이 없습니다") and "테이블이 없습니다" in checks[1]["reason"], (why, checks))
health = {"available": False}
r = ask(["ora_org", "ora_toe"], ["ora_org", "ora_toe"], intent="x")
why = next((u["reason"] for u in r["unavailable"] if u["strategy"] == "causal_discovery"), "")
check("통계 서비스가 없으면 그 까닭 하나(이 앱의 보통 경우)", why == "통계 서비스에 연결할 수 없습니다" and r["inputs"]["timeseries_checks"] == [], why)

# 상한 — 스키마가 많아도 카탈로그는 MAX_TIMESERIES_TARGETS 개까지만 읽는다
health = {"available": True}
catalogs = {}
read_calls.clear()
many = [f"ds{i}" for i in range(30)]
r = ask(many, many, intent="x")
check(f"카탈로그는 {build_strategy.MAX_TIMESERIES_TARGETS}개까지만 읽는다",
      len(read_calls) == build_strategy.MAX_TIMESERIES_TARGETS and len(r["inputs"]["datasources"]) == 30, len(read_calls))
why = next((u["reason"] for u in r["unavailable"] if u["strategy"] == "causal_discovery"), "")
check("상한을 넘으면 고른 수와 읽은 수를 함께 말한다", why == "고른 스키마 30개 가운데 앞의 20개에 시계열 전제를 충족하는 것이 없습니다", why)

# 카탈로그가 예외를 내도 권장은 멈추지 않는다
def broken(ds, schema):
    raise RuntimeError("bridge down")
schema_ontology.read_catalog = broken
r = ask(["ora_org"], ["ora_org"], intent="x")
why = next((u["reason"] for u in r["unavailable"] if u["strategy"] == "causal_discovery"), "")
check("카탈로그 오류 → 까닭으로(권장은 그대로)", r["recommended"] == "catalog_schema" and why.startswith("카탈로그를 읽을 수 없습니다"), why)

# 구축 에이전트 도구도 같은 검사(build_strategy.timeseries_over_targets)를 쓴다 — 화면과 다르게 답하지 않는다
t = json.loads(tools.build_strategy_recommend(has_documents=False, datasource="ora_org", schema="ora_org", intent="x"))
why_tool = next((u["reason"] for u in t["unavailable"] if u["strategy"] == "causal_discovery"), "")
check("에이전트 도구도 카탈로그 오류를 까닭으로(예전: 도구 전체 error)", "error" not in t and why_tool == why, t)
schema_ontology.read_catalog = read_catalog
catalogs = {("ora_quota", "ora_quota"): ts}
t = json.loads(tools.build_strategy_recommend(has_documents=False, datasource="ora_quota", schema="ora_quota", intent="정원 충족률"))
check("에이전트 도구 — 시계열이 되는 스키마면 인과 발견", t["recommended"] == "causal_discovery", t["recommended"])
health = {"available": False}
t = json.loads(tools.build_strategy_recommend(has_documents=True, datasource="ora_quota", schema="ora_quota", intent="x"))
check("에이전트 도구 — 통계 서비스가 없으면 그 까닭(예전과 같음)",
      t["recommended"] == "doc_reverse_bind" and any(u["reason"] == "통계 서비스에 연결할 수 없습니다" for u in t["unavailable"]), t)

passed = sum(results.values())
print(f"{passed}/{len(results)} passed")
sys.exit(0 if passed == len(results) else 1)
