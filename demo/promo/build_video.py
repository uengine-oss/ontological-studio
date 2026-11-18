#!/usr/bin/env python3
"""Ontological Studio 홍보 영상 — 실제 실행 화면 + 자막 → mp4 (자막을 입히고 .srt 도 넣는다, 나레이션 없음).

    python3 build_video.py            # script.json + capture/ (+ ../<demo>/capture/) → out/
    python3 build_video.py --frames   # 장면마다 첫 그림만 out/preview/ 에 (영상 없이 확인)

script.json 의 장면마다 shots 를 자막 길이 동안 고르게 나눠 보여 준다. 그림 출처:
  promo:<장면>[#last]          capture/frames.json 의 그 장면 (record.js 가 찍은 것)
  demo:<폴더>:<장면>[#last]     ../<폴더>/capture/frames.json 의 그 장면 (다른 시연 녹화)
  @title · @end                제목·마무리 카드 (이 스크립트가 그림)
  {"slide": {"title", "lines"}} 개념 슬라이드
장면 길이는 자막을 읽는 시간(초당 약 7자)으로 정하고, 그림이 많으면(실행 구간) 빨리 보기로 넘긴다.
"""
import json
import os
import re
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.dirname(HERE)
OUT = os.path.join(HERE, "out")
SEG = os.path.join(OUT, "segments")
W, H = 1920, 1080
CPS = 7.0           # 자막 읽는 속도 (초당 글자)
MIN_SCENE = 4.0
FRAME_MIN = 0.45    # 빨리 보기에서 그림 한 장의 최소 시간
BG = (20, 23, 28)
ACCENT = (24, 182, 160)
FONT_B = "/usr/share/fonts/truetype/nanum/NanumSquareB.ttf"
FONT_R = "/usr/share/fonts/truetype/nanum/NanumSquareR.ttf"


def font(size, bold=True):
    return ImageFont.truetype(FONT_B if bold else FONT_R, size)


def mmss(sec):
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def sentences(text):
    return [p for p in re.split(r"(?<=[.?!])\s+", text.strip()) if p]


def wrap(draw, text, fnt, width):
    lines, cur = [], ""
    for word in text.split(" "):
        test = (cur + " " + word).strip()
        if draw.textlength(test, font=fnt) <= width:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


_frames = {}


def frames_of(folder):
    if folder not in _frames:
        cap = os.path.join(HERE if folder == "promo" else os.path.join(DEMO, folder), "capture")
        _frames[folder] = (cap, json.load(open(os.path.join(cap, "frames.json"))))
    return _frames[folder]


def resolve(ref):
    """A shot reference → list of (picture source, real_sec of its scene or None)."""
    if isinstance(ref, dict) or ref.startswith("@"):
        return [(ref, None)]
    last = ref.endswith("#last")
    ref = ref[:-5] if last else ref
    parts = ref.split(":")
    folder, scene = ("promo", parts[1]) if parts[0] == "promo" else (parts[1], parts[2])
    cap, fr = frames_of(folder)
    if scene not in fr:
        raise SystemExit(f"{folder}: 장면 {scene} 이 없습니다 (있는 장면: {', '.join(fr)})")
    info = fr[scene]
    fs = info["frames"][-1:] if last else info["frames"]
    return [((cap, f), info.get("real_sec")) for f in fs]


def window(src):
    cap, f = src
    if f.get("tab"):
        strip = Image.open(os.path.join(cap, f["strip"])).convert("RGB")
        tab = Image.open(os.path.join(cap, f["tab"])).convert("RGB")
        if tab.width != strip.width:
            tab = tab.resize((strip.width, round(tab.height * strip.width / tab.width)), Image.LANCZOS)
        win = Image.new("RGB", (strip.width, strip.height + tab.height))
        win.paste(strip, (0, 0)); win.paste(tab, (0, strip.height))
        return win
    return Image.open(os.path.join(cap, f["full"])).convert("RGB")


def card(kind, meta):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, W, 8), fill=ACCENT)
    if kind == "@title":
        d.text((160, 330), meta["card_title"], font=font(104), fill=(240, 244, 248))
        y = 470
        for line in meta["subtitle"]:
            d.text((164, y), line, font=font(44, False), fill=(170, 182, 196)); y += 66
        d.text((164, 860), meta["by"], font=font(34, False), fill=ACCENT)
    else:
        d.text((160, 300), meta["end_title"], font=font(80), fill=(240, 244, 248))
        y = 440
        for line in meta["end_lines"]:
            d.text((164, y), line, font=font(42, False), fill=(190, 200, 212)); y += 70
        d.text((164, 860), meta["by"], font=font(34, False), fill=ACCENT)
    return img


def slide(s):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, W, 8), fill=ACCENT)
    d.text((140, 150), s["title"], font=font(68), fill=(240, 244, 248))
    y = 300
    for line in s["lines"]:
        if line.startswith("→ ") or line.startswith("· "):
            d.text((180, y), line, font=font(44, False), fill=(200, 210, 222))
        else:
            d.text((150, y), line, font=font(48), fill=ACCENT if line.endswith(":") else (226, 232, 240))
        y += 84
    return img


def picture(src, meta):
    if isinstance(src, dict):
        return slide(src["slide"])
    if isinstance(src, str):
        return card(src, meta)
    win = window(src)
    scale = min(W / win.width, H / win.height)
    win = win.resize((round(win.width * scale), round(win.height * scale)), Image.LANCZOS)
    img = Image.new("RGB", (W, H), BG)
    img.paste(win, ((W - win.width) // 2, (H - win.height) // 2))
    return img


def overlay(img, caption, chapter, badge):
    img = img.copy()
    d = ImageDraw.Draw(img, "RGBA")
    if chapter:
        f = font(28)
        tw = d.textlength(chapter, font=f)
        d.rounded_rectangle((36, H - 60 - 0, 36 + tw + 40, H - 14), radius=10, fill=(16, 20, 26, 215), outline=(*ACCENT, 255), width=2)
        d.text((56, H - 54), chapter, font=f, fill=(*ACCENT, 255))
    if badge:
        f = font(28)
        tw = d.textlength(badge, font=f)
        x1, y1 = W - 36, 76
        d.rounded_rectangle((x1 - tw - 40, y1, x1, y1 + 54), radius=12, fill=(16, 20, 26, 225), outline=(*ACCENT, 255), width=2)
        d.text((x1 - tw - 20, y1 + 12), badge, font=f, fill=(*ACCENT, 255))
    if caption:
        f = font(42)
        lines = wrap(d, caption, f, 1560)
        lh = 60
        box_h = lh * len(lines) + 36
        y0 = H - 84 - box_h
        widest = max(d.textlength(l, font=f) for l in lines)
        d.rounded_rectangle(((W - widest) / 2 - 34, y0, (W + widest) / 2 + 34, y0 + box_h), radius=14, fill=(8, 10, 14, 215))
        for i, l in enumerate(lines):
            tw = d.textlength(l, font=f)
            d.text(((W - tw) / 2, y0 + 18 + i * lh), l, font=f, fill=(242, 246, 250, 255))
    return img


def fmt_srt(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def main():
    only_frames = "--frames" in sys.argv
    script = json.load(open(os.path.join(HERE, "script.json")))
    meta = script["meta"]
    os.makedirs(SEG, exist_ok=True)
    prev = os.path.join(OUT, "preview")
    if only_frames:
        os.makedirs(prev, exist_ok=True)
    concat, srt, chapters, t = [], [], [], 0.0
    report = []
    cache = {}
    for n, sc in enumerate(script["scenes"], 1):
        shots = [s for ref in sc["shots"] for s in resolve(ref)]
        text = sc.get("caption", "")
        sents = sentences(text) if text else []
        read = sum(len(s) for s in sents) / CPS + 0.8 * len(sents)
        length = max(MIN_SCENE, read + 1.0, sc.get("hold", 0), FRAME_MIN * len(shots) if len(shots) > 3 else 0)
        if sc.get("max"):
            length = min(length, max(sc["max"], read + 1.0))
        # caption timeline: sentences share the scene by length, with a short lead
        cuts, c = [], 0.3
        span_all = length - 0.6
        total = sum(len(s) for s in sents) or 1
        for s in sents:
            span = span_all * len(s) / total
            cuts.append((c, c + span, s)); c += span
        for a, b, s in cuts:
            srt.append((t + a, t + b, s))
        if sc.get("chapter") and (not chapters or chapters[-1][1] != sc["chapter"]):
            chapters.append((t, sc["chapter"]))
        real = max((r for _, r in shots if r), default=None)
        badge = None
        if len(shots) > 3 and real and real / length >= 1.5:
            badge = f"실제 {mmss(real)} → ×{round(real / length)} 빨리 보기"
        fspan = length / len(shots)
        marks = sorted({0.0, length} | {i * fspan for i in range(len(shots))} | {a for a, _, _ in cuts} | {b for _, b, _ in cuts})
        marks = [m for m in marks if 0 <= m <= length]
        if only_frames:
            overlay(picture(shots[0][0], meta), sents[0] if sents else "", sc.get("chapter"), badge).save(os.path.join(prev, f"{n:02d}.png"))
        else:
            for i in range(len(marks) - 1):
                a, b = marks[i], marks[i + 1]
                if b - a < 0.02:
                    continue
                mid = (a + b) / 2
                src = shots[min(len(shots) - 1, int(mid // fspan))][0]
                key = id(src) if not isinstance(src, str) else src
                if key not in cache:
                    cache = {key: picture(src, meta)}  # one at a time: frames change in order
                capt = next((s for x, y, s in cuts if x <= mid < y), "")
                name = f"s{n:02d}-{i:03d}.png"
                overlay(cache[key], capt, sc.get("chapter"), badge).save(os.path.join(SEG, name), compress_level=1)
                concat.append((name, b - a))
        report.append((n, round(t, 1), round(length, 1), len(shots), sc.get("chapter", ""), badge or ""))
        t += length

    print(" #   start  length  shots  chapter / badge")
    for r in report:
        print(f"{r[0]:>2}  {mmss(r[1]):>6}  {r[2]:>6}  {r[3]:>5}  {r[4]} {r[5]}")
    print(f"total {mmss(t)} ({t:.0f}s)")
    if only_frames:
        print(f"→ {prev}")
        return

    with open(os.path.join(SEG, "list.txt"), "w") as f:
        for name, d in concat:
            f.write(f"file '{name}'\nduration {d:.3f}\n")
        f.write(f"file '{concat[-1][0]}'\n")
    srt_path = os.path.join(OUT, "captions.srt")
    with open(srt_path, "w") as f:
        for i, (a, b, s) in enumerate(srt, 1):
            f.write(f"{i}\n{fmt_srt(a)} --> {fmt_srt(b)}\n{s}\n\n")
    with open(os.path.join(OUT, "chapters.txt"), "w") as f:
        for a, c in chapters:
            f.write(f"{mmss(a)} {c}\n")
    mp4 = os.path.join(OUT, meta["file"])
    av = os.path.join(OUT, "_v.mp4")
    # picture + a silent audio track (players and upload sites expect one)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", os.path.join(SEG, "list.txt"),
                    "-f", "lavfi", "-t", f"{t:.3f}", "-i", "anullsrc=r=44100:cl=stereo",
                    "-map", "0:v", "-map", "1:a", "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                    "-c:a", "aac", "-b:a", "96k", "-t", f"{t:.3f}", av], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", av, "-i", srt_path,
                    "-map", "0", "-map", "1", "-c", "copy", "-c:s", "mov_text", "-metadata:s:s:0", "language=kor",
                    "-metadata", f"title={meta['title']}", "-movflags", "+faststart", mp4], check=True)
    os.remove(av)
    print(f"→ {mp4}")


if __name__ == "__main__":
    main()
