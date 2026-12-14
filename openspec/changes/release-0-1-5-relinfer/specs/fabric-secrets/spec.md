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

### Requirement: 열리지 않은 프로젝트도 MCP 로 부르면 보관된 참조로 원천을 읽는다

MCP 가 열려 있지 않은 프로젝트를 부르면 앱은 그 프로젝트를 백그라운드로 띄우고, 그 프로젝트의 키체인 참조 데이터소스를 읽어야 한다(SHALL).
백그라운드 프로세스는 키체인이 없으므로 앱의 메인 프로세스가 그 프로세스의 프로젝트에 보관된 항목만 풀어 넘겨야 하며(SHALL), 다른 프로젝트의 것을
넘겨서는 안 된다(SHALL NOT). 푼 값은 파일 · 로그에 남지 않아야 한다(SHALL) — 원천 커넥터가 실행 중에만 읽는 파일 말고는.

#### Scenario: 두 번째 프로젝트를 닫고 MCP 로 묻는다

- **GIVEN** 예제를 넣은 두 번째 프로젝트에서 자기 원천(PostgreSQL)을 키체인 참조로 연결하고 그 표 위에 가상 노드 `BgRows` 를 만든 뒤, 기본 프로젝트로 돌아왔다
- **WHEN** 열린 프로젝트의 MCP 로 `ontology_graph_cypher` 를 `project = <두 번째 프로젝트>` 로 `MATCH (s:BgRows) RETURN count(s)` 를 부른다
- **THEN** 게이트웨이가 그 프로젝트를 백그라운드로 띄우고, 답의 `_project` 는 그 프로젝트이며, 열려 있을 때와 같은 행 수(10)가 온다
- **AND** 그 프로젝트 폴더에 `secrets.json` 이 생기지 않고, `project.log` · `desktop.log` 에 그 프로젝트의 PostgreSQL 암호 · 예제 원천 암호 · 원천 암호가 없다
- **AND** 앱을 끄면 그 프로젝트의 커넥터 파일 폴더가 사라진다

#### Scenario: 워커는 자기 프로젝트 것만 받는다

- **WHEN** 백그라운드 워커가 다른 프로젝트 id 를 적거나 보관 항목이 아닌 이름(`../../etc`)으로 묻는다
- **THEN** 앱은 워커를 띄운 프로젝트의 것으로만 찾고, 항목 이름이 아니면 값 없이 거절한다(`test/background-secrets.test.js`)
