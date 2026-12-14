#!/usr/bin/env python3
"""Results video: per-scene slide PNGs + narration → mp4 with burned-in captions + srt (copied from ../nvidia-wwi-tutorial-v2).

    python3 build_video.py                  # reads capture/slides, narration/, narration.json → out/

narration.json: [{"scene": 1, "text": "...", "shots": ["slides:title"]}]
No browser is recorded: each scene is a still slide held for exactly its measured narration length (+ lead/tail), and the
stills are joined with the ffmpeg concat demuxer, so the picture and the voice cannot drift apart under machine load.
A caption cue is one sentence; a sentence that would need more than two caption lines is split at its commas.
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
TITLE = "NVIDIA Auto Ontology와의 격차를 좁힌 여덟 번의 평가 — Ontological Studio 결과(r1~r8)"
OUT_NAME = "nvidia-auto-ontology와의-격차를-좁힌-여덟-번의-평가.mp4"
PRODUCT = {"slides": None}  # slides only — no product screen, so no product badge
# The narration is written to be read aloud; captions show the written forms.
CAPTION_FORMS = {  # longer phrases first: they are replaced in this order
    "엔비디아 오토 온톨로지": "NVIDIA Auto Ontology", "온톨로지컬 스튜디오": "Ontological Studio", "와이드 월드 임포터스": "Wide World Importers",
    "지피티 사 점 일": "GPT-4.1", "레거시 모더나이저": "Legacy Modernizer", "엔비디아": "NVIDIA", "스튜디오": "Studio",
    "페이블": "Fable", "오퍼스": "Opus", "볼트": "Bolt", "십일월 십사일": "11월 14일",
    "이십사 점 이 퍼센트": "24.2%", "팔십이 점 오 퍼센트": "82.5%", "구십사 점 육 퍼센트": "94.6%", "칠십육 점 팔 퍼센트": "76.8%",
    "구십이 점 팔 퍼센트": "92.8%", "십사 점 칠 개": "14.7개",
    "사십일 초": "41초", "이십일 초": "21초", "십육 초": "16초", "십삼 초": "13초", "구 초": "9초",
    "일곱 번째와 여덟 번째 평가": "r7 · r8 평가", "첫 번째 평가": "r1 평가", "두 번째 평가": "r2 평가", "세 번째 평가": "r3 평가",
    "다섯 번째 평가": "r5 평가", "여섯 번째 평가": "r6 평가", "여덟 번째 평가": "r8 평가", "세 번째에는": "r3에는",
    "다섯 번째부터는": "r5부터는", "첫 평가 때는": "r1 평가 때는",
    "열두 번 가까이": "12번 가까이", "두 번 남짓": "2번 남짓",
    "스물한 개": "21개", "대여섯 개": "5~6개", "열다섯 개": "15개", "열네 개": "14개", "열두 개": "12개", "열 개": "10개",
    "아홉 개": "9개", "여섯 개": "6개", "네 개": "4개", "여덟 가지": "8가지",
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


def cues(text):
    """sentences, with any sentence that needs more than two caption lines split after a comma"""
    d = ImageDraw.Draw(Image.new("RGB", (W, 200)))
    out = []
    for snt in sentences(text):
        if len(wrap(d, written(snt), font(38), 1560)) <= 2 or "," not in snt:
            out.append(snt)
            continue
        parts = [p.strip() for p in re.split(r"(?<=,)\s+", snt)]
        cur = ""
        for p in parts:
            test = (cur + " " + p).strip()
            if cur and len(wrap(d, written(test), font(38), 1560)) > 2:
                out.append(cur)
                cur = p
            else:
                cur = test
        out.append(cur)
    return out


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
    caps = {k: json.load(open(os.path.join(CAP, k, "frames.json"))) for k in ("slides",)}
    concat, srt, audio_parts, t, report = [], [], [], 0.0, []
    for sc in scenes:
        n = sc["scene"]
        dur = durs[n]["duration"]
        length = LEAD + dur + TAIL
        shots = resolve(sc["shots"], caps)
        sents = cues(sc["text"])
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
        report.append((n, round(t, 3), round(dur, 3), round(length, 3), len(shots)))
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
    json.dump([{"scene": r[0], "start_sec": r[1], "narration_sec": r[2], "length_sec": r[3]} for r in report],
              open(os.path.join(OUT, "scenes-timing.json"), "w"), indent=1)
    print("scene  start  narr  length  frames")
    for r in report:
        print(f"{r[0]:>5}  {r[1]:>5}  {r[2]:>4}  {r[3]:>6}  {r[4]:>6}")
    print(f"total {t:.1f}s ({t / 60:.1f}분) → {mp4}")


if __name__ == "__main__":
    main()
