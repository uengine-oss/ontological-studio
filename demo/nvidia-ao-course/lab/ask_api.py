"""NVIDIA Auto Ontology REST API 맛보기 — 용어 검색 → 답할 수 있는지 확인 → 질문(SSE 스트림).

    export AUTO_ONTOLOGY_API_TOKEN=...      # 사용자 메뉴 → API Tokens 에서 만든 토큰
    python3 ask_api.py "질문"
"""
import json
import os
import sys
import time

import requests

BASE = os.environ.get("AUTO_ONTOLOGY_URL", "http://localhost:3100")
api = requests.Session()
api.headers["x-api-key"] = os.environ["AUTO_ONTOLOGY_API_TOKEN"]
question = sys.argv[1]

# 1) 용어집에서 'invoice' 가 들어간 용어
terms = api.get(f"{BASE}/api/terms", params={"query": "invoice"}).json()
print("용어:", ", ".join(t["name"] for t in terms["terms"]))

# 2) 질문의 개체를 의미 계층이 얼마나 덮는지 (MCP 의 check_answerable 과 같은 API)
cov = api.post(f"{BASE}/api/question-entity-coverage", json={"question": question}).json()
print("덮는 비율:", cov["data"]["coverage"])

# 3) 질문 — 답은 server-sent events 로 흘러온다
t0 = time.time()
with api.post(f"{BASE}/api/chat/completions", json={"question": question}, stream=True, timeout=900) as r:
    for line in r.iter_lines(decode_unicode=True):
        if not line or not line.startswith("data:"):
            continue
        payload = line.removeprefix("data:").strip()
        if payload == "[DONE]":
            break
        event = json.loads(payload)
        if event["type"] == "step" and event.get("phase") == "end":
            print(f"  {time.time() - t0:5.1f}s  단계: {event.get('node')}")
        elif event["type"] == "result":
            answer = event["answer"]
            print("\n답:", answer["response"])
            print("SQL:\n" + (answer.get("sql_code") or "(없음)"))
            print("행:", answer.get("sql_response_from_db"))
        elif event["type"] == "error":
            raise SystemExit(event["message"])
print(f"\n걸린 시간 {time.time() - t0:.1f}초")
