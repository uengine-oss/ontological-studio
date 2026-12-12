# 할 일

## 1. 재현 · 원인

- [x] 1.1 실습 원천 9개(Oracle 5 · PostgreSQL 2 · MySQL 2)를 내 시험 인스턴스에 데이터소스로 등록하고 `FABRIC_BRIDGE_SQL=true`
- [x] 1.2 브리지 SQL 경로 · psql(슈퍼유저)로 같은 질의를 돌려 층을 가른다 — 브리지 · 엔진 패치 · oracle_fdw · postgres_fdw 는 원인 아님
- [x] 1.3 엔진별 · 모양별(= · < · >, 날짜 · 숫자 · 텍스트, 상관 · 비상관, 원천 간) 최소 사례와 로컬 사본(임시 테이블)과의 비교
- [x] 1.4 `EXPLAIN (ANALYZE, VERBOSE)` 와 supabase-wrappers 0.2.4 원본으로 원인 확인(`BeginForeignScan` 에서 InitPlan 전 파라미터 평가)

## 2. 수정

- [x] 2.1 `fdw/vendor/supabase-wrappers-0.2.4.patch` `src/scan.rs` — `started` · `wants_late_begin` · `start`, 첫 행에서 시작, ReScan · End 처리
- [x] 2.2 `scripts/build-connectors.sh stage` 로 og_connectors · databricks_fdw 빌드(macOS arm64), 0.1.4 런타임 사본에 넣어 확인

## 3. 회귀 시험

- [x] 3.1 `scripts/check-connectors-load.sh` — SQLite(패키지 Python)로 InitPlan 조건 확인, `CHECK_PG_PORT`. 0.1.4 커넥터 FAIL(종료 1) · 고친 커넥터 ok(종료 0)
- [x] 3.2 `scripts/connectors/fabric-engines.sql` — `lite_initplan_*` · `my_initplan_*` · `ms_initplan_date` · `cross_initplan_join`(MySQL 부분은 임시 MySQL 8.0 으로 기대값 확인)
- [ ] 3.2.1 `test-connectors.sh` 전체(Docker 원천 11종)로 `ms_initplan_date` · `cross_initplan_join` 실행 — 이 PC 에서는 SQL Server 2022 이미지가 Rosetta 없이 뜨지 않아 못 함(Linux 서버나 CI 에서)
- [x] 3.3 `npm test` 19개 통과(JS 변경 없음 — 회귀 확인)
- [x] 3.4 e2e 증빙: 브리지로 8개 사례 고치기 전 3/8 → 뒤 8/8(`01-before.png` · `02-after.png`), EXPLAIN 전후

## 4. 문서 · 기록

- [x] 4.1 `docs/fabric-troubleshooting.ko.md` 12절(증상 · 원인 · 조치 · 0.1.4 우회 · 확인)
- [x] 4.2 스펙 델타 · design.md · videos.md · record.md
