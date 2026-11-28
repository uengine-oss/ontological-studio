#!/usr/bin/env python3
"""튜토리얼 질문 4개를 공개 API(/api/chat/completions, SSE)로 묻고 시간·단계·SQL 재작성 횟수·답·모델을 기록한다.

    python3 measure_chat.py <라벨> [qid …]     # 결과: measure/<라벨>.json (질문은 동시에 묻는다)

토큰은 $NV_RUN/course/api-token.txt(0600)에서 읽는다. 모델·추론 강도는 중계기 호출 기록(shim-calls.jsonl)에서 질문 시간대로 읽는다.
"""
import json
import os
import sys
import threading
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
RUN = "/Users/uengine/worktrees/nv-run/course"
BASE = "http://localhost:3100"
sys.path.insert(0, HERE)
from rec_nv import QUESTIONS  # noqa: E402

TOKEN = open(os.path.join(RUN, "api-token.txt")).read().strip()
label = sys.argv[1]
ids = sys.argv[2:] or list(QUESTIONS)
out = {}


def ask(qid):
    s = requests.Session()
    s.headers["x-api-key"] = TOKEN
    rec = {"q": QUESTIONS[qid], "steps": [], "sql_events": 0}
    t0 = time.time()
    rec["t0"] = t0
    try:
        with s.post(f"{BASE}/api/chat/completions", json={"question": QUESTIONS[qid]}, stream=True, timeout=1800) as r:
            r.raise_for_status()
            for line in r.iter_lines(decode_unicode=True):
                if not line or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                ev = json.loads(payload)
                if ev["type"] == "step":
                    rec["steps"].append([round(time.time() - t0, 1), ev.get("node"), ev.get("phase")])
                elif ev["type"] == "sql":
                    rec["sql_events"] += 1
                elif ev["type"] == "result":
                    a = ev["answer"]
                    rec.update(response=a.get("response"), sql=a.get("sql_code"), rows=a.get("sql_response_from_db"))
                elif ev["type"] == "error":
                    rec["error"] = ev.get("message")
    except Exception as e:  # noqa: BLE001
        rec["error"] = str(e)
    rec["seconds"] = round(time.time() - t0, 1)
    rec["t1"] = time.time()
    ends = [n for _, n, p in rec["steps"] if p == "end"]
    rec["node_counts"] = {n: ends.count(n) for n in sorted(set(ends))}
    out[qid] = rec
    print(qid, rec["seconds"], "s", rec["node_counts"], str(rec.get("rows"))[:120], rec.get("error", ""), flush=True)


threads = [threading.Thread(target=ask, args=(q,)) for q in ids]
for t in threads:
    t.start()
for t in threads:
    t.join()
calls = [json.loads(l) for l in open(os.path.join(RUN, "shim-calls.jsonl")) if l.strip()]
lo, hi = min(r["t0"] for r in out.values()), max(r["t1"] for r in out.values())
win = [c for c in calls if lo <= c["t"] <= hi]
meta = {"label": label, "answered_by": sorted({str(c.get("answered")) for c in win}), "effort": sorted({c["effort"] for c in win}),
        "chat_calls": len(win), "measured_at": time.strftime("%Y-%m-%d %H:%M:%S")}
os.makedirs(os.path.join(HERE, "measure"), exist_ok=True)
json.dump({"meta": meta, "answers": out}, open(os.path.join(HERE, "measure", f"{label}.json"), "w"), ensure_ascii=False, indent=1, default=str)
print(json.dumps(meta, ensure_ascii=False))
