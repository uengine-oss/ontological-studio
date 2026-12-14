# 기록 — kinetic-studio-env

- 2026-12-13 · 원인: `src/main/kinetic.js` `start()` 가 실행기를 앱 프로세스 환경 + 예제 비밀 세 개로만 띄움. `studio.env` 는 Studio 백엔드에만 들어감.
  튜토리얼 「시스템」 장 팁(`demo/chapters/scripts/systems.json` — 「studio.env 에 `ERP_API_KEY=...`」)의 이름이 예제 `sample-erp` 비밀 이름과 같다는 것도 확인.
- 2026-12-13 · 수정: studio.env 를 실행기 환경에 넣되 `KINETIC_*` · `PYTHON*` · `PATH` · `DYLD_*` · `LD_*` 는 뺌. 예제 비밀 이름이 겹치면 사용자 값이 이기고
  예제 서비스도 같은 값으로 띄움. 로그에는 이름만.
- 2026-12-13 · 검증(spec-check 1회차): 서버 모드에서 studio.env 앱 키가 실행기로 새는 길 지적 → 서버 모드는 넘기지 않게 고침(0.1.4 동작 유지),
  design 에 시작 흐름 · 모듈 그림 · 배포 변화 없음, 스펙에 서버 모드 · WMS_BASIC 꼴 시나리오.
- 2026-12-13 · 검증 2회차: 서버 모드 문서에서 운영 빈틈 설명을 빼고 중립 표현으로. 3회차 통과 뒤 남은 주의(데스크톱에서 Studio 자신의 키도 넘어감)를 반영해
  `studio.env.example` 의 Studio 설정(에이전트 · LLM 키 · 패브릭 SQL 등)도 실행기에 넘기지 않게 함 — 예시 파일과 목록을 시험이 맞춰 봄.
- 2026-12-13 · 시험: `npm test` 25/25(새 6개). 화면 시험은 녹화 중인 화면을 피해 창 없는 워커(`src/server/worker.js`, 0.1.4 런타임 사본 · 데이터 폴더 따로 ·
  기본 포트 피함)와 헤드리스 Chromium 으로. 고치기 전 판은 같은 origin/main 코드(손대지 않은 작업 트리)로 같은 studio.env 를 넣어 띄움.

## 시험 증빙 (`specs/kinetic-runtime-env/e2e/`)

시험용 시스템 둘(`keyed_service.py` — X-API-Key 가 맞아야 200)을 띄워 Studio 로 등록하고 「시스템 등록」 화면에서 눌러 봤다.
`plan-svc` 는 `$PLAN_SVC_API_KEY`, `my-erp` 는 튜토리얼 팁과 같은 `$ERP_API_KEY`. 다시 만들기: `node run_e2e.js <Studio origin> <데이터 폴더> <그림 폴더> [--before]`.

| 폴더 · 파일 | 무엇 |
|---|---|
| `before/01-systems-grid.png` | 0.1.4 — 시스템 목록(예제 셋 + 시험용 둘) |
| `before/02-plan-svc-query.png` | 0.1.4 — `plan-svc` 「조회」 **HTTP 401**(실행기에 키 없음) |
| `before/03-plan-svc-connection-test.png` | 0.1.4 — 편집 › 연결 테스트 환경변수 줄 **「없음: PLAN_SVC_API_KEY」** |
| `before/04-my-erp-query.png` | 0.1.4 — `my-erp`($ERP_API_KEY) 「조회」 **HTTP 401**(실행기가 예제 키를 보냄) |
| `before/05-sample-erp-query.png` | 0.1.4 — 예제 `sample-erp` 「조회」 HTTP 200 |
| `after/01`~`05` | 고친 뒤 — `plan-svc` **200** · 연결 테스트 **「필요한 이름이 모두 있습니다」** · `my-erp` **200** · `sample-erp` **200** |
| `after/kinetic-process-env.txt` | 고친 뒤 실행기 프로세스 환경(값 가림) — 두 키 있음, `AGENT_BACKEND` 등 Studio 설정은 없음, `KINETIC_DB_URL` · `PYTHONPATH` 는 앱 값, studio.env 가 가리킨 `/tmp/oqf-should-not-be-used.db` 없음, 로그 줄(이름만) |
| `restart-1-running/` | 실행 중에 studio.env 의 `PLAN_SVC_API_KEY` 를 바꾸고 다시 시작하지 않음 — `plan-svc` **401**(실행기는 시작 때 값) |
| `restart-2-after-restart/` | 다시 시작한 뒤 — `plan-svc` **200** |
| `server-mode/kinetic-server-mode.txt` | 서버 모드 워커(`server: true`)로 같은 데이터 폴더를 띄움 — 로그 「서버 모드 — 넘기지 않음」, 실행기 환경에 `PLAN_SVC_API_KEY` 없음 |
| `wms-basic/wms-basic-format.txt` | `WMS_BASIC=abc`(콜론 없음)일 때 예제 WMS 인증 함수가 실행기가 보낼 값을 401 로 거절함 |
| `*/result.json` | 각 실행의 판정(고치기 전은 판정 없이 본 것만) |

## 확인하지 못한 것

- Electron 창 · macOS 패키지 · Windows CI 로는 돌리지 않았다(녹화 중인 화면을 피해 창 없는 워커만). 실행기를 띄우는 코드는 데스크톱 · 서버 모드 · MCP 백그라운드 워커가 같은 `runtime.js` 를 쓴다.
- 실제 회사 시스템 · 실습 업무 시스템(`LAB_REQUIRE_AUTH=1`)으로는 하지 않았다 — 실습 컨테이너는 바꾸지 않는 조건.
- 검증 · 2026-12-13 07:37 · 단계 A+B · 고칠 것 2 · 물을 것 1 → 곧바로 구현하는 change — 계획 검토 없이: 고칠 것은 구현자가 고치고, 물을 것은 오케스트레이터가 사용자에게 (verify.md)
- 검증 · 2026-12-13 07:43 · 단계 A+B · 고칠 것 1 · 물을 것 1 → 곧바로 구현하는 change — 계획 검토 없이: 고칠 것은 구현자가 고치고, 물을 것은 오케스트레이터가 사용자에게 (verify.md)
- 검증 · 2026-12-13 07:48 · 단계 A+B · 통과 (verify.md)
- 검증 · 2026-12-13 07:52 · 단계 A+B · 통과 (verify.md)

## 검수 요청

- 검수 요청 · 2026-12-13 07:54
