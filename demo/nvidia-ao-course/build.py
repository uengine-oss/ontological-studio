#!/usr/bin/env python3
"""AX School 「NVIDIA Auto Ontology 실습」 장별 영상 — scripts/<slug>.json → out/<NN>-<slug>.mp4 (+ .srt · .json · .jpg)

    python3 build.py --frames <slug>        # 장면 그림만(capture/preview/<slug>/) — 나레이션 없이 확인
    python3 build.py --narrate <slug>|all   # 나레이션만 미리(ElevenLabs, 안치윤) — 같은 문장은 다시 쓴다
    python3 build.py <slug> … | all         # 나레이션 + 영상
    python3 build.py --manifest             # out/videos.json(유튜브 업로드 목록, scripts/yt/upload.py 형식) · out/youtube.md

본보기 `../chapters/build.py`(Ontological Studio 튜토리얼)를 이 교재에 맞게 옮긴 것이다. 원고는 홈페이지 작업 트리
(SITE_DIR, 기본 /Users/uengine/worktrees/site-nvidia-ao)의 tools/industry-docs/nvidia-auto-ontology/src/*.md,
장 순서는 tools/industry-docs/build.py 의 PRODUCTS["nvidia-auto-ontology"].

scripts/<slug>.json = {"say": {읽는 말: 자막 글자}, "scenes": [{"show": [...], "text": "...", "badge": "...", "hold": 초}]}
show 의 그림(장면 나레이션 길이 동안 고르게 나눠 보여 준다):
  "@title" · "@next"                    제목 카드 · 다음 장 카드 (번호·부·제목·요약은 원고에서)
  "nv:<장면>#<n>[@x0,y0,x1,y1]"           capture/nv/<장면>/<n>.png (rec_nv.py 가 찍은 NVIDIA 화면), n 이 -1 이면 마지막, @ 는 비율로 잘라 크게
  "term:<이름>[@x0,y0,x1,y1]"            capture/term/<이름>.png (터미널 화면: rec_term.py)
  "v2:<capture 안 경로>[@…]"              ../nvidia-wwi-tutorial-v2/capture/<경로> (2판 비교 영상의 슬라이드 등 파일)
  "v2s:<장면>[#n][@…]"                    2판 비교 영상의 Studio 장면(탭 줄 + 본문을 이어 붙임)
  "file:<절대 경로>[@…]"                  아무 그림
  {"slide": {"title": "...", "md": "..."}}  교재 모양 슬라이드(markdown: 표·코드·목록·인용)
"badge": 그림 오른쪽 위에 붙이는 작은 표(예: 이 답을 낸 모델). "hold": 나레이션 뒤에 더 머무는 초.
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
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "overview"))
import build_video as ov  # noqa: E402  자막 그리기·문장 나누기·srt

KEY = "nvidia-auto-ontology"
SITE = os.environ.get("SITE_DIR", "/Users/uengine/worktrees/site-nvidia-ao")
SRC = os.path.join(SITE, "tools", "industry-docs", KEY, "src")
NVCAP = os.path.join(HERE, "capture", "nv")
TERMCAP = os.path.join(HERE, "capture", "term")
V2CAP = os.path.join(HERE, "..", "nvidia-wwi-tutorial-v2", "capture")
SLIDES = os.path.join(HERE, "capture", "slides")
NAR = os.path.join(HERE, "narration")
OUT = os.path.join(HERE, "out")
SCRIPTS = os.path.join(HERE, "scripts")
W, H = ov.W, ov.H
LEAD, TAIL = 0.3, 0.7
DOCS_URL = f"uengine.org/docs/{KEY}/"
UI = {"brand": "uEngine AX School · NVIDIA Auto Ontology 실습", "chapter": "{n}장", "next": "다음 장", "done": "수고하셨습니다"}
COURSE = "NVIDIA Auto Ontology 실습"
ENV_FILE = "/Users/uengine/uengine-platform/.env"

# 읽는 말 → 자막 글자 (장별 "say" 가 덧붙는다, 긴 것부터 바꾼다)
SAY = {
    "엔비디아 오토 온톨로지": "NVIDIA Auto Ontology", "오토 온톨로지": "Auto Ontology", "엔비디아": "NVIDIA",
    "온톨로지컬 스튜디오": "Ontological Studio", "와이드 월드 임포터스": "Wide World Importers",
    "포스트그레스큐엘": "PostgreSQL", "에스큐엘": "SQL", "에이피아이": "API", "엠씨피": "MCP", "오오스": "OAuth",
    "클로드 코드": "Claude Code", "도커 컴포즈": "Docker Compose", "도커": "Docker", "깃허브": "GitHub",
    "오픈에이아이": "OpenAI", "지피티 육 점 일 솔": "GPT-6.1 sol", "지피티 사 점 일": "GPT-4.1", "님": "NIM",
    "제 일 장": "1장", "제 이 장": "2장", "제 삼 장": "3장", "제 사 장": "4장", "제 오 장": "5장", "제 육 장": "6장",
    "제 칠 장": "7장", "제 팔 장": "8장", "리드미": "README", "퀵스타트": "Quickstart", "레스트 에이피아이": "REST API",
    "제이슨": "JSON", "에스에스이": "SSE", "피지벡터": "pgvector", "넥스트제이에스": "Next.js", "패스트에이피아이": "FastAPI",
}


def product_chapters():
    """홈페이지 tools/industry-docs/build.py 의 PRODUCTS[KEY]["chapters"] — (slug, 부) 목록."""
    text = open(os.path.join(SITE, "tools", "industry-docs", "build.py"), encoding="utf-8").read()
    body = text[text.index(f'"{KEY}": dict('):]
    body = body[body.index("chapters=["):]
    return re.findall(r'\("([\w-]+)",\s*"([^"]+)"\)', body[:body.index("]),")])


def chapter_info(slug):
    order = product_chapters()
    i = [s for s, _ in order].index(slug)
    md = open(os.path.join(SRC, f"{slug}.md"), encoding="utf-8").read()
    title = re.search(r"^# (.+)$", md, re.M).group(1).strip()
    lead = (re.search(r"^> (.+)$", md, re.M) or [None, ""])[1].strip()
    lead = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", lead).replace("**", "").replace("`", "")
    nxt = None
    if i + 1 < len(order):
        s2 = order[i + 1][0]
        t2 = re.search(r"^# (.+)$", open(os.path.join(SRC, f"{s2}.md"), encoding="utf-8").read(), re.M).group(1).strip()
        nxt = (i + 1, s2, t2)
    return {"no": i, "slug": slug, "part": order[i][1], "title": title, "lead": lead, "next": nxt}


# ---------------------------------------------------------------- 슬라이드 (HTML → PNG)

def mark_uri():
    with open(os.path.join(SITE, "images", "favicon.png"), "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


CSS = """
:root { --fg:#1d2129; --dim:#555d6b; --mute:#8a92a0; --line:#e3e6eb; --panel:#f6f7f9; --accent:#6652b8; --accent-soft:#efecfb; --green:#4f7d0a; --code-bg:#f4f5f7; }
* { box-sizing: border-box; }
html, body { margin:0; width:1920px; height:1080px; overflow:hidden; background:#fff; color:var(--fg);
  font-family: "Pretendard Variable", Pretendard, "Apple SD Gothic Neo", sans-serif; word-break: keep-all; }
.bar { position:absolute; top:0; left:0; right:0; height:96px; display:flex; align-items:center; gap:18px; padding:0 72px;
  border-bottom:1px solid var(--line); color:var(--mute); font-size:26px; font-weight:600; }
.bar img { width:44px; height:44px; }
.bar b { color:var(--fg); }
.bar .ch { margin-left:auto; color:var(--accent); }
main { position:absolute; top:96px; left:0; right:0; bottom:190px; padding:52px 120px 0; display:flex; flex-direction:column; }
h1 { margin:0 0 30px; font-size:58px; line-height:1.25; letter-spacing:-0.5px; }
.md { font-size:36px; line-height:1.55; color:#2a2f38; }
.md p { margin:0 0 20px; }
.md ul, .md ol { margin:0 0 18px; padding-left:46px; } .md li { margin:6px 0; }
.md strong { color:var(--fg); }
.md code { font-family: Menlo, "Apple SD Gothic Neo", monospace; font-size:.84em; background:var(--code-bg); border-radius:8px; padding:2px 10px; }
.md pre { margin:0 0 22px; background:var(--code-bg); border:1px solid var(--line); border-radius:16px; padding:22px 32px; }
.md pre code { background:none; padding:0; font-size:27px; line-height:1.5; }
.md table { border-collapse:collapse; font-size:30px; margin:0 0 22px; }
.md th, .md td { border-bottom:1px solid var(--line); padding:12px 24px; text-align:left; vertical-align:top; }
.md th { background:var(--panel); font-weight:700; }
.md blockquote { margin:0 0 20px; padding:16px 30px; border-left:8px solid var(--accent); background:var(--accent-soft); border-radius:0 14px 14px 0; }
.md blockquote p { margin:0; }
.md .src { font-size:24px; color:var(--mute); }
.card { position:absolute; inset:0; display:flex; flex-direction:column; justify-content:center; padding:0 170px 120px; }
.card .brand { display:flex; align-items:center; gap:22px; font-size:34px; font-weight:700; color:var(--dim); margin-bottom:70px; }
.card .brand img { width:84px; height:84px; }
.card .part { font-size:34px; font-weight:700; color:var(--accent); margin-bottom:18px; }
.card h1 { font-size:86px; margin:0 0 34px; }
.card h1 .no { color:var(--accent); margin-right:26px; }
.card .lead { font-size:38px; line-height:1.6; color:var(--dim); max-width:1550px; }
.card .url { margin-top:56px; font-size:34px; color:var(--accent); font-weight:600; }
.card .fine { position:absolute; left:170px; bottom:170px; font-size:24px; color:var(--mute); }
.card::after { content:""; position:absolute; left:0; right:0; bottom:0; height:16px; background:linear-gradient(90deg, #6652b8, #9b8cf0); }
"""
FINE = "uEngine의 독립 교육 자료입니다. NVIDIA와 제휴하거나 NVIDIA의 승인을 받은 자료가 아닙니다. 상표는 각 소유자에게 있습니다."


def slide_html(info, kind, data):
    mark = mark_uri()
    no = UI["chapter"].format(n=info["no"]) if info["no"] else ""
    if info["part"] == "부록":
        no = "부록"
    if kind == "title":
        body = f"""<div class="card"><div class="brand"><img src="{mark}">{UI["brand"]}</div>
          <div class="part">{html.escape(info['part'])}</div>
          <h1>{f'<span class="no">{no}</span>' if no else ""}{html.escape(info['title'])}</h1>
          <div class="lead">{html.escape(info['lead'])}</div><div class="fine">{FINE}</div></div>"""
    elif kind == "next" and not info["next"]:
        body = f"""<div class="card"><div class="brand"><img src="{mark}">{UI["brand"]}</div>
          <div class="part">{UI["done"]}</div><h1>{COURSE}</h1>
          <div class="url">{DOCS_URL}</div><div class="fine">{FINE}</div></div>"""
    elif kind == "next":
        n, s2, t2 = info["next"]
        page = "index.html" if s2 == "index" else f"{s2}.html"
        nlabel = "부록" if s2 == "troubleshooting" else UI["chapter"].format(n=n)
        body = f"""<div class="card"><div class="brand"><img src="{mark}">{UI["brand"]}</div>
          <div class="part">{UI["next"]}</div>
          <h1><span class="no">{nlabel}</span>{html.escape(t2)}</h1>
          <div class="url">{DOCS_URL}{page}</div></div>"""
    else:
        md = markdown.markdown(data.get("md", ""), extensions=["tables", "fenced_code", "codehilite", "md_in_html"],
                               extension_configs={"codehilite": {"noclasses": True, "pygments_style": "friendly"}})
        body = f"""<div class="bar"><img src="{mark}"><b>{UI["brand"]}</b>
          <span class="ch">{no} {html.escape(info['title'])}</span></div>
          <main><h1>{html.escape(data.get('title', ''))}</h1><div class="md">{md}</div></main>"""
    return f"<!doctype html><html lang=ko><head><meta charset=utf-8><style>{CSS}</style></head><body>{body}</body></html>"


class Slides:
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
    s = min(box_w / im.width, box_h / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    canvas = Image.new("RGB", (W, H), bg)
    canvas.paste(im, ((W - im.width) // 2, (H - im.height) // 2 if top is None else top))
    return canvas


def full_width(im, bg=(16, 19, 24)):
    h = round(im.height * W / im.width)
    im = im.resize((W, h), Image.LANCZOS)
    if h >= H:
        return im.crop((0, 0, W, H))
    canvas = Image.new("RGB", (W, H), bg)
    canvas.paste(im, (0, (H - h) // 2))
    return canvas


def cropped(path, box):
    im = Image.open(path).convert("RGB")
    if not box:
        return full_width(im)
    x0, y0, x1, y1 = (float(v) for v in box.split(","))
    im = im.crop((round(x0 * im.width), round(y0 * im.height), round(x1 * im.width), round(y1 * im.height)))
    return fit(im, W - 80, H - 230, im.getpixel((2, im.height - 3)), top=40)


def nv_frame(ref):
    scene, _, n = ref.partition("#")
    files = sorted(f for f in os.listdir(os.path.join(NVCAP, scene)) if f.endswith(".png"))
    k = int(n) if n else -1
    return os.path.join(NVCAP, scene, files[k] if k < 0 else f"{k:04d}.png")


def picture(item, info, slides):
    if isinstance(item, dict):
        return slides.png(slide_html(info, "slide", item["slide"]))
    if item == "@title":
        return slides.png(slide_html(info, "title", None))
    if item == "@next":
        return slides.png(slide_html(info, "next", None))
    kind, rest = item.split(":", 1)
    ref, _, box = rest.partition("@")
    if kind == "nv":
        return cropped(nv_frame(ref), box)
    if kind == "term":
        return cropped(os.path.join(TERMCAP, ref + ".png"), box)
    if kind == "v2":
        return cropped(os.path.join(V2CAP, ref), box)
    if kind == "file":
        return cropped(ref, box)
    if kind == "v2s":  # 2판 비교 영상의 Studio 장면: strip(탭 줄)+tab(본문)을 이어 붙인 한 장, #n 은 장면 안 몇째(기본 마지막)
        scene, _, n = ref.partition("#")
        sdir = os.path.join(V2CAP, "studio")
        frs = json.load(open(os.path.join(sdir, "frames.json")))[scene]["frames"]
        fr = frs[int(n) if n else -1]
        if fr.get("tab"):
            strip = Image.open(os.path.join(sdir, fr["strip"])).convert("RGB")
            tab = Image.open(os.path.join(sdir, fr["tab"])).convert("RGB")
            im = Image.new("RGB", (tab.width, strip.height + tab.height))
            im.paste(strip, (0, 0)); im.paste(tab, (0, strip.height))
        else:
            im = Image.open(os.path.join(sdir, fr["full"])).convert("RGB")
        if not box:
            return full_width(im)
        x0, y0, x1, y1 = (float(v) for v in box.split(","))
        im = im.crop((round(x0 * im.width), round(y0 * im.height), round(x1 * im.width), round(y1 * im.height)))
        return fit(im, W - 80, H - 230, im.getpixel((2, im.height - 3)), top=40)
    raise SystemExit(f"모르는 그림: {item}")


def with_badge(im, text):
    if not text:
        return im
    im = im.copy()
    d = ImageDraw.Draw(im, "RGBA")
    f = ov.font(28)
    lines = text.split("\n")
    w = max(d.textlength(l, font=f) for l in lines) + 44
    h = 40 * len(lines) + 24
    x0, y0 = W - w - 36, 116
    d.rounded_rectangle((x0, y0, x0 + w, y0 + h), radius=14, fill=(102, 82, 184, 232))
    for i, l in enumerate(lines):
        d.text((x0 + 22, y0 + 12 + i * 40), l, font=f, fill=(255, 255, 255, 255))
    return im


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
    scenes, say = spec["scenes"], dict(spec.get("say", {}))
    for sc in scenes:  # 장면에 적은 say 도 장 전체에 쓴다
        say.update(sc.get("say", {}))
    slides = Slides()
    try:
        if frames_only:
            pdir = os.path.join(HERE, "capture", "preview", slug)
            os.makedirs(pdir, exist_ok=True)
            for f in os.listdir(pdir):
                os.remove(os.path.join(pdir, f))
            chars = 0
            for i, sc in enumerate(scenes, 1):
                chars += len(sc["text"])
                for k, item in enumerate(sc["show"]):
                    cap = written(ov.sentences(sc["text"])[0], say) if sc["text"] else ""
                    try:
                        pic = picture(item, info, slides)
                    except (FileNotFoundError, KeyError, IndexError) as e:
                        print(f"  ! s{i:02d} {item}: {e}")
                        pic = slides.png(slide_html(info, "slide", {"title": "(그림 없음)", "md": f"`{item}`"}))
                    ov.compose(with_badge(pic, sc.get("badge")), cap).save(os.path.join(pdir, f"s{i:02d}-{k}.png"))
            print(f"{slug}: {pdir} · 나레이션 {chars}자 ≈ {chars / 8.5 / 60:.1f}분")
            return
        durs = narrate(slug, scenes)
        seg = os.path.join(OUT, "segments", slug)
        os.makedirs(seg, exist_ok=True)
        for f in os.listdir(seg):
            os.remove(os.path.join(seg, f))
        concat, srt, audio, t = [], [], [], 0.0
        for i, sc in enumerate(scenes, 1):
            dur = durs[i]["duration"]
            length = LEAD + dur + TAIL + sc.get("hold", 0)
            bases = [with_badge(picture(s, info, slides), sc.get("badge")) for s in sc["show"]]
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
            t += length
        thumb = slides.png(slide_html(info, "title", None))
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
    thumb.resize((1280, 720), Image.LANCZOS).save(base + ".jpg", quality=90)
    json.dump({"slug": slug, "no": info["no"], "title": title, "seconds": round(t, 1),
               "page": f"https://www.{DOCS_URL}{'index.html' if slug == 'index' else slug + '.html'}"},
              open(base + ".json", "w"), ensure_ascii=False, indent=1)
    print(f"{slug}: {int(t // 60)}:{int(t % 60):02d} → {base}.mp4")


def youtube_title(info):
    t = (f"AX School · {COURSE} 부록 · {info['title']}" if info["part"] == "부록" else
         f"AX School · {COURSE} {info['no']:02d}장 · {info['title']}" if info["no"]
         else f"AX School · {COURSE} · {info['title']}")
    return t if len(t) <= 100 else t[:99] + "…"


def manifest():
    """scripts/yt/upload.py 가 읽는 형식의 업로드 목록(out/videos.json)과 사람이 읽는 out/youtube.md."""
    vids, rows = [], []
    for slug, _ in product_chapters():
        info = chapter_info(slug)
        meta = os.path.join(OUT, f"{info['no']:02d}-{slug}.json")
        if not os.path.exists(meta):
            continue
        m = json.load(open(meta, encoding="utf-8"))
        desc = (f"{info['lead']}\n\n교재 본문: {m['page']}\nAX School: https://www.uengine.org/contents/axschool.html\n\n"
                f"{FINE}")
        vids.append({"key": slug, "file": meta[:-5] + ".mp4", "title": m["title"], "description": desc,
                     "thumbnail": meta[:-5] + ".jpg", "seconds": m["seconds"]})
        sec = m["seconds"]
        rows.append(f"## {m['title']}\n\n길이 {int(sec // 60)}:{int(sec % 60):02d} · 파일 `{meta[:-5]}.mp4`\n\n```\n{desc}\n```\n")
    json.dump({"channel": "UCWXNEfACspVtCa-hyYBC76g", "playlist": f"{COURSE} (AX School)", "videos": vids},
              open(os.path.join(OUT, "videos.json"), "w"), ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, "youtube.md"), "w", encoding="utf-8") as f:
        f.write(f"# 유튜브 업로드 — 재생목록 「{COURSE} (AX School)」\n\n장 순서대로 올린다(0장 → {len(vids) - 1}장). "
                "업로드: `python3 ~/.claude/skills/tutorial-video-studio/scripts/yt/upload.py --manifest out/videos.json --unlisted`\n\n"
                + "\n".join(rows))
    print(f"{len(vids)}편 → {OUT}/videos.json")


def main():
    args = sys.argv[1:]
    if "--manifest" in args:
        return manifest()
    frames_only = "--frames" in args
    slugs = [a for a in args if not a.startswith("--")]
    if slugs == ["all"]:
        slugs = [s for s, _ in product_chapters() if os.path.exists(os.path.join(SCRIPTS, f"{s}.json"))]
    for slug in slugs:
        if "--narrate" in args:
            narrate(slug, json.load(open(os.path.join(SCRIPTS, f"{slug}.json"), encoding="utf-8"))["scenes"])
            continue
        build(slug, frames_only)


if __name__ == "__main__":
    main()
