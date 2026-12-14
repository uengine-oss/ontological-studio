## MODIFIED Requirements

### Requirement: 데이터소스는 암호 대신 참조를 가진다

데이터소스를 만들 때 앱은 암호를 OS 키체인에 암호화해 넣고 생성 문장에는 참조만 담아 보내야 한다(SHALL). 이는 원천 커넥터가 암호 파일을
읽을 수 있는 모든 엔진에 해당한다(SHALL) — PostgreSQL · TimescaleDB(libpq passfile), MySQL · SQL Server(og_connectors, 없으면 mysql_fdw ·
tds_fdw), Oracle(oracle_fdw), Databricks, MongoDB · InfluxDB · ClickHouse · Elasticsearch/OpenSearch · Snowflake · BigQuery(og_connectors).
여러 줄로 된 키(BigQuery 서비스 계정 JSON · Snowflake 개인 키)도 참조로 보관한다(SHALL). 접속 정보(엔진 · 호스트 · 포트 · DB · 계정)가 같은
데이터소스는 참조로 만들어도 한 원천 연결(서버)을 함께 쓴다(SHALL). Windows 의 Oracle 데이터소스는 0.1.4 와 같은 방식으로 연결한다.

#### Scenario: 세 엔진의 실습 원천을 참조로 연결한다

- **GIVEN** 키체인을 쓰는 macOS 의 앱(`ontological.fabric_inline_passwords = refuse`)
- **WHEN** 데이터소스 탭으로 Oracle · PostgreSQL · MySQL 원천 9개를 읽기 전용 계정과 암호로 연결한다
- **THEN** 9개 모두 연결되고, 생성 문장에는 `credentials: 'keychain:ds/<이름>'` 만 있다
- **AND** 같은 PostgreSQL DB 의 두 스키마(`plan` · `budget`)는 원천 연결 하나를 함께 쓴다

## ADDED Requirements

### Requirement: 0.1.4 데이터 폴더의 평문 데이터소스도 옮긴다

0.1.4 로 만든 데이터소스(원천 연결이 접속 정보별로 공유된 것)에 암호가 사용자 매핑에 있으면, 앱은 첫 시작 때 그것을 키체인으로 옮겨야
한다(SHALL). 데이터소스와 사용자 매핑은 카탈로그의 서버 이름으로 잇는다(SHALL).

#### Scenario: 예전 데이터 폴더로 시작한다

- **GIVEN** 0.1.4 에서 암호를 직접 넣어 만든 데이터소스가 있는 데이터 폴더
- **WHEN** 0.1.5 로 시작한다
- **THEN** 그 데이터소스는 `keychain:ds/<이름>` 참조로 바뀌고 같은 행 수를 읽는다
