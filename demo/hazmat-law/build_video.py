#!/usr/bin/env python3
"""촬영 프레임 + 나레이션 → 홍보 영상 mp4 (+ captions.srt, chapters.txt)

    python3 build_video.py              # 전체
    python3 build_video.py S04 S05      # 그 장면만 (out/seg/<id>.mp4 확인용)
    python3 build_video.py --plan       # 장면별 실제 길이·나레이션 길이 표만

장면 길이 = 앞 여백 + 나레이션 실측 길이 + 뒤 여백. 녹화는 그림만 준다:
  - 실속도 구간은 그대로 (넘치면 최대 ×2.5 까지 빠르게),
  - 빨리 보기(lapse) 구간은 남는 시간에 맞춰 압축하고 「실제 m:ss → ×N 빨리 보기」 배지,
  - cut 구간은 버린다, 모자라면 마지막 화면을 멈춰 둔다.
화면 배치: 앱 화면을 80%(1536×864)로 줄여 둥근 창으로 놓고, 위에 제품·단계 표시줄, 아래에 자막.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "capture")
NAR = os.path.join(HERE, "narration")
OUT = os.path.join(HERE, "out")
SEG = os.path.join(OUT, "seg")
GFX = os.path.join(OUT, "gfx")
W, H, FPS = 1920, 1080, 30
WX, WY, WW, WH = 192, 82, 1536, 864        # 앱 창 자리
LEAD, TAIL = 0.4, 0.8
LAPSE_MIN = 3.0                             # 빨리 보기 구간 하나의 최소 길이
MAX_SPEED = 2.5                             # 실속도 구간을 빠르게 할 수 있는 한도
MARK = os.path.expanduser("~/ontological-studio/src/renderer/brand-mark.svg")

STUDIO_STEPS = ["프로젝트", "법령 등록", "온톨로지 구축", "질의", "앱·에이전트", "발행"]
PLATFORM_STEPS = ["프로젝트 가져오기", "질의", "앱 사용"]
SCENES = json.load(open(os.path.join(HERE, "scenes.json")))
# 나레이션은 읽는 말(TTS), 자막은 쓰는 말
CAPTION_FORMS = {}
if os.path.exists(os.path.join(HERE, "caption_forms.json")):
    CAPTION_FORMS = json.load(open(os.path.join(HERE, "caption_forms.json")))


def sh(args):
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"command failed: {' '.join(args[:6])} …\n{r.stderr[-2000:]}")
    return r.stdout


def mmss(sec):
    return f"{int(sec // 60)}:{int(round(sec) % 60):02d}"


# ── 그림(HTML → PNG) ──
CSS = """
* { margin: 0; padding: 0; box-sizing: border-box; }
body { width: 1920px; height: 1080px; font-family: 'NanumSquare Neo', 'NanumSquare', sans-serif; color: #e9eef3; overflow: hidden; }
.bg { position: absolute; inset: 0; background:
  radial-gradient(1200px 700px at 12% -10%, rgba(24,182,160,.20), transparent 60%),
  radial-gradient(1100px 700px at 100% 110%, rgba(124,111,242,.22), transparent 60%), #0c0f14; }
.mark { width: 44px; height: 30px; }
"""


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def mark_img(h=30):
    import base64
    data = base64.b64encode(open(MARK, "rb").read()).decode()
    return f'<img src="data:image/svg+xml;base64,{data}" style="height:{h}px">'


def frame_html(sc):
    app = sc["app"]
    steps = STUDIO_STEPS if app == "studio" else PLATFORM_STEPS
    color = "#18b6a0" if app == "studio" else "#8b7ff5"
    name = "Ontologic Studio" if app == "studio" else "Ontologic Platform"
    role = "만드는 곳" if app == "studio" else "쓰는 곳"
    cur = steps.index(sc["step"])
    pills = []
    for i, s in enumerate(steps):
        st = "cur" if i == cur else ("done" if i < cur else "")
        pills.append(f'<div class="st {st}"><b>{i + 1}</b>{esc(s)}</div>')
    return f"""<html><head><style>{CSS}
.top {{ position:absolute; left:{WX}px; right:{W - WX - WW}px; top:18px; height:48px; display:flex; align-items:center; gap:18px; }}
.prod {{ display:flex; align-items:center; gap:12px; font-weight:800; font-size:24px; white-space:nowrap; }}
.prod small {{ font-weight:400; font-size:17px; color:#9aa7b4; margin-left:2px; }}
.steps {{ margin-left:auto; display:flex; gap:8px; }}
.st {{ display:flex; align-items:center; gap:8px; padding:7px 14px 7px 8px; border-radius:999px; font-size:17px; color:#7f8b97; background:rgba(255,255,255,.04); border:1px solid rgba(255,255,255,.06); white-space:nowrap; }}
.st b {{ width:24px; height:24px; border-radius:50%; display:grid; place-items:center; font-size:13px; background:rgba(255,255,255,.08); }}
.st.done {{ color:#b8c3cd; }}
.st.done b {{ background:rgba(255,255,255,.18); }}
.st.cur {{ color:#fff; background:{color}2e; border-color:{color}; font-weight:800; }}
.st.cur b {{ background:{color}; color:#0c0f14; }}
.win {{ position:absolute; left:{WX - 1}px; top:{WY - 1}px; width:{WW + 2}px; height:{WH + 2}px; border-radius:15px; border:1px solid rgba(255,255,255,.14);
  box-shadow:0 30px 80px rgba(0,0,0,.55), 0 0 0 6px rgba(255,255,255,.025); background:#000; }}
</style></head><body><div class="bg"></div>
<div class="top"><div class="prod">{mark_img(30)}<span style="color:{color}">{name}</span><small>{role}</small></div><div class="steps">{''.join(pills)}</div></div>
<div class="win"></div></body></html>"""


def mask_html():
    return f"""<html><head><style>body{{margin:0;width:{WW}px;height:{WH}px;background:#000}}
div{{width:{WW}px;height:{WH}px;border-radius:14px;background:#fff}}</style></head><body><div></div></body></html>"""


def caption_html(text):
    return f"""<html><head><style>{CSS} body {{ background: transparent; }}
.cap {{ position:absolute; left:{WX}px; width:{WW}px; top:{WY + WH + 14}px; height:{H - WY - WH - 22}px; display:flex; align-items:center; justify-content:center; }}
.cap span {{ max-width:1500px; text-align:center; font-size:33px; line-height:1.38; font-weight:700; color:#f3f6f9; text-shadow:0 2px 8px rgba(0,0,0,.6); word-break:keep-all; }}
</style></head><body><div class="cap"><span>{esc(text)}</span></div></body></html>"""


def badge_html(text):
    return f"""<html><head><style>{CSS} body {{ background: transparent; }}
.b {{ position:absolute; right:{W - WX - WW + 22}px; top:{WY + 20}px; padding:12px 22px; border-radius:12px; font-size:26px; font-weight:800;
  color:#18b6a0; background:rgba(12,15,20,.9); border:2px solid #18b6a0; box-shadow:0 8px 30px rgba(0,0,0,.5); }}
.b i {{ font-style:normal; color:#e9eef3; font-weight:700; margin-right:10px; }}
</style></head><body><div class="b"><i>⏩</i>{esc(text)}</div></body></html>"""


def card_html(sc):
    c = sc["card"]
    kind = c["kind"]
    if kind == "title":
        body = f"""
<div style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:34px">
  <div style="display:flex;align-items:center;gap:18px;font-size:30px;font-weight:800;color:#b8c3cd">{mark_img(46)}Ontologic</div>
  <div style="font-size:76px;font-weight:800;text-align:center;line-height:1.25;letter-spacing:-1px">{c['title']}</div>
  <div style="font-size:30px;color:#9aa7b4">{esc(c.get('sub', ''))}</div>
  <div style="display:flex;align-items:center;gap:34px;margin-top:40px">
    <div class="pbox" style="border-color:#18b6a0"><b style="color:#18b6a0">Ontologic Studio</b><span>만드는 곳</span></div>
    <div style="display:flex;flex-direction:column;align-items:center;color:#9aa7b4;font-size:22px;gap:6px"><span>발행</span><span style="font-size:44px;color:#e9eef3">→</span></div>
    <div class="pbox" style="border-color:#8b7ff5"><b style="color:#8b7ff5">Ontologic Platform</b><span>쓰는 곳</span></div>
  </div>
  <div style="position:absolute;bottom:64px;font-size:22px;color:#7f8b97">예제 프로젝트 · {esc(c.get('project', ''))}</div>
</div>"""
    elif kind == "chapter":
        color = "#18b6a0" if sc["app"] == "studio" else "#8b7ff5"
        steps = STUDIO_STEPS if sc["app"] == "studio" else PLATFORM_STEPS
        chips = "".join(f'<div class="chip"><b style="background:{color}">{i + 1}</b>{esc(s)}</div>' + ('<span class="arr">→</span>' if i < len(steps) - 1 else '')
                        for i, s in enumerate(steps))
        body = f"""
<div style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:30px">
  <div style="font-size:26px;font-weight:800;letter-spacing:6px;color:{color}">{esc(c['kicker'])}</div>
  <div style="font-size:84px;font-weight:800;letter-spacing:-1px">{esc(c['title'])}</div>
  <div style="font-size:32px;color:#b8c3cd">{esc(c.get('sub', ''))}</div>
  <div style="display:flex;align-items:center;gap:14px;margin-top:44px;flex-wrap:wrap;justify-content:center;max-width:1700px">{chips}</div>
</div>"""
    else:  # ending
        lines = "".join(f'<div class="ln"><b>{i + 1}</b>{esc(s)}</div>' for i, s in enumerate(c["lines"]))
        body = f"""
<div style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:26px">
  <div style="display:flex;flex-direction:column;gap:22px">{lines}</div>
  <div style="font-size:22px;color:#9aa7b4;margin-top:34px">{esc(c.get('note', ''))}</div>
  <div style="display:flex;align-items:center;gap:22px;margin-top:50px;font-size:34px;font-weight:800">{mark_img(52)}
    <span style="color:#18b6a0">Ontologic Studio</span><span style="color:#5d6873">·</span><span style="color:#8b7ff5">Ontologic Platform</span></div>
</div>"""
    return f"""<html><head><style>{CSS}
.pbox {{ width:420px; padding:30px; border-radius:20px; border:2px solid; background:rgba(255,255,255,.035); display:flex; flex-direction:column; align-items:center; gap:10px; }}
.pbox b {{ font-size:34px; }} .pbox span {{ font-size:24px; color:#b8c3cd; }}
.chip {{ display:flex; align-items:center; gap:12px; padding:14px 24px 14px 14px; border-radius:999px; background:rgba(255,255,255,.05); border:1px solid rgba(255,255,255,.1); font-size:28px; font-weight:700; }}
.chip b {{ width:38px; height:38px; border-radius:50%; display:grid; place-items:center; color:#0c0f14; font-size:20px; }}
.arr {{ color:#5d6873; font-size:28px; }}
.ln {{ display:flex; align-items:center; gap:24px; font-size:46px; font-weight:800; }}
.ln b {{ width:58px; height:58px; border-radius:16px; display:grid; place-items:center; font-size:28px; background:linear-gradient(135deg,#18b6a0,#7c6ff2); color:#0c0f14; }}
</style></head><body><div class="bg"></div>{body}</body></html>"""


def render(jobs):
    if not jobs:
        return
    path = os.path.join(GFX, "_jobs.json")
    json.dump(jobs, open(path, "w"), ensure_ascii=False)
    sh(["node", os.path.join(HERE, "render.js"), path])


# ── 녹화 ──
def find_capture(sid):
    """그 장면이 든 가장 최근 촬영 폴더."""
    best = None
    for d in glob.glob(os.path.join(CAP, "*")):
        if os.path.basename(d).startswith("_"):
            continue
        mp = os.path.join(d, "marks.jsonl")
        if not os.path.exists(mp):
            continue
        marks = [json.loads(l) for l in open(mp)]
        if any(m["kind"] == "scene" and m["id"] == sid for m in marks):
            mt = os.path.getmtime(mp)
            if not best or mt > best[0]:
                best = (mt, d, marks)
    if not best:
        raise SystemExit(f"{sid}: 촬영 없음")
    return best[1], best[2]


def pieces_of(sid):
    d, marks = find_capture(sid)
    frames = [json.loads(l) for l in open(os.path.join(d, "frames.jsonl"))]
    start = [m for m in marks if m["kind"] == "scene" and m["id"] == sid][-1]["t"]
    end = next((m["t"] for m in marks if m["t"] > start and m["kind"] in ("scene", "end")), frames[-1]["t"])
    # 구간: 마커를 순서대로 따라가며 real/lapse/cut 을 정한다
    mode, cut, t, out = "real", False, start, []
    for m in [m for m in marks if start < m["t"] < end] + [{"t": end, "kind": "_end"}]:
        if m["t"] > t and not cut:
            out.append([t, m["t"], mode])
        t = m["t"]
        k = m["kind"]
        if k == "lapse":
            mode = "lapse"
        elif k == "real":
            mode = "real"
        elif k == "cut":
            cut = True
        elif k == "uncut":
            cut = False
    out = [p for p in out if p[1] - p[0] > 0.05]
    # 이웃한 같은 종류는 합친다
    merged = []
    for p in out:
        if merged and merged[-1][2] == p[2] and abs(merged[-1][1] - p[0]) < 0.01:
            merged[-1][1] = p[1]
        else:
            merged.append(p)
    return d, frames, merged


def plan_capture(sid, target):
    d, frames, pieces = pieces_of(sid)
    R = sum(b - a for a, b, k in pieces if k == "real")
    lapses = [b - a for a, b, k in pieces if k == "lapse"]
    L = sum(lapses)
    lmin = sum(min(x, LAPSE_MIN) for x in lapses)
    speed = 1.0
    if R + lmin > target:                       # 실속도만으로도 넘친다 → 빠르게
        speed = min(MAX_SPEED, R / max(target - lmin, 0.01))
    avail = max(target - R / speed, lmin)
    outs = []
    for a, b, k in pieces:
        if k == "real":
            outs.append((b - a) / speed)
        else:
            outs.append(min(b - a, max(min(b - a, LAPSE_MIN), avail * (b - a) / L)) if L else 0)
    total = sum(outs)
    hold = max(0.0, target - total)
    return {"dir": d, "frames": frames, "pieces": pieces, "outs": outs, "speed": speed, "hold": hold,
            "length": total + hold, "real": R, "lapse": L}


def capture_concat(sid, plan):
    """출력 시간축에 놓은 프레임 목록(ffmpeg concat) + 빨리 보기 배지 구간."""
    frames, d = plan["frames"], plan["dir"]
    ts = [f["t"] for f in frames]

    def at(x):
        lo, hi = 0, len(ts) - 1
        if x < ts[0]:
            return 0
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if ts[mid] <= x:
                lo = mid
            else:
                hi = mid - 1
        return lo

    entries, badges, o = [], [], 0.0
    for (a, b, k), out in zip(plan["pieces"], plan["outs"]):
        if out <= 0:
            continue
        f = (b - a) / out
        i = at(a)
        pts = [(a, i)] + [(ts[j], j) for j in range(i + 1, len(ts)) if a < ts[j] < b]
        for n, (t, j) in enumerate(pts):
            t2 = pts[n + 1][0] if n + 1 < len(pts) else b
            dur = (t2 - t) / f
            if dur > 0.0005:
                entries.append((os.path.join(d, frames[j]["f"]), dur))
        if k == "lapse" and f >= 2.5 and (b - a) >= 15:
            badges.append((o, o + out, f"실제 {mmss(b - a)} → ×{round(f)} 빨리 보기"))
        o += out
    if plan["hold"] > 0:
        entries.append((entries[-1][0], plan["hold"]))
    return entries, badges


def sentences(text):
    return [p for p in re.split(r"(?<=[.?!])\s+", text.strip()) if p]


def written(text):
    for spoken in sorted(CAPTION_FORMS, key=len, reverse=True):
        text = text.replace(spoken, CAPTION_FORMS[spoken])
    return text


def pauses(mp3):
    """나레이션 안의 쉼(가운데 시각) — 자막 경계를 실제 말의 끊김에 맞춘다."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", mp3, "-af", "silencedetect=n=-40dB:d=0.18", "-f", "null", "-"],
                       capture_output=True, text=True)
    st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return [(a + b) / 2 for a, b in zip(st, en) if a > 0.05]


def caption_cuts(text, dur, mp3=None):
    """나레이션 시간을 글자 수로 나눠 문장마다 자막 구간. 긴 문장은 쉼표에서 둘로.
    경계는 근처(±1.5초)의 실제 쉼으로 옮긴다."""
    parts = []
    for s in sentences(text):
        if len(s) > 58 and "," in s:
            mid = len(s) // 2
            cands = [m.end() for m in re.finditer(r",\s*", s)]
            cut = min(cands, key=lambda c: abs(c - mid))
            parts += [s[:cut].strip(), s[cut:].strip()]
        else:
            parts.append(s)
    total = sum(len(p) for p in parts) or 1
    gaps = pauses(mp3) if mp3 else []
    bounds, acc, prev = [0.0], 0, 0.0
    for p in parts[:-1]:
        acc += len(p)
        est = dur * acc / total
        near = [g for g in gaps if prev + 0.5 < g < dur - 0.5 and abs(g - est) < 1.5]
        b = min(near, key=lambda g: abs(g - est)) if near else max(est, prev + 0.5)
        bounds.append(b)
        prev = b
    bounds.append(dur)
    return [(LEAD + a, LEAD + b, written(p)) for a, b, p in zip(bounds, bounds[1:], parts)]


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    plan_only = "--plan" in sys.argv
    os.makedirs(SEG, exist_ok=True)
    os.makedirs(GFX, exist_ok=True)
    narr = {s["scene"]: s for s in json.load(open(os.path.join(HERE, "narration.json")))} if os.path.exists(os.path.join(HERE, "narration.json")) else {}
    durs = {d["scene"]: d for d in json.load(open(os.path.join(NAR, "durations.json")))} if os.path.exists(os.path.join(NAR, "durations.json")) else {}

    # 그림: 마스크, 카드, 장면 틀
    jobs = []
    if not os.path.exists(os.path.join(GFX, "mask.png")):
        jobs.append({"out": os.path.join(GFX, "mask.png"), "html": mask_html()})
    rows, t = [], 0.0
    todo = []
    for sc in SCENES:
        sid = sc["id"]
        nd = durs.get(sid, {}).get("duration") or sc.get("guess", 8)
        target = LEAD + nd + TAIL
        if sc["kind"] == "card":
            length = max(target, sc.get("min", 3))
            rows.append((sid, round(t, 1), nd, length, "", ""))
            if not args or sid in args:
                todo.append((sc, length, None))
                jobs.append({"out": os.path.join(GFX, f"card-{sid}.png"), "html": card_html(sc)})
        else:
            try:
                p = plan_capture(sid, target)
            except SystemExit as e:
                if args and sid not in args:
                    rows.append((sid, round(t, 1), nd, round(target, 1), "(촬영 없음)", ""))
                    t += target
                    continue
                raise e
            length = p["length"]
            rows.append((sid, round(t, 1), nd, round(length, 1), f"실{p['real']:.0f}s+빨{p['lapse']:.0f}s", f"×{p['speed']:.2f}" if p["speed"] > 1 else ""))
            if not args or sid in args:
                todo.append((sc, length, p))
                jobs.append({"out": os.path.join(GFX, f"frame-{sid}.png"), "html": frame_html(sc)})
        t += length
    print("scene  start  narr  length  capture          speed")
    for r in rows:
        print(f"{r[0]:>5}  {r[1]:>5}  {r[2]:>4}  {r[3]:>6}  {r[4]:<16} {r[5]}")
    print(f"total {t:.1f}s ({mmss(t)})")
    if plan_only:
        return

    # 자막·배지 그림
    plans = {}
    for sc, length, p in todo:
        sid = sc["id"]
        caps = caption_cuts(narr[sid]["text"], durs[sid]["duration"], os.path.join(NAR, durs[sid]["file"])) if sid in narr and sid in durs else []
        badges = []
        if p:
            entries, badges = capture_concat(sid, p)
            plans[sid] = entries
        sc["_caps"] = caps if sc["kind"] != "card" else []
        sc["_badges"] = badges
        for i, (_, _, txt) in enumerate(sc["_caps"]):
            jobs.append({"out": os.path.join(GFX, f"cap-{sid}-{i}.png"), "html": caption_html(txt), "transparent": True})
        for i, (_, _, txt) in enumerate(badges):
            jobs.append({"out": os.path.join(GFX, f"badge-{sid}-{i}.png"), "html": badge_html(txt), "transparent": True})
    render(jobs)

    # 장면 영상
    for sc, length, p in todo:
        sid = sc["id"]
        seg = os.path.join(SEG, f"{sid}.mp4")
        over = [(os.path.join(GFX, f"cap-{sid}-{i}.png"), a, b) for i, (a, b, _) in enumerate(sc["_caps"])]
        over += [(os.path.join(GFX, f"badge-{sid}-{i}.png"), a, b) for i, (a, b, _) in enumerate(sc["_badges"])]
        if sc["kind"] == "card":
            inputs = ["-loop", "1", "-t", f"{length:.3f}", "-i", os.path.join(GFX, f"card-{sid}.png")]
            fin = sc.get("fade_in", 0.5)
            filt = f"[0:v]fps={FPS},format=yuv420p,fade=t=in:st=0:d={fin}:color=black,fade=t=out:st={max(0, length - 0.45):.3f}:d=0.45:color=black[v]"
        else:
            lst = os.path.join(SEG, f"{sid}.txt")
            with open(lst, "w") as f:
                for path, dur in plans[sid]:
                    f.write(f"file '{path}'\nduration {dur:.4f}\n")
                f.write(f"file '{plans[sid][-1][0]}'\n")
            inputs = ["-f", "concat", "-safe", "0", "-i", lst,
                      "-loop", "1", "-i", os.path.join(GFX, f"frame-{sid}.png"),
                      "-loop", "1", "-i", os.path.join(GFX, "mask.png")]
            filt = (f"[0:v]fps={FPS},scale={WW}:{WH}:flags=lanczos,format=rgba[app];[2:v]crop={WW}:{WH}:0:0,format=gray[m];"
                    f"[app][m]alphamerge[w];[1:v][w]overlay={WX}:{WY}:shortest=1[v0]")
            last = "v0"
            for i, (png, a, b) in enumerate(over):
                inputs += ["-loop", "1", "-i", png]
                filt += f";[{last}][{3 + i}:v]overlay=0:0:enable='between(t,{a:.3f},{b:.3f})'[o{i}]"
                last = f"o{i}"
            filt += f";[{last}]format=yuv420p[v]"
        sh(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", filt, "-map", "[v]", "-t", f"{length:.3f}",
            "-r", str(FPS), "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", seg])
        print(f"  {sid}: {length:.1f}s → {seg}")
    if args:
        return

    # 소리: 장면마다 앞 여백 + 나레이션 + 남는 시간
    parts, srt, chapters, t = [], [], [], 0.0
    lengths = {r[0]: r[3] for r in rows}
    for sc in SCENES:
        sid = sc["id"]
        length = lengths[sid]
        wav = os.path.join(SEG, f"{sid}.wav")
        if sid in durs:
            sh(["ffmpeg", "-y", "-loglevel", "error", "-i", os.path.join(NAR, durs[sid]["file"]), "-af",
                f"adelay={int(LEAD * 1000)}:all=1,apad=whole_dur={length:.3f}", "-t", f"{length:.3f}", "-ar", "44100", "-ac", "2", wav])
            for a, b, txt in caption_cuts(narr[sid]["text"], durs[sid]["duration"], os.path.join(NAR, durs[sid]["file"])):
                srt.append((t + a, t + b, txt))
        else:
            sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", f"{length:.3f}", wav])
        parts.append(wav)
        if sc.get("chapter"):
            chapters.append((t, sc["chapter"]))
        t += length
    with open(os.path.join(SEG, "audio.txt"), "w") as f:
        f.writelines(f"file '{p}'\n" for p in parts)
    with open(os.path.join(SEG, "video.txt"), "w") as f:
        f.writelines(f"file '{os.path.join(SEG, sc['id'] + '.mp4')}'\n" for sc in SCENES)
    sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", os.path.join(SEG, "audio.txt"), "-c:a", "pcm_s16le", os.path.join(OUT, "narration.wav")])

    def ts(x):
        ms = int(round(x * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    with open(os.path.join(OUT, "captions.srt"), "w") as f:
        for i, (a, b, s) in enumerate(srt, 1):
            f.write(f"{i}\n{ts(a)} --> {ts(b)}\n{s}\n\n")
    with open(os.path.join(OUT, "chapters.txt"), "w") as f:
        f.writelines(f"{mmss(a)} {c}\n" for a, c in chapters)
    name = json.load(open(os.path.join(HERE, "meta.json")))["file"] if os.path.exists(os.path.join(HERE, "meta.json")) else "promo.mp4"
    av = os.path.join(OUT, "_av.mp4")
    sh(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", os.path.join(SEG, "video.txt"),
        "-i", os.path.join(OUT, "narration.wav"), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", av])
    final = os.path.join(OUT, name)
    sh(["ffmpeg", "-y", "-loglevel", "error", "-i", av, "-i", os.path.join(OUT, "captions.srt"), "-map", "0", "-map", "1",
        "-c", "copy", "-c:s", "mov_text", "-metadata:s:s:0", "language=kor", "-movflags", "+faststart", final])
    os.remove(av)
    print(f"→ {final} ({mmss(t)})")


if __name__ == "__main__":
    main()
