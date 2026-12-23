## 구현과 시험

2026-12-23 · 앱 빌더(「📊 앱 빌더」 → 「말로 만드는 온톨로지 앱」)는 종류 기본값이 대시보드였고, 화면을 열 때마다 대시보드로 돌아갔다. 그래서 그냥 「앱 만들기」를 누르면 늘 대시보드 앱이 나왔다(고치기 전 사진 `specs/codeapp-default-ideas/e2e/before/01-board-default.png` — 0.1.4 화면). 이번에 기본을 코드 앱으로 바꾸고, 코드 앱 위에 「✦ 추천 앱」을 붙였다.

- 추천: 코드 앱을 쓰는 것과 같은 CLI 에이전트(이 맥에서는 Claude Code)가 모델 하나의 목적, 골든 퀘스천, 골든 커맨드, 그 모델의 액션(골든 커맨드 포함), 클래스와 관계를 읽고 앱 3~4개를 낸다. 어떤 앱을 낼지는 에이전트가 정한다. 코드는 모양만 지킨다: 최대 4개, 번호로 가리킨 질문 · 명령을 모델의 문장으로 바꾸고, 모델에 없는 클래스는 뺀다. 추천하는 동안 에이전트는 도구를 쓰지 않는다(`--tools ""`, 세션 남기지 않음).
- 저장: `<프로젝트>/codeapps/.ideas.json` 에 모델마다 저장한다. 목적 · 질문 · 명령 · 클래스와 속성 · 관계 · 액션 · 화면 언어의 지문이 같으면 다시 묻지 않는다. 건수와 예시 값은 지문에 넣지 않는다. 실패한 까닭도 저장해서 같은 모델이면 저절로 다시 돌지 않는다(「↻ 다시 추천」으로 다시 묻는다).
- 첫 추천이 기본: 요청 칸이 비어 있으면 첫 카드를 골라 이름과 요청(@클래스 칩)을 채운다. 그대로 「코드로 앱 만들기 →」를 누르면 아이디어가 `.app.json` 의 `idea` 로 남고, 첫 턴 요청에 「고른 앱 아이디어」 절(답할 골든 퀘스천 · 실행할 골든 커맨드, 사람 요청이 다르면 사람 요청을 따름)이 들어간다.
- 권한: `/codeapps/api/ideas` 는 Studio 화면만 부를 수 있다. 앱(Origin null)과 og-api 도구는 403 을 받는다.

### 시험(12-23)

- 단위 · HTTP: `test/codeapp-ideas.test.js` 7건. 가짜 CLI 와 가짜 Studio 백엔드를 쓰고, web.js · codeapps.js · code_app_turn.py 는 실제 코드다. `npm test` 26/26 통과(기존 19 + 새 7) — 출력 `specs/codeapp-default-ideas/e2e/results/npm-test.txt`.
- 실제 화면: 이 작업 트리 코드로 창 없는 워커(`src/server/worker.js`, `.oqf-shared/run-worker.sh`)를 띄우고 헤드리스 Chromium(1280×860×1.5)으로 `e2e/run_e2e.js <웹> <폴더> --make` 를 돌렸다. 실제 Claude Code 로 10/10 단계 통과 — `specs/codeapp-default-ideas/e2e/after/result.json`.
  - 예제 「공급망 운영 (예제)」(골든 퀘스천 3 · 골든 커맨드 4 · 클래스 7 · 액션 3). 추천 4개를 20~22초에 받음: 입고 지연 긴급 처리판 · 협력사 발주 보류 관리 · 클레임 고객 안내 센터 · 협력사 리스크 대시보드(두 번째 실행 — 첫 실행은 이름이 조금 달랐다).
  - 첫 추천 「입고 지연 긴급 처리판」(질문 1 · 명령 2)이 기본으로 채워짐(칩 @Shipment @PurchaseOrder @Supplier). 둘째 카드 · 직접 쓰기 · 대시보드 전환(추천 숨김)을 확인함.
  - 그대로 만들기: 124초 만에 app.js · index.html · style.css 를 씀. 미리보기에 골든 퀘스천의 답이 보임(SHP-03 9일 PO-002 $41,000 · SHP-02 7일 PO-001 $82,000, 둘 다 Shenzhen Goldline PCB). 골든 커맨드 「긴급 처리」(Shipment.expediteShipment) 단추가 있고 사유 기본값은 「생산 차질 우려」. 에이전트 보고에 「골든 퀘스천 답」 절이 따로 있음.
  - 사진 `e2e/after/01-ideas-running.png`(고르는 중 · 기준) · `02-first-idea-default.png`(첫 추천 채움) · `03-second-idea.png` · `04-agent-writing.png` · `05-app-made.png` · `06-app-preview.png`.
- 그림: design.md 의 classDiagram · sequenceDiagram 두 장을 렌더해 직접 봄(중괄호 · `#` 때문에 깨진 줄을 고침).
- 시험하지 않은 것: 영어 모드 화면, Codex 로 추천, Electron 창 · 설치 꾸러미 · Windows. 에이전트가 쓴 앱의 「긴급 처리」를 실제로 눌러 실행하는 것은 시험 단계에 넣지 않음.

### 겪은 일

- 처음에 다른 작업 트리의 `runtime` 을 `cp -cR` 로 복사했는데, 그것이 공용 `.oqf-shared/runtime-0.1.4` 를 가리키는 링크였다. 그래서 `build-studio.sh` 가 공용 runtime 의 studio · frontend 를 main 코드로 다시 빌드했다(그때 그 runtime 을 쓰는 프로세스는 없었음). 이 작업 트리에는 공용 runtime 의 진짜 사본을 따로 두었다. 공용 runtime 은 0.1.4(9732c9a)를 임시 작업 트리로 꺼내 `build-studio.sh` 로 다시 빌드해 되돌렸다(끝 코드 0 · bin · frontend · kinetic · pg · portal · studio 모두 있음 · 479M). 그 0.1.4 기준인 kinetic-role-catalog · kinetic-studio-env 작업 트리는 overlay · patches 를 바꾸지 않아 영향이 없다.
