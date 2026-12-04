#!/usr/bin/env python3
"""capture/raw.mp4 + capture/timeline.json → out/codeapp-agent.mp4 (no narration).

    python3 build_video.py

The recording is real time. Waiting stretches (typing a long instruction, the Agent thinking, the coding agent
writing the app) play faster — timeline.json `fast` — with a badge saying how much faster. Captions
(timeline.json `captions`, recording time) move with that and are burned in (ASS, libass) and written as .srt.
"""
import json
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "capture")
OUT = os.path.join(HERE, "out")
FONT = "NanumSquare"
FONTS_DIR = "/usr/share/fonts/truetype/nanum"


def segments(tl):
    """[(from, to, speed)] covering the whole recording."""
    out, t = [], 0.0
    for f in sorted(tl["fast"], key=lambda x: x["from"]):
        a, b = max(f["from"], t), f["to"]
        if b - a < 0.5:
            continue
        if a > t:
            out.append((t, a, 1.0))
        out.append((a, b, float(f["speed"])))
        t = b
    if tl["duration"] > t:
        out.append((t, tl["duration"], 1.0))
    return out


def mapper(segs):
    def at(t):
        acc = 0.0
        for a, b, s in segs:
            if t <= b:
                return acc + (max(t, a) - a) / s
            acc += (b - a) / s
        return acc
    return at


def ass_time(t):
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def main():
    os.makedirs(OUT, exist_ok=True)
    tl = json.load(open(os.path.join(CAP, "timeline.json")))
    segs = segments(tl)
    at = mapper(segs)
    total = at(tl["duration"])

    ass = [
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1920", "PlayResY: 1080", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,{FONT},40,&H00F8F4F0,&H000000FF,&HC80E0A08,&HC80E0A08,-1,0,0,0,100,100,0,0,3,18,0,2,120,120,46,1",
        f"Style: Badge,{FONT},30,&H00A0B618,&H000000FF,&HE01A1410,&HE01A1410,-1,0,0,0,100,100,0,0,3,12,0,9,40,40,30,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    srt = []
    for i, c in enumerate(tl["captions"]):
        a, b = at(c["from"]), at(c["to"] if c.get("to") is not None else tl["duration"])
        if b - a < 0.3:
            continue
        ass.append(f"Dialogue: 0,{ass_time(a)},{ass_time(b)},Cap,,0,0,0,,{c['text']}")
        srt += [str(len(srt) // 4 + 1), f"{srt_time(a)} --> {srt_time(b)}", c["text"], ""]
    for a, b, s in segs:
        if s > 1:
            ass.append(f"Dialogue: 1,{ass_time(at(a))},{ass_time(at(b))},Badge,,0,0,0,,▶▶ {s:g}배 빠르게")
    open(os.path.join(OUT, "captions.ass"), "w", encoding="utf-8").write("\n".join(ass) + "\n")
    open(os.path.join(OUT, "captions.srt"), "w", encoding="utf-8").write("\n".join(srt))

    parts = []
    for i, (a, b, s) in enumerate(segs):
        parts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=(PTS-STARTPTS)/{s:g}[v{i}]")
    graph = ";".join(parts) + ";" + "".join(f"[v{i}]" for i in range(len(segs))) + f"concat=n={len(segs)}:v=1:a=0,fps=30[c];" \
        + f"[c]subtitles={os.path.join(OUT, 'captions.ass')}:fontsdir={FONTS_DIR}[out]"
    out = os.path.join(OUT, "codeapp-agent.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", os.path.join(CAP, "raw.mp4"), "-filter_complex", graph, "-map", "[out]",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out], check=True)
    print(f"{out}  {int(total // 60)}:{int(total % 60):02d} (recorded {int(tl['duration'] // 60)}:{int(tl['duration'] % 60):02d})")
    for a, b, s in segs:
        if s > 1:
            print(f"  ×{s:g}  {b - a:.0f} s → {(b - a) / s:.0f} s")


if __name__ == "__main__":
    main()
