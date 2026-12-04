#!/usr/bin/env python3
"""capture/timeline.json → narration.json (+ caption_forms.json): the narration, written by Fable in two passes.

    python3 write_narration.py            # draft (narration.draft.json) → polish (narration.json)
    python3 write_narration.py --polish   # only the polish pass, on the existing draft (e.g. after editing it)

1 draft  — Fable 5.1 writes one paragraph per scene from what the scene shows (timeline `shows`), what the
           screens really said (timeline `facts`) and how long the scene's footage is, so the voice fits the picture.
2 polish — Fable 5.1 again, as an editor (윤문): spoken Korean that reads well aloud, no repetition between scenes,
           every number and name checked against the facts, the same length budget.
The narration is read by TTS (ElevenLabs): codes and Latin letters are written the way they are read
(L00011 → 엘 공공공일일). caption_forms.json maps those spoken forms back to the written ones for the captions.
Runs the Claude Code CLI (`claude -p --model claude-fable-5-1`) — no API key here.
"""
import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "capture")
MODEL = "claude-fable-5-1"
CHARS_PER_SEC = 6.2   # ElevenLabs multilingual v2, 안치윤 voice, Korean — measured on the earlier demos


def scene_lengths(tl):
    """seconds each scene's footage takes once the fast stretches are sped up (before fitting to the voice)"""
    out = {}
    for s in tl["scenes"]:
        a, b, total = s["from"], s["to"], 0.0
        t = a
        for f in sorted(tl["fast"], key=lambda x: x["from"]):
            x, y = max(f["from"], a), min(f["to"], b)
            if y <= x:
                continue
            total += (x - t) + (y - x) / f["speed"]
            t = y
        total += b - t
        out[s["scene"]] = round(total, 1)
    return out


def fable(prompt):
    r = subprocess.run(["claude", "-p", "--model", MODEL, "--output-format", "text"], input=prompt, text=True,
                       capture_output=True, cwd=HERE, timeout=900)
    if r.returncode:
        sys.exit(f"claude -p failed: {r.stderr[-800:]}")
    m = re.search(r"\{.*\}", r.stdout, re.S)
    if not m:
        sys.exit(f"no JSON in Fable's answer:\n{r.stdout[-1500:]}")
    return json.loads(m.group(0))


COMMON = """형식 규칙 (TTS 로 읽힌다):
- 존댓말 「~합니다/~입니다」체. 한 문장은 40자 안팎으로 짧게, 문장마다 마침표.
- 영문 약어·코드·숫자는 읽는 소리대로 한글로 쓴다. 예: L00011 → 엘 공공공일일, LOS → 엘오에스, TTS → 티티에스,
  DDM-0026-RDM01 → 쓰지 않는다(장비 이름은 「동대문구국사 장비」처럼 풀어 말한다), 2,917명 → 이천구백십칠 명, 40초 → 사십 초.
  Agent → 에이전트, Claude Code → 클로드 코드, Platform → 플랫폼.
- 괄호·따옴표·화살표·기호를 쓰지 않는다. 화면의 버튼 이름은 그대로 말한다(오류 분석, 조치 계획, 계획 보기).
- 사실(facts)에 없는 숫자·이름·결과를 지어내지 않는다.
- caption_forms 에는 네가 소리대로 바꿔 쓴 표기 → 자막에 보일 원래 표기를 모두 적는다(긴 것부터).

출력은 JSON 하나만: {"scenes": [{"scene": 1, "title": "...", "text": "..."}, ...], "caption_forms": {"엘 공공공일일": "L00011", ...}}"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--polish", action="store_true", help="only the polish pass, on narration.draft.json")
    a = ap.parse_args()
    tl = json.load(open(os.path.join(CAP, "timeline.json")))
    lengths = scene_lengths(tl)
    scenes = [{"scene": s["scene"], "title": s["title"], "shows": s["shows"], "footage_sec": lengths[s["scene"]],
               "max_chars": int(max(lengths[s["scene"]], 6) * CHARS_PER_SEC)} for s in tl["scenes"]]
    facts = {k: (v[:1800] if isinstance(v, str) else v) for k, v in tl["facts"].items()}
    brief = json.dumps({"scenes": scenes, "facts": facts}, ensure_ascii=False, indent=1)
    draft_path = os.path.join(HERE, "narration.draft.json")

    if not a.polish:
        draft = fable(f"""너는 B2B 소프트웨어 시연 영상의 한국어 나레이션 작가다.
영상: Ontological Studio 에서 통신 장애 탐지용 에이전트 두 개(오류 감지 에이전트, 조치 에이전트)를 만들고,
실시간 장비 로그를 보는 코드 앱에 붙인 뒤, 실제로 들어온 선로 절단 경보를 오류 감지 에이전트가 분석하고
조치 에이전트가 장애 티켓 접수 액션을 계획해 사람이 승인·실행하기까지의 실제 화면 녹화다.
보는 사람: 통신망 운영·장애 대응 담당자와 그 팀장. 이 기능이 무엇이고 왜 쓸모 있는지 알게 하는 것이 목적이다.
핵심 메시지: 판단(오류 감지)과 실행(조치)을 두 에이전트로 나눈다. 에이전트는 계획까지만, 실행은 사람이 승인한다.
에이전트 정의(지시문)는 앱이 아니라 프로젝트에 있어 여러 앱이 같이 쓴다. 숫자는 온톨로지로 원천 데이터를 실제 조회한 값이다.

아래 scenes 는 장면마다 화면에 보이는 것(shows)과 화면 길이(footage_sec)다. 장면마다 나레이션 한 단락을 쓴다.
- 길이: max_chars 를 넘지 않는다(공백 포함). 화면이 짧으면 한두 문장이면 된다.
- 화면에 보이는 것을 설명하되 화면을 그대로 읽지 말고, 왜 중요한지 한마디를 곁들인다.
- 1장면은 무엇을 보여 줄지 소개, 마지막 장면은 정리.

{COMMON}

자료:
{brief}""")
        json.dump(draft, open(draft_path, "w"), ensure_ascii=False, indent=1)
        print(f"draft → {draft_path}")
    draft = json.load(open(draft_path))

    final = fable(f"""너는 한국어 방송 원고 교정·윤문 편집자다. 아래 시연 영상 나레이션 초안을 윤문한다.
- 귀로 들었을 때 자연스럽게: 번역투·명사 나열·중복 표현을 고치고, 장면 사이 같은 말이 되풀이되지 않게 한다.
- 장면 흐름이 이어지게 접속을 다듬되, 장면마다 max_chars 를 넘지 않는다(줄이는 것은 괜찮다).
- 모든 숫자·이름·결과를 facts 와 대조한다. facts 와 다르거나 facts 에 없는 내용은 고치거나 뺀다.
- 과장(혁신적, 완벽하게 등)을 뺀다.

{COMMON}

자료:
{brief}

초안:
{json.dumps(draft, ensure_ascii=False, indent=1)}""")
    json.dump(sorted(final["scenes"], key=lambda s: s["scene"]), open(os.path.join(HERE, "narration.json"), "w"), ensure_ascii=False, indent=1)
    forms = dict(sorted({**draft.get("caption_forms", {}), **final.get("caption_forms", {})}.items(), key=lambda kv: -len(kv[0])))
    json.dump(forms, open(os.path.join(HERE, "caption_forms.json"), "w"), ensure_ascii=False, indent=1)
    for s in sorted(final["scenes"], key=lambda s: s["scene"]):
        budget = next(x["max_chars"] for x in scenes if x["scene"] == s["scene"])
        print(f"{s['scene']:>2} {len(s['text']):>4}/{budget:<4} {s['text']}")


if __name__ == "__main__":
    main()
