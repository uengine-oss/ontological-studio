#!/usr/bin/env python3
"""Every number the narration says (in its written caption form) and every number on the slides, checked against
measured.json (raw measurement files, fill_slides_data.py) and the recording's own facts (capture/*/facts.json).

    python3 check_numbers.py           # exit 1 if a number has no source
"""
import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
M = {k: v["value"] for k, v in json.load(open(os.path.join(HERE, "measured.json"))).items()}
F = json.load(open(os.path.join(HERE, "capture", "studio", "facts.json")))
NV = json.load(open(os.path.join(HERE, "capture", "nvidia", "facts.json")))
spec = importlib.util.spec_from_file_location("bv", os.path.join(HERE, "build_video.py"))
bv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bv)

# number (as written in captions / slides) → (where it comes from, does the source agree)
r = lambda x, n=0: round(x, n)  # noqa: E731
SRC = {
    "1": ("1판 / 1위 / 1회차 — label or Q2 answer rank (facts q2: 'Air cushion machine' 매출 1위)", "매출 1위" in F["q2"]["answer"]),
    "2": ("2판 · 참조 열 2개 · 2번(도구 호출 2.1) · 2초(초안 1.9 / 검토본 2.0 / 녹화 초안 1.97)",
          M["join.missed_even_with_unverified"] == 2 and r(M["tools.studio_r3"]) == 2 and M["draft.seconds"] < 2 and F["draft_apply_wall_sec"] < 2 and r(M["review.seconds"]) == 2),
    "3": ("뷰 3개 · 확인 못 한 후보 3개", M["join.table_marks"]["view"] == 3 and M["join.unverified.count"] == 3 and F["unverified_summary"].endswith("3개")),
    "5": ("스키마 5개 (record_studio.js SCHEMAS)", True),
    "6": ("2015년 6월 (튜토리얼 질문)", True),
    "9": ("NVIDIA GPT-4.1 9.1초 · 도구 호출 9.1번(11-14)", r(M["time.nvidia_gpt41"]) == 9 and r(M["tools.studio_1114"]) == 9),
    "11": ("11월 14일 (1판 촬영일)", True),
    "12": ("Studio 1판 12문항 · 도구 호출 11.8번(1회차) → '열두 번쯤'", M["eval.studio_1114"]["correct"] == 12 and r(M["tools.studio_r1"]) == 12),
    "14": ("11월 14일 · NVIDIA 14문항 · 초안 2회째 14", M["eval.nvidia_gpt41"]["correct"] == 14 and M["eval.nvidia_frontier"]["correct"] == 14 and 14 in M["eval.studio_draft.runs"]),
    "15": ("검토본 3회째 15", 15 in M["eval.studio_review.runs"]),
    "15.3": ("초안 평균", M["eval.studio_draft.mean"] == 15.3),
    "15.7": ("검토본 평균", M["eval.studio_review.mean"] == 15.7),
    "16": ("초안 16·14·16 · 검토본 16·16·15 · 질문당 약 16초(16.5 / 15.8)", M["eval.studio_draft.runs"].count(16) == 2 and r(M["time.studio_review"]) == 16),
    "17": ("이력 표 17개", M["join.table_marks"]["archive"] == 17 and len([t for t in F["table_notes"] if t.startswith("이력 표")]) == 17),
    "19": ("한국어 Q1 19.2초 (녹화)", r(F["q1ko"]["seconds"]) == 19),
    "20.3": ("Studio 1판 찾은 비율", M["join.studio_1114.recall"] == 20.3),
    "21": ("평가 세트 21문항", M["eval.n"] == 21),
    "22": ("22만 줄 — sales.invoicelines 228,265행 (녹화 Q2 답에 표시)", "228,265" in F["q2"]["answer"]),
    "24.2": ("Studio 1판 맞은 비율", M["join.studio_1114.precision"] == 24.2),
    "30": ("NVIDIA 다른 모델 29.8초 · Q2 30.8초 → '30초 남짓'", r(M["time.nvidia_frontier"]) == 30 and 30 <= F["q2"]["seconds"] < 31),
    "31": ("클래스 31개 (초안 계획·결과, 검토본)", M["draft.classes"] == 31 and M["review.classes"] == 31 and "클래스 31개" in F["draft_plan"]),
    "41": ("Studio 1판 40.7초", r(M["time.studio_1114"]) == 41),
    "51": ("표 51개 · NVIDIA 용어 51개(1판 화면)", F["tables"] == 51 and "Terms" in NV["terms_text"]),
    "64": ("제안 64개 · 초안 관계 64개", F["suggest_rows"] == 64 and M["draft.relationships"] == 64 and M["join.studio_now.tp"] == 64),
    "68.1": ("NVIDIA 찾은 비율", M["join.nvidia.recall"] == 68.1),
    "69": ("업무 키 69개 · 검토본 관계 69개", M["join.business_truth"] == 69 and M["review.relationships"] == 69),
    "82.5": ("NVIDIA 맞은 비율", M["join.nvidia.precision"] == 82.5),
    "92.8": ("Studio 지금 찾은 비율", M["join.studio_now.recall"] == 92.8),
    "0.4": ("관계 제안 0.41초 · 화면 '0.4초'", r(M["join.studio_now.seconds"], 1) == 0.4 and "0.4초" in F["suggest_summary"]),
    "100": ("값 겹침 100번 확인 (화면)", "100번" in F["suggest_summary"]),
    "128": ("NVIDIA 한국어 Q1 total_sales 128 (1판 화면)", "total_sales: 128" in NV["q1ko"]["text"]),
    "2015": ("튜토리얼 질문", True),
    "4.1": ("모델 이름 GPT-4.1 (숫자 아님)", True),
    "512.00": ("Studio 녹화 Q1 세전 값", "$512.00" in F["q1ko"]["answer"] and "$512.00" in F["q1en"]["answer"]),
    "588.80": ("정답 · Studio 녹화 Q1 세금 포함 값", "$588.80" in F["q1ko"]["answer"] and "$588.80" in F["q1en"]["answer"]),
}

bad = []
print("── narration (caption forms) ──")
for s in json.load(open(os.path.join(HERE, "narration.json"))):
    w = bv.written(s["text"])
    nums = re.findall(r"\$?\d+(?:\.\d+)?", w)
    out = []
    for n in nums:
        k = n.lstrip("$")
        src = SRC.get(k)
        ok = bool(src and src[1])
        out.append(f"{n}{'' if ok else '✗'}")
        if not ok:
            bad.append((s["scene"], n))
    print(f"scene {s['scene']:>2}: {' '.join(out) or '—'}")
print("── sources ──")
for k, (what, ok) in SRC.items():
    print(f"{'✓' if ok else '✗'} {k:>7}  {what}")
    if not ok:
        bad.append(("source", k))

# slides: every number in slides-data.json is either a measured value or a label number
D = json.load(open(os.path.join(HERE, "slides-data.json")))
blob = json.dumps(D, ensure_ascii=False)
slide_nums = sorted(set(re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w])", blob)), key=lambda x: float(x))
flat = set()
for v in M.values():
    for x in (v if isinstance(v, list) else v.values() if isinstance(v, dict) else [v]):
        if isinstance(x, (int, float)):
            flat |= {str(x), f"{x:.1f}", f"{x:.0f}", str(round(x))}
LABELS = {"0", "1", "2", "3", "5", "6", "11", "14", "15", "63", "147.20", "0.00", "128", "588.80", "512.00", "51", "2015", "2026", "1.2.0", "0.1.2", "4.1", "6.1",
          "0.1", "1.2", "512", "588"}  # pieces of version strings and of 512.00 / 588.80 followed by a particle
unknown = [n for n in slide_nums if n not in flat and n not in LABELS]
print("── slides-data.json numbers ──")
print(" ".join(slide_nums))
print("not traced to measured.json or a label:", unknown or "none")
if unknown:
    bad += [("slides", n) for n in unknown]
print("RESULT:", "PASS" if not bad else f"FAIL {bad}")
sys.exit(1 if bad else 0)
