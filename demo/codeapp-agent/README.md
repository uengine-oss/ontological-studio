# 시연 영상 — 코드 앱 Agent: 만들고, 시험하고, 앱에서 부르기 (나레이션 없음)

`out/codeapp-agent.mp4` (2:04, 1920×1080, 자막을 입힘) · `out/captions.srt`

데스크톱 앱(Electron, 이 체크아웃의 runtime/)을 새 데이터 폴더(예제 온톨로지)로 띄워 화면을 그대로 녹화했다(ffmpeg x11grab, 실제 시간).
기다리는 구간(지시문 입력, Agent 의 답, 코딩 에이전트)만 빠르게 돌리고 「▶▶ N배 빠르게」 표시를 붙인다.

| 장면 | 화면 |
|---|---|
| 1 | 「온톨로지 앱」 갤러리 아래 Agent 목록 → 「＋ 새 Agent」: 협력사 위험 분석가 · `supplier-risk` · 지시문 · 입력 안내 → 저장 |
| 2 | 열어서 「시험」(Shenzhen Goldline PCB) — 조회 단계와 답이 생성되는 대로(og.agent 스트림, 채팅과 같은 마크다운), 도구 수 |
| 3 | 코드 앱: 「@Supplier 목록 … 「위험 분석」 버튼 → 협력사 위험 분석가 Agent」 → Claude Code 가 앱을 쓴다 |
| 4 | 앱에서 협력사를 고르고 「위험 분석」 — 앱 안에 답이 생성되는 대로 (`agent(AGENT_ID, input, { onText, onEvent })`) |
| 5 | 앱 코드의 `agent(…)` 한 줄 — 지시문은 앱에 없다 |
| 6 | 「사용 이력」 — 시험과 앱의 호출(앱 id), 요청·답 앞부분(마크다운)·걸린 시간 |

## 다시 만들기

```bash
cd demo/codeapp-agent
DEMO_USER_DATA=<새 빈 폴더> bash record.sh     # Xvfb(1920×1080) + 녹화, 장면마다 검증 — 실패하면 capture/FAIL-*.png (약 5분)
python3 build_video.py                         # capture/raw.mp4 + timeline.json → out/
```

`npm run build:runtime`(적어도 `bash scripts/build-frontend.sh`)이 최신이어야 한다. 코딩 에이전트·Agent 는 실제 Claude Code 로 돈다(비용이 든다).
