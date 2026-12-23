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
- 영어 모드(`ONTOLOGICAL_STUDIO_LANG=en` 워커, `run_e2e.js … --lang en`, 만들기 없이) 9/9 단계 통과. 추천 4개를 16초에 영어로 받음(Late Shipment Desk · Supplier PO Hold Console · Claim to Customer Tracer · Supplier Risk Scorecard). 머리 · 카드 · 상세 · 단추가 모두 영어이고, 요청 문장도 영어(@Shipment @PurchaseOrder @Supplier 칩). 카드 표지가 「1 questions」로 보여 「Questions: 1」 · 「Commands: 2」 꼴로 고침. 워커를 다시 띄운 뒤에는 저장된 추천이 곧바로 보임(기다림 0초 · 에이전트 다시 안 돎) — 사진 `e2e/after-en/01-ideas-running.png`(첫 실행) · `02-first-idea-default.png` · `03-second-idea.png`(다시 띄운 뒤), 결과 `result-first-run.json` · `result.json`.
- 그림: design.md 의 classDiagram · sequenceDiagram 두 장을 렌더해 직접 봄(중괄호 · `#` 때문에 깨진 줄을 고침).
- 시험하지 않은 것: 영어 모드로 앱을 실제로 만드는 것, Codex 로 추천, Electron 창 · 설치 꾸러미 · Windows. 에이전트가 쓴 앱의 「긴급 처리」를 실제로 눌러 실행하는 것은 시험 단계에 넣지 않음.

### 독립 검증(spec-check)에서 고친 것

- B2-1(❌): 지문에 넣는 클래스 속성을 그래프의 예시 노드 하나가 가진 키에서 뽑고 있었다. 그래서 데이터만 바뀌어도(노드마다 속성이 다르거나 0건 → N건) 에이전트를 다시 부를 수 있었다. 지문은 이제 모델 정의(`/api/schemas`)의 속성만 쓰고, 그래프의 실제 키는 프롬프트에만 넣는다. 시험 「데이터만 바뀌면(건수 · 예시 노드의 키) 다시 묻지 않는다」를 더했다 — 옛 코드에서는 이 시험이 실패한다(다시 돌아 'running'). `npm test` 27/27.
- 함께 고친 것(⚠️): `.ideas.json` 을 임시 파일 → 이름 바꾸기로 쓴다. proposal 의 저장 위치 · 카드 표시 문구를 실제에 맞춤. 스펙의 「도구를 쓰지 않는다」를 「파일을 바꾸거나 Studio 를 부르지 못한다(Claude Code 는 도구 없이, Codex 는 읽기 전용)」로 고치고, 시나리오(데이터만 바뀌면 · 에이전트 없음 · 시간 초과 · 클래스 없는 모델 · og-api 403)를 더함. design 에 「프로젝트마다 워커 하나」 전제 · PII 범위 · 횟수 상한 없음을 적음.
- 시험에 없는 것: 에이전트를 찾지 못함 · 5분 시간 초과 길(스펙 시나리오만 있음).
- 두 번째 검증(15:50): 고칠 것 0 · 물을 것 1 — 서버 모드에서 「다시 추천」의 사람별 · 회사별 횟수 상한. 결정: 추천안 (가) 지금은 두고, 서버 모드에서 비용이 문제가 되면 쿨다운을 더한다(design 「위험」). 되돌리기 쉬운 일이라 이대로 진행하고 승인 요청 A-1223-01 로 올림.

### 겪은 일

- 처음에 다른 작업 트리의 `runtime` 을 `cp -cR` 로 복사했는데, 그것이 공용 `.oqf-shared/runtime-0.1.4` 를 가리키는 링크였다. 그래서 `build-studio.sh` 가 공용 runtime 의 studio · frontend 를 main 코드로 다시 빌드했다(그때 그 runtime 을 쓰는 프로세스는 없었음). 이 작업 트리에는 공용 runtime 의 진짜 사본을 따로 두었다. 공용 runtime 은 0.1.4(9732c9a)를 임시 작업 트리로 꺼내 `build-studio.sh` 로 다시 빌드해 되돌렸다(끝 코드 0 · bin · frontend · kinetic · pg · portal · studio 모두 있음 · 479M). 그 0.1.4 기준인 kinetic-role-catalog · kinetic-studio-env 작업 트리는 overlay · patches 를 바꾸지 않아 영향이 없다.
- 검증 · 2026-12-23 15:44 · 단계 A+B · 고칠 것 1 · 물을 것 0 → 곧바로 구현하는 change — 계획 검토 없이: 고칠 것은 구현자가 고치고, 물을 것은 오케스트레이터가 사용자에게 (verify.md)
- 검증 · 2026-12-23 15:50 · 단계 A+B · 고칠 것 0 · 물을 것 1 → 곧바로 구현하는 change — 계획 검토 없이: 고칠 것은 구현자가 고치고, 물을 것은 오케스트레이터가 사용자에게 (verify.md)

## 영상

- 데모(실제 화면 · 실제 Claude Code · 대역 없음 — 창 없는 Studio 워커 · 예제 온톨로지 「공급망 운영 (예제)」 · 예제 ERP · WMS): https://youtu.be/Zcx39b6KWOw (2:46, 일부 공개). 변경 전(0.1.4) 화면은 `e2e/before/01-board-default.png` 사진으로 보여 주고, 이 작업 트리의 코드(1cc848d)로 녹화했다. 앱 빌더를 열면 「코드 앱」이 선택되어 있고, 단추에는 「코드로 앱 만들기 →」가 표시된다. 「✦ 추천 앱」이 「골든 퀘스천 3 · 골든 커맨드 4 · 클래스 7 기준」으로 22초 만에 앱 4개를 추천했다 — 지연 입고 긴급 처리판 · 협력사 발주 보류 콘솔 · 품질 클레임 고객 안내 · 협력사 리스크 지도. 첫 번째 추천으로 앱 이름과 요청(@Shipment @Supplier @PurchaseOrder 칩)이 채워졌고, 두 번째 카드로 바꿨다가 첫 번째로 돌아와 그대로 만들었다. 에이전트가 app.js · index.html · style.css를 작성해 134초(화면 표시 「133초 · 20단계」) 만에 app-42245aa4 「지연 입고 긴급 처리판」을 만들었다. 보고에 나온 「골든 퀘스천의 답」은 SHP-03 9일 통관 보류 PO-002 · SHP-02 7일 운송 중 PO-001(둘 다 Shenzhen Goldline PCB)이다. 만든 앱에서 SHP-03을 선택하고 골든 커맨드 「긴급 처리」를 누르자 승인 창(Shipment.expediteShipment · reason = 생산 차질 우려)이 열렸고, 계획(허용 1건 · 거부 0건 · 사람 승인 필요) → 승인 → 실행 성공(wms ✓ erp ✓) 후 표에는 「▲ 긴급 URGENT」가, 요약에는 「이미 긴급 1건」이 표시됐다. 대기 시간(추천 고르기 · 에이전트 작성)은 「⏩ 빨리 감기」 표시를 붙여 줄였다. 긴급 처리 부분은 첫 녹화에서 승인 창을 기다리는 선택자가 잘못되어 계획을 누르지 못했기 때문에, 같은 녹화 시계로 두 번째 세션을 열어(갤러리에서 같은 앱을 다시 엶) 이어서 찍었다.
- 구현 설명: https://youtu.be/rS_y_vcaB9g (3:15, 일부 공개). 문제(사용자 질문 + 고치기 전 사진) → 원인 세 가지 → 구성(화면 · main 턴 스크립트 · Studio 백엔드 · 에이전트를 새로 그림) → 흐름(sequence) → 새로 정한 사항(기본은 코드 앱 · 같은 CLI 에이전트 · 뜻은 에이전트가 정하고 코드는 모양만 · 지문은 모델 정의의 속성만 · 추천은 Studio 화면만 · 막히지 않음)과 선택하지 않은 안 → 독립 검증에서 수정한 사항(B2-1 → 옛 코드에서 실패하는 회귀 시험) → 실제 화면 사진(after 02 · 06) → 시험(`npm test` 27/27 · 화면 10/10 · 영어 9/9 · 데모의 긴급 처리 성공)과 시험하지 않은 사항 · 남은 사항(서버 모드 「다시 추천」 횟수 상한 없음 — 승인 요청) → 맺음.
- 원본 폴더: `pgpt-pro/demo/product/codeapp-default-ideas-demo-ko/` · `pgpt-pro/demo/explain/` (slug `codeapp-default-ideas-ko`)
- 데모 장면: `e2e/codeapp-default-ideas-demo-frame-01~05.webp`(01 추천을 고르는 중 · 기준 줄 · 02 첫 추천이 기본으로 채워짐 · 03 카드 상세 확대(화면 · 답하는 골든 퀘스천 · 실행하는 골든 커맨드) · 04 긴급 처리 실행 결과 성공 · 05 표에 URGENT · 「1건 긴급 처리를 실행했습니다.」)
- 녹화 환경: 워커 `src/server/worker.js`(`.oqf-shared/run-worker.sh`, 데이터 폴더는 녹화용 임시) · 헤드리스 Chromium 1280×720×1.5 · 내레이션은 로컬 Qwen3-TTS(안치윤 목소리 복제) · 문장은 codex astra로 다듬었다.
- 녹화 중 발견한 점(고친 코드 없음):
  - 만든 앱의 「방금 한 처리 취소」에는 에이전트가 실행 결과에서 계획 번호를 담는 칸의 이름을 추정해 넣었다. 코드 앱 안내(AGENTS.md)에 되돌리기용 번호 칸이 명시되어 있지 않기 때문이다. 에이전트 보고에도 「확인하지 못한 부분」으로 적혀 있으며, 녹화에서는 누르지 않았다(이 변경 범위 밖 — 코드 앱 안내를 보강할 거리).
  - 승인 창을 담는 `[data-testid="og-approve"]`는 크기가 0이라 Playwright가 hidden으로 판단한다. 시험에서는 `.og-act-card`를 기다려야 한다(제품 결함 아님).
  - 승인 창의 가로 위치가 계획 · 승인 · 실행 단계마다 조금씩 다르다(겉모양, 사소함).
  - 추천 이름은 실행할 때마다 조금씩 다르다(시험 때 「입고 지연 긴급 처리판」, 녹화 때 「지연 입고 긴급 처리판」). 뜻은 에이전트가 정하므로 예상한 동작이다.
  - 워커를 처음 실행할 때 로그에 「Embedding failed: HTTP Error 404」가 남는다(예제 온톨로지를 심을 때 임베딩 서버가 없음). 발행은 정상적으로 이루어진다.
- 제작 파일 삭제 · 2026-12-23 16:25 · 3곳 · 약 269MB (데모 폴더 `codeapp-default-ideas-demo-ko/` 134MB · explain 의 slug 파일 diagrams · extra · narration · preview · out · scripts 26MB · 녹화용 워커 데이터 · 임시 폴더 `/tmp/codeapp-ideas-video` 109MB)
