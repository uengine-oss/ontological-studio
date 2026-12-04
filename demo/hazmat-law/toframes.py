#!/usr/bin/env python3
"""capture/<stage>/raw.mp4 → f/NNNNNN.jpg + frames.jsonl {f, t}  (build_video.py 가 읽는 모양)

    python3 toframes.py <stage> [...]

실속도 구간은 초당 10장, 빨리 보기(lapse) 구간은 초당 1장, 버리는(cut) 구간은 남기지 않는다. t 는 벽시계 초(marks.jsonl 과 같은 축).
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def spans(marks, on, off, end):
    out, start = [], None
    for m in marks:
        if m["kind"] == on and start is None:
            start = m["t"]
        elif m["kind"] == off and start is not None:
            out.append((start, m["t"]))
            start = None
    if start is not None:
        out.append((start, end))
    return out


def main(stage):
    d = os.path.join(HERE, "capture", stage)
    marks = [json.loads(l) for l in open(os.path.join(d, "marks.jsonl"))]
    t0 = next(m["t"] for m in marks if m["kind"] == "start")
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", os.path.join(d, "raw.mp4")],
                               capture_output=True, text=True).stdout.strip())
    fdir = os.path.join(d, "f")
    shutil.rmtree(fdir, ignore_errors=True)
    os.makedirs(fdir)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", os.path.join(d, "raw.mp4"), "-vf", "fps=10", "-q:v", "2", os.path.join(fdir, "%06d.jpg")], check=True)
    lapses, cuts = spans(marks, "lapse", "real", t0 + dur), spans(marks, "cut", "uncut", t0 + dur)
    inside = lambda t, ss: any(a <= t < b for a, b in ss)
    kept = 0
    with open(os.path.join(d, "frames.jsonl"), "w") as out:
        for name in sorted(os.listdir(fdir)):
            n = int(name[:6])
            t = t0 + (n - 1) / 10
            if inside(t, cuts) or (inside(t, lapses) and (n - 1) % 10):
                os.remove(os.path.join(fdir, name))
                continue
            out.write(json.dumps({"f": f"f/{name}", "t": t}) + "\n")
            kept += 1
    print(f"{stage}: {dur:.1f}s → {kept} frames")


if __name__ == "__main__":
    for s in sys.argv[1:]:
        main(s)
