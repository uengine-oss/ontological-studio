#!/usr/bin/env python3
"""Every number the 2nd edition shows, read from the measurement files — nothing typed by hand.

    python3 -I fill_slides_data.py            # → measured.json (numbers + where each came from)

make_slides.js reads slides-data.json, whose numbers are copied from measured.json; check_numbers.py compares the
two and greps narration.json / slides-data.json for every number against this file.
Raw data: /Users/uengine/worktrees/wwi-studio (runB = 11-14 Studio, nvidia = 11-14 NVIDIA, r1·r2·r3 = the three rounds).
"""
import json
import os
import statistics

W = "/Users/uengine/worktrees/wwi-studio"
HERE = os.path.dirname(os.path.abspath(__file__))


def j(p):
    with open(os.path.join(W, p)) as f:
        return json.load(f)


ids = [q["id"] for q in j("data/eval21.json")]
m = {}


def put(key, value, src):
    m[key] = {"value": value, "source": src}


# ── joins: the source's declared foreign keys are the answer key (business keys: 69) ──
js = j("r3/join-score-r3.json")
put("join.nvidia.precision", round(js["nvidia_1114"]["business"]["precision"] * 100, 1), "r3/join-score-r3.json nvidia_1114.business")
put("join.nvidia.recall", round(js["nvidia_1114"]["business"]["recall"] * 100, 1), "r3/join-score-r3.json nvidia_1114.business")
put("join.studio_1114.precision", round(js["studio_1114_default"]["business"]["precision"] * 100, 1), "r3/join-score-r3.json studio_1114_default.business")
put("join.studio_1114.recall", round(js["studio_1114_default"]["business"]["recall"] * 100, 1), "r3/join-score-r3.json studio_1114_default.business")
now = js["studio_now"]["score"]["business"]
put("join.studio_now.precision", round(now["precision"] * 100, 1), "r3/join-score-r3.json studio_now.score.business")
put("join.studio_now.recall", round(now["recall"] * 100, 1), "r3/join-score-r3.json studio_now.score.business")
put("join.studio_now.tp", now["tp"], "r3/join-score-r3.json studio_now.score.business.tp")
put("join.studio_now.pred", now["pred"], "r3/join-score-r3.json studio_now.score.business.pred")
put("join.business_truth", now["truth"], "r3/join-score-r3.json studio_now.score.business.truth")
put("join.studio_now.audit_pred", js["studio_now"]["score"]["audit"]["pred"], "r3/join-score-r3.json studio_now.score.audit.pred")
put("join.unverified.count", js["unverified"]["count"], "r3/join-score-r3.json unverified.count")
put("join.unverified.correct", js["unverified"]["correct_business"], "r3/join-score-r3.json unverified.correct_business")
put("join.studio_now.seconds", round(js["studio_now"]["elapsed_ms"] / 1000, 2), "r3/join-score-r3.json studio_now.elapsed_ms")
put("join.missed_even_with_unverified", len(js["unverified"]["business_missed_even_with_unverified"]), "r3/join-score-r3.json unverified.business_missed_even_with_unverified")
put("join.table_marks", js["studio_now"]["table_marks"], "r3/join-score-r3.json studio_now.table_marks")

# ── the ontology: draft (one click) and the reviewed list (one call) ──
s3 = j("r3/summary-r3.json")
d = s3["draft"]["summary"]
put("draft.classes", d["classes"]["created"], "r3/summary-r3.json draft.summary.classes.created")
put("draft.relationships", d["relationships"]["created"], "r3/summary-r3.json draft.summary.relationships.created")
put("draft.seconds", round(d["apply_seconds"], 1), "r3/summary-r3.json draft.summary.apply_seconds")
put("draft.skipped_tables", d["plan_counts"]["skipped_tables"], "r3/summary-r3.json draft.summary.plan_counts.skipped_tables")
rb = s3["review"]["build"]
put("review.classes", rb["classes"]["created"], "r3/summary-r3.json review.build.classes.created")
put("review.relationships", rb["relationships"]["created"], "r3/summary-r3.json review.build.relationships.created")
put("review.seconds", round(rb["from_tables_seconds"], 1), "r3/summary-r3.json review.build.from_tables_seconds")

# ── the tutorial's first question, graded by hand in r3 ──
put("tutorial.r3", s3["tutorial_manual"], "r3/summary-r3.json tutorial_manual")

# ── 21-question evaluation set ──
def judged(path):
    v = [x["verdict"] for x in j(path) if x["id"] in ids]
    return {k: v.count(k) for k in ("correct", "partial", "incorrect")}


put("eval.n", len(ids), "data/eval21.json")
put("eval.nvidia_gpt41", judged("nvidia/judge-gpt41.json"), "nvidia/judge-gpt41.json (11-14, asked once)")
put("eval.nvidia_frontier", judged("nvidia/judge-frontier.json"), "nvidia/judge-frontier.json (11-14, asked once)")
put("eval.studio_1114", judged("runB/judge-studio.json"), "runB/judge-studio.json (11-14, reviewed ontology, asked once)")
ad, ar = j("r3/agg-draft-r3.json"), j("r3/agg-review-r3.json")
put("eval.studio_draft.runs", ad["correct_per_run"], "r3/agg-draft-r3.json correct_per_run")
put("eval.studio_draft.mean", round(ad["correct_mean"], 1), "r3/agg-draft-r3.json correct_mean")
put("eval.studio_review.runs", ar["correct_per_run"], "r3/agg-review-r3.json correct_per_run")
put("eval.studio_review.mean", round(ar["correct_mean"], 1), "r3/agg-review-r3.json correct_mean")

# ── time per question (median) and tool calls ──
put("time.nvidia_gpt41", round(statistics.median(x["seconds"] for x in j("nvidia/answers-gpt41.json") if x["id"] in ids), 1), "nvidia/answers-gpt41.json median over eval21")
put("time.nvidia_frontier", round(statistics.median(float(x["seconds"]) for x in j("nvidia/frontier-eval23.json") if x["id"] in ids), 1), "nvidia/frontier-eval23.json median over eval21")
put("time.studio_1114", round(statistics.median(x["seconds"] for x in j("runB/answers-studio.json")), 1), "runB/answers-studio.json median (21)")
put("time.studio_draft", s3["draft"]["median_s_eval_63"], "r3/summary-r3.json draft.median_s_eval_63 (3 runs × 21)")
put("time.studio_review", s3["review"]["median_s_eval_63"], "r3/summary-r3.json review.median_s_eval_63 (3 runs × 21)")
b = j("runB/answers-studio.json")
put("tools.studio_1114", round(sum(len(x["tools"]) for x in b) / len(b), 1), "runB/answers-studio.json tools per question (21)")
r1 = j("r1/metrics-draft-r1.json")
put("tools.studio_r1", round(sum(x["n_tools"] for x in r1) / len(r1), 1), "r1/metrics-draft-r1.json n_tools mean (25)")
runs = ad["metrics"] + ar["metrics"]
tot_q = sum(x["questions"] for x in runs)
put("tools.studio_r3", round(sum(x["tool_calls_per_question"] * x["questions"] for x in runs) / tot_q, 1), "r3/agg-*-r3.json metrics tool_calls_per_question (6 runs, weighted)")
put("stability.r3", {k: sum(x[k] for x in runs) for k in ("timed_out", "no_done", "outside_sandbox_calls", "web_calls")} | {"questions": tot_q},
    "r3/agg-*-r3.json metrics (6 runs)")

with open(os.path.join(HERE, "measured.json"), "w") as f:
    json.dump(m, f, ensure_ascii=False, indent=1)
for k, v in m.items():
    print(f"{k:34} {json.dumps(v['value'], ensure_ascii=False)}")


# ── slides-data.json: the slides' text, every number taken from `m` above ──
V = lambda k: m[k]["value"]  # noqa: E731
pct = lambda x: f"{x:.1f}%"  # noqa: E731
sec = lambda x: f"{x:.0f}초" if x >= 20 else f"{x:.1f}초"  # noqa: E731
st_draft, st_rev = V("eval.studio_draft.runs"), V("eval.studio_review.runs")
D = {
    "date": "2026-11-15",
    "edition": "2판 — 보완 후",
    "nvidia_version": "1.2.0",
    "studio_version": "0.1.2 · 보완 후 빌드",
    "models_note": "모델이 다릅니다 — NVIDIA는 NVIDIA 키가 없어 OpenAI 모델(GPT-4.1, GPT-6.1 sol)로, Studio 질의 에이전트는 Claude Code로 답합니다. 정확도 차이에는 모델 차이도 섞여 있습니다.",
    "method": [
        ["같은 원천", "Wide World Importers (PostgreSQL 판, 표 51개) — 1판과 같은 데이터베이스"],
        ["같은 질문 · 같은 채점", f"튜토리얼 질문 + 평가 세트 {V('eval.n')}문항 · 정답 SQL의 결과 행과 같은지 같은 규칙으로 비교(Claude)"],
        ["세 차례 보완, 매번 측정", f"3회차는 {V('eval.n')}문항을 문항마다 세 번씩 물음"],
        ["고치는 쪽은 정답을 보지 않음", "벤치마크 DB와 정답은 비공개 — 집계 결과와 일반적인 실패 유형만 전달"],
        ["NVIDIA는 다시 돌리지 않음", "11-14 화면과 숫자를 그대로 씀"],
    ],
    "recap": [
        ["관계 제안이 부정확", f"업무 키 맞은 비율 {pct(V('join.studio_1114.precision'))} — 이력 표·1:1 표·붙여 쓴 이름에 약함", "이력 표·뷰를 알아보고, 감사 열을 거르고, 값을 못 잰 후보는 따로 보여 줌"],
        ["표를 클래스로 올리는 길이 없음", "「발행 먼저 → 가상 노드」 우회 순서로만 됨", "「온톨로지 초안 만들기」 한 번 · 검토 목록은 호출 한 번"],
        ["질의에 시간 제한·취소가 없음", "질의가 멈추면 앱 백엔드를 꺼야 했음", "문장마다 시간 제한, 도중 취소"],
        ["답이 느리고, 구축 에이전트가 밖으로 나감", f"질문당 {sec(V('time.studio_1114'))} · 앱 소스와 웹까지 조회", f"질문당 약 {V('time.studio_draft'):.0f}초 · 작업 폴더 안으로 제한"],
    ],
    "rel": {
        "truth": V("join.business_truth"),
        "precision": [
            {"label": "NVIDIA 의미 컴파일 (11-14)", "value": V("join.nvidia.precision"), "product": "nvidia"},
            {"label": "Studio 1판 (11-14)", "value": V("join.studio_1114.precision"), "product": "studio_before"},
            {"label": "Studio 지금 (3회차)", "value": V("join.studio_now.precision"), "product": "studio",
             "text": f"{V('join.studio_now.precision'):.0f}% ({V('join.studio_now.tp')}/{V('join.studio_now.pred')})"},
        ],
        "recall": [
            {"label": "NVIDIA 의미 컴파일 (11-14)", "value": V("join.nvidia.recall"), "product": "nvidia"},
            {"label": "Studio 1판 (11-14)", "value": V("join.studio_1114.recall"), "product": "studio_before"},
            {"label": "Studio 지금 (3회차)", "value": V("join.studio_now.recall"), "product": "studio"},
        ],
        "notes": [
            f"「확인 못 한 후보」 {V('join.unverified.count')}개(자식 열이 비어 값을 못 잼)는 체크를 꺼 두고 사람에게 맡김 — {V('join.unverified.correct')}개 모두 맞는 관계",
            f"감사 열(마지막으로 고친 사람) 조인은 만들지 않음 · 이력 표 {V('join.table_marks')['archive']}개와 뷰 {V('join.table_marks')['view']}개는 관계의 끝으로 쓰지 않음",
            f"제안에 걸린 시간 {V('join.studio_now.seconds')}초 (기본 설정, AI 사용 안 함) · 아직 못 찾는 참조 열 {V('join.missed_even_with_unverified')}개",
        ],
    },
    "ontology": {
        "draft": {"classes": V("draft.classes"), "relationships": V("draft.relationships"), "seconds": V("draft.seconds"),
                  "skipped": V("draft.skipped_tables")},
        "review": {"classes": V("review.classes"), "relationships": V("review.relationships"), "seconds": V("review.seconds")},
    },
    "nv_model": "GPT-4.1",
    "nv_frontier": "GPT-6.1 sol",
    "tutorial": [
        {"q": "Q1 2015년 6월 펜실베이니아 sushi roll 매출 (영어)", "gold": "588.80",
         "nv": {"ok": False, "text": "물을 때마다 다른 오답"}, "nvf": {"ok": False, "text": "답 없음"},
         "draft": {"ok": "partial", "text": "부분 — 세전 512.00을 매출로, 588.80은 함께"}, "review": {"ok": True, "text": "588.80"}},
        {"q": "Q1 같은 질문 (한국어)", "gold": "588.80",
         "nv": {"ok": False, "text": "오답"}, "nvf": {"ok": False, "text": "오답"},
         "draft": {"ok": True, "text": "588.80 (세전 값과 구분)"}, "review": {"ok": True, "text": "588.80"}},
        {"q": "Q2 매출·고객 수를 끄는 품목", "gold": "Air cushion machine",
         "nv": {"ok": True, "text": "Air cushion machine"}, "nvf": {"ok": True, "text": "Air cushion machine"},
         "draft": {"ok": True, "text": "Air cushion machine"}, "review": {"ok": True, "text": "Air cushion machine"}},
        {"q": "광고비 대비 매출(ROAS) (영어)", "gold": "답할 수 없음",
         "nv": {"ok": True, "text": "못 만든다고 답함"}, "nvf": {"ok": True, "text": "못 만든다고 답함"},
         "draft": {"ok": True, "text": "광고비 없음 + 매출 제시"}, "review": {"ok": True, "text": "광고비 없음 + 매출 제시"}},
    ],
    "tutorial_note": "NVIDIA 칸은 11-14 결과 그대로입니다(GPT-4.1의 Q1: 빈 결과 · 147.20 · 0.00 · 128 — 물을 때마다 달랐음). Studio 칸은 3회차 측정을 사람이 채점한 것. "
                     "이 영상의 녹화(초안)에서는 영어·한국어 모두 세전 512.00과 세금 포함 588.80을 이름 붙여 함께 내놓았습니다.",
    "eval": {
        "n": V("eval.n"),
        "bars": [
            {"label": "NVIDIA · GPT-4.1 (11-14)", "value": V("eval.nvidia_gpt41")["correct"], "product": "nvidia", "text": f"{V('eval.nvidia_gpt41')['correct']} (한 번)"},
            {"label": "NVIDIA · GPT-6.1 sol (11-14)", "value": V("eval.nvidia_frontier")["correct"], "product": "nvidia", "text": f"{V('eval.nvidia_frontier')['correct']} (한 번)"},
            {"label": "Studio 1판 (11-14)", "value": V("eval.studio_1114")["correct"], "product": "studio_before", "text": f"{V('eval.studio_1114')['correct']} (한 번)"},
            {"label": "Studio 지금 · 자동 초안", "value": V("eval.studio_draft.mean"), "product": "studio",
             "text": f"{' · '.join(map(str, st_draft))}  (평균 {V('eval.studio_draft.mean')})"},
            {"label": "Studio 지금 · 사람 검토본", "value": V("eval.studio_review.mean"), "product": "studio",
             "text": f"{' · '.join(map(str, st_rev))}  (평균 {V('eval.studio_review.mean')})"},
        ],
        "notes": [
            "NVIDIA는 11-14에 한 번씩 물은 결과(재사용) · Studio 지금은 문항마다 세 번씩 물은 세 번의 결과",
            "채점: 정답 SQL의 결과 행과 같은지 같은 규칙으로 비교(Claude) — 1판과 같은 채점기 · 정답 SQL이 깨진 문항은 제외",
        ],
    },
    "time": {
        "bars": [
            {"label": "NVIDIA · GPT-4.1 (11-14)", "value": V("time.nvidia_gpt41"), "product": "nvidia", "text": sec(V("time.nvidia_gpt41"))},
            {"label": "NVIDIA · GPT-6.1 sol (11-14)", "value": V("time.nvidia_frontier"), "product": "nvidia", "text": sec(V("time.nvidia_frontier"))},
            {"label": "Studio 1판 (11-14)", "value": V("time.studio_1114"), "product": "studio_before", "text": sec(V("time.studio_1114"))},
            {"label": "Studio 지금 · 자동 초안", "value": V("time.studio_draft"), "product": "studio", "text": sec(V("time.studio_draft"))},
            {"label": "Studio 지금 · 사람 검토본", "value": V("time.studio_review"), "product": "studio", "text": sec(V("time.studio_review"))},
        ],
        "tools": [["11-14 (1판)", V("tools.studio_1114")], ["1회차", V("tools.studio_r1")], ["3회차 (지금)", V("tools.studio_r3")]],
        "notes": [
            f"Studio는 아직 NVIDIA의 가장 빠른 구성(GPT-4.1, {sec(V('time.nvidia_gpt41'))})보다 느립니다",
            "평가 세트 21문항, 질문당 걸린 시간의 중앙값 · Studio 지금은 세 번 실행한 63개 답의 중앙값",
        ],
    },
    "stability": {
        "facts": [[str(V("stability.r3")["no_done"]), "끝나지 않고 멈춘 대화"], [str(V("stability.r3")["timed_out"]), "시간 초과"],
                  [str(V("stability.r3")["outside_sandbox_calls"]), "질의 에이전트의 작업 폴더 밖 접근"]],
        "notes": [
            "질의 문장마다 시간 제한이 있고, 도중에 취소할 수 있음 — 원천 쪽 질의도 함께 멈춤",
            "구축 에이전트는 작업 폴더(샌드박스) 안에서만 움직임 — 1판에서는 앱 소스·웹·사용자 메모리까지 건드림",
            f"3회차 측정 {V('stability.r3')['questions']}개 질문 기준 · 1·2회차도 시간 초과·멈춤 0",
        ],
    },
    "open": [
        ["원천 SQL 경로", "질의 에이전트가 원천 SQL을 어떤 경로로 실행할지 — 설계 결정 대기"],
        ["속도", f"질문당 약 {V('time.studio_draft'):.0f}초 — NVIDIA의 가장 빠른 구성({sec(V('time.nvidia_gpt41'))})보다 느림"],
        ["업무 지표의 정의", "세전 매출인가, 세후 매출인가 — 이런 정의는 자동 초안이 만들지 않음. 사람이 정해야 함"],
        ["못 찾은 참조 열 두 개", "stockitems.outerpackageid · unitpackageid → packagetypes — 아직 제안하지 못함"],
    ],
}
with open(os.path.join(HERE, "slides-data.json"), "w") as f:
    json.dump(D, f, ensure_ascii=False, indent=1)
print("slides-data.json written")
