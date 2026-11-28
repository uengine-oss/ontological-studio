#!/usr/bin/env python3
"""Every number the narration says (in its written caption form) and every number drawn on the slides must come from
data.json (the evaluator's aggregates) or be a named label (round names, dates, axis ticks). Nothing is typed by hand.

    python3 check_numbers.py           # exit 1 if a number has no source

Slide text is what the browser actually rendered (capture/slides/texts.json, written by make_slides.js).
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_video as bv  # noqa: E402

D = json.load(open(os.path.join(HERE, "data.json")))
TEXTS = json.load(open(os.path.join(HERE, "capture", "slides", "texts.json")))


def flat(x):
    if isinstance(x, dict):
        for v in x.values():
            yield from flat(v)
    elif isinstance(x, list):
        for v in x:
            yield from flat(v)
    elif isinstance(x, (int, float)) and not isinstance(x, bool):
        yield x


DATA = set()
for v in flat(D):
    DATA |= {str(v), f"{v:.1f}"} | ({str(int(v))} if float(v).is_integer() else set())

late = [v for r in ("r5", "r6", "r7", "r8") for v in D["seconds"][r]]
E = D["eval"]
DERIVED = {  # numbers that are a stated rounding or reading of data.json values — each with its check
    "13": ("「13초 안팎」 · 「약 13초」 = r5~r8 질문당 중앙값", min(late) >= 12 and max(late) <= 14.3),
    "12": ("「12번 가까이」 = r1 도구 호출 11.8 (그리고 Studio 11-14 12문항 · r5 12초는 data)", round(D["tools_per_question"]["r1"]) == 12),
    "15": ("「평균 15개를 넘겨」 = r3 15.3 · 15.7, 「15개로 돌아왔습니다」 = r7·r8 초안 15.0",
           min(E["r3"]["draft"], E["r3"]["review"]) > 15 and E["r7"]["draft"] == 15.0 == E["r8"]["draft"]),
}
LABELS = {  # numbers that are names, dates, scales or descriptions, not measurements
    "1": "r1 · 1위 · 1:1 · GPT-4.1", "2": "r2", "3": "r3", "4": "r4 · GPT-4.1", "5": "r5 · 5·6회차 · 축 눈금",
    "6": "r6 · 5·6회차", "7": "r7 · 7·8·9회차", "8": "r8 · 8가지 · 7·8·9회차", "9": "7·8·9회차",
    "11": "11-14 · 11월 14일 · 2026-11-16", "14": "11-14 · 11월 14일 (NVIDIA 14 는 data)", "16": "2026-11-16",
    "2026": "날짜", "4.1": "모델 이름 GPT-4.1",
    "0": "축 눈금", "10": "축 눈금", "20": "축 눈금", "25": "축 눈금", "30": "축 눈금 (NVIDIA 30초는 data)", "40": "축 눈금",
    "45": "시간 막대 눈금 0~45초", "50": "축 눈금", "75": "축 눈금", "100": "축 눈금 0~100%",
}


def nums(text):
    text = re.sub(r"\br(\d)\b", r"r\1", text)
    return re.findall(r"(?<![\w.])\d+(?:\.\d+)?", text)


bad = []
print("── narration (caption forms) ──")
for s in json.load(open(os.path.join(HERE, "narration.json"))):
    w = bv.written(s["text"])
    out = []
    for n in nums(w):
        ok = n in DATA or (n in DERIVED and DERIVED[n][1]) or n in LABELS
        out.append(n if ok else n + "✗")
        if not ok:
            bad.append((s["scene"], n))
    print(f"scene {s['scene']:>2}: {' '.join(out) or '—'}")
    leftover = re.findall(r"[일이삼사오육칠팔구십백]+ 점 [일이삼사오육칠팔구영]+", w)
    if leftover:
        bad.append((s["scene"], f"spoken number without caption form: {leftover}"))

print("── slides (rendered text) ──")
for name, text in TEXTS.items():
    found = sorted(set(nums(text)), key=float)
    unknown = [n for n in found if not (n in DATA or (n in DERIVED and DERIVED[n][1]) or n in LABELS)]
    print(f"{name:<13} {' '.join(found)}" + (f"   ✗ {unknown}" if unknown else ""))
    bad += [(name, n) for n in unknown]

print("── derived ──")
for k, (what, ok) in DERIVED.items():
    print(f"{'✓' if ok else '✗'} {k:>4}  {what}")
    if not ok:
        bad.append(("derived", k))
print("RESULT:", "PASS" if not bad else f"FAIL {bad}")
sys.exit(1 if bad else 0)
