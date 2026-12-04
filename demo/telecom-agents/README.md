# 시연 영상 — 통신 장애 탐지: 오류 감지 에이전트 · 조치 에이전트

`out/ontological-studio-통신-장애-Agent.mp4` (2분 47초, 나레이션 · 자막을 입힘) · `out/captions.srt`

프로젝트 「통신 장애 탐지」(GIS 선로 · NMS 장비 · OSS 회선 · FM 경보 · TTS 장애 티켓)에서 Agent 두 개를 만들고, 실시간 로그를 보는 코드 앱에 붙인다.
실제로 들어온 선로 절단 경보를 **오류 감지 에이전트**(질의)가 판정하고, **조치 에이전트**(액션 계획)가 장애 티켓 접수를 계획한다. 실행은 사람이 승인 창에서 한다.
화면은 실제 녹화다. 경보는 데이터셋의 로그 생성기가 원천 DB(MariaDB `src_fm`)에 넣고, 티켓은 액션이 TTS(PostgreSQL `src_tts`)에 기록한다.

| # | 장면 | 화면 |
|---|---|---|
| 1–2 | 소개 · 실시간 앱 | 코드 앱 「선로·장비 실시간 현황」 — 지도, 미해소 알람, 5초마다 갱신되는 실시간 로그 |
| 3 | 오류 감지 에이전트 | 「＋ 새 Agent」 `fault-detector` · 질의 — 같은 선로·장비 경보를 묶어 원인 · 영향(회선 · 가입자 · 이중화) · 기존 티켓 판정 |
| 4 | 조치 에이전트 | `fault-responder` · 액션 계획 — 선로 절단 → `reportCableCut`, 카드 고장 → `reportCardFailure`, 열린 티켓이 있으면 출동 작업지시 |
| 5 | 앱에 연결 | 코드 앱에 말로: 경보 행마다 「오류 분석」, 판정 뒤 「조치 계획」, 「계획 보기」 → Claude Code 가 앱을 고친다 |
| 6 | 장애 발생 | 생성기에 `FIBER_CUT` 주입 → 양 끝 장비 LOS(치명) · APS 절체 경보가 몇 초 만에 앱에, 알림 |
| 7–8 | 오류 분석 | 오류 감지 에이전트의 판정이 서랍에 생성되는 대로 — 근거 경보 표, 영향, 권하는 조치 |
| 9–10 | 조치 | 조치 에이전트의 계획 → 「계획 보기」 승인 창 → 사람이 「실행」 → TTS 에 선로 절단 티켓 |
| 11–12 | 사용 이력 · 정리 | 두 Agent 의 실행이 앱 id 와 함께 |

## 다시 만들기

```bash
cd demo/telecom-agents
bash prepare.sh <기준 폴더>                      # 서버 데이터에서 「통신 장애 탐지」(p-69c1d4)를 복사 + FABRIC_BRIDGE_SQL=true
DEMO_BASE=<기준 폴더> DEMO_USER_DATA=<새 폴더> bash record.sh   # Xvfb + 녹화, 장면마다 검증 — 실패하면 capture/FAIL-*.png (약 6분)
python3 write_narration.py                       # Fable 5.1 초안(narration.draft.json) → 윤문(narration.json, caption_forms.json)
python3 gen_narration_elevenlabs.py --script narration.json --out-dir narration   # 안치윤 (키: ~/.config/ontological-demo/elevenlabs.env)
python3 build_video.py                           # 장면마다 나레이션 길이에 맞춰(기다림은 빠르게, 목소리의 1.5배까지는 제 속도, 짧으면 마지막 화면 유지) → out/
```

- 필요한 것: 통신 데이터셋 서비스(`~/dataset`, `telecom-api@{inventory,faults,ops}` · MariaDB :3306 · PostgreSQL :5432), `npm run build:runtime`(적어도 `scripts/build-frontend.sh`).
- **원천이 바뀐다**: 녹화마다 장애 1건(경보)과 실제 장애 티켓 1건이 생긴다. 생성기는 녹화 뒤에도 돌다가 장애가 해제된 뒤 스스로 멈춘다(`--run-minutes 45`).
  같은 선로를 다시 쓰면 앞 녹화의 경보가 판정에 섞이니 `DEMO_CABLE=<티켓 없는 선로>` 로 바꾼다.
- 코딩 에이전트 · Agent 는 실제 Claude Code 로 돈다(비용이 든다). `AlarmEvent` 는 `mindsdb.v_fm_alarm` 뷰라 `FABRIC_BRIDGE_SQL=true` 가 없으면 경보를 못 읽는다(501).
