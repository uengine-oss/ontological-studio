#!/usr/bin/env python3
"""Captured frames + narration → mp4 (with burned-in captions) + srt.

    python3 build_video.py            # reads capture/, narration/, narration.json → out/

Scene length comes from the narration's measured length (narration/durations.json), not
from the wall clock of the recording — the recording only supplies pictures. A scene with
several frames is a time-lapse of what really happened; it gets a badge with the real
time it took. Captions are drawn on the frames (this ffmpeg has no libass) and also
written as a soft subtitle track.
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
LEAD, TAIL = 0.35, 0.75          # silence before / after each scene's narration
FONT = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
TITLE = "골든 퀘스천으로 묻고, 골든 커맨드로 만든 액션을 앱 버튼으로 · Ontological Studio"
# The narration is written to be read aloud (TTS); captions show the written forms.
CAPTION_FORMS = {  # longest first: a shorter spoken form inside a longer one must not win
    "선전 골드라인 피씨비": "Shenzhen Goldline PCB", "액트 한 줄": "act() 한 줄", "삼 일": "3일", "일 분": "1분", "클로드 코드": "Claude Code", "더블유엠에스": "WMS",
    "에스 케이알 공일": "S-KR-01", "피오 공공팔": "PO-008", "피오 공공삼": "PO-003", "에스에이치피 공삼": "SHP-03",
    "이알피": "ERP", "에이피아이": "API", "에스디케이": "SDK", "피씨비": "PCB", "골든 퀘스천": "Golden Question",
    "골든 커맨드": "Golden Command", "골뱅이": "@", "온 홀드": "ON_HOLD", "어전트": "URGENT",
}


def font(size, bold=True):
    # AppleSDGothicNeo.ttc: index 0 Regular … 6 Bold (macOS)
    return ImageFont.truetype(FONT, size, index=6 if bold else 0)


def written(text):
    for spoken, form in CAPTION_FORMS.items():
        text = text.replace(spoken, form)
    return text


def mmss(sec):
    return f"{int(sec // 60)}:{int(sec % 60):02d}"


def sentences(text):
    parts = re.split(r"(?<=[.?!])\s+", text.strip())
    return [p for p in parts if p]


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


def compose(frame, caption, badge):
    """One output picture: the captured window, scaled to 1920×1080, plus caption/badge."""
    if frame.get("tab"):
        strip = Image.open(os.path.join(CAP, frame["strip"])).convert("RGB")
        tab = Image.open(os.path.join(CAP, frame["tab"])).convert("RGB")
        win = Image.new("RGB", (strip.width, strip.height + tab.height))
        win.paste(strip, (0, 0)); win.paste(tab, (0, strip.height))
    else:
        win = Image.open(os.path.join(CAP, frame["full"])).convert("RGB")
    img = win.resize((W, H), Image.LANCZOS)
    d = ImageDraw.Draw(img, "RGBA")
    if badge:
        f = font(26)
        tw = d.textlength(badge, font=f)
        x1, y1 = W - 36, 76
        d.rounded_rectangle((x1 - tw - 36, y1, x1, y1 + 50), radius=12, fill=(16, 20, 26, 225), outline=(24, 182, 160, 255), width=2)
        d.text((x1 - tw - 18, y1 + 10), badge, font=f, fill=(24, 182, 160, 255))
    if caption:
        f = font(38)
        lines = wrap(d, caption, f, 1500)
        lh = 54
        box_h = lh * len(lines) + 34
        y0 = H - 56 - box_h
        widest = max(d.textlength(l, font=f) for l in lines)
        d.rounded_rectangle(((W - widest) / 2 - 30, y0, (W + widest) / 2 + 30, y0 + box_h), radius=14, fill=(8, 10, 14, 200))
        for i, l in enumerate(lines):
            tw = d.textlength(l, font=f)
            d.text(((W - tw) / 2, y0 + 17 + i * lh), l, font=f, fill=(240, 244, 248, 255))
    return img


def fmt_srt(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def main():
    os.makedirs(SEG, exist_ok=True)
    scenes = {s["scene"]: s for s in json.load(open(os.path.join(HERE, "narration.json")))}
    durs = {d["scene"]: d for d in json.load(open(os.path.join(NAR, "durations.json")))}
    cap = json.load(open(os.path.join(CAP, "frames.json")))      # {scene: {frames: [...], real_sec}}

    concat, srt, audio_parts, t = [], [], [], 0.0
    report = []
    for n in sorted(scenes):
        sc, dur = scenes[n], durs[n]["duration"]
        info = cap[str(n)]
        frames = info["frames"]
        length = LEAD + dur + TAIL
        # caption timeline: sentences share the narration time by length
        sents = sentences(sc["text"])
        total_chars = sum(len(s) for s in sents)
        cuts, c = [], LEAD
        for s in sents:
            span = dur * len(s) / total_chars
            cuts.append((c, c + span, s)); c += span
        cuts = [(a, b, written(s)) for a, b, s in cuts]
        for a, b, s in cuts:
            srt.append((t + a, t + b, s))
        # frame timeline: evenly spread (a time-lapse when there are several)
        fspan = length / len(frames)
        badge = None
        if len(frames) > 1 and info.get("real_sec") and info["real_sec"] / length >= 1.5:
            real, off = info["real_sec"], info.get("real_offset", 0)
            badge = f"실제 {mmss(off)}–{mmss(off + real)} · ×{round(real / length)} 빨리 보기"
        # segments where neither the frame nor the caption changes
        marks = sorted({0.0, length} | {i * fspan for i in range(len(frames))} | {a for a, _, _ in cuts} | {b for _, b, _ in cuts})
        marks = [m for m in marks if 0 <= m <= length]
        for i in range(len(marks) - 1):
            a, b = marks[i], marks[i + 1]
            if b - a < 0.02:
                continue
            mid = (a + b) / 2
            frame = frames[min(len(frames) - 1, int(mid // fspan))]
            capt = next((s for x, y, s in cuts if x <= mid < y), "")
            name = f"s{n:02d}-{i:03d}.png"
            compose(frame, capt, badge).save(os.path.join(SEG, name), compress_level=1)
            concat.append((name, b - a))
        # audio: lead silence + narration + tail silence
        audio_parts.append((os.path.join(NAR, durs[n]["file"]), LEAD, length - LEAD - dur))
        report.append((n, round(t, 1), round(dur, 1), round(length, 1), len(frames), badge or ""))
        t += length

    with open(os.path.join(SEG, "list.txt"), "w") as f:
        for name, d in concat:
            f.write(f"file '{name}'\nduration {d:.3f}\n")
        f.write(f"file '{concat[-1][0]}'\n")
    # narration track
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
    mp4 = os.path.join(OUT, "ontological-studio-앱-액션-버튼.mp4")
    av = os.path.join(OUT, "_av.mp4")
    # 1) picture + narration. Lengths match by construction (both are built from the same
    #    scene lengths), so no -shortest: with a subtitle input it makes ffmpeg wait forever.
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", os.path.join(SEG, "list.txt"),
                    "-i", os.path.join(OUT, "narration.wav"), "-map", "0:v", "-map", "1:a",
                    "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                    "-c:a", "aac", "-b:a", "160k", av], check=True)
    # 2) the soft subtitle track, copied in without re-encoding
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", av, "-i", os.path.join(OUT, "captions.srt"),
                    "-map", "0", "-map", "1", "-c", "copy", "-c:s", "mov_text", "-metadata:s:s:0", "language=kor",
                    "-metadata", f"title={TITLE}", mp4], check=True)
    os.remove(av)
    print("scene  start  narr  length  frames  badge")
    for r in report:
        print(f"{r[0]:>5}  {r[1]:>5}  {r[2]:>4}  {r[3]:>6}  {r[4]:>6}  {r[5]}")
    print(f"total {t:.1f}s ({t / 60:.1f}분) → {mp4}")


if __name__ == "__main__":
    main()
