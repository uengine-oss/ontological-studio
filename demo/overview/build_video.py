#!/usr/bin/env python3
"""Ontological Studio 한눈에 보기 — 장면 그림 + 나레이션 → mp4(자막 입힘) + srt.

    python3 gen_narration_elevenlabs.py --script narration.json --out-dir narration --env-file ../../../.env
    python3 build_video.py

narration.json 의 장면마다 images 를 나레이션 길이 동안 고르게 나눠 보여 준다. 그림 출처:
  tut:<파일>        capture/tut/   — 튜토리얼 사이트를 만들며 앱에서 실제로 찍은 화면(낮 테마)
  demo:<폴더>:<장면> ../<폴더>/capture/frames.json 의 그 장면 마지막 프레임(탭 줄 + 탭, 밤 테마)
  img:<경로>        capture/img/   — 홈페이지 개념도
  @title, @end      제목·마무리 카드 (이 스크립트가 그림)
장면 길이는 나레이션 실측 길이로 정한다(narration/durations.json).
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
LEAD, TAIL = 0.3, 0.6
FONT = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
TITLE = "Ontological Studio 한눈에 보기 — 만들고, 묻고, 실행하고, 앱으로"
CAPTION_FORMS = {  # 읽는 말 → 자막에 쓰는 말 (긴 것부터)
    "온톨로지컬 스튜디오": "Ontological Studio", "온톨로지컬 디비": "Ontological DB", "익스플레인 패브릭": "EXPLAIN FABRIC",
    "오픈 에이피아이": "OpenAPI", "더블유엠에스": "WMS", "에이피아이": "API", "이알피": "ERP", "씨알엠": "CRM",
    "골든 퀘스천": "Golden Question", "골든 커맨드": "Golden Command", "사이퍼": "Cypher", "골뱅이": "@", "오 분": "5분",
}


def font(size, bold=True):
    return ImageFont.truetype(FONT, size, index=6 if bold else 0)


def written(text):
    for spoken, form in CAPTION_FORMS.items():
        text = text.replace(spoken, form)
    return text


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


def card(kind):
    img = Image.new("RGB", (W, H), (16, 19, 24))
    d = ImageDraw.Draw(img)
    for y in range(H):  # 은은한 세로 그라데이션
        c = int(16 + 10 * y / H)
        d.line([(0, y), (W, y)], fill=(c, c + 3, c + 8))
    mark = Image.open(os.path.join(CAP, "ol-mark.png")).convert("RGBA")
    mark = mark.crop(mark.getbbox())
    mw = 360 if kind == "title" else 260
    mark = mark.resize((mw, round(mark.height * mw / mark.width)), Image.LANCZOS)
    top = 250 if kind == "title" else 210
    img.paste(mark, ((W - mark.width) // 2, top), mark)
    y = top + mark.height + 70
    lines = ([("Ontological Studio", 92, (240, 244, 248)), ("만들고 · 묻고 · 실행하고 · 앱으로", 46, (24, 182, 160))]
             if kind == "title" else
             [("Golden Question — 무엇을 보여 줄지", 50, (176, 168, 255)), ("Golden Command — 무엇을 할 수 있을지", 50, (24, 182, 160)),
              ("uengine.org · 다운로드와 튜토리얼", 38, (170, 178, 191))])
    for text, size, color in lines:
        f = font(size)
        tw = d.textlength(text, font=f)
        d.text(((W - tw) / 2, y), text, font=f, fill=color)
        y += size + 34
    return img


def picture(src):
    if src in ("@title", "@end"):
        return card("title" if src == "@title" else "end")
    kind, rest = src.split(":", 1)
    if kind == "tut":
        im = Image.open(os.path.join(CAP, "tut", rest)).convert("RGB")
    elif kind == "img":
        im = Image.open(os.path.join(CAP, "img", rest)).convert("RGB")
        bg = Image.new("RGB", (W, H), (255, 255, 255))
        im.thumbnail((W - 160, H - 260), Image.LANCZOS)
        bg.paste(im, ((W - im.width) // 2, 90))
        return bg
    else:  # demo:<folder>:<scene>
        folder, scene = rest.split(":")
        cdir = os.path.join(HERE, "..", folder, "capture")
        fr = json.load(open(os.path.join(cdir, "frames.json")))[scene]["frames"][-1]
        if fr.get("tab"):
            strip = Image.open(os.path.join(cdir, fr["strip"])).convert("RGB")
            tab = Image.open(os.path.join(cdir, fr["tab"])).convert("RGB")
            im = Image.new("RGB", (tab.width, strip.height + tab.height))
            im.paste(strip, (0, 0)); im.paste(tab, (0, strip.height))
        else:
            im = Image.open(os.path.join(cdir, fr["full"])).convert("RGB")
    # 화면을 가로로 꽉 채우고, 넘치는 세로는 아래를 자른다(자막이 덮는 자리)
    h = round(im.height * W / im.width)
    im = im.resize((W, h), Image.LANCZOS)
    if h >= H:
        return im.crop((0, 0, W, H))
    bg = Image.new("RGB", (W, H), (16, 19, 24))
    bg.paste(im, (0, (H - h) // 2))
    return bg


def compose(base, caption):
    img = base.copy()
    if caption:
        d = ImageDraw.Draw(img, "RGBA")
        f = font(40)
        lines = wrap(d, caption, f, 1560)
        lh = 56
        box_h = lh * len(lines) + 34
        y0 = H - 54 - box_h
        widest = max(d.textlength(l, font=f) for l in lines)
        d.rounded_rectangle(((W - widest) / 2 - 32, y0, (W + widest) / 2 + 32, y0 + box_h), radius=14, fill=(8, 10, 14, 210))
        for i, l in enumerate(lines):
            tw = d.textlength(l, font=f)
            d.text(((W - tw) / 2, y0 + 17 + i * lh), l, font=f, fill=(240, 244, 248, 255))
    return img


def fmt_srt(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def main():
    os.makedirs(SEG, exist_ok=True)
    scenes = json.load(open(os.path.join(HERE, "narration.json")))
    durs = {d["scene"]: d for d in json.load(open(os.path.join(NAR, "durations.json")))}
    concat, srt, audio, t, chapters = [], [], [], 0.0, []
    for sc in scenes:
        n, dur = sc["scene"], durs[sc["scene"]]["duration"]
        length = LEAD + dur + TAIL
        bases = [picture(s) for s in sc["images"]]
        sents = sentences(sc["text"])
        total = sum(len(s) for s in sents)
        cuts, c = [], LEAD
        for s in sents:
            span = dur * len(s) / total
            cuts.append((c, c + span, written(s))); c += span
        srt += [(t + a, t + b, s) for a, b, s in cuts]
        fspan = length / len(bases)
        marks = sorted({0.0, length} | {i * fspan for i in range(len(bases))} | {a for a, _, _ in cuts} | {b for _, b, _ in cuts})
        for i in range(len(marks) - 1):
            a, b = marks[i], marks[i + 1]
            if b - a < 0.02:
                continue
            mid = (a + b) / 2
            base = bases[min(len(bases) - 1, int(mid // fspan))]
            capt = next((s for x, y, s in cuts if x <= mid < y), "")
            name = f"s{n:02d}-{i:03d}.png"
            compose(base, capt).save(os.path.join(SEG, name), compress_level=1)
            concat.append((name, b - a))
        audio.append((os.path.join(NAR, durs[n]["file"]), LEAD, length - LEAD - dur))
        chapters.append((t, sc["text"][:40]))
        t += length
    with open(os.path.join(SEG, "list.txt"), "w") as f:
        for name, d in concat:
            f.write(f"file '{name}'\nduration {d:.3f}\n")
        f.write(f"file '{concat[-1][0]}'\n")
    filt, inputs = [], []
    for i, (wav, lead, tail) in enumerate(audio):
        inputs += ["-i", wav]
        filt.append(f"[{i}:a]adelay={int(lead * 1000)}:all=1,apad=pad_dur={tail:.3f}[a{i}]")
    filt.append("".join(f"[a{i}]" for i in range(len(audio))) + f"concat=n={len(audio)}:v=0:a=1[aout]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filt), "-map", "[aout]",
                    "-ar", "44100", "-ac", "1", os.path.join(OUT, "narration.wav")], check=True)
    with open(os.path.join(OUT, "captions.srt"), "w") as f:
        for i, (a, b, s) in enumerate(srt, 1):
            f.write(f"{i}\n{fmt_srt(a)} --> {fmt_srt(b)}\n{s}\n\n")
    mp4 = os.path.join(OUT, "ontological-studio-한눈에-보기.mp4")
    av = os.path.join(OUT, "_av.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", os.path.join(SEG, "list.txt"),
                    "-i", os.path.join(OUT, "narration.wav"), "-map", "0:v", "-map", "1:a",
                    "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                    "-c:a", "aac", "-b:a", "160k", av], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", av, "-i", os.path.join(OUT, "captions.srt"),
                    "-map", "0", "-map", "1", "-c", "copy", "-c:s", "mov_text", "-metadata:s:s:0", "language=kor",
                    "-metadata", f"title={TITLE}", mp4], check=True)
    os.remove(av)
    for st, txt in chapters:
        print(f"{int(st // 60)}:{int(st % 60):02d}  {txt}")
    print(f"total {t:.1f}s ({int(t // 60)}:{int(t % 60):02d}) → {mp4}")


if __name__ == "__main__":
    main()
