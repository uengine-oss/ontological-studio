#!/usr/bin/env python3
"""Captured frames (NVIDIA web, Studio app, slides) + narration → mp4 with burned-in captions + srt.

    python3 build_video.py                  # reads capture/{nvidia,studio,slides}, narration/, narration.json → out/

narration.json: [{"scene": 1, "text": "...", "shots": ["slides:title", "nvidia:n-terms", "studio:s-q1en@-2", ...]}]
A shot names a captured scene (all its frames, a time-lapse when it ran longer than the narration) or one frame of it
(`@i`, Python indexing). Scene length comes from the narration's measured length, not from any wall clock.
Each frame carries the product it shows (top right), so a viewer always knows whose screen it is.
"""
import json
import os
import re
import subprocess
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "capture")
NAR = os.path.join(HERE, "narration")
OUT = os.path.join(HERE, "out")
SEG = os.path.join(OUT, "segments")
W, H = 1920, 1080
LEAD, TAIL = 0.35, 0.75
FONT = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
TITLE = "NVIDIA Auto Ontology 튜토리얼을 Ontological Studio로 따라 하기 — 2판(보완 후)"
OUT_NAME = "nvidia-auto-ontology-튜토리얼-studio로-따라하기-2판.mp4"
# NVIDIA frames are the 11-14 captures of the 1st edition (not re-run): the label says so on every frame.
PRODUCT = {"nvidia": ("NVIDIA Auto Ontology · 11-14 화면", (118, 185, 0)), "studio": ("Ontological Studio · 지금", (0, 147, 138)), "slides": None}
# The narration is written to be read aloud; captions show the written forms.
CAPTION_FORMS = {  # longer phrases first: they are replaced in this order
    "유에스비 스시 롤 플래시 드라이브": "USB food flash drive - sushi roll", "오백팔십팔 달러 팔십 센트": "$588.80",
    "오백십이 달러": "$512.00", "이천십오 년 유월": "2015년 6월", "십일월 십사일": "11월 14일",
    "지피티 사 점 일": "GPT-4.1", "엔비디아 오토 온톨로지": "NVIDIA Auto Ontology", "온톨로지컬 스튜디오": "Ontological Studio",
    "오토 온톨로지": "Auto Ontology", "엔비디아": "NVIDIA", "에어 쿠션 머신": "Air cushion machine", "펜실베이니아": "Pennsylvania",
    "에스큐엘": "SQL", "로아스": "ROAS", "맥 키체인": "macOS 키체인",
    "팔십이 점 오 퍼센트": "82.5%", "육십팔 점 일 퍼센트": "68.1%", "이십사 점 이 퍼센트": "24.2%", "이십 점 삼 퍼센트": "20.3%",
    "구십이 점 팔 퍼센트": "92.8%", "열다섯 점 삼": "15.3", "열다섯 점 칠": "15.7", "영 점 사 초": "0.4초",
    "열여섯, 열넷, 열여섯 문항": "16 · 14 · 16문항", "열여섯, 열여섯, 열다섯 문항": "16 · 16 · 15문항",
    "스물한 문항": "21문항", "열네 문항": "14문항", "열두 문항": "12문항",
    "아홉 번에서 열두 번쯤": "9번에서 12번쯤", "두 번 남짓": "2번 남짓", "백 번": "100번",
    "이십이만 줄": "22만 줄", "삼십 초 남짓": "30초 남짓", "사십일 초": "41초", "삼십 초": "30초", "십구 초": "19초",
    "십육 초": "16초", "구 초": "9초", "이 초가": "2초가",
    "예순아홉 개": "69개", "예순네 개": "64개", "서른한 개": "31개", "쉰한 개": "51개", "열일곱 개": "17개",
    "다섯 개": "5개", "세 개": "3개", "두 개": "2개", "백이십팔": "128", "일 위": "1위",
}


def font(size, bold=True):
    return ImageFont.truetype(FONT, size, index=6 if bold else 0)


def written(text):
    for spoken, form in CAPTION_FORMS.items():
        text = text.replace(spoken, form)
    return text


def mmss(sec):
    return f"{int(sec // 60)}:{int(sec % 60):02d}"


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


def load(kind, frame):
    d = os.path.join(CAP, kind)
    if frame.get("tab"):
        strip = Image.open(os.path.join(d, frame["strip"])).convert("RGB")
        tab = Image.open(os.path.join(d, frame["tab"])).convert("RGB")
        win = Image.new("RGB", (strip.width, strip.height + tab.height))
        win.paste(strip, (0, 0))
        win.paste(tab, (0, strip.height))
        return win
    return Image.open(os.path.join(d, frame["full"])).convert("RGB")


def compose(kind, frame, caption, lapse):
    img = load(kind, frame).resize((W, H), Image.LANCZOS)
    d = ImageDraw.Draw(img, "RGBA")
    label = PRODUCT.get(kind)
    if label:
        name, color = label
        text = name + (f"  ·  {lapse}" if lapse else "")
        f = font(26)
        tw = d.textlength(text, font=f)
        x1, y1 = W - 30, 70
        d.rounded_rectangle((x1 - tw - 40, y1, x1, y1 + 52), radius=12, fill=(16, 20, 26, 230), outline=color + (255,), width=3)
        d.text((x1 - tw - 20, y1 + 11), text, font=f, fill=color + (255,))
    if caption:
        f = font(38)
        lines = wrap(d, caption, f, 1560)
        lh = 54
        box_h = lh * len(lines) + 34
        y0 = H - 50 - box_h
        widest = max(d.textlength(l, font=f) for l in lines)
        d.rounded_rectangle(((W - widest) / 2 - 30, y0, (W + widest) / 2 + 30, y0 + box_h), radius=14, fill=(8, 10, 14, 205))
        for i, l in enumerate(lines):
            tw = d.textlength(l, font=f)
            d.text(((W - tw) / 2, y0 + 17 + i * lh), l, font=f, fill=(240, 244, 248, 255))
    return img


def resolve(shots, caps):
    """['nvidia:n-q1en', 'studio:s-q1en@-1'] → [(kind, frame, group, real_sec_or_None)]; group = index of the shot"""
    out = []
    for g, s in enumerate(shots):
        kind, ref = s.split(":", 1)
        name, _, idx = ref.partition("@")
        info = caps[kind][name]
        fr = info["frames"]
        if idx:
            out += [(kind, fr[int(i)], g, None) for i in idx.split(",")]
        else:
            out += [(kind, f, g, info.get("real_sec")) for f in fr]
    return out


def fmt_srt(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def main():
    os.makedirs(SEG, exist_ok=True)
    scenes = json.load(open(os.path.join(HERE, "narration.json")))
    durs = {d["scene"]: d for d in json.load(open(os.path.join(NAR, "durations.json")))}
    caps = {k: json.load(open(os.path.join(CAP, k, "frames.json"))) for k in ("nvidia", "studio", "slides")}
    concat, srt, audio_parts, t, report = [], [], [], 0.0, []
    for sc in scenes:
        n = sc["scene"]
        dur = durs[n]["duration"]
        length = LEAD + dur + TAIL
        shots = resolve(sc["shots"], caps)
        sents = sentences(sc["text"])
        total = sum(len(s) for s in sents)
        cuts, c = [], LEAD
        for s in sents:
            span = dur * len(s) / total
            cuts.append((c, c + span, written(s)))
            c += span
        srt += [(t + a, t + b, s) for a, b, s in cuts]
        # frames share the scene evenly; a run that took longer than its frames' share is labelled as a time-lapse
        fspan = length / len(shots)
        per_group = {}
        for _, _, g, _ in shots:
            per_group[g] = per_group.get(g, 0) + 1
        marks = sorted({0.0, length} | {i * fspan for i in range(len(shots))} | {a for a, _, _ in cuts} | {b for _, b, _ in cuts})
        marks = [m for m in marks if 0 <= m <= length]
        for i in range(len(marks) - 1):
            a, b = marks[i], marks[i + 1]
            if b - a < 0.02:
                continue
            mid = (a + b) / 2
            kind, frame, g, real = shots[min(len(shots) - 1, int(mid // fspan))]
            shown = fspan * per_group[g]
            lapse = f"실제 {mmss(real)} · ×{round(real / shown)} 빨리 보기" if real and per_group[g] > 1 and real / shown >= 1.5 else ""
            capt = next((s for x, y, s in cuts if x <= mid < y), "")
            name = f"s{n:02d}-{i:03d}.png"
            compose(kind, frame, capt, lapse).save(os.path.join(SEG, name), compress_level=1)
            concat.append((name, b - a))
        audio_parts.append((os.path.join(NAR, durs[n]["file"]), LEAD, length - LEAD - dur))
        report.append((n, round(t, 1), round(dur, 1), round(length, 1), len(shots)))
        t += length

    with open(os.path.join(SEG, "list.txt"), "w") as f:
        for name, d in concat:
            f.write(f"file '{name}'\nduration {d:.3f}\n")
        f.write(f"file '{concat[-1][0]}'\n")
    filt, inputs = [], []
    for i, (wav, lead, tail) in enumerate(audio_parts):
        inputs += ["-i", wav]
        filt.append(f"[{i}:a]adelay={int(lead * 1000)}:all=1,apad=pad_dur={tail:.3f}[a{i}]")
    filt.append("".join(f"[a{i}]" for i in range(len(audio_parts))) + f"concat=n={len(audio_parts)}:v=0:a=1[aout]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filt), "-map", "[aout]",
                    "-ar", "44100", "-ac", "1", os.path.join(OUT, "narration.wav")], check=True)
    with open(os.path.join(OUT, "captions.srt"), "w") as f:
        for i, (a, b, s) in enumerate(srt, 1):
            f.write(f"{i}\n{fmt_srt(a)} --> {fmt_srt(b)}\n{s}\n\n")
    mp4 = os.path.join(OUT, OUT_NAME)
    av = os.path.join(OUT, "_av.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", os.path.join(SEG, "list.txt"),
                    "-i", os.path.join(OUT, "narration.wav"), "-map", "0:v", "-map", "1:a",
                    "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                    "-c:a", "aac", "-b:a", "160k", "-shortest", av], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", av, "-i", os.path.join(OUT, "captions.srt"),
                    "-map", "0", "-map", "1", "-c", "copy", "-c:s", "mov_text", "-metadata:s:s:0", "language=kor",
                    "-metadata", f"title={TITLE}", mp4], check=True)
    os.remove(av)
    print("scene  start  narr  length  frames")
    for r in report:
        print(f"{r[0]:>5}  {r[1]:>5}  {r[2]:>4}  {r[3]:>6}  {r[4]:>6}")
    print(f"total {t:.1f}s ({t / 60:.1f}분) → {mp4}")


if __name__ == "__main__":
    main()
