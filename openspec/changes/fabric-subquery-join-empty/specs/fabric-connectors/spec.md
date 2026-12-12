## ADDED Requirements

### Requirement: 하위 쿼리 값과 비교하는 원천 조건은 그 값을 계산한 뒤 원천에 보낸다

커넥터는 SHALL 하위 쿼리 값을 계산한 뒤에 원천 질의를 보낸다. og_connectors 로 읽는 원천(MySQL · SQL Server · SQLite · MongoDB · InfluxDB 등
supabase-wrappers 바탕의 커넥터와 databricks_fdw)의 외부 테이블 조건이 PostgreSQL 이 InitPlan 으로 계산하는 값(상관 없는 스칼라 하위 쿼리 `(SELECT MAX(…) FROM …)` 등 — 실행 파라미터 `PARAM_EXEC`)과 비교될 때,
커넥터는 그 값을 계산한 뒤에 원천 질의를 보내야 한다(SHALL). 결과는 같은 뜻의 파생 테이블 조인과 같아야 하며(SHALL), 오류 없이 빈 결과를
돌려주어서는 안 된다(SHALL NOT). 그 조건은 계산한 값으로 원천에 계속 보낸다(푸시다운 유지, SHALL).
고친 곳은 이 커넥터들이 함께 쓰는 틀의 스캔 시작 경로 하나다. 실제로 돌려 확인한 원천은 MySQL(실습 원천 · 임시 MySQL 8.0)과 SQLite 이고,
SQL Server · 원천 간 단언은 Docker 원천 점검(`fabric-engines.sql`) 몫이며, MongoDB · InfluxDB · databricks_fdw 는 같은 경로라 함께 고쳐지되 따로 확인하지 않았다.

#### Scenario: 두 원천을 잇는 조인 조건의 하위 쿼리 (구축 에이전트가 쓴 모양)

- **GIVEN** 실습 원천이 데이터소스로 등록돼 있고(Oracle `quota`, MySQL `pers`) studio.env 에 `FABRIC_BRIDGE_SQL=true`
- **WHEN** Studio 의 SQL 경로(`/fabric-bridge/text2sql/direct-sql`)로
  `SELECT count(*) FROM quota.TB09 q JOIN pers.tb33 h ON h.c001 = q.C001 AND h.c012 = q.C012 AND h.c091 = (SELECT MAX(c091) FROM pers.tb33)` 를 실행하면
- **THEN** 결과는 파생 테이블 모양(`JOIN (SELECT MAX(c091) AS d FROM pers.tb33) m ON h.c091 = m.d`)과 같은 713 이다(0.1.4 는 0)

#### Scenario: 한 원천 안의 날짜 · 숫자 비교

- **WHEN** MySQL 외부 테이블 `pers.tb33` 에 `c091 = (SELECT MAX(c091) …)`, `c086 = (SELECT MIN(c086) …)`, `c091 < (SELECT MAX(c091) …)` 를 묻으면
- **THEN** 각각 716 · 445 · 728 행으로 파생 테이블 모양과 같다(0.1.4 는 모두 0)

#### Scenario: 다른 원천이 계산한 값

- **WHEN** MySQL 조건에 PostgreSQL 원천의 값을 쓴다 — `pers.tb33 h WHERE h.c091 <= (SELECT MAX(c004) FROM plan.tb41)`
- **THEN** 1444 행으로 파생 테이블 모양과 같다(0.1.4 는 0)

#### Scenario: 조건은 원천에서 거른다

- **WHEN** `EXPLAIN (ANALYZE, VERBOSE)` 로 `SELECT count(*) FROM pers.tb33 h WHERE h.c091 = (SELECT MAX(c091) FROM pers.tb33)` 를 보면
- **THEN** 외부 테이블 스캔의 `Wrappers: quals` 에 그 조건이 있고 `actual rows=716` 이며 `Rows Removed by Filter` 가 없다 — 원천이 걸러 716 행만 돌려준다

#### Scenario: 예전부터 맞던 모양은 그대로

- **WHEN** 상관 하위 쿼리(`h.c091 = (SELECT MAX(x.c091) FROM pers.tb33 x WHERE x.c001 = h.c001)`), 리터럴 비교, 준비된 문장의 파라미터(`$1`),
  값이 NULL 인 하위 쿼리, `LIMIT 0`, 중첩 반복 조인(해시 · 병합 조인 끔)으로 같은 질문을 하면
- **THEN** 결과는 각각 726 · 716 · 728 · 0 · 0행 · 713 으로, 같은 질문을 로컬 사본(임시 테이블)이나 파생 테이블 모양으로 계산한 값과 같다

#### Scenario: 첫 행에서 원천 질의를 시작하지 못하면 오류로 끝난다

- **GIVEN** og_sqlite_fdw 외부 테이블이 원천에 없는 테이블을 가리킨다
- **WHEN** `SELECT count(*) FROM gone_t WHERE id = (SELECT max(id) FROM ok_t)` 를 실행하면
- **THEN** 빈 결과가 아니라 원천 오류(`og_connectors source: no such table: no_such_table`, 보낸 SQL 에는 계산한 값 `"id" = 2`)로 끝나고, 같은 세션의 다음 질의는 정상이다

#### Scenario: Oracle · PostgreSQL 원천은 영향이 없다

- **WHEN** `toe.TB05`(Oracle) · `budget.tb51`(PostgreSQL)에 `= (SELECT MAX(…))` 조건을 묻으면
- **THEN** 고치기 전과 후 모두 파생 테이블 모양과 같다(1 · 13)

위 행 수는 튜토리얼 실습 원천(`org-quota-lab`)에서 잰 증빙이다. 그 원천 없이 도는 회귀 확인은 다음 요구의 SQLite 점검이 맡는다.

### Requirement: 패키지 커넥터 점검이 하위 쿼리 조건을 확인한다

패키지 커넥터 점검은 SHALL 하위 쿼리 조건의 행 수를 확인한다. `scripts/check-connectors-load.sh <runtime/pg>`(CI 가 macOS · Windows 패키지마다 실행)는 커넥터를 올리는 것에 더해, 서버 없이 SQLite 파일(패키지의 Python 으로 만듦)과
og_connectors 의 `og_sqlite_fdw` 로 InitPlan 값과 비교하는 조건(숫자 `=` · 날짜 `=` · 날짜 `<`)의 행 수를 확인해야 한다(SHALL). 틀리면 `FAIL` 과 함께
0 이 아닌 종료 코드로 끝나야 한다(SHALL). Python 을 찾지 못하면 그 단계만 건너뛰고 알린다(SHALL).
`scripts/connectors/fabric-engines.sql`(Docker 원천 전체 점검)도 SQLite · MySQL · SQL Server · 두 원천 조인에서 같은 모양을 확인한다(SHALL).

#### Scenario: 0.1.4 커넥터는 걸린다

- **WHEN** Ontological Studio 0.1.4 패키지의 `runtime/pg` 로 점검을 돌리면
- **THEN** `FAIL og_connectors: a restriction with an InitPlan's value … division by zero` 를 찍고 종료 코드 1

#### Scenario: 고친 커넥터는 통과한다

- **WHEN** 고친 og_connectors 를 넣은 `runtime/pg` 로 점검을 돌리면
- **THEN** `ok og_connectors: a restriction with an InitPlan's value (col = (SELECT max(col) …))` 를 찍고 종료 코드 0

#### Scenario: Python 이 없으면 그 단계만 건너뛴다

- **GIVEN** 점검할 `runtime/pg` 옆에 패키지 Python(`../studio/python`)이 없고 PATH 에도 `python3` 가 없다
- **WHEN** 점검을 돌리면
- **THEN** `-  og_connectors InitPlan check (no Python to make the SQLite file)` 을 찍고 그 단계만 건너뛰며, 종료 코드는 나머지 점검(커넥터 올리기)대로다.
  패키지에는 늘 `runtime/studio/python` 이 있으므로 CI 의 패키지 점검에서는 건너뛰지 않는다(CI 로그에 `ok og_connectors: a restriction …` 줄)

#### Scenario: 점검 포트를 바꿀 수 있다

- **WHEN** `CHECK_PG_PORT=<포트>` 를 주면
- **THEN** 임시 클러스터가 그 포트로 뜬다(기본 27599)

### Requirement: 증상 · 원인 · 피하는 법을 문서로 남긴다

`docs/fabric-troubleshooting.ko.md` SHALL 이 증상(오류 없는 0행), 어느 원천에서 나는지, 원인(InitPlan 초기화 전에 평가한 파라미터), 조치(틀 패치),
이미 배포된 0.1.4 에서 피하는 법(파생 테이블 조인 · CTE)과 확인 방법을 적는다.

#### Scenario: 0.1.4 사용자가 문서로 우회한다

- **WHEN** 0.1.4 사용자가 `= (SELECT MAX(…))` 질의가 0행인 까닭을 문서 12절에서 찾으면
- **THEN** 같은 뜻의 파생 테이블 조인 예(`JOIN (SELECT MAX(c091) AS d FROM pers.tb33) m ON h.c091 = m.d`)와, 상관 하위 쿼리 · 리터럴 · `IN` 목록은 해당하지 않는다는 안내를 본다
