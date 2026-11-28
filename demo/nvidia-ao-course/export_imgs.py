#!/usr/bin/env python3
"""녹화 프레임 → 홈페이지 교재 그림 docs/nvidia-auto-ontology/img/*.webp (가로 1600, WebP 85).

    python3 export_imgs.py            # 모두
    python3 export_imgs.py nv-term    # 이름 하나만

IMGS: 이름 → (원본, 자르기 비율 x0,y0,x1,y1 또는 None). 원본은 capture/ 아래 상대 경로이거나 v2:(2판 비교 영상 캡처).
"""
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("IMG_OUT", "/Users/uengine/worktrees/site-nvidia-ao/docs/nvidia-auto-ontology/img")
V2 = os.path.join(HERE, "..", "nvidia-wwi-tutorial-v2", "capture", "studio")
IMGS = {
    "nv-login": ("nv/login/0002.png", None),
    "nv-home": ("nv/home/0001.png", None),
    "nv-start": ("term/setup-03-ports.png", None),
    "nv-conn-empty": ("nv/conn/0001.png", None),
    "nv-conn-pick": ("nv/conn/0002.png", None),
    "nv-conn-form": ("nv/conn/0004.png", None),
    "nv-conn-test": ("nv/conn/0006.png", None),
    "nv-conn-list": ("nv/conn/0011.png", None),
    "nv-compile-before": ("nv/compile/0001.png", None),
    "nv-compile-running": ("nv/compile/0002.png", None),
    "nv-compile-ready": ("nv/compile/0018.png", None),
    "nv-term-edit": ("file:/private/tmp/claude-501/-Users-uengine-uengine-platform/43af570d-e225-44b2-8d97-67b8294974d8/scratchpad/probe/e1.png", None),
    "nv-terms": ("nv/terms/0001.png", None),
    "nv-term": ("nv/term/0001.png", None),
    "nv-term-columns": ("nv/term/0002.png", None),
    "nv-graph": ("nv/graph/0001.png", None),
    "nv-graph-order": ("nv/graph/0003.png", None),
    "nv-graph-data": ("nv/graph/0004.png", None),
    "nv-catalog": ("nv/data/0002.png", None),
    "nv-discovery": ("nv/discovery/0001.png", None),
    "nv-ask-working": ("nv/chat-q1en/0003.png", None),
    "nv-ask-q1": ("nv/chat-q1en/0011.png", None),
    "nv-ask-q2": ("nv/chat-q2/-1", None),
    "nv-ask-roas": ("nv/chat-roas/-3", None),
    "nv-fix-attr": ("nv/fix/0002.png", None),
    "nv-fix-certified": ("nv/fix/0006.png", None),
    "nv-fix-q1": ("nv/chat-q1en-fix/-1", None),
    "nv-token": ("nv/token/0005.png", None),
    "nv-mcp-consent": ("nv/mcp-oauth/0003.png", None),
    "nv-mcp-login": ("nv/mcp-oauth/0002.png", None),
    "nv-mcp-add": ("term/mcp-03-list-needs-auth.png", None),
    "nv-mcp-auth": ("term/mcp-07-authenticating.png", None),
    "nv-mcp-tools": ("term/mcp-09-tools.png", None),
    "nv-mcp-answerable": ("term/mcp2-04-answerable.png", None),
    "nv-mcp-ask": ("term/mcp2-06-ask-done.png", None),
    "nv-api-curl": ("term/api-02-curl-terms.png", None),
    "nv-api-coverage": ("term/api-03-coverage.png", None),
    "nv-api-run": ("term/api-06-done.png", None),
    "st-suggest": ("v2:s-suggest#1", (0.13, 0, 1, 0.8)),
    "st-q1": ("v2:s-q1ko#6", (0.06, 0, 0.56, 1)),
}


def source(ref):
    if ref.startswith("file:"):
        return Image.open(ref[5:]).convert("RGB")
    if ref.startswith("v2:"):
        import json
        scene, _, n = ref[3:].partition("#")
        fr = json.load(open(os.path.join(V2, "frames.json")))[scene]["frames"][int(n) if n else -1]
        if fr.get("tab"):
            strip = Image.open(os.path.join(V2, fr["strip"])).convert("RGB")
            tab = Image.open(os.path.join(V2, fr["tab"])).convert("RGB")
            im = Image.new("RGB", (tab.width, strip.height + tab.height))
            im.paste(strip, (0, 0)); im.paste(tab, (0, strip.height))
            return im
        return Image.open(os.path.join(V2, fr["full"])).convert("RGB")
    path = os.path.join(HERE, "capture", ref)
    if not os.path.exists(path):  # "nv/<장면>/-1" = 끝에서 첫째 프레임
        d, _, k = ref.rpartition("/")
        files = sorted(f for f in os.listdir(os.path.join(HERE, "capture", d)) if f.endswith(".png"))
        path = os.path.join(HERE, "capture", d, files[int(k)])
    return Image.open(path).convert("RGB")


def main():
    os.makedirs(OUT, exist_ok=True)
    names = sys.argv[1:] or list(IMGS)
    for n in names:
        ref, box = IMGS[n]
        try:
            im = source(ref)
        except (FileNotFoundError, KeyError, IndexError) as e:
            print(f"  ! {n}: {e}")
            continue
        if box:
            x0, y0, x1, y1 = box
            im = im.crop((round(x0 * im.width), round(y0 * im.height), round(x1 * im.width), round(y1 * im.height)))
        if im.width > 1600:
            im = im.resize((1600, round(im.height * 1600 / im.width)), Image.LANCZOS)
        im.save(os.path.join(OUT, n + ".webp"), "WEBP", quality=85)
        print(n, im.size)


if __name__ == "__main__":
    main()
