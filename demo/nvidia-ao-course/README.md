# AX School 「NVIDIA Auto Ontology 실습」 — 장별 영상 도구

2026-11-15. NVIDIA Auto Ontology 1.2.0(커밋 c447003)을 Docker 없이 띄우고 OpenAI `gpt-6.1-sol`을 연결해, README Quickstart(Wide World Importers)를
처음부터 따라 하며 찍은 화면으로 장별 영상 10편(0~8장 + 부록)을 만든다. 교재 원고는 홈페이지 작업 트리
`/Users/uengine/worktrees/site-nvidia-ao`(브랜치 feat/nvidia-auto-ontology-course)의 `tools/industry-docs/nvidia-auto-ontology/`.
**업로드·푸시는 하지 않았다** — `out/videos.json`(업로드 목록)과 `fill_videos.py`가 그다음 단계.

## 다시 만들기

```bash
bash run/start-course.sh                 # 앱 DB ao_course(새것), CONNECTION_STRINGS 비움, 모델 gpt-6.1-sol, 중계기 :3109
python3 rec_nv.py connect|compile|browse|chat [q…]|fix|certify|token   # NVIDIA 화면 → capture/nv/
python3 measure_chat.py <라벨>            # 질문 4개를 API 로(동시에) — measure/<라벨>.json (모델·추론 강도는 중계기 기록)
SHIM_REASONING_EFFORT=low bash run/start-course.sh shim   # 추론 강도 바꾸기(중계기만 다시)
python3 rec_mcp.py                       # Claude Code(따로 둔 설정 폴더 + 사내 Frentis) → /mcp OAuth → 도구 목록  capture/term/mcp-*
python3 rec_mcp2.py                      # 공식 MCP Python SDK 클라이언트(lab/mcp_client.py) OAuth → check_answerable · ask_question
python3 rec_api.py                       # API 토큰 · curl · lab/ask_api.py 스트림
python3 rec_setup.py                     # 1장 터미널(내렸다 다시 띄우기, PostgreSQL 은 그대로)
python3 export_imgs.py                   # 교재 그림 → 홈페이지 docs/nvidia-auto-ontology/img/*.webp
python3 build.py --frames <slug>         # 장면 확인 → capture/preview/<slug>/
python3 build.py <slug>|all              # 나레이션(안치윤, ElevenLabs) + 영상 → out/NN-<slug>.mp4 · .srt · .json · .jpg
python3 build.py --manifest              # out/videos.json(scripts/yt/upload.py 형식) · out/youtube.md
python3 fill_videos.py out/results.json  # 업로드 뒤: 교재 videos.json 에 ID 채우고 다시 빌드
bash run/stop-course.sh [keep-pg]        # 이 스크립트로 띄운 것만 내림
```

막힌 곳은 홈페이지 원고 옆 `issues.json`(`python3 add_issue.py '<json>'`)에 적고, `make_troubleshooting.py`가 부록을 만든다.

## 위치

| 무엇 | 위치 |
|---|---|
| 실행 데이터·비밀(0600) | `/Users/uengine/worktrees/nv-run/course/` (api-token.txt, browser-state.json, shim-calls.jsonl, 로그) |
| NVIDIA 클론 | `/Users/uengine/worktrees/nv-auto-ontology` (.env, 1.2.0) |
| Studio 장면 | `../nvidia-wwi-tutorial-v2/capture/studio` (2판 비교 영상에서 재사용) |
| 측정 | `measure/sol-default.json` · `sol-low.json` · `export-native.out`(컴파일 결과 내보내기) · `join-score-sol.json` |

## 함정

- tmux `-e PATH=…`는 새 셸의 PATH 를 바꾸지 않는다 → `term.py`가 세션마다 rc 파일을 쓴다. `;`는 `\;`로 보낸다.
- 녹화용 `claude` 래퍼가 PATH 앞의 자기 이름을 다시 부르면 무한 반복 → `run/claude-course.sh`가 진짜 claude 경로를 따로 찾는다.
  이 세션의 `CLAUDECODE`·`CLAUDE_CODE_*` 환경 변수(메시지 소켓 포함)를 물려주지 않게 지운다.
- 사내 Frentis 게이트웨이는 MCP 도구 호출 요청에 500 → 도구 호출 장면은 MCP Python SDK 클라이언트로.
- 채팅 완료 판정은 `button[aria-label="Stop generation"]`이 사라질 때(전송 단추는 늘 있다). 사용자 메뉴 단추는 `name="User menu"`.
