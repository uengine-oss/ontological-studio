#!/usr/bin/env python3
"""Frame-exact check of the built video against the narration.

    python3 verify_video.py

1. Decodes every frame of the mp4 (30 fps), crops the slide area above the caption band, and labels each frame with the
   slide PNG it matches best (mean absolute difference on a small grayscale thumbnail). Each scene's on-screen length is
   its frame count / 30.
2. Finds where speech starts and stops in the scene's audio (silencedetect on out/narration.wav).
3. Reports, per scene: on-screen length vs narration length + lead/tail (must agree within 0.2 s), and whether the voice
   sits inside the scene's picture (onset/offset inside the scene's span, 0.2 s tolerance).
Exit 1 on any miss.
"""
import json
import os
import re
import subprocess
import sys

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
sys.path.insert(0, HERE)
import build_video as bv  # noqa: E402

TW, TH, FPS, TOL = 96, 36, 30, 0.2
CROP_H = 760  # px of the 1080 frame above the burned-in caption band (captions start at y >= 830)


def thumb(img):
    return np.asarray(img.convert("L").crop((0, 0, 1920, CROP_H)).resize((TW, TH), Image.BILINEAR), dtype=np.float32)


def main():
    scenes = json.load(open(os.path.join(HERE, "narration.json")))
    timing = json.load(open(os.path.join(OUT, "scenes-timing.json")))
    frames = json.load(open(os.path.join(HERE, "capture", "slides", "frames.json")))
    names = [s["shots"][0].split(":", 1)[1] for s in scenes]
    refs = {n: thumb(Image.open(os.path.join(HERE, "capture", "slides", frames[n]["frames"][0]["full"]))) for n in set(names)}
    mp4 = os.path.join(OUT, bv.OUT_NAME)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", mp4, "-vf", f"crop=1920:{CROP_H}:0:0,scale={TW}:{TH}:flags=bilinear,format=gray",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    vid = np.frombuffer(raw, dtype=np.uint8).reshape(-1, TH, TW).astype(np.float32)
    keys = list(refs)
    stack = np.stack([refs[k] for k in keys])
    labels = [keys[int(np.argmin(np.abs(stack - f).mean(axis=(1, 2))))] for f in vid]
    worst_match = max(float(np.abs(refs[l] - f).mean()) for l, f in zip(labels, vid))
    # runs of identical labels, in order
    runs = []
    for i, l in enumerate(labels):
        if runs and runs[-1][0] == l:
            runs[-1][2] = i + 1
        else:
            runs.append([l, i, i + 1])
    sil = subprocess.run(["ffmpeg", "-hide_banner", "-i", os.path.join(OUT, "narration.wav"), "-af", "silencedetect=noise=-45dB:d=0.45",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    marks = [(m.group(1), float(m.group(2))) for m in re.finditer(r"silence_(start|end): ([0-9.]+)", sil)]
    bad = []
    print(f"frames {len(vid)} ({len(vid) / FPS:.2f}s) · scenes {len(scenes)} · picture runs {len(runs)} · worst frame-to-slide diff {worst_match:.2f}/255")
    print(" #  slide          video s  narr+pad s   Δ s    voice in picture")
    if [r[0] for r in runs] != names:
        bad.append("slide order")
        print("slide order mismatch:", [r[0] for r in runs])
    for sc, tm, run in zip(scenes, timing, runs):
        v0, v1 = run[1] / FPS, run[2] / FPS
        vlen = v1 - v0
        want = tm["narration_sec"] + bv.LEAD + bv.TAIL
        d = vlen - want
        # speech onset = first silence_end after the scene's picture starts; offset = last silence_start before it ends
        onset = next((t for k, t in marks if k == "end" and t >= v0 - TOL), None)
        offset = max((t for k, t in marks if k == "start" and t <= v1 + TOL), default=None)
        inside = onset is not None and offset is not None and onset >= v0 - TOL and offset <= v1 + TOL and offset > onset
        ok = abs(d) <= TOL and inside
        if not ok:
            bad.append(sc["scene"])
        print(f"{sc['scene']:>2}  {run[0]:<14} {vlen:7.2f}  {want:9.2f}  {d:+6.3f}   {onset:6.2f} → {offset:6.2f} in [{v0:.2f}, {v1:.2f}] {'✓' if ok else '✗'}")
    print("RESULT:", "PASS" if not bad else f"FAIL {bad}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
