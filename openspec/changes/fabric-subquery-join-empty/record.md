# 기록 — fabric-subquery-join-empty

- 2026-12-13 · 재현: 실습 원천(Oracle `FREEPDB1` · PostgreSQL `unitplan` · MySQL `pers`/`eapv`, 읽기 전용 계정)을 내 시험 인스턴스(헤드리스 워커,
  0.1.4 런타임 사본, 데이터 폴더 따로 · 기본 포트 피함)에 9개 데이터소스로 등록. MySQL(og_connectors `og_mysql_fdw`) 쪽 조건이 InitPlan 값과 비교되면
  0행(오류 없음). Oracle · PostgreSQL · 상관 하위 쿼리 · 브리지 정규화는 원인 아님.
- 2026-12-13 · 원인: supabase-wrappers 0.2.4 `begin_foreign_scan` 이 InitPlan 초기화 전에 파라미터를 평가(0 → 날짜 2000-01-01)하고 바로 원천 질의를 보냄.
- 2026-12-13 · 수정: `fdw/vendor/supabase-wrappers-0.2.4.patch` `src/scan.rs` — 실행 파라미터 조건이 있는 스캔은 첫 행에서 시작(`wants_late_begin`).
  `scripts/build-connectors.sh stage` 로 macOS arm64 빌드 3분(og_connectors 17.9 MB · databricks_fdw 4.0 MB), 0.1.4 런타임 사본에 넣어 확인.
- 2026-12-13 · 회귀 시험: `scripts/check-connectors-load.sh`(SQLite, CI 가 패키지마다), `scripts/connectors/fabric-engines.sql`(Docker 원천 전체), `npm test` 19/19.
- 2026-12-13 · 문서: `docs/fabric-troubleshooting.ko.md` 12절.

## 시험 증빙 (`specs/fabric-connectors/e2e/`)

| 파일 | 무엇 |
|---|---|
| `01-before.png` | 고치기 전(0.1.4 og_connectors, sha256 0f815a1d…) — Studio SQL 경로(브리지 direct-sql)로 8개 사례, 하위 쿼리 모양 vs 파생 테이블 모양: **3/8 일치**. C1(구축 에이전트가 쓴 두 원천 조인) 0 vs 713 |
| `02-after.png` | 고친 뒤(패치한 og_connectors, sha256 5e8fa1cf…) — 같은 8개 사례 **8/8 일치**, C1 713 |
| `results-before.json` · `results-after.json` · `results-*.html` | 위 두 화면의 원자료와 HTML(헤드리스 Chromium 으로 찍음) |
| `run_e2e.js` | 위 화면을 다시 만드는 스크립트 — `node run_e2e.js --web <Studio 로컬 origin 포트> --label before\|after` |
| `explain-before.txt` | `EXPLAIN (ANALYZE, VERBOSE)` — 외부 스캔 `actual rows=0`, `Rows Removed by Filter` 없음(원천이 0행을 돌려줌) |
| `explain-after.txt` | 같은 질의 — `actual rows=716`, 조건은 원천에서 거름(푸시다운 유지) |
| `check-connectors-load-before.txt` | 패키지 커넥터 점검 — 0.1.4 커넥터 `FAIL og_connectors: … division by zero`(종료 1) |
| `check-connectors-load-after.txt` | 고친 커넥터 `ok og_connectors: a restriction with an InitPlan's value …`(종료 0) |
| `late-start-error.txt` | 늦게 시작한 스캔이 첫 행에서 실패하면 빈 결과가 아니라 원천 오류(보낸 SQL 에 계산한 값 `"id" = 2`), 세션은 계속 정상 |
| `mysql-connector-check.txt` | `fabric-engines.sql` 에 넣은 MySQL 단언의 기대값 확인 — 임시 MySQL 8.0(oqf-k4-mysql, 확인 뒤 지움)에 시드, 0.1.4 는 모두 0 · 고친 뒤 1 · 1 · 3 · 1 |

## 확인하지 못한 것

- `fabric-engines.sql` 의 `ms_initplan_date` · `cross_initplan_join`(SQL Server 2022 이미지는 이 Mac 에서 Rosetta 없이 못 뜸)과 `test-connectors.sh` 전체(Docker 원천 11종).
- Windows · Linux · Intel 빌드(CI 몫). 이미 설치된 0.1.4 는 다음 판까지 문서의 우회(파생 테이블 조인)를 쓴다.
- 검증 · 2026-12-13 07:09 · 단계 A+B · 통과 (verify.md)
- 검증 · 2026-12-13 07:11 · 단계 A+B · 통과 (verify.md)
- 검증 · 2026-12-13 07:12 · 단계 A+B · 통과 (verify.md)
- 검증 · 2026-12-13 07:13 · 단계 A+B · 통과 (verify.md)

## 검수 요청

- 검수 요청 · 2026-12-13 07:15
