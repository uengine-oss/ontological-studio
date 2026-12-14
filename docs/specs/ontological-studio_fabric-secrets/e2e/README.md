# fabric-secrets — 시험과 증거

## 실행

| 무엇 | 명령 | 환경 |
|---|---|---|
| 엔진 회귀 (15번: 참조·파일·암호 바꾸기·인라인·거절, 29번: `ontological.fabric_inline_passwords` — 6회차) | `PGHOST=127.0.0.1 PGPORT=<시험 서버> PGUSER=og bash vendor/ontological/tests/run.sh` | 버리는 PostgreSQL 16.15, `og_fabric_pw` 역할만 scram (`host all og_fabric_pw 127.0.0.1/32 scram-sha-256`) |
| 앱이 PostgreSQL 을 참조만 받게 띄우기 (6회차) | `node --test test/inline-passwords.test.js` — 설정·argv·브리지는 엔진 없이, 마지막 하나는 앱과 같은 argv(`postgres.serverArgs`)로 띄운 버리는 PostgreSQL 과 Bolt 게이트웨이에서 | `runtime/` 의 엔진이 0014 이전이면 그 하나는 이유를 대고 건너뜀(`OG_TEST_PG_BIN`·`OG_TEST_BOLT` 로 엔진 사본) |
| 보관자 단위 시험 | `node --test test/credentials.test.js` | Node 20, safeStorage 대신 AES 대역 |
| Vault 경로 | `bash scripts/test-vault.sh` | OpenBao 2.7.2 개발 서버(체크섬 확인) — **자동 모드가 외부 실행 파일 실행을 막아 아직 돌리지 못함** |
| 앱 E2E (S1) | `ONTOLOGY_LITE_USER_DATA=<새 폴더> node scripts/e2e-credentials.js --dev` | 실제 앱 · 실제 macOS 키체인(시험 전용 항목, 끝나면 삭제) |

## 스펙 시나리오 ↔ 시험

| 시나리오 | 시험 |
|---|---|
| 새 원천을 연결한다 | e2e-credentials: `the statement shown carries the reference`, `new source connected by reference` |
| 데이터베이스 어디에도 암호가 없다 | e2e-credentials: `no password in the user mappings`, `credentials.json holds ciphertext only`, `no password in the PostgreSQL log` · 엔진 15번 |
| 원천 관리자가 암호를 바꾼다 | e2e-credentials: `old password refused`, `ALTER DATASOURCE … SET CREDENTIALS`, `the same virtual node reads again` · 엔진 15번 |
| 껐다 켠다 | e2e-credentials: `quit removes the connectors' files`, `restart: files written again` |
| 키체인 항목을 잃었다 | e2e-credentials: `a lost secret is reported`, `that datasource fails`, `the others still work` · 단위: `materialize … fails closed` |
| 평문 데이터소스가 있는 채로 켠다 | e2e-credentials: `the inline datasource moved`, `no password left in the user mappings` · 단위: `secrets.json … moved` (6회차부터 legacy 는 거절 설정을 그 세션에서만 `allow` 로 둔 슈퍼유저 psql 세션에서 만든다 — 암호는 `\getenv` + `\bind` 로, 명령줄·SQL 글에 없음) |
| Bolt 로 암호를 직접 넣는다 | e2e-credentials: `PostgreSQL started with ontological.fabric_inline_passwords = refuse`, `an inline-password CREATE DATASOURCE is refused (42501 → Neo.ClientError.Security.Forbidden)`, `… and nothing was made`, `… SQLSTATE 42501 for a SQL caller too`, `no password in the PostgreSQL log` · node `started the app's way, the engine refuses an inline password and takes a reference` · 엔진 29번 |
| 암호를 직접 넣어 암호를 바꾼다 | e2e-credentials: `ALTER DATASOURCE … SET CREDENTIALS with an inline password is refused too`, `… and erp2 still reads by its reference` · node 같은 시험 · 엔진 29번 |
| (키체인 없는 PC 는 allow) | node `refuse where the keeper can encrypt, allow only where it cannot`, `a keeper that cannot encrypt under refuse is a 403 with the reason, not an inline password` — 실제로 키체인이 없는 PC 에서는 돌려 보지 않았다 |
| Vault 경로로 연결한다 | 단위: `vault: AppRole login, KV v2 read …` (scripts/test-vault.sh) — 미실행 |

## 결과 (2026-11-15, 6회차 통합 — 엔진 0014 를 얹은 `runtime/`, 개발 실행 · 새 데이터 폴더 · 시험 전용 키체인 항목은 끝나고 지움)

- `results/e2e-credentials-r6.txt` — **27/27 통과**(예전 21 + 거절 설정 · 직접 넣은 암호 거절 · 아무것도 안 생김 · SQL 호출자의 42501 · 평문 SET CREDENTIALS 거절 · erp2 는 참조로 계속)
- `results/node-inline-passwords-r6.txt` — 6/6 통과(DB 부분 포함)
- 엔진 회귀 30/30(29번 포함, 통합 검증 폴더 `gap-r6-verify/logs/engine-regression.log`)

## 결과 (2026-11-06)

- `results/e2e-credentials.txt` — 21/21 통과 (macOS 26.0.1, Apple M4 Max, 개발 모드)
- `results/unit-credentials.txt` — 7 통과, 1 건너뜀(Vault)
- `results/engine-15-fabric-credentials.txt` — 엔진 15번 단독 실행 출력 (전체 17/17 통과)
