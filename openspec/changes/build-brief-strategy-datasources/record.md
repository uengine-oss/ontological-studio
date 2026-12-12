# 기록 — build-brief-strategy-datasources

- 2026-12-13 · 재현: 0.1.4 런타임 · 화면 그대로(창 없는 워커, 따로 둔 데이터 폴더)에 실습 원천 9개(Oracle 5 · PostgreSQL 2 · MySQL 2, 읽기 전용 계정)를 데이터소스로 등록하고 브리프에서 데이터소스 칩만 한 번씩 눌렀다. 문서 3개와 함께면 「문서 기반 (인스턴스 적재) — 바인딩할 데이터소스가 없습니다」, 문서 없이는 권장 카드가 아예 없다(튜토리얼 이슈 I-04 그대로).
- 원인: 패브릭 데이터소스는 스키마가 늘 하나(데이터소스와 같은 이름)인데 브리프가 그 스키마 칩을 따로 눌러야 (데이터소스, 스키마) 짝을 만들고, 3단계 권장 요청은 그 짝의 첫째만 보냈다. 백엔드 권장 API 도 데이터소스 하나만 받았다. 구축 프롬프트는 데이터소스 이름을 그대로 써서 구축은 됐다.
- 고침: `patches/studio-frontend/0024-build-brief-strategy-sees-every-datasource.patch`(하나뿐인 스키마 함께 고르기 · 고른 데이터소스 모두 보내기 · 카드에 「대상 데이터소스 N개」 · 늦게 온 답 막기 · 빈 스키마 목록 문구), `patches/studio-backend/0018-build-strategy-recommend-takes-every-datasource.patch`(`datasource`·`schema` 여러 번 · 스키마마다 시계열 검사 · `inputs` 에 본 것). 판단 표는 그대로.
- 그 밖: `src/renderer/i18n/ko-en.json` 5줄, `scripts/e2e-brief-strategy.js`(새 화면 검사), `scripts/e2e.js`(스키마 칩이 이미 골라졌으면 누르지 않음), `docs/DEVELOPMENT.ko.md`, 시험 `test/backend-build-strategy.test.js` + `test/backend/build_strategy_targets_check.py`.
- 시험: `npm test` 21/21(새 것: 파이썬 검사 21/21 · 영어 사전 1). 화면 검사(`node scripts/e2e-brief-strategy.js`) — 데이터소스만 9개 7/7, 문서 + 데이터소스 9개 7/7(검증 지적 반영 뒤 다시), 영어 모드 8/8.
- 2026-12-13 · 검증(spec-check) 1차 「고칠 것 1」(design 에 classDiagram · 배포 없음) + 주의 몇 가지 → 반영: design 에 classDiagram · 배포 절, 시계열 검사를 `build_strategy.timeseries_over_targets` 하나로 모아 API 와 구축 에이전트 도구가 같이 씀(도구는 카탈로그 오류를 이제 까닭으로 — 예전엔 도구 전체 error), 카탈로그 읽기 최대 20, 스키마 목록 빈 결과는 실패로 적고 다시 고르면 다시 읽음, 스펙에 실패 · 불러온 브리프 · 상한 · 오류 시나리오와 `inputs.targets` · 짝 정리 규칙, 서버 모드 범위(프로젝트 워커) 한 줄. 2차 검증은 통과, 남은 주의(상한을 넘을 때 문구 · 빈 이름 규칙 문장 · 권장 실패 시나리오 · 빼는 클릭의 다시 읽기)도 반영. 3차 검증도 통과 — 주의 셋 반영(요약 문구를 「… 충족하는 것이 없습니다」로 넓힘 · 2xx 가 아닌 권장 응답은 카드 감춤 · 스키마 목록 두 번 읽기는 design 에 까닭).
- 화면으로 돌려 보지 않은 시나리오(코드 · 단위 검사로만): 스키마 목록 읽기 실패 뒤 다시 읽기, 불러온 브리프, 늦게 온 답(9개를 빠르게 고른 실행에서 요청 20번 중 마지막 답이 카드에 남는 것으로 간접 확인).
- 시험 환경: 이 change 의 작업 트리에서 `src/server/worker.js` 를 창 없이 띄움(포트는 기본값을 피한 임시 포트), 런타임은 배포된 0.1.4 앱의 runtime 복사본에 백엔드 패치 두 파일만 바꿔 넣음, 화면은 `ONTOLOGY_STUDIO_SRC=sources/ontology-studio FRONTEND_OUT=… bash scripts/build-frontend.sh`(스냅숏 원천 + 모든 패치가 순서대로 붙는 것 확인). 시험용 studio.env 는 `AGENT_BACKEND=deepagents`·키 없음 — 데이터소스를 고를 때 도는 「초안」 에이전트가 LLM 을 쓰지 않게 했다. 그래서 스크린샷의 초안 칸에 「초안을 만들지 못했습니다 … 401」이 보인다(이 change 와 무관).
- 하지 않은 것: macOS · Windows 패키지(`npm run dist`)와 Electron 창으로는 돌리지 않았다(녹화 중인 화면을 피함 — 같은 화면 · 같은 백엔드를 창 없는 Chromium 으로 확인). 구축 에이전트 도구 `build_strategy_recommend` 는 데이터소스 하나를 받는 그대로 둠(에이전트는 자기가 고른 대상 하나로 묻는다).

## 시험 증빙 (`specs/build-brief-strategy/e2e/`)

| 파일 | 무엇 |
|---|---|
| `01-before-0.1.4-sources.png` | 0.1.4 — 데이터소스 칩 9개를 눌렀지만 스키마 칩은 골라지지 않음 |
| `02-before-0.1.4-strategy.png` · `03-before-0.1.4-card.png` | 0.1.4 — 문서 3개 + 데이터소스 9개인데 「문서 기반 — 바인딩할 데이터소스가 없습니다」, 세 전략 모두 「데이터소스가 없습니다」 |
| `before-0.1.4-result.json` | 0.1.4 — 마지막 권장 요청 `datasource=[""]` |
| `04-after-sources-schema-picked.png` | 고친 뒤 — 데이터소스 칩 한 번에 그 아래 스키마 칩도 골라짐(9개) |
| `05-after-catalog-shortcut.png` | 고친 뒤 — 「테이블 구조로 바로 생성」 대상 목록이 생김(9개) |
| `06-after-strategy-docs-datasources.png` · `07-after-card-docs-datasources.png` | 고친 뒤 — 문서 + 데이터소스 9개 → 「문서 엔티티 → 데이터소스 역바인딩」, 「대상 데이터소스 9개」 |
| `after-docs-and-datasources-result.json` | 위 실행의 검사 7개 · 마지막 요청(9개 모두) |
| `08-after-strategy-datasources-only.png` · `09-after-card-datasources-only.png` · `after-datasources-only-result.json` | 고친 뒤 — 데이터소스만 9개 → 「테이블 구조 그대로 매핑」 |
| `10-after-strategy-english.png` · `11-after-card-english.png` · `after-english-result.json` | 영어 모드 — 「Data sources considered: 9」, 「… and 3 more」, 카드에 한글 없음 |
| `12-after-schema-chip-taken-off.png` · `13-after-strategy-datasource-without-schema.png` · `after-schema-chip-taken-off-result.json` | 함께 골라진 스키마 칩을 다시 눌러 뺌 → 권장 요청은 `schema=` 빈 값으로 데이터소스 3개를 그대로 보내고 카드도 「대상 데이터소스 3개」 |
- 검증 · 2026-12-13 07:09 · 단계 A+B · 고칠 것 1 · 물을 것 0 → 곧바로 구현하는 change — 계획 검토 없이: 고칠 것은 구현자가 고치고, 물을 것은 오케스트레이터가 사용자에게 (verify.md)
- 검증 · 2026-12-13 07:15 · 단계 A+B · 통과 (verify.md)
- 검증 · 2026-12-13 07:19 · 단계 A+B · 통과 (verify.md)
- 검증 · 2026-12-13 07:22 · 단계 A+B · 통과 (verify.md)

## 검수 요청

- 검수 요청 · 2026-12-13 07:24
