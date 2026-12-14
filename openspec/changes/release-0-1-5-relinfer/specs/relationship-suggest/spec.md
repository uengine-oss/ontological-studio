## ADDED Requirements

### Requirement: 원천이 말하는 표 종류와 기본 키를 Oracle · MySQL 원천에서도 읽는다

엔진은 데이터소스를 만들거나 새로 읽을 때 원천의 카탈로그에서 표마다 종류(표 · 뷰 · 구체화된 뷰)와 기본 키를 읽어 `SHOW TABLES` ·
`SHOW COLUMNS` · `SHOW COLUMN STATS` 에 실어야 한다(SHALL). PostgreSQL · MySQL(og_mysql_fdw · mysql_fdw)에 더해 Oracle(oracle_fdw)에서도
그래야 하며(SHALL), 새 접속 정보로 처음 만든 데이터소스에서도 그래야 한다(SHALL). 원천이 카탈로그를 주지 않으면 그 값만 비고 데이터소스는
만들어진다(SHALL).

#### Scenario: Oracle 원천의 키와 뷰

- **GIVEN** 실습 원천 Oracle `FREEPDB1` 의 `TOE` 스키마를 읽기 전용 계정으로 데이터소스 `toe` 로 연결했다
- **WHEN** `SHOW TABLES FROM toe` 를 보낸다
- **THEN** `toe.tb05`(키 `c001`) · `toe.tb06`(키 `c001, c003`) · `toe.tb07`(키 `c001`)은 `table`, `toe.v_unit_position` 은 `view` 다

#### Scenario: 새 접속 정보의 MySQL 원천

- **GIVEN** og_mysql_fdw 로 읽는 MySQL 원천에 아직 데이터소스가 없다
- **WHEN** 실습 원천 `pers` 를 처음 데이터소스로 만든다
- **THEN** `pers.tb33` 의 기본 키 `c001, c012, c091` 과 종류 `table` 이 바로 보인다(다시 읽지 않아도)

### Requirement: 여러 엔진에 걸친 관계 제안

데이터소스 탭의 「관계 제안」은 PostgreSQL · Oracle · MySQL 데이터소스를 한꺼번에 받아, 엔진이 잰 표본(`SHOW COLUMN STATS` ·
`SHOW VALUE OVERLAP`)으로 relinfer(robo-data-catalog 1.6.0 사본)가 판단한 관계를 내야 한다(SHALL). 판단 규칙은 relinfer 의 것이며 이
change 는 바꾸지 않는다.

#### Scenario: 조직 · 정원 관리 실습 원천 9개

- **GIVEN** Oracle 5(`org` · `toe` · `quota` · `code` · `hist`) · PostgreSQL 2(`plan` · `budget`) · MySQL 2(`pers` · `eapv`) 데이터소스를 키체인 참조로 연결했다
- **WHEN** 9개를 모두 골라 관계 제안을 받는다
- **THEN** `quota.tb09.c001 → org.tb01.c001`, `pers.tb33.c001 → org.tb01.c001`(MySQL → Oracle), `toe.tb06.c001 → toe.tb05.c001`,
  `hist.tb95.c001 → toe.tb05.c001`, `plan.tb42.c001 → plan.tb41.c001` 다섯이 나오고, 정답지에 없는 관계는 나오지 않는다(0.5초 안팎)
