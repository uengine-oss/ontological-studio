#!/usr/bin/env python3
"""NVIDIA Auto Ontology 화면 녹화(정지 화면) — AX School 「NVIDIA Auto Ontology 실습」 장별 영상의 재료.

    python3 rec_nv.py connect      # 2장: 로그인 → 빈 연결 목록 → PostgreSQL(WWI, 읽기 전용 계정) 연결 만들기
    python3 rec_nv.py compile      # 3장: Semantic Compilation 켜기 → 진행 → 준비됨 (시간 기록)
    python3 rec_nv.py browse       # 3·4장: 용어 목록·용어 상세·조인·그래프·데이터 카탈로그
    python3 rec_nv.py chat [id…]   # 5장: 튜토리얼 질문을 Chat 에 (질문마다 새 대화, 시간·SQL·모델 기록)
    python3 rec_nv.py token        # 7장: 사용자 메뉴 → API Tokens → 새 토큰 (화면의 토큰은 가리고, 값은 0600 파일로만)

start-course.sh 로 띄운 실행(웹 :3100)에 붙는다. 화면은 논리 1280×720 × 1.5 = 1920×1080.
결과: capture/nv/<장면>/NNNN.png, capture/nv/frames.json(장면 → 프레임·시각), capture/nv/facts.json(화면에서 읽은 값).
비밀번호·토큰은 파일에서 읽어 입력칸에만 넣는다. 출력·기록하지 않는다.
"""
import json
import os
import re
import sys
import time

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "capture", "nv")
BASE = os.environ.get("AO_URL", "http://localhost:3100")
NV_RUN = "/Users/uengine/worktrees/nv-run"
CHROME = os.environ.get("CHROME_PATH", os.path.expanduser(
    "~/Library/Caches/ms-playwright/chromium-1254/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing"))
STATE = os.path.join(NV_RUN, "course", "browser-state.json")  # 로그인 쿠키(저장소 밖)
SHIM_LOG = os.path.join(NV_RUN, "course", "shim-calls.jsonl")
QUESTIONS = {
    "q1en": "What was revenue for the USB food flash drive - sushi roll in Pennsylvania in June 2015?",
    "q1ko": "2015년 6월 펜실베이니아에서 USB food flash drive - sushi roll 의 매출은 얼마였나?",
    "q2": "Which products drive the most revenue and highest customer count?",
    "roas": "What was return on ad spend for the sushi roll flash drive in June 2015?",
}
T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:7.1f}]", *a, flush=True)


class Rec:
    def __init__(self, pw):
        os.makedirs(CAP, exist_ok=True)
        self.frames_path = os.path.join(CAP, "frames.json")
        self.facts_path = os.path.join(CAP, "facts.json")
        self.frames = json.load(open(self.frames_path)) if os.path.exists(self.frames_path) else {}
        self.facts = json.load(open(self.facts_path)) if os.path.exists(self.facts_path) else {}
        self.browser = pw.chromium.launch(executable_path=CHROME, headless=True,
                                          args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        kw = dict(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        if os.path.exists(STATE):
            kw["storage_state"] = STATE
        self.ctx = self.browser.new_context(**kw)
        self.page = self.ctx.new_page()

    def reset_scene(self, scene):
        d = os.path.join(CAP, scene)
        if os.path.isdir(d):
            for f in os.listdir(d):
                os.remove(os.path.join(d, f))
        self.frames[scene] = {"frames": []}

    def snap(self, scene, note=""):
        d = os.path.join(CAP, scene)
        os.makedirs(d, exist_ok=True)
        fr = self.frames.setdefault(scene, {"frames": []})["frames"]
        name = f"{len(fr) + 1:04d}.png"
        self.page.screenshot(path=os.path.join(d, name))
        fr.append({"file": f"{scene}/{name}", "t": round(time.time(), 1), "note": note})
        self.save()
        return name

    def save(self):
        json.dump(self.frames, open(self.frames_path, "w"), ensure_ascii=False, indent=1)
        json.dump(self.facts, open(self.facts_path, "w"), ensure_ascii=False, indent=1, default=str)

    def body(self):
        try:
            return self.page.inner_text("body")
        except Exception:  # noqa: BLE001
            return ""

    def login(self, scene=None):
        pg = self.page
        pg.goto(BASE + "/chat")
        pg.wait_for_timeout(2500)
        if "/login" not in pg.url:
            return
        if scene:
            self.snap(scene, "login page")
        pg.fill("input[type=email]", "admin@example.com")
        pg.fill("input[type=password]", open(os.path.join(NV_RUN, "adminpass.txt")).read().strip())
        if scene:
            self.snap(scene, "login filled (password masked)")
        pg.keyboard.press("Enter")
        pg.wait_for_url(lambda u: "/login" not in u, timeout=30000)
        pg.wait_for_timeout(2500)
        self.ctx.storage_state(path=STATE)
        os.chmod(STATE, 0o600)

    def close(self):
        self.save()
        self.browser.close()


# ---------------------------------------------------------------- 2장: 연결

def stage_connect(r):
    pg = r.page
    for s in ("login", "home", "conn"):
        r.reset_scene(s)
    if os.path.exists(STATE):
        os.remove(STATE)
        r.ctx.clear_cookies()
    r.login("login")
    r.snap("home", "first screen after sign-in")
    pg.goto(BASE + "/settings/connections"); pg.wait_for_timeout(3000)
    r.snap("conn", "no connections yet")
    pg.get_by_role("button", name="Create New Connection").first.click(); pg.wait_for_timeout(1500)
    r.snap("conn", "connector picker")
    pg.get_by_role("button", name="PostgreSQL").click(); pg.wait_for_timeout(1200)
    r.snap("conn", "empty PostgreSQL form")
    inputs = pg.locator("div[role=dialog] input, form input").all() or pg.locator("input").all()
    vals = ["127.0.0.1", "28930", "wwi_ro", None, "wideworldimporters"]
    texts = [i for i in pg.locator("input").all() if i.get_attribute("type") in ("text", "password")]
    for inp, v in zip(texts, vals):
        if v is None:
            inp.fill(open("/Users/uengine/worktrees/wwi-studio/wwi_ro.pass").read().strip())
        else:
            inp.fill(v)
        pg.wait_for_timeout(150)
    r.snap("conn", "form filled: host 127.0.0.1, port 28930, user wwi_ro, db wideworldimporters")
    # 아래쪽(허용·제외 목록과 Test Connection) 보이기
    pg.get_by_role("button", name="Test Connection").scroll_into_view_if_needed(); pg.wait_for_timeout(600)
    r.snap("conn", "allow/deny lists and Test Connection")
    t = time.time()
    pg.get_by_role("button", name="Test Connection").click()
    for _ in range(60):
        pg.wait_for_timeout(1000)
        b = r.body()
        if re.search(r"success|succeeded|connected|failed|error", b, re.I) and "Testing" not in b:
            break
    r.facts["connection_test"] = {"seconds": round(time.time() - t, 1), "text": re.findall(r"[^\n]*(?:uccess|ailed|rror|onnected)[^\n]*", r.body())[:5]}
    r.snap("conn", "test result")
    t = time.time()
    pg.get_by_role("button", name="Create").last.click(); pg.wait_for_timeout(3000)
    r.facts["connection_created_at"] = t
    r.snap("conn", "connection list after create")
    for k in range(4):  # 적재(ingest)가 도는 동안 목록
        pg.wait_for_timeout(8000); pg.reload(); pg.wait_for_timeout(2500)
        r.snap("conn", f"connection list +{(k + 1) * 10}s")
    r.facts["connection_list_text"] = r.body()[-1500:]
    log("connect done", r.facts["connection_test"])


# ---------------------------------------------------------------- 3장: 의미 컴파일

def stage_compile(r, watch=False):
    pg = r.page
    if watch:  # 이미 켜 둔 컴파일을 이어서 지켜본다(녹화기가 중간에 끊겼을 때)
        t = r.facts["compile_started_at"]
        return watch_compile(r, t)
    r.reset_scene("compile")
    r.reset_scene("precompile")
    pg.goto(BASE + "/data"); pg.wait_for_timeout(5000)
    r.snap("precompile", "data catalog after ingest, before compilation")
    r.facts["data_before_text"] = r.body()[:4000]
    pg.goto(BASE + "/terms"); pg.wait_for_timeout(4000)
    r.snap("precompile", "glossary before compilation")
    r.facts["terms_before_text"] = r.body()[:2000]
    pg.goto(BASE + "/settings/semantic-compilation"); pg.wait_for_timeout(3000)
    r.snap("compile", "before enabling")
    t = time.time()
    pg.get_by_label("Enable Semantic Compilation").click(); pg.wait_for_timeout(2500)
    r.snap("compile", "just enabled")
    r.facts["compile_started_at"] = t
    r.save()
    watch_compile(r, t)


def watch_compile(r, t):
    pg = r.page
    last = 0
    status = ""
    while time.time() - t < 3 * 3600:
        pg.wait_for_timeout(5000)
        if time.time() - last >= 30:
            last = time.time()
            pg.reload(); pg.wait_for_timeout(3000)
            b = r.body()
            status = "ready" if "Semantic compilation is ready" in b else "failed" if "compilation failed" in b else "running"
            r.snap("compile", f"{status} +{int(time.time() - t)}s")
            log("compile", status, int(time.time() - t), "s")
            if status in ("ready", "failed"):
                break
    r.facts["compile"] = {"status": status, "seconds": round(time.time() - t, 1), "text": r.body()[-800:]}
    log("compile end", r.facts["compile"]["status"], r.facts["compile"]["seconds"])


# ---------------------------------------------------------------- 3·4장: 둘러보기

def stage_browse(r):
    pg = r.page
    for sc in ("terms", "term", "graph", "data", "discovery"):
        r.reset_scene(sc)
    pg.goto(BASE + "/terms"); pg.wait_for_timeout(5000)
    r.snap("terms", "glossary list")
    r.facts["terms_text"] = r.body()[:6000]
    search = pg.locator('input[placeholder^="Search Terms"]').first
    search.fill("Invoice"); pg.wait_for_timeout(2500)
    r.snap("terms", "glossary search Invoice")
    pg.get_by_text("Invoice Line", exact=True).first.click(); pg.wait_for_timeout(4000)
    r.facts["term_opened"] = "Invoice Line"
    r.snap("term", "term detail top")
    r.facts["term_text"] = r.body()[:5000]
    pg.get_by_text("Column Attributes", exact=True).last.evaluate("e => e.scrollIntoView({block: 'start'})"); pg.wait_for_timeout(1200)
    r.snap("term", "column attributes")
    pg.get_by_text("SQL Attributes", exact=True).last.evaluate("e => e.scrollIntoView({block: 'center'})"); pg.wait_for_timeout(1200)
    r.snap("term", "sql attributes (none)")
    pg.goto(BASE + "/exploration"); pg.wait_for_timeout(10000)
    r.snap("graph", "semantic graph")
    gs = pg.locator('input[placeholder^="Search terms"]').first
    gs.fill("Order"); pg.wait_for_timeout(2500)
    r.snap("graph", "graph search Order")
    pg.get_by_text("Order", exact=True).first.click(); pg.wait_for_timeout(6000)
    r.snap("graph", "Order selected — info panel")
    r.facts["graph_order_text"] = r.body()[:3000]
    pg.get_by_role("button", name="Switch to Data Objects").click(); pg.wait_for_timeout(9000)
    r.snap("graph", "data objects view")
    r.facts["graph_data_objects_text"] = r.body()[-1500:]
    pg.goto(BASE + "/data"); pg.wait_for_timeout(4000)
    pg.get_by_text("wideworldimporters", exact=True).first.click(); pg.wait_for_timeout(2500)
    r.snap("data", "database: 5 schemas")
    pg.get_by_text("sales", exact=True).first.click(); pg.wait_for_timeout(2000)
    pg.get_by_text("invoicelines", exact=True).first.click(); pg.wait_for_timeout(3500)
    r.snap("data", "table invoicelines: columns")
    r.facts["table_invoicelines_text"] = r.body()[:3000]
    pg.goto(BASE + "/discovery"); pg.wait_for_timeout(4000)
    box = pg.locator('input[placeholder^="Search"]').last
    box.fill("revenue"); pg.wait_for_timeout(800)
    ap = pg.get_by_role("button", name="Apply")
    if ap.count():
        ap.first.click()
    else:
        pg.keyboard.press("Enter")
    pg.wait_for_timeout(5000)
    r.snap("discovery", "discovery search revenue")
    r.facts["discovery_text"] = r.body()[:3000]
    log("browse done")


# ---------------------------------------------------------------- 5장: 질문

def shim_calls_between(t0, t1):
    if not os.path.exists(SHIM_LOG):
        return {}
    calls = [json.loads(l) for l in open(SHIM_LOG) if l.strip()]
    calls = [c for c in calls if t0 <= c["t"] <= t1]
    out = {"calls": len(calls), "answered_by": sorted({str(c.get("answered")) for c in calls}),
           "effort": sorted({c.get("effort") for c in calls})}
    return out


def stage_chat(r, ids):
    pg = r.page
    for qid in ids:
        scene = f"chat-{qid}{os.environ.get('SCENE_SUFFIX', '')}"
        r.reset_scene(scene)
        pg.goto(BASE + "/chat"); pg.wait_for_timeout(2500)
        nb = pg.get_by_role("button", name=re.compile("New Chat", re.I))
        if nb.count():
            nb.first.click(); pg.wait_for_timeout(1500)
        box = pg.locator("textarea").first
        box.fill(QUESTIONS[qid]); pg.wait_for_timeout(600)
        r.snap(scene, "question typed")
        t = time.time()
        box.press("Enter")
        pg.wait_for_timeout(3000)
        last = 0
        seen_stop = False
        while time.time() - t < 20 * 60:
            if time.time() - last >= 8:
                last = time.time()
                r.snap(scene, f"working +{int(time.time() - t)}s")
            running = pg.locator('button[aria-label="Stop generation"]').count() > 0
            seen_stop = seen_stop or running
            if seen_stop and not running:
                break
            pg.wait_for_timeout(1000)
        sec = time.time() - t
        pg.wait_for_timeout(2500)
        text = r.body()
        # 답 머리(설명 문장)부터 SQL·결과 표까지 차례로
        msgs = pg.get_by_text("Auto Ontology Agent", exact=True)
        if msgs.count():
            msgs.last.scroll_into_view_if_needed(); pg.evaluate("window.scrollBy(0,0)"); pg.wait_for_timeout(800)
            try:
                msgs.last.evaluate("e => e.scrollIntoView({block: 'start'})"); pg.wait_for_timeout(800)
            except Exception:  # noqa: BLE001
                pass
        r.snap(scene, f"answer top ({sec:.0f}s)")
        sql_el = pg.locator("pre, code").filter(has_text=re.compile("SELECT", re.I)).last
        sql = sql_el.inner_text() if sql_el.count() else ""
        if sql_el.count():
            sql_el.evaluate("e => e.scrollIntoView({block: 'start'})"); pg.wait_for_timeout(1000)
            r.snap(scene, "SQL")
        res = pg.get_by_text("Query results", exact=True)
        if res.count():
            res.last.evaluate("e => e.scrollIntoView({block: 'start'})"); pg.wait_for_timeout(1000)
            r.snap(scene, "query results")
        r.facts[scene] = {"question": QUESTIONS[qid], "seconds": round(sec, 1), "text": text[-4000:], "sql": sql,
                          "model": shim_calls_between(t, time.time())}
        r.save()
        log(qid, f"{sec:.0f}s", r.facts[scene]["model"], sql.replace("\n", " ")[:140])


# ---------------------------------------------------------------- 5장 끝: 지표 정의(SQL 속성)를 만들고 인증

FIX_SQL = "SELECT SUM(il.extendedprice) AS revenue\nFROM sales.invoicelines AS il"
FIX_DESC = ("Revenue of invoice lines including tax: the sum of extendedprice (Line Total Including Tax). "
            "Use this measure whenever a question asks for revenue or sales.")


def stage_fix(r):
    pg = r.page
    r.reset_scene("fix")
    pg.goto(BASE + "/terms"); pg.wait_for_timeout(4000)
    pg.locator('input[placeholder^="Search Terms"]').first.fill("Invoice Line"); pg.wait_for_timeout(2500)
    pg.get_by_text("Invoice Line", exact=True).first.click(); pg.wait_for_timeout(4000)
    pg.get_by_role("button", name="Create New SQL Attribute").click(); pg.wait_for_timeout(2000)
    dlg = pg.locator("[role=dialog]").last
    dlg.locator('input[placeholder="Attribute Name"]').fill("Revenue")
    dlg.locator("textarea").first.fill(FIX_DESC)
    sqlbox = dlg.locator("textarea").last
    sqlbox.fill(FIX_SQL); pg.wait_for_timeout(600)
    r.snap("fix", "new SQL attribute filled")
    dlg.get_by_role("button", name="Validate SQL").click(); pg.wait_for_timeout(3000)
    r.snap("fix", "validated")
    r.facts["fix_validate_text"] = dlg.inner_text()[-500:]
    dlg.get_by_role("button", name="Create").click(); pg.wait_for_timeout(4000)
    r.snap("fix", "created")
    pg.get_by_text("SQL Attributes", exact=True).last.evaluate("e => e.scrollIntoView({block: 'start'})"); pg.wait_for_timeout(1500)
    r.snap("fix", "SQL attribute listed under Invoice Line")
    r.facts["fix_term_text"] = r.body()[-2500:]
    r.save()
    log("fix: SQL attribute created")


def stage_certify(r):
    """Revenue SQL 속성을 Certified 로 (fix 장면에 이어 찍는다)."""
    pg = r.page
    pg.goto(BASE + "/terms"); pg.wait_for_timeout(4000)
    pg.locator('input[placeholder^="Search Terms"]').first.fill("Invoice Line"); pg.wait_for_timeout(2500)
    pg.get_by_text("Invoice Line", exact=True).first.click(); pg.wait_for_timeout(4000)
    row = pg.locator("tr").filter(has_text="Revenue").last
    row.evaluate("e => e.scrollIntoView({block: 'center'})"); pg.wait_for_timeout(800)
    row.locator("button").last.click(); pg.wait_for_timeout(1200)
    r.snap("fix", "certification menu")
    pg.get_by_text("Certified", exact=True).last.click(); pg.wait_for_timeout(2500)
    row = pg.locator("tr").filter(has_text="Revenue").last
    row.evaluate("e => e.scrollIntoView({block: 'center'})"); pg.wait_for_timeout(800)
    r.snap("fix", "Revenue certified")
    log("certified")


# ---------------------------------------------------------------- 7장: API 토큰

MASK_JS = r"""() => {
  // 토큰처럼 보이는 긴 글자열(입력칸 값·코드·글자)을 화면에서만 가린다.
  const re = /[A-Za-z0-9_\-]{28,}/g;
  for (const el of document.querySelectorAll('input, textarea')) {
    if (re.test(el.value)) { el.dataset.realValue = el.value; el.value = el.value.slice(0, 6) + '••••••••••••••••••••'; }
    re.lastIndex = 0;
  }
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n; while ((n = walk.nextNode())) { if (re.test(n.nodeValue)) n.nodeValue = n.nodeValue.replace(re, (m) => m.slice(0, 6) + '••••••••••••••••••••'); re.lastIndex = 0; }
}"""


def stage_token(r):
    pg = r.page
    r.reset_scene("token")
    pg.goto(BASE + "/chat"); pg.wait_for_timeout(2500)
    pg.get_by_role("button", name="User menu").click(); pg.wait_for_timeout(1200)
    r.snap("token", "user menu")
    pg.get_by_text("API Tokens", exact=False).first.click(); pg.wait_for_timeout(2500)
    r.snap("token", "API tokens page")
    pg.get_by_role("button", name=re.compile("New token", re.I)).first.click(); pg.wait_for_timeout(1500)
    r.snap("token", "new token dialog")
    name_in = pg.locator('input[placeholder^="nightly"]').first
    name_in.fill("ax-school-course"); pg.wait_for_timeout(500)
    sel = pg.locator("select").first
    opts = sel.locator("option").all_inner_texts() if sel.count() else []
    r.facts["token_expiry_options"] = opts
    pick = next((o for o in opts if "30" in o), None)
    if pick:
        sel.select_option(label=pick); pg.wait_for_timeout(400)
    r.snap("token", "token named")
    pg.get_by_role("button", name="Create token").click(); pg.wait_for_timeout(2500)
    # 값을 읽어 0600 파일에만 쓴다 — 화면은 가리고 찍는다
    token = pg.evaluate(r"""() => { const re = /[A-Za-z0-9_\-]{28,}/;
      for (const el of document.querySelectorAll('input, textarea')) if (re.test(el.value)) return el.value.match(re)[0];
      const m = document.body.innerText.match(re); return m ? m[0] : null }""")
    if token:
        path = os.path.join(NV_RUN, "course", "api-token.txt")
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(token)
        r.facts["token_saved"] = True
    pg.evaluate(MASK_JS); pg.wait_for_timeout(300)
    r.snap("token", "token shown once (masked)")
    close = pg.get_by_role("button", name=re.compile("Done|Close|OK", re.I))
    if close.count():
        close.last.click(); pg.wait_for_timeout(1500)
    pg.evaluate(MASK_JS)
    r.snap("token", "token list")
    log("token saved" if token else "token NOT found")


def main():
    stage = sys.argv[1] if len(sys.argv) > 1 else sys.exit(__doc__)
    with sync_playwright() as pw:
        r = Rec(pw)
        try:
            if stage != "connect":
                r.login()
            if stage == "connect":
                stage_connect(r)
            elif stage == "compile":
                stage_compile(r)
            elif stage == "compile-watch":
                stage_compile(r, watch=True)
            elif stage == "browse":
                stage_browse(r)
            elif stage == "chat":
                stage_chat(r, sys.argv[2:] or list(QUESTIONS))
            elif stage == "fix":
                stage_fix(r)
            elif stage == "certify":
                stage_certify(r)
            elif stage == "token":
                stage_token(r)
        finally:
            r.close()


if __name__ == "__main__":
    main()
