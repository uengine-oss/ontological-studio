#!/usr/bin/env python3
"""7장 녹화 — API 토큰으로 공개 API 를 부르는 터미널 장면. capture/term/api-*.png · capture/api-facts.json

토큰은 $NV_RUN/course/api-token.txt(0600)에서 셸 변수로만 읽는다. 화면에는 토큰 값이 나오지 않는다.
"""
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from playwright.sync_api import sync_playwright  # noqa: E402
from term import Term  # noqa: E402
import rec_nv  # noqa: E402

RUN = "/Users/uengine/worktrees/nv-run/course"
LAB = os.path.join(RUN, "lab")
Q1 = "What was revenue for the USB food flash drive - sushi roll in Pennsylvania in June 2015?"
facts = {}
T0 = time.time()


def main():
    shutil.copy(os.path.join(HERE, "lab", "ask_api.py"), os.path.join(LAB, "ask_api.py"))
    with sync_playwright() as pw:
        chrome = pw.chromium.launch(executable_path=rec_nv.CHROME, headless=True)
        t = Term("api", title="~/ax-school/lab  —  REST API", cwd=LAB, browser=chrome, env={"BASH_SILENCE_DEPRECATION_WARNING": "1"})
        t.type("clear"); t.enter(); time.sleep(0.5)
        t.type("export AUTO_ONTOLOGY_API_TOKEN=$(cat ~/worktrees/nv-run/course/api-token.txt)"); t.enter(); time.sleep(0.5)
        t.snap("api-01-token-env")
        t.type('curl -s -H "x-api-key: $AUTO_ONTOLOGY_API_TOKEN" "http://localhost:3100/api/terms?query=invoice" | python3 -m json.tool | head -24')
        t.enter(); time.sleep(0.8); t.wait(r"^\$\s*$", 30); time.sleep(1); t.snap("api-02-curl-terms")
        t.type("clear"); t.enter(); time.sleep(0.5)
        t.type('curl -s -H "x-api-key: $AUTO_ONTOLOGY_API_TOKEN" -H "content-type: application/json" '
               '-d \'{"question": "What was return on ad spend for the sushi roll flash drive in June 2015?"}\' '
               'http://localhost:3100/api/question-entity-coverage | python3 -m json.tool', rate=80)
        t.enter(); time.sleep(0.8); t.wait(r"^\$\s*$", 60); time.sleep(1); t.snap("api-03-coverage"); facts["coverage_screen"] = t.screen()
        t.type("clear"); t.enter(); time.sleep(0.5)
        t.type(f'python3 ask_api.py "{Q1}"', rate=80); t.snap("api-04-run-typed"); t.enter()
        tq = time.time(); k = 0
        while time.time() - tq < 900:
            time.sleep(10); k += 1
            t.snap(f"api-05-running-{k:02d}")
            if "걸린 시간" in t.screen():
                break
        facts["ask_seconds_wall"] = round(time.time() - tq, 1)
        time.sleep(1); t.snap("api-06-done"); facts["ask_screen"] = t.screen()
        t.close()
        chrome.close()
    calls = [json.loads(l) for l in open(os.path.join(RUN, "shim-calls.jsonl")) if l.strip()]
    win = [c for c in calls if c["t"] >= T0]
    facts["nvidia_model_calls"] = {"count": len(win), "answered_by": sorted({str(c.get("answered")) for c in win}),
                                   "effort": sorted({c["effort"] for c in win})}
    json.dump(facts, open(os.path.join(HERE, "capture", "api-facts.json"), "w"), ensure_ascii=False, indent=1)
    print("done", facts["ask_seconds_wall"], facts["nvidia_model_calls"])


if __name__ == "__main__":
    main()
