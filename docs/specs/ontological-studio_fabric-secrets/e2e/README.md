# fabric-secrets — 시험과 증거

## 실행

| 무엇 | 명령 | 환경 |
|---|---|---|
| 엔진 회귀 (15번: 참조·파일·암호 바꾸기·인라인·거절) | `PGHOST=127.0.0.1 PGPORT=<시험 서버> PGUSER=og bash vendor/ontological/tests/run.sh` | 버리는 PostgreSQL 16.15, `og_fabric_pw` 역할만 scram (`host all og_fabric_pw 127.0.0.1/32 scram-sha-256`) |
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
| 평문 데이터소스가 있는 채로 켠다 | e2e-credentials: `the inline datasource moved`, `no password left in the user mappings` · 단위: `secrets.json … moved` |
| Vault 경로로 연결한다 | 단위: `vault: AppRole login, KV v2 read …` (scripts/test-vault.sh) — 미실행 |

## 결과 (2026-11-06)

- `results/e2e-credentials.txt` — 21/21 통과 (macOS 26.0.1, Apple M4 Max, 개발 모드)
- `results/unit-credentials.txt` — 7 통과, 1 건너뜀(Vault)
- `results/engine-15-fabric-credentials.txt` — 엔진 15번 단독 실행 출력 (전체 17/17 통과)
