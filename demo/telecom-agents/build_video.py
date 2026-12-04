#!/usr/bin/env python3
"""capture/raw.mp4 + timeline.json + narration → out/ontological-studio-통신-장애-Agent.mp4 (narrated, captions burned in) + .srt

    python3 build_video.py

The recording is one continuous real-time screen capture; timeline.json cuts it into scenes. Each scene is fitted
to its narration (narration/durations.json): the waiting stretches (timeline `fast`) play faster first; a scene up
to SLACK× as long as its voice then plays at its own pace (silence after the voice), a longer one speeds up just
enough, and a shorter one holds its last frame. Wherever the picture plays at 1.5× or more, a badge says how much faster. Captions are the narration's
sentences in their written forms (caption_forms.json: 엘 공공공일일 → L00011), burned in (ASS, libass) and as .srt.
"""
import json
import os
import re
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "capture")
NAR = os.path.join(HERE, "narration")
OUT = os.path.join(HERE, "out")
NAME = "ontological-studio-통신-장애-Agent.mp4"
FONT = "NanumSquare"
FONTS_DIR = "/usr/share/fonts/truetype/nanum"
LEAD, TAIL = 0.4, 0.8          # silence before / after each scene's narration
SLACK = 1.5                    # a scene may run this much longer than its voice before it speeds up


def pieces(tl, a, b):
    """[(from, to, speed)] covering [a, b] — the fast stretches at their speed, the rest at 1"""
    out, t = [], a
    for f in sorted(tl["fast"], key=lambda x: x["from"]):
        x, y = max(f["from"], a), min(f["to"], b)
        if y - x < 0.2:
            continue
        if x > t:
            out.append((t, x, 1.0))
        out.append((x, y, float(f["speed"])))
        t = y
    if b - t > 0.05:
        out.append((t, b, 1.0))
    return out


def ass_time(t):
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def sentences(text):
    return [p for p in re.split(r"(?<=[.?!])\s+", text.strip()) if p]


def main():
    os.makedirs(OUT, exist_ok=True)
    tl = json.load(open(os.path.join(CAP, "timeline.json")))
    narr = {s["scene"]: s for s in json.load(open(os.path.join(HERE, "narration.json")))}
    durs = {d["scene"]: d for d in json.load(open(os.path.join(NAR, "durations.json")))}
    forms_path = os.path.join(HERE, "caption_forms.json")
    forms = json.load(open(forms_path)) if os.path.exists(forms_path) else {}

    def written(s):  # longest first: a shorter spoken form inside a longer one must not win
        for spoken, form in sorted(forms.items(), key=lambda kv: -len(kv[0])):
            s = s.replace(spoken, form)
        return s

    vfilt, vlabels, audio, cues, badges, report = [], [], [], [], [], []
    t = 0.0
    k = 0
    for sc in tl["scenes"]:
        n = sc["scene"]
        voice = durs[n]["duration"]
        target = LEAD + voice + TAIL
        ps = pieces(tl, sc["from"], sc["to"])
        base = sum((b - a) / s for a, b, s in ps)
        # up to SLACK× its voice a scene plays at its own pace (the voice ends, the screen stays readable);
        # beyond that it speeds up just enough
        extra = max(1.0, base / (target * SLACK))
        hold = max(0.0, target - base / extra)
        length = base / extra + hold
        labels = []
        tt = t
        for a, b, s in ps:
            sp = s * extra
            vfilt.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=(PTS-STARTPTS)/{sp:.4f}[p{k}]")
            labels.append(f"[p{k}]")
            if sp >= 1.5 and (b - a) / sp >= 1.0:
                badges.append((tt, tt + (b - a) / sp, sp))
            tt += (b - a) / sp
            k += 1
        vfilt.append("".join(labels) + f"concat=n={len(labels)}:v=1:a=0" + (f",tpad=stop_mode=clone:stop_duration={hold:.3f}" if hold > 0.01 else "") + f"[s{n}]")
        vlabels.append(f"[s{n}]")
        # captions: the scene's sentences share its narration time by length
        sents = sentences(narr[n]["text"])
        total = sum(len(x) for x in sents)
        c = t + LEAD
        for x in sents:
            span = voice * len(x) / total
            cues.append((c, c + span, written(x)))
            c += span
        audio.append((os.path.join(NAR, durs[n]["file"]), LEAD, length - LEAD - voice))
        report.append((n, sc["title"], round(t, 1), round(sc["to"] - sc["from"], 1), round(base, 1), round(voice, 1), round(extra, 2), round(hold, 1)))
        t += length

    ass = [
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1920", "PlayResY: 1080", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Cap,{FONT},38,&H00F8F4F0,&H000000FF,&HC80E0A08,&HC80E0A08,-1,0,0,0,100,100,0,0,3,16,0,2,160,160,44,1",
        f"Style: Badge,{FONT},30,&H00A0B618,&H000000FF,&HE01A1410,&HE01A1410,-1,0,0,0,100,100,0,0,3,12,0,9,40,40,30,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for a, b, x in cues:
        ass.append(f"Dialogue: 0,{ass_time(a)},{ass_time(b)},Cap,,0,0,0,,{x}")
    for a, b, sp in badges:
        ass.append(f"Dialogue: 1,{ass_time(a)},{ass_time(b)},Badge,,0,0,0,,▶▶ {sp:.0f}배 빠르게" if sp >= 2 else
                   f"Dialogue: 1,{ass_time(a)},{ass_time(b)},Badge,,0,0,0,,▶▶ {sp:.1f}배 빠르게")
    ass_path = os.path.join(OUT, "captions.ass")
    open(ass_path, "w", encoding="utf-8").write("\n".join(ass) + "\n")
    with open(os.path.join(OUT, "captions.srt"), "w", encoding="utf-8") as f:
        for i, (a, b, x) in enumerate(cues, 1):
            f.write(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{x}\n\n")

    # narration track: lead silence + voice + tail silence, scene after scene
    inputs, afilt = [], []
    for i, (wav, lead, tail) in enumerate(audio):
        inputs += ["-i", wav]
        afilt.append(f"[{i}:a]adelay={int(lead * 1000)}:all=1,apad=pad_dur={tail:.3f}[a{i}]")
    afilt.append("".join(f"[a{i}]" for i in range(len(audio))) + f"concat=n={len(audio)}:v=0:a=1[aout]")
    wav = os.path.join(OUT, "narration.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(afilt), "-map", "[aout]",
                    "-ar", "44100", "-ac", "1", wav], check=True)

    graph = ";".join(vfilt) + ";" + "".join(vlabels) + f"concat=n={len(vlabels)}:v=1:a=0,fps=30,subtitles={ass_path}:fontsdir={FONTS_DIR}[v]"
    out = os.path.join(OUT, NAME)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", os.path.join(CAP, "raw.mp4"), "-i", wav,
                    "-filter_complex", graph, "-map", "[v]", "-map", "1:a",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out], check=True)
    print("scene  title        start  raw    base   voice  ×more  hold")
    for r in report:
        print(f"{r[0]:>5}  {r[1]:<11} {r[2]:>6} {r[3]:>6} {r[4]:>6} {r[5]:>6} {r[6]:>6} {r[7]:>5}")
    print(f"{out}  {int(t // 60)}:{int(t % 60):02d} (recorded {int(tl['duration'] // 60)}:{int(tl['duration'] % 60):02d})")


if __name__ == "__main__":
    main()
