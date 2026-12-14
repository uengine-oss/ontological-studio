# 기록 — release-0-1-5-relinfer

- 2026-12-14 · 사용자 선택 「1」(가지를 합쳐 0.1.5 로 출시). 작업 트리 `ontology-studio-desktop-release-0-1-5-relinfer`, 가지 `feat/release-0-1-5-relinfer`(origin/main 9732c9a).
- 2026-12-14 · `git merge feat/golden-augment` — 충돌 22파일(엔진 원천 9 · Electron 3 · 문서/스크립트/설정 10). 엔진은 손으로 합치지 않고 패치 열을 다시 만들어 `snapshot-sources.sh` 로 `sources/` 재생성.
- 2026-12-14 · 엔진 패치: 버리는 저장소에서 가지의 0005–0015 를 main 0001–0011 위로 cherry-pick → 0012–0022. 42bb77b 위 전체 열 정확히 들어감.
- 2026-12-14 · Studio 패치: 같은 방법(스냅숏 바탕) — main 열 다시 만듦, 가지 백엔드 0018–0036 · 시험 패치 같은 번호 · 화면 0024–0028. 충돌 풀이는 design.md D8–D14.
- 2026-12-14 · 빌드: env.sh 가 Studio 를 늘 스냅숏에서(D15), `uv export --frozen`(D16). 엔진 · 커넥터 · Studio · kinetic 런타임 전체.
- 2026-12-14 · 시험: relinfer 110 · npm 66 · 백엔드 1906(새 실패 0) · 개발 E2E 6종 통과(verify.md).
- 2026-12-14 · 실습 원천 관계 제안 1차: 관계 1개 — Oracle 표 정보 없음 · og_mysql 새 서버 판별 오류 확인 → 엔진 0023 → 2차 관계 5개(틀림 0).
- 2026-12-14 · Windows Oracle 은 0.1.4 방식 유지(D5), Linux FDW 빌드에도 `patches/fdw`.
- 2026-12-14 · 0.1.5 버전, 제3자 고지, 영어 사전 4곳. macOS arm64 패키지를 이 PC 에서 만들어 패키지 E2E 3종 통과.
- 2026-12-14 · 가지 푸시, CI 수동 실행 → 계정 결제 · 지출 한도로 두 워크플로 모두 작업 시작 안 됨(run 49274198516 · 49274204111). 결제가 풀리면 같은 명령으로 다시.

- 2026-12-14 · 오케스트레이터 요청: 열리지 않은 프로젝트(MCP → 게이트웨이 → 백그라운드 워커)가 키체인 참조를 풀지 못하는 회귀. 확인해 보니 워커는 앱
  비밀값(PostgreSQL 슈퍼유저)도 못 읽어 시작하지 못했다. 워커가 포크 채널로 메인 프로세스에 자기 프로젝트 항목을 묻고(`secretFor`, 워커의 프로젝트
  id 로만), 보관자는 읽기 전용 `remote` 로 받음. 예제 재등록은 보관된 참조가 같은 암호일 때 다시 씀. 새 E2E · 단위 시험, npm · S1 · 기본 E2E
  개발 · 패키지 다시 — 모두 통과(D18, verify.md).

## 시험 증빙 (`specs/*/e2e/`)

| 파일 | 무엇 |
|---|---|
| `relationship-suggest/e2e/lab-org-quota-result.json` | 실습 원천 9개 등록 · 엔진 문장 · 관계 제안(전체 · DB 하나씩)의 원자료 |
| `relationship-suggest/e2e/lab-suggest.js` | 위를 다시 만드는 스크립트(앱 개발 실행, `LAB_RO_PASSWORD`) |
| `relationship-suggest/e2e/grounding-result.json` · `e2e-grounding.log` | S2 관계 제안(예제 erp · wms · crm) · S3 답 가능성, 개발 실행 |
| `fabric-secrets/e2e/credentials-result.json` · `e2e-credentials.log` | S1 원천 암호 참조 27개 확인(예전 평문 데이터소스 옮기기 포함) |
| `fabric-secrets/e2e/background-project-{dev,packaged}-result.json` · `e2e-background-project-*.log` | 열리지 않은 프로젝트를 MCP 로 — 키체인 참조 원천 읽기 12/12(개발 · 패키지 arm64) |
| `fabric-secrets/e2e/e2e-credentials*-after-background-fix.log` · `build-sources/e2e/*-after-background-fix.json` | D18 뒤 S1 · 기본 E2E 다시(개발 · 패키지) |
| `ontology-behaviors/e2e/pytest-behaviors.txt` | behavior 관련 백엔드 시험 90 통과 |
| `build-sources/e2e/e2e-dev-result.json` · `04-datasource-tab.png` · `e2e-base.log` | 기본 E2E(개발 실행) |
| `build-sources/e2e/e2e-packaged-arm64-*.{json,log}` | 패키지(macOS arm64, 이 PC) E2E — 기본 · S1 · S2·S3 |
| `build-sources/e2e/parity-result.json` · `graph-editing-result.json` · `e2e-{parity,graph-editing,tab-title}.log` | S6 · S7 · 질의 탭 제목 |
| `build-sources/e2e/i18n-check-en.log` | 영어 모드 8개 화면 |
| `build-sources/e2e/backend-pytest-merged.log` | Studio 백엔드 시험 전체 요약 |
| `build-sources/e2e/run-e2e.sh` | E2E 실행 감싸개(새 데이터 폴더 · 포트 28xxx · 시험 키체인 항목 정리) |
