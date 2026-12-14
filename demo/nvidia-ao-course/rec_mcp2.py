#!/usr/bin/env python3
"""6장 녹화 2부 — 공식 MCP Python SDK 로 만든 작은 클라이언트(lab/mcp_client.py)가 OAuth 로 붙어 check_answerable·ask_question 을 부른다.

    python3 rec_mcp2.py      # capture/term/mcp2-*.png · capture/nv/mcp2-oauth/*.png · capture/mcp2-facts.json

로그인 주소는 클라이언트가 파일(LOGIN_URL_FILE)로 넘기고, 이 스크립트의 헤드리스 브라우저(로그인 안 된 새 창)가 열어 로그인·승인한다.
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
URLF = os.path.join(RUN, "login-url.txt")
CHECK_Q = "What was return on ad spend for the sushi roll flash drive in June 2015?"
ASK_Q = "What was revenue for the USB food flash drive - sushi roll in Pennsylvania in June 2015?"
facts = {}
T0 = time.time()


def main():
    shutil.copy(os.path.join(HERE, "lab", "mcp_client.py"), os.path.join(LAB, "mcp_client.py"))
    if os.path.exists(URLF):
        os.remove(URLF)
    sdir = os.path.join(rec_nv.CAP, "mcp2-oauth")
    shutil.rmtree(sdir, ignore_errors=True); os.makedirs(sdir)
    with sync_playwright() as pw:
        chrome = pw.chromium.launch(executable_path=rec_nv.CHROME, headless=True)
        t = Term("mcp2", title="~/ax-school/lab  —  MCP Python SDK", cwd=LAB, browser=chrome,
                 env={"PATH": f"{RUN}/bin2:" + os.environ["PATH"], "LOGIN_URL_FILE": URLF})
        t.type("clear"); t.enter(); time.sleep(0.5)
        t.type(f'python mcp_client.py "{CHECK_Q}" \\'); t.enter()
        t.type(f'    "{ASK_Q}"'); t.snap("mcp2-01-typed"); t.enter()
        for _ in range(60):
            if os.path.exists(URLF):
                break
            time.sleep(1)
        time.sleep(1); t.snap("mcp2-02-login-url")
        ctx = chrome.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        pg = ctx.new_page()
        pg.goto(open(URLF).read().strip()); pg.wait_for_timeout(3000); pg.screenshot(path=os.path.join(sdir, "0001.png"))
        pg.fill("input[type=email]", "admin@example.com")
        pg.fill("input[type=password]", open("/Users/uengine/worktrees/nv-run/adminpass.txt").read().strip())
        pg.screenshot(path=os.path.join(sdir, "0002.png"))
        pg.keyboard.press("Enter"); pg.wait_for_timeout(5000)
        pg.screenshot(path=os.path.join(sdir, "0003.png")); facts["consent"] = pg.inner_text("body")[:500]
        pg.get_by_role("button", name="Authorize").click(); pg.wait_for_timeout(3000)
        pg.screenshot(path=os.path.join(sdir, "0004.png"))
        ctx.close()
        t.wait(r"\[3\] 도구", 60); time.sleep(1); t.snap("mcp2-03-tools")
        t.wait(r"\[4\] check_answerable", 120); time.sleep(1); t.snap("mcp2-04-answerable"); facts["answerable_screen"] = t.screen()
        k = 0; tq = time.time()
        while time.time() - tq < 900:
            time.sleep(15); k += 1
            if "[5] ask_question" in t.screen():
                break
            t.snap(f"mcp2-05-asking-{k:02d}")
        time.sleep(2); t.snap("mcp2-06-ask-done"); facts["ask_screen"] = t.screen()
        facts["ask_wall_seconds"] = round(time.time() - tq, 1)
        t.close()
        chrome.close()
    calls = [json.loads(l) for l in open(os.path.join(RUN, "shim-calls.jsonl")) if l.strip()]
    win = [c for c in calls if c["t"] >= T0]
    facts["nvidia_model_calls"] = {"count": len(win), "answered_by": sorted({str(c.get("answered")) for c in win}),
                                   "effort": sorted({c["effort"] for c in win})}
    json.dump(facts, open(os.path.join(HERE, "capture", "mcp2-facts.json"), "w"), ensure_ascii=False, indent=1)
    print("done", facts["nvidia_model_calls"])


if __name__ == "__main__":
    main()
