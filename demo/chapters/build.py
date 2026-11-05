#!/usr/bin/env python3
"""Ontological Studio 튜토리얼 장별 영상 — scripts/<slug>.json → out/<NN>-<slug>.mp4 (+ .srt)

    bash prepare.sh                              # 튜토리얼 원문·그림 (홈페이지 저장소 origin/main)
    DEMO_USER_DATA=<새 폴더> node capture.js        # 포털에서 Cypher 를 실행한 화면
    python3 build.py cypher-basics [ask ...]     # 나레이션(안치윤, ElevenLabs) + 영상.  all = 전부
    python3 build.py --frames cypher-basics      # 장면 그림만(capture/preview/) — 나레이션 없이 확인
    python3 build.py --upload                    # out/upload/<유튜브 제목>.mp4 + youtube.md (설명·재생목록)
    python3 build.py --narrate all               # 나레이션만 미리 만든다(영상을 만들 때 그대로 다시 쓴다)

scripts/<slug>.json = {"say": {읽는 말: 자막에 쓰는 말}, "scenes": [{"show": [...], "text": "..."}]}
show 의 그림은 장면 나레이션 길이 동안 고르게 나눠 보여 준다:
  "@title"                 장 제목 카드 (번호·부·제목·요약은 튜토리얼 원문에서)
  "@next"                  다음 장 안내 카드
  "q:<slug>#<n>"           capture.js 가 포털에서 실행한 n번째 cypher 블록의 결과 (확대)
  "q:<slug>#<n>:edit"      같은 질의를 입력칸에 적은 화면 (확대),  ":full" · ":edit-full" 은 창 전체
  "tut:<이름>"              튜토리얼 그림 img/<이름>.webp (앱에서 찍은 원본 PNG 가 있으면 그것)
  "img:<경로>"              홈페이지 images/<경로> (개념도)
  "demo:<폴더>:<장면>"       ../<폴더>/capture 시연 녹화의 장면 마지막 프레임
  "cap:<파일>[@x0,y0,x1,y1]" capture/extra 의 화면(capture_install.js 등), @ 뒤는 잘라 볼 영역(0~1 비율)
  {"slide": {"title": "...", "md": "..."}}   튜토리얼 모양의 슬라이드 (markdown: 표·코드·목록)
장면의 "hold": 초 — 나레이션이 끝난 뒤 그만큼 더 보여 준다(확인 문제처럼 멈춰 생각할 자리).

영문판은 --en (yt_upload.py · publish_site.py · yt_reorder.py 도 같다): 대본 scripts-en/, 원문 src-en/, 화면은 영어 모드
앱에서 찍은 capture/q-en · capture/extra-en · ../<폴더>/capture-en · 영문 튜토리얼 그림, 결과는 narration-en/ · out-en/.
"""
import base64
import hashlib
import html
import json
import os
import re
import subprocess
import sys

import markdown
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "overview"))
import build_video as ov  # noqa: E402  자막 그리기·문장 나누기·srt 를 그대로 쓴다

EN = "--en" in sys.argv
SITE = os.path.join(HERE, "capture", "site")
SRC = os.path.join(SITE, "tools", "os-docs", "src-en" if EN else "src")
QCAP = os.path.join(HERE, "capture", "q-en" if EN else "q")
EXTRA = os.path.join(HERE, "capture", "extra-en" if EN else "extra")
DEMO_CAPTURE = "capture-en" if EN else "capture"
TUT_IMG = os.path.join(SITE, "en" if EN else "", "docs", "ontological-studio", "img")
SLIDES = os.path.join(HERE, "capture", "slides")
NAR = os.path.join(HERE, "narration-en" if EN else "narration")
OUT = os.path.join(HERE, "out-en" if EN else "out")
SCRIPTS = os.path.join(HERE, "scripts-en" if EN else "scripts")
OV_TUT = os.path.join(HERE, "..", "overview", "capture", "tut")
W, H = ov.W, ov.H
LEAD, TAIL = 0.3, 0.7
DOCS_URL = f"uengine.org/{'en/' if EN else ''}docs/ontological-studio/"
EN_PARTS = {"시작하기": "Getting started", "온톨로지 개념": "Ontology concepts", "데이터 연결": "Connecting data",
            "Cypher 익히기": "Learning Cypher", "온톨로지 구축": "Building the ontology", "액션": "Actions",
            "애플리케이션": "Applications", "마무리": "Final project", "고급 기능": "Advanced features", "부록": "Appendix"}
# 카드·막대의 고정 글자
UI = ({"brand": "Ontological Studio Tutorial", "chapter": "Chapter {n}", "next": "Next chapter", "done": "Well done",
       "appendix": "Appendix — cheat sheet · FAQ"} if EN else
      {"brand": "Ontological Studio 튜토리얼", "chapter": "{n}장", "next": "다음 장", "done": "수고하셨습니다",
       "appendix": "부록 — 치트시트 · 자주 묻는 질문"})
ENV_FILE = "/Users/uengine/uengine-platform/.env"

# 튜토리얼에서 공통으로 읽는 말 → 자막 (장별 "say" 가 덧붙는다, 긴 것부터 바꾼다)
SAY = {} if EN else {
    "온톨로지컬 스튜디오": "Ontological Studio", "온톨로지컬 디비": "Ontological DB", "온톨로지컬 포털": "Ontological Portal",
    "익스플레인 패브릭": "EXPLAIN FABRIC", "오픈 에이피아이": "OpenAPI", "에스디케이": "SDK", "에이피아이": "API",
    "이알피": "ERP", "더블유엠에스": "WMS", "씨알엠": "CRM", "에스큐엘": "SQL", "포스트그레스큐엘": "PostgreSQL",
    "골든 퀘스천": "Golden Question", "골든 커맨드": "Golden Command", "사이퍼": "Cypher", "골뱅이": "@",
    "클로드 코드": "Claude Code", "코덱스": "Codex", "제이슨": "JSON", "피씨비": "PCB",
}


def chapters():
    """build.py 의 CHAPTERS 순서 그대로 — (slug, 부) 목록. 번호는 그 순서(index = 0장)."""
    text = open(os.path.join(SITE, "tools", "os-docs", "build.py"), encoding="utf-8").read()
    body = text[text.index("CHAPTERS = ["):]
    return re.findall(r'\("([\w-]+)",\s*"([^"]+)"\)', body[:body.index("]")])


def chapter_info(slug):
    order = chapters()
    i = [s for s, _ in order].index(slug)
    md = open(os.path.join(SRC, f"{slug}.md"), encoding="utf-8").read()
    title = re.search(r"^# (.+)$", md, re.M).group(1).strip()
    lead = (re.search(r"^> (.+)$", md, re.M) or [None, ""])[1].strip()
    lead = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", lead).replace("**", "").replace("`", "")  # 카드에는 글자만
    nxt = None
    if i + 1 < len(order) and order[i + 1][1] != "부록":
        s2 = order[i + 1][0]
        t2 = re.search(r"^# (.+)$", open(os.path.join(SRC, f"{s2}.md"), encoding="utf-8").read(), re.M).group(1).strip()
        nxt = (i + 1, s2, t2)
    part = EN_PARTS.get(order[i][1], order[i][1]) if EN else order[i][1]
    return {"no": i, "slug": slug, "part": part, "title": title, "lead": lead, "next": nxt}


# ---------------------------------------------------------------- 슬라이드 (HTML → PNG)

def ol_mark():
    with open(os.path.join(SITE, "images", "ontological-studio", "ol-mark.svg"), "rb") as f:
        return "data:image/svg+xml;base64," + base64.b64encode(f.read()).decode()


CSS = """
:root { --fg:#1d2129; --dim:#555d6b; --mute:#8a92a0; --line:#e3e6eb; --panel:#f6f7f9; --accent:#0f9e8a; --accent-soft:#e3f6f2; --purple:#7c6cf0; --code-bg:#f4f5f7; }
* { box-sizing: border-box; }
html, body { margin:0; width:1920px; height:1080px; overflow:hidden; background:#fff; color:var(--fg);
  font-family: "Pretendard Variable", Pretendard, "Apple SD Gothic Neo", sans-serif; word-break: keep-all; }
.bar { position:absolute; top:0; left:0; right:0; height:96px; display:flex; align-items:center; gap:18px; padding:0 72px;
  border-bottom:1px solid var(--line); color:var(--mute); font-size:26px; font-weight:600; }
.bar img { width:44px; height:44px; }
.bar b { color:var(--fg); }
.bar .ch { margin-left:auto; color:var(--accent); }
main { position:absolute; top:96px; left:0; right:0; bottom:190px; padding:56px 120px 0; display:flex; flex-direction:column; }
h1 { margin:0 0 34px; font-size:60px; line-height:1.25; letter-spacing:-0.5px; }
.md { font-size:38px; line-height:1.6; color:#2a2f38; }
.md p { margin:0 0 22px; }
.md ul, .md ol { margin:0 0 20px; padding-left:46px; } .md li { margin:8px 0; }
.md strong { color:var(--fg); }
.md code { font-family: Menlo, "Apple SD Gothic Neo", monospace; font-size:.86em; background:var(--code-bg); border-radius:8px; padding:2px 10px; }
.md pre { margin:0 0 24px; background:var(--code-bg); border:1px solid var(--line); border-radius:16px; padding:26px 34px; }
.md pre code { background:none; padding:0; font-size:32px; line-height:1.55; }
.md table { border-collapse:collapse; font-size:32px; margin:0 0 24px; }
.md th, .md td { border-bottom:1px solid var(--line); padding:14px 26px; text-align:left; vertical-align:top; }
.md th { background:var(--panel); font-weight:700; }
.md blockquote { margin:0 0 22px; padding:18px 30px; border-left:8px solid var(--accent); background:var(--accent-soft); border-radius:0 14px 14px 0; }
.md blockquote p { margin:0; }
/* 제목·다음 장 카드 */
.card { position:absolute; inset:0; display:flex; flex-direction:column; justify-content:center; padding:0 170px 120px; }
.card .brand { display:flex; align-items:center; gap:22px; font-size:34px; font-weight:700; color:var(--dim); margin-bottom:70px; }
.card .brand img { width:84px; height:84px; }
.card .part { font-size:34px; font-weight:700; color:var(--accent); margin-bottom:18px; }
.card h1 { font-size:92px; margin:0 0 34px; }
.card h1 .no { color:var(--purple); margin-right:26px; }
.card .lead { font-size:40px; line-height:1.6; color:var(--dim); max-width:1500px; }
.card .url { margin-top:56px; font-size:34px; color:var(--accent); font-weight:600; }
.card::after { content:""; position:absolute; left:0; right:0; bottom:0; height:16px; background:linear-gradient(90deg, var(--accent), var(--purple)); }
"""


def slide_html(info, kind, data):
    mark = ol_mark()
    no = UI["chapter"].format(n=info["no"]) if info["no"] else ""  # 0장(튜토리얼 소개)은 번호 없이
    if kind == "title":
        body = f"""<div class="card"><div class="brand"><img src="{mark}">{UI["brand"]}</div>
          <div class="part">{html.escape(info['part'])}</div>
          <h1>{f'<span class="no">{no}</span>' if no else ""}{html.escape(info['title'])}</h1>
          <div class="lead">{html.escape(info['lead'])}</div></div>"""
    elif kind == "next" and not info["next"]:  # 마지막 장: 부록으로
        body = f"""<div class="card"><div class="brand"><img src="{mark}">{UI["brand"]}</div>
          <div class="part">{UI["done"]}</div>
          <h1>{UI["appendix"]}</h1>
          <div class="url">{DOCS_URL}cheatsheet.html</div></div>"""
    elif kind == "next":
        n, s2, t2 = info["next"]
        page = "index.html" if s2 == "index" else f"{s2}.html"
        body = f"""<div class="card"><div class="brand"><img src="{mark}">{UI["brand"]}</div>
          <div class="part">{UI["next"]}</div>
          <h1><span class="no">{UI["chapter"].format(n=n)}</span>{html.escape(t2)}</h1>
          <div class="url">{DOCS_URL}{page}</div></div>"""
    else:
        md = markdown.markdown(data.get("md", ""), extensions=["tables", "fenced_code", "codehilite"],
                               extension_configs={"codehilite": {"noclasses": True, "pygments_style": "friendly"}})
        body = f"""<div class="bar"><img src="{mark}"><b>{UI["brand"]}</b>{html.escape(info['part'])}
          <span class="ch">{no} {html.escape(info['title'])}</span></div>
          <main><h1>{html.escape(data.get('title', ''))}</h1><div class="md">{md}</div></main>"""
    return f"<!doctype html><html lang=ko><head><meta charset=utf-8><style>{CSS}</style></head><body>{body}</body></html>"


class Slides:
    """한 브라우저로 슬라이드를 PNG 로 그린다. 같은 HTML 은 다시 그리지 않는다."""

    def __init__(self):
        self.pw = self.browser = self.page = None

    def png(self, doc):
        os.makedirs(SLIDES, exist_ok=True)
        path = os.path.join(SLIDES, hashlib.sha256(doc.encode()).hexdigest()[:16] + ".png")
        if not os.path.exists(path):
            if not self.page:
                from playwright.sync_api import sync_playwright
                self.pw = sync_playwright().start()
                self.browser = self.pw.chromium.launch()
                self.page = self.browser.new_page(viewport={"width": W, "height": H})
            self.page.set_content(doc, wait_until="load")
            overflow = self.page.evaluate("() => { const m = document.querySelector('main'); return m ? m.scrollHeight - m.clientHeight : 0 }")
            if overflow > 4:
                print(f"  ! 슬라이드가 {overflow}px 넘침: {path}")
            self.page.screenshot(path=path)
        return Image.open(path).convert("RGB")

    def close(self):
        if self.browser:
            self.browser.close()
            self.pw.stop()


# ---------------------------------------------------------------- 그림

def fit(im, box_w, box_h, bg, top=None):
    """box 안에 비율을 지켜 넣는다(작으면 키운다). top 이 없으면 세로 가운데."""
    s = min(box_w / im.width, box_h / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    canvas = Image.new("RGB", (W, H), bg)
    canvas.paste(im, ((W - im.width) // 2, (H - im.height) // 2 if top is None else top))
    return canvas


def full_width(im, bg=(16, 19, 24)):
    """창 화면: 가로를 꽉 채우고 넘치는 아래는 자른다(자막이 덮는 자리)."""
    h = round(im.height * W / im.width)
    im = im.resize((W, h), Image.LANCZOS)
    if h >= H:
        return im.crop((0, 0, W, H))
    canvas = Image.new("RGB", (W, H), bg)
    canvas.paste(im, (0, (H - h) // 2))
    return canvas


QINDEX = None


def query_picture(ref):
    global QINDEX
    if QINDEX is None:
        QINDEX = json.load(open(os.path.join(QCAP, "index.json"), encoding="utf-8"))
    key, _, mode = ref.partition(":")
    q = QINDEX[key]
    im = Image.open(os.path.join(QCAP, q["edit"] if mode.startswith("edit") else q["result"])).convert("RGB")
    if mode in ("full", "edit-full"):
        return full_width(im)
    # 입력칸이나 결과 카드 둘레만 잘라 크게 — 자막 자리(아래 190px) 위의 가운데에
    sc, pad = q["scale"], 14
    x, y, w, h = q["editBox"] if mode == "edit" else q["resultBox"]
    box = [round(v * sc) for v in (x - pad, y - pad, x + w + pad, y + h + pad)]
    crop = im.crop(box)
    bg = im.getpixel((box[2] - 3, box[3] - 3))
    s = min((W - 80) / crop.width, (H - 230) / crop.height)
    return fit(crop, W - 80, H - 230, bg, top=max(30, round((H - 190 - crop.height * s) / 2)))


def tutorial_picture(name):
    import glob
    if EN:  # 영어 모드 앱에서 다시 찍은 영문 튜토리얼 그림
        return full_width(Image.open(os.path.join(TUT_IMG, f"{name}.webp")).convert("RGB"))
    tab = glob.glob(os.path.join(OV_TUT, f"[0-9][0-9]-{name}-tab.png"))
    if tab:
        strip = Image.open(tab[0].replace("-tab.png", "-strip.png")).convert("RGB")
        t = Image.open(tab[0]).convert("RGB")
        im = Image.new("RGB", (t.width, strip.height + t.height))
        im.paste(strip, (0, 0)); im.paste(t, (0, strip.height))
        return full_width(im)
    full = glob.glob(os.path.join(OV_TUT, f"[0-9][0-9]-{name}.png"))
    path = full[0] if full else os.path.join(SITE, "docs", "ontological-studio", "img", f"{name}.webp")
    return full_width(Image.open(path).convert("RGB"))


def demo_picture(folder, scene):
    """The last frame of a scene in ../<folder>/capture-en (an English-mode recording) — ov.picture's way."""
    cdir = os.path.join(HERE, "..", folder, DEMO_CAPTURE)
    fr = json.load(open(os.path.join(cdir, "frames.json")))[scene]["frames"][-1]
    if fr.get("tab"):
        strip = Image.open(os.path.join(cdir, fr["strip"])).convert("RGB")
        tab = Image.open(os.path.join(cdir, fr["tab"])).convert("RGB")
        im = Image.new("RGB", (tab.width, strip.height + tab.height))
        im.paste(strip, (0, 0)); im.paste(tab, (0, strip.height))
    else:
        im = Image.open(os.path.join(cdir, fr["full"])).convert("RGB")
    return full_width(im)


def picture(item, info, slides):
    if isinstance(item, dict):
        return slides.png(slide_html(info, "slide", item["slide"]))
    if item == "@title":
        return slides.png(slide_html(info, "title", None))
    if item == "@next":
        return slides.png(slide_html(info, "next", None))
    kind, rest = item.split(":", 1)
    if kind == "q":
        return query_picture(rest)
    if kind == "tut":
        return tutorial_picture(rest)
    if kind == "img":
        im = Image.open(os.path.join(SITE, "images", rest)).convert("RGB")
        return fit(im, W - 200, H - 260, (255, 255, 255), top=60)
    if kind == "demo":
        return ov.picture(item) if not EN else demo_picture(*rest.split(":"))
    if kind == "cap":  # capture/extra/<파일>[@x0,y0,x1,y1] — 비율로 잘라 크게
        name, _, box = rest.partition("@")
        im = Image.open(os.path.join(EXTRA, name)).convert("RGB")
        if not box:
            return full_width(im)
        x0, y0, x1, y1 = (float(v) for v in box.split(","))
        im = im.crop((round(x0 * im.width), round(y0 * im.height), round(x1 * im.width), round(y1 * im.height)))
        return fit(im, W - 80, H - 230, im.getpixel((2, im.height - 3)), top=40)
    raise SystemExit(f"모르는 그림: {item}")


# ---------------------------------------------------------------- 영상

def written(text, say):
    forms = {**SAY, **say}
    for spoken in sorted(forms, key=len, reverse=True):
        text = text.replace(spoken, forms[spoken])
    return text


def narrate(slug, scenes):
    d = os.path.join(NAR, slug)
    os.makedirs(d, exist_ok=True)
    script = os.path.join(d, "narration.json")
    json.dump([{"scene": i + 1, "text": s["text"]} for i, s in enumerate(scenes)], open(script, "w"), ensure_ascii=False, indent=1)
    subprocess.run([sys.executable, os.path.join(HERE, "..", "overview", "gen_narration_elevenlabs.py"),
                    "--script", script, "--out-dir", d, "--env-file", ENV_FILE], check=True)
    return {x["scene"]: x for x in json.load(open(os.path.join(d, "durations.json")))}


def build(slug, frames_only=False):
    info = chapter_info(slug)
    spec = json.load(open(os.path.join(SCRIPTS, f"{slug}.json"), encoding="utf-8"))
    scenes, say = spec["scenes"], spec.get("say", {})
    slides = Slides()
    try:
        if frames_only:
            pdir = os.path.join(HERE, "capture", "preview", slug)
            os.makedirs(pdir, exist_ok=True)
            for i, sc in enumerate(scenes, 1):
                for k, item in enumerate(sc["show"]):
                    cap = written(ov.sentences(sc["text"])[0], say) if sc["text"] else ""
                    try:
                        pic = picture(item, info, slides)
                    except (FileNotFoundError, KeyError) as e:  # a capture not taken yet: say so, keep going
                        print(f"  ! s{i:02d} {item}: {e}")
                        pic = slides.png(slide_html(info, "slide", {"title": "(missing picture)", "md": f"`{item}`"}))
                    ov.compose(pic, cap).save(os.path.join(pdir, f"s{i:02d}-{k}.png"))
            print(f"{slug}: {pdir}")
            return
        durs = narrate(slug, scenes)
        seg = os.path.join(OUT, "segments", slug)
        os.makedirs(seg, exist_ok=True)
        concat, srt, audio, t, marks_out = [], [], [], 0.0, []
        for i, sc in enumerate(scenes, 1):
            dur = durs[i]["duration"]
            length = LEAD + dur + TAIL + sc.get("hold", 0)
            bases = [picture(s, info, slides) for s in sc["show"]]
            sents = ov.sentences(sc["text"])
            total = sum(len(s) for s in sents)
            cuts, c = [], LEAD
            for s in sents:
                span = dur * len(s) / total
                cuts.append((c, c + span, written(s, say))); c += span
            srt += [(t + a, t + b, s) for a, b, s in cuts]
            fspan = length / len(bases)
            marks = sorted({0.0, length} | {k * fspan for k in range(len(bases))} | {a for a, _, _ in cuts} | {b for _, b, _ in cuts})
            for k in range(len(marks) - 1):
                a, b = marks[k], marks[k + 1]
                if b - a < 0.02:
                    continue
                mid = (a + b) / 2
                base = bases[min(len(bases) - 1, int(mid // fspan))]
                capt = next((s for x, y, s in cuts if x <= mid < y), "")
                name = f"s{i:02d}-{k:03d}.png"
                ov.compose(base, capt).save(os.path.join(seg, name), compress_level=1)
                concat.append((name, b - a))
            audio.append((os.path.join(NAR, slug, durs[i]["file"]), LEAD, length - LEAD - dur))
            marks_out.append(t)
            t += length
    finally:
        slides.close()
    with open(os.path.join(seg, "list.txt"), "w") as f:
        for name, d in concat:
            f.write(f"file '{name}'\nduration {d:.3f}\n")
        f.write(f"file '{concat[-1][0]}'\n")
    filt, inputs = [], []
    for k, (wav, lead, tail) in enumerate(audio):
        inputs += ["-i", wav]
        filt.append(f"[{k}:a]adelay={int(lead * 1000)}:all=1,apad=pad_dur={tail:.3f}[a{k}]")
    filt.append("".join(f"[a{k}]" for k in range(len(audio))) + f"concat=n={len(audio)}:v=0:a=1[aout]")
    wav = os.path.join(seg, "narration.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filt), "-map", "[aout]",
                    "-ar", "44100", "-ac", "1", wav], check=True)
    base = os.path.join(OUT, f"{info['no']:02d}-{slug}")
    with open(base + ".srt", "w") as f:
        for k, (a, b, s) in enumerate(srt, 1):
            f.write(f"{k}\n{ov.fmt_srt(a)} --> {ov.fmt_srt(b)}\n{s}\n\n")
    av = base + "._av.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", os.path.join(seg, "list.txt"),
                    "-i", wav, "-map", "0:v", "-map", "1:a", "-vf", "fps=30,format=yuv420p", "-c:v", "libx264",
                    "-preset", "medium", "-crf", "20", "-c:a", "aac", "-b:a", "160k", av], check=True)
    title = youtube_title(info)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", av, "-i", base + ".srt", "-map", "0", "-map", "1",
                    "-c", "copy", "-c:s", "mov_text", "-metadata:s:s:0", "language=kor", "-metadata", f"title={title}",
                    base + ".mp4"], check=True)
    os.remove(av)
    json.dump({"slug": slug, "no": info["no"], "title": title, "seconds": round(t, 1),
               "page": f"https://www.{DOCS_URL}{'index.html' if slug == 'index' else slug + '.html'}"},
              open(base + ".json", "w"), ensure_ascii=False, indent=1)
    print(f"{slug}: {int(t // 60)}:{int(t % 60):02d} → {base}.mp4")


def youtube_title(info):
    if EN:
        t = (f"Ontological Studio Tutorial · Chapter {info['no']:02d} · {info['title']}" if info["no"]
             else "Ontological Studio Tutorial · Introduction")
        # YouTube titles are at most 100 characters: keep the chapter title's head (before " — ")
        return t if len(t) <= 100 else f"Ontological Studio Tutorial · Chapter {info['no']:02d} · {info['title'].split(' — ')[0]}"
    return (f"Ontological Studio 튜토리얼 {info['no']:02d}장 · {info['title']}" if info["no"]
            else "Ontological Studio 튜토리얼 · 소개")


def upload_sheet():
    """유튜브 일괄 업로드용: 파일 이름이 곧 제목이 되게 out/upload/ 에 하드 링크, 설명은 youtube.md."""
    up = os.path.join(OUT, "upload")
    os.makedirs(up, exist_ok=True)
    rows = []
    for slug, _ in chapters():
        meta = os.path.join(OUT, f"{chapter_info(slug)['no']:02d}-{slug}.json")
        if not os.path.exists(meta):
            continue
        m, info = json.load(open(meta, encoding="utf-8")), chapter_info(slug)
        title = youtube_title(info)
        thumb = meta[:-5] + ".jpg"  # 썸네일 = 제목 카드
        if not os.path.exists(thumb):
            slides = Slides()
            try:
                slides.png(slide_html(info, "title", None)).resize((1280, 720), Image.LANCZOS).save(thumb, quality=90)
            finally:
                slides.close()
        dst = os.path.join(up, title + ".mp4")
        if os.path.exists(dst):
            os.remove(dst)
        os.link(meta[:-5] + ".mp4", dst)
        sec = m["seconds"]
        rows.append(f"## {title}\n\n{'Length' if EN else '길이'} {int(sec // 60)}:{int(sec % 60):02d}\n\n```\n{info['lead']}\n\n"
                    + (f"Tutorial: {m['page']}\nDownload: https://www.uengine.org/en/contents/ontologystudio.html\n```\n" if EN else
                       f"튜토리얼 본문: {m['page']}\n내려받기: https://www.uengine.org/contents/ontologystudio.html\n```\n"))
    with open(os.path.join(OUT, "youtube.md"), "w", encoding="utf-8") as f:
        head = ("# YouTube upload — playlist \"Ontological Studio Tutorial\"\n\n"
                "Files in out-en/upload/ are named after their titles. Paste the description below.\n\n") if EN else (
                "# 유튜브 업로드 — 재생목록 「Ontological Studio 튜토리얼」\n\n"
                "out/upload/ 의 파일을 한꺼번에 올리면 파일 이름이 제목이 된다. 설명은 아래를 붙인다.\n\n")
        f.write(head + "\n".join(rows))
    print(f"{len(rows)}편 → {up}")


def main():
    args = sys.argv[1:]
    if "--upload" in args:
        return upload_sheet()
    frames_only = "--frames" in args
    slugs = [a for a in args if not a.startswith("--")]
    if slugs == ["all"]:
        slugs = [s for s, _ in chapters() if os.path.exists(os.path.join(SCRIPTS, f"{s}.json"))]
    for slug in slugs:
        if "--narrate" in args:  # 나레이션만 (그림이 아직 없어도) — 영상은 나중에
            narrate(slug, json.load(open(os.path.join(SCRIPTS, f"{slug}.json"), encoding="utf-8"))["scenes"])
            continue
        build(slug, frames_only)


if __name__ == "__main__":
    main()
