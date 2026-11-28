#!/usr/bin/env python3
"""6장 녹화 — Claude Code 를 NVIDIA Auto Ontology MCP 서버(:3103)에 OAuth 로 붙이고 도구를 부른다.

    python3 rec_mcp.py            # capture/term/mcp-*.png · capture/nv/mcp-oauth/*.png · capture/mcp-facts.json

Claude Code 는 run/claude-course.sh(따로 둔 설정 폴더 + 사내 Frentis 모델)로 띄운다. 브라우저 열기는 fakebin/open 이
가로채 주소만 남기고, 그 주소를 이 스크립트의 헤드리스 브라우저(로그인 안 된 새 창)가 연다 — 사용자 화면에 창이 뜨지 않는다.
"""
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from playwright.sync_api import sync_playwright  # noqa: E402
from term import Term  # noqa: E402
import rec_nv  # noqa: E402

RUN = "/Users/uengine/worktrees/nv-run/course"
LAB = os.path.join(RUN, "lab")
WRAP = os.path.join(HERE, "run", "claude-course.sh")
URLS = os.path.join(RUN, "opened-urls.txt")
facts = {"started": time.strftime("%Y-%m-%d %H:%M:%S")}
T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:6.1f}]", *a, flush=True)


def wait_idle(t, timeout=600):
    """Claude Code 가 답을 마치고 입력을 기다릴 때까지(권한 묻기가 뜨면 허락)."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        s = t.screen()
        if re.search(r"Do you want to (proceed|allow)|❯ 1\. Yes", s):
            t.keys("Enter"); time.sleep(1.5); continue
        busy = re.search(r"esc to interrupt|Running…|Calling|✻|✽|✶|✳|✢|·\s+\w+ing…", s)
        if not busy and re.search(r"^\s*❯[\s\u00a0]*$", s, re.M):
            return time.time() - t0
        time.sleep(1.5)
    return None


def main():
    # 처음 상태로: 서버 설정·인증 지우기
    subprocess.run([WRAP, "mcp", "remove", "auto-ontology", "-s", "local"], cwd=LAB, capture_output=True)
    subprocess.run(["security", "delete-generic-password", "-s", "Claude Code-credentials-4334bffe"], capture_output=True)
    if os.path.exists(URLS):
        os.remove(URLS)
    with sync_playwright() as pw:
        chrome = pw.chromium.launch(executable_path=rec_nv.CHROME, headless=True)
        t = Term("mcp", title="~/ax-school/lab  —  Claude Code", cwd=LAB, browser=chrome,
                 env={"BASH_SILENCE_DEPRECATION_WARNING": "1", "PATH": f"{RUN}/bin:" + os.environ["PATH"]})
        t.type("type claude"); t.enter(); time.sleep(1.5)
        if f"{RUN}/bin/claude" not in t.screen():  # 사용자의 진짜 Claude Code 설정을 건드리지 않게
            t.close(); chrome.close(); sys.exit("claude 가 녹화용 래퍼가 아니다 — 멈춤")
        t.type("clear"); t.enter(); time.sleep(1)
        # 1) 서버 더하기
        t.type("claude mcp add --transport http auto-ontology http://localhost:3103/mcp"); t.snap("mcp-01-add-typed")
        t.enter(); t.wait(r"Added HTTP MCP server", 60); time.sleep(1)
        if "claude-config" not in t.screen().replace("\n", ""):
            t.close(); chrome.close(); sys.exit("녹화용 설정 폴더가 아닌 곳에 더해졌다 — 멈춤")
        t.snap("mcp-02-added")
        t.type("claude mcp list"); t.enter(); t.wait(r"Needs authentication|Connected|Failed", 90); time.sleep(1)
        t.snap("mcp-03-list-needs-auth"); facts["list_before"] = t.screen()[-600:]
        t.type("clear"); t.enter(); time.sleep(0.5)
        # 2) Claude Code 띄우기 → /mcp → Authenticate
        t.type("claude"); t.enter()
        for _ in range(40):
            s = t.screen()
            if "Yes, I trust this folder" in s:
                t.keys("Down"); time.sleep(0.3); t.keys("Enter")
            elif "disable external imports" in s:
                t.keys("Enter")
            elif re.search(r"^\s*❯[\s\u00a0]*$", s, re.M) and "MCP server needs authentication" in s:
                break
            time.sleep(1)
        time.sleep(2)
        if "frentis" not in t.screen().lower():
            t.keys("C-d"); time.sleep(1); t.keys("C-d"); t.close(); chrome.close(); sys.exit("녹화용 모델이 아니다 — 멈춤")
        t.snap("mcp-04-claude-needs-auth")
        t.type("/mcp"); time.sleep(0.8); t.enter(); time.sleep(3); t.snap("mcp-05-server-list")
        t.enter(); time.sleep(3); t.snap("mcp-06-server-detail")
        t.enter(); time.sleep(5); t.snap("mcp-07-authenticating")
        for _ in range(30):
            if os.path.exists(URLS):
                break
            time.sleep(1)
        url = open(URLS).read().split()[-1]
        # 3) 브라우저: NVIDIA 로그인 → 승인
        ctx = chrome.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        pg = ctx.new_page()
        sdir = os.path.join(rec_nv.CAP, "mcp-oauth")
        os.makedirs(sdir, exist_ok=True)
        for f in os.listdir(sdir):
            os.remove(os.path.join(sdir, f))
        pg.goto(url); pg.wait_for_timeout(3000); pg.screenshot(path=os.path.join(sdir, "0001.png"))
        pg.fill("input[type=email]", "admin@example.com")
        pg.fill("input[type=password]", open("/Users/uengine/worktrees/nv-run/adminpass.txt").read().strip())
        pg.screenshot(path=os.path.join(sdir, "0002.png"))
        pg.keyboard.press("Enter"); pg.wait_for_timeout(5000)
        pg.screenshot(path=os.path.join(sdir, "0003.png")); facts["consent"] = pg.inner_text("body")[:600]
        pg.get_by_role("button", name="Authorize").click(); pg.wait_for_timeout(4000)
        pg.screenshot(path=os.path.join(sdir, "0004.png")); facts["callback"] = pg.inner_text("body")[:200]
        ctx.close()
        t.wait(r"Authentication successful", 60); time.sleep(2); t.snap("mcp-08-connected")
        # 4) 도구 목록
        t.type("/mcp"); time.sleep(0.8); t.enter(); time.sleep(3); t.enter(); time.sleep(3); t.enter(); time.sleep(3)
        t.snap("mcp-09-tools"); facts["tools"] = t.screen()
        t.keys("Escape"); time.sleep(1); t.keys("Escape"); time.sleep(1); t.keys("Escape"); time.sleep(1)
        t.type("/clear"); t.enter(); time.sleep(2)
        # 5) check_answerable
        q = ("auto-ontology MCP의 check_answerable 도구로 이 질문을 답할 수 있는지 확인하고, coverage 값과 덮지 못한 개념을 "
             "한국어로 짧게 알려 줘: What was return on ad spend for the sushi roll flash drive in June 2015?")
        t.type(q, rate=120); time.sleep(0.5); t.snap("mcp-10-ask-answerable"); t.enter()
        time.sleep(6); t.snap("mcp-11-answerable-working")
        sec = wait_idle(t, 300); facts["answerable_sec"] = sec
        time.sleep(1); t.snap("mcp-12-answerable-done"); facts["answerable_screen"] = t.screen()
        log("answerable", sec)
        # 6) ask_question
        q2 = ("이번엔 ask_question 도구로 'Which products drive the most revenue and highest customer count?' 를 묻고, "
              "상위 3개 상품과 Auto Ontology 가 실행한 SQL 을 보여 줘")
        t.type(q2, rate=120); time.sleep(0.5); t.snap("mcp-13-ask-question"); t.enter()
        tq = time.time()
        k = 0
        while time.time() - tq < 900:
            time.sleep(20); k += 1
            t.snap(f"mcp-14-ask-working-{k:02d}")
            if wait_idle(t, 1) is not None:
                break
        sec = wait_idle(t, 900); facts["ask_question_sec"] = round(time.time() - tq, 1)
        time.sleep(1); t.snap("mcp-15-ask-done"); facts["ask_screen"] = t.screen()
        t.keys("PageUp"); time.sleep(1); t.snap("mcp-16-ask-done-up")
        log("ask_question", facts["ask_question_sec"])
        t.keys("C-d"); time.sleep(1); t.keys("C-d"); time.sleep(2)
        t.close()
        chrome.close()
    calls = [json.loads(l) for l in open(os.path.join(RUN, "shim-calls.jsonl")) if l.strip()]
    win = [c for c in calls if c["t"] >= T0]
    facts["nvidia_model_calls"] = {"count": len(win), "answered_by": sorted({str(c.get("answered")) for c in win}),
                                   "effort": sorted({c["effort"] for c in win})}
    json.dump(facts, open(os.path.join(HERE, "capture", "mcp-facts.json"), "w"), ensure_ascii=False, indent=1)
    log("done")


if __name__ == "__main__":
    main()
