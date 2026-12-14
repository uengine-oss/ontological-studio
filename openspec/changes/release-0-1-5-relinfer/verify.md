# 검증 — release-0-1-5-relinfer (2026-12-14)

## 요약

가지의 기능(관계 제안 · 답 가능성 · 원천 암호 참조 · 용어집/인증 · Cypher behavior · Ossie · 그래프 자리 · 골든 퀘스천 제안 · NVIDIA 대비
엔진/백엔드 보완)이 0.1.4 위에서 빌드되고 시험을 통과한다. 두 쪽이 부딪친 곳은 main 의 동작을 지켰다(design.md D1–D17). 실습 원천
(Oracle · PostgreSQL · MySQL)에서 관계 제안이 처음에는 거의 비었고(관계 1개), 원인인 엔진의 원천 표 정보(Oracle 없음 · og_mysql 새 서버)를
엔진 0023 으로 고쳐 관계 5개(모두 정답, 틀린 것 0)가 된다. **CI 는 돌지 못했다** — GitHub 계정 결제 · 지출 한도로 작업이 시작되지 않음.

## 돌린 것과 결과

| 무엇 | 명령 · 위치 | 결과 |
|---|---|---|
| relinfer 단위 | `cd resources/relinfer && python3 -m unittest test_relinfer` | 110 통과 |
| relinfer 사본 고정 | `node scripts/check-relinfer.js` | robo-data-catalog `eaed1e8`(1.6.0)과 같음 |
| relinfer 개발용 점수 | `python3 test/relinfer-score.py` | 5개 데이터 선언 143 · 제안 139 · 맞음 122(정밀 87.8% · 재현 85.3%) — 가지와 같음 |
| Node 시험 | `npm test` | 70개: 통과 69 · 건너뜀 1(Vault 서버 없음) · 실패 0 — `test/background-secrets.test.js` 4개 포함 |
| Studio 백엔드 시험 | 4d6844d 시험 + `patches/studio-backend-tests` 0018–0037 을 얹은 사본, pytest (`specs/build-sources/e2e/backend-pytest-merged.log`) | 1906개: 통과 1887 · 건너뜀 1 · 실패 7 · 오류 11 — 18개 모두 main 만의 열(4d6844d 시험)이나 가지에서도 실패하던 것(마켓플레이스 · 배포 점검 등 환경). 합치며 새로 깨진 것 0 |
| behavior 실행기 | pytest `-k behavior` | 90 통과 |
| 엔진 · 커넥터 빌드 | `build-ontological.sh` · `build-fdw.sh` · `build-connectors.sh` | 통과(경고만) |
| Studio · 화면 빌드 | `build-studio.sh`(패치 정확히 들어감 검사 포함) · `build-kinetic.sh` | 통과 |
| 패치 열 정확성 | 42bb77b 위에 엔진 패치 24개 · 스냅숏 위에 백엔드 40 · 화면 31 | 어긋남 · 퍼지 0, 엔진 결과 = `sources/ontological` |
| 개발 실행 E2E | `specs/build-sources/e2e/run-e2e.sh`(새 데이터 폴더 · 포트 28xxx · 시험용 키체인 항목, 끝나면 지움) | 기본 `scripts/e2e.js` 통과(첫 화면 6.9초) · 자격 증명 S1 27/27 · 관계 제안 + 답 가능성 S2·S3 11/11 · Ossie S6 10/10 · 그래프 편집 S7 18/18 · 질의 탭 제목 통과 |
| 패키지 E2E(이 PC, macOS arm64) | `npm run dist` → `Ontological Studio-0.1.5-arm64.dmg`(243 MB), `node scripts/e2e.js` | 기본 통과(첫 화면 10.0초, 가상 노드 9행, 계획 승인 대기) · S1 27/27 · S2·S3 11/11 |
| 열리지 않은 프로젝트 · MCP(D18) | `scripts/e2e-background-project.js`(개발 실행 · 패키지 arm64, 원천은 실습 PostgreSQL 읽기 전용 계정 — `BG_PG_*` 로 바꿈) | 12/12 두 번 모두: 두 번째 프로젝트의 원천을 키체인 참조로 연결 · 가상 노드 10행 → 기본 프로젝트로 돌아온 뒤 MCP `ontology_graph_cypher`(project=그 프로젝트)가 백그라운드 워커에서 같은 10행(2.4초), `_project` 그 프로젝트, 예제 데이터소스는 워커 포트로 보관된 참조를 다시 써 등록, `secrets.json` 없음, 로그에 암호 없음, 끈 뒤 커넥터 파일 없음 |
| D18 뒤 다시 돌린 것 | `npm test` · 자격 증명 S1 · 기본 `e2e.js`(개발 실행과 패키지 arm64 모두) | 70/69(건너뜀 1) · S1 27/27 ×2 · 기본 통과 ×2(첫 화면 4.8초 · 패키지 다시 빌드) |
| 영어 모드 | `scripts/i18n-check.js` | 8개 화면 남은 한글 0(0.1.4 의 연결 스키마 · Agent 안내 4곳을 이번에 번역) |
| 실습 원천 관계 제안 | `specs/relationship-suggest/e2e/lab-suggest.js` → `lab-org-quota-result.json` | 아래 |
| CI | `gh workflow run macos.yml · windows.yml --ref feat/release-0-1-5-relinfer` | run 49274198516(macOS) · 49274204111(Windows) — **작업이 시작되지 않음**: 「recent account payments have failed or your spending limit needs to be increased」 |

D18 고치기 전에는 열리지 않은 프로젝트를 MCP 로 부르면 워커가 시작하지 못했다(앱 비밀값을 풀지 못함 → 고친 뒤 첫 실행에서는 예제 재등록이 「a password given inline is refused」로 멈춤 → 보관된 참조 재사용으로 해결).

돌리지 않은 것: 조향 E2E(`scripts/e2e-steering.js`, 세 에이전트의 실제 턴), 골든 퀘스천 제안 화면 구동(`docs/design/golden-augment-evidence/drive.js
--ui`, Claude Code 턴 + Northwind) — 단위 시험(백엔드 0035 · 0036 · 0027 의 시험 패치)은 통과.

## 실습 원천 — 관계 제안 대 정답지

조직 · 정원 관리 실습(`/Users/Shared/oqt/org-quota-lab`, 컨테이너 `oql-*`, 재설정 안 함, 읽기 전용 계정만)의 원천 9개를 새 데이터 폴더의 앱에
데이터소스 탭과 같은 길(브리지 `POST /fabric/datasources`, 키체인 참조)로 등록했다. 9개 모두 연결.

엔진 문장(relinfer 가 보내는 것):

| 문장 | PostgreSQL | Oracle | MySQL(og_mysql_fdw) |
|---|---|---|---|
| `SHOW TABLES` 의 kind · primary_key | 됨 | **0.1.4 엔진에서 null** → 0023 후 됨 | **새 서버의 첫 데이터소스에서 null** → 0023 후 됨 |
| `SHOW COLUMN STATS … SAMPLE 1000` | 됨(15 ms) | 됨 | 됨(13 ms) |
| `SHOW VALUE OVERLAP` | 됨(`plan.tb42(c012) IN budget.tb51(c012)` 8 ms) | 됨 | 됨 |
| `QUERY FABRIC` | 됨 | 됨 | 됨 |

관계 제안(LLM 없이, 9개 한꺼번에, 0.49초):

| 정답지(연결) | 결과 |
|---|---|
| `QUOTA.TB09(C001, C012)` ↔ `pers.tb33(c001, c012)`(R19, 복합 조인 키) | 복합으로는 **안 나옴**. 두 표가 같은 부모를 가리키는 `quota.tb09.c001 → org.tb01.c001`(80/80) · `pers.tb33.c001 → org.tb01.c001`(81/81, MySQL → Oracle)은 나옴 — 공유 차원 조인 키 후보는 relinfer 규칙 밖 |
| `ORG.TB01.C001` ↔ `TOE.TB05.C002`(R05) | **안 나옴** — 같은 이름 `c002` 인 `plan.tb41.c002` 를 이름 근거로 부모 후보로 잡아 9/85 로 떨어지고 값만으로 다시 재지 않음(검증 노트 ③ A 의 「범위를 넓히자 잃은 두 개」와 같음) |
| `TOE.TB05` ↔ `TB06` ↔ `TB07`(R07 · R08) | `toe.tb06.c001 → toe.tb05.c001`(90/90) 나옴, `toe.tb06.c002 → toe.tb07.c001` **안 나옴**(같은 `c002` 함정, 0/48) |
| `ORG.TB01.C005/C006` ↔ `CODE.TB90.C002`(R03 · R04) | **안 나옴** — 공통코드표 키가 (그룹, 코드)라 `C002` 혼자 유일하지 않음 |
| `plan.tb41` ↔ `plan.tb42`(R23) | `plan.tb42.c001 → plan.tb41.c001`(10/10, 0.855) 나옴 |
| `plan.tb42.c012` ↔ `budget.tb51.c012`(R24) | **안 나옴** — 조인 키(FK 아님). `SHOW VALUE OVERLAP` 은 잼 |
| (정답 R14) `HIST.TB95.C001 → TOE.TB05.C001` | 나옴(90/90) |
| 틀린 제안 | 0 (검증 노트의 sql 어댑터 실행은 우연한 복합 `QUOTA.TB09(C012,C090) → budget.tb51` 하나를 틀렸음) |

데이터베이스 하나씩: Oracle 만 3개(R12 · R14 · R07), PostgreSQL 만 1개(R23), MySQL 만 0. 검증 노트 ③ A(relinfer 1.6.0 을 sql.py 어댑터로 직접
돌린 것)는 한꺼번에 7개 · 하나씩 합쳐 9개였다. 차이는 그쪽이 값만으로 잰 후보(`plan.tb41.c002 → ORG.TB01.C001` 0.45, `eapv.appr_doc.src_key →
plan.tb41.c001` 0.43, Oracle 만일 때 R05 · R08)인데, Studio 의 패브릭 어댑터 실행에서는 값만 후보가 `value_only_low_distinct`(고유 값 8개
미만) 등으로 걸러졌다. relinfer 규칙은 이번에 바꾸지 않았다(검증 노트 ⑥ 의 규칙 보완 제안은 robo-data-catalog 에서).

## 공개 문서 점검

스펙 · 설계 · HANDOVER 에 보안 약점 서술 없음(기능 범위만). change 폴더의 시험 스크립트 사본은 실습 암호를 환경 변수로 받는다.
