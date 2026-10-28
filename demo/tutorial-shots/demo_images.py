#!/usr/bin/env python3
"""The tutorial's demo-* screenshots in English, from the English demo recordings.

Each Korean demo-*.webp was cut from a Korean recording (`../<folder>/capture/frames.json`). This finds
that frame by picture (downscaled difference), takes the frame at the same place in the same scene of the
English recording (`capture-en/`), and saves it at the Korean image's size.

    python3 demo_images.py <Korean img dir> <English img dir> [prefix …]    (prefix: demo-build demo-gc demo-act)
"""
import json
import os
import sys

from PIL import Image, ImageChops

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = {"demo-build": "doc-build-ask", "demo-gc": "golden-command-action", "demo-act": "app-actions"}
SMALL = (200, 107)


def frame_image(cdir, fr):
    """What the window showed: the tab alone (as the tutorial images are), or the full window."""
    return Image.open(os.path.join(cdir, fr.get("tab") or fr["full"])).convert("RGB")


def small(im):
    return im.resize(SMALL, Image.BILINEAR).convert("L")


def diff(a, b):
    h = ImageChops.difference(a, b).histogram()
    return sum(i * n for i, n in enumerate(h)) / (SMALL[0] * SMALL[1])


def main():
    ko_dir, en_dir, *prefixes = sys.argv[1:]
    prefixes = prefixes or list(FOLDER)
    for name in sorted(os.listdir(ko_dir)):
        prefix = next((p for p in prefixes if name.startswith(p + "-")), None)
        if not prefix or not name.endswith(".webp"):
            continue
        folder = os.path.join(HERE, "..", FOLDER[prefix])
        ko_frames = json.load(open(os.path.join(folder, "capture", "frames.json")))
        en_frames = json.load(open(os.path.join(folder, "capture-en", "frames.json")))
        target = Image.open(os.path.join(ko_dir, name)).convert("RGB")
        t = small(target)
        best = None
        for scene, f in ko_frames.items():
            for i, fr in enumerate(f["frames"]):
                d = diff(t, small(frame_image(os.path.join(folder, "capture"), fr)))
                if best is None or d < best[0]:
                    best = (d, scene, i, len(f["frames"]))
        d, scene, i, n = best
        en = en_frames[scene]["frames"]
        j = len(en) - 1 if n == 1 else round(i / (n - 1) * (len(en) - 1))
        out = frame_image(os.path.join(folder, "capture-en"), en[j]).resize(target.size, Image.LANCZOS)
        out.save(os.path.join(en_dir, name), quality=85)
        print(f"{name:26} ← {FOLDER[prefix]} scene {scene} frame {i + 1}/{n} (diff {d:.1f}) → English frame {j + 1}/{len(en)}")


if __name__ == "__main__":
    main()
