# 데이터 패브릭 커넥터 13종 — 작업 정리

2026-12-04. 데이터 패브릭(`CREATE DATASOURCE … WITH ENGINE`)이 붙는 외부 데이터베이스를 기존 5종에서 13종(엔진 이름 14개)으로
늘리고, Linux·macOS·Windows 에서 같은 커넥터를 쓰게 한 작업의 정리. 관련 문서: `docs/DEVELOPMENT.ko.md`(「바깥 데이터베이스」),
`docs/fabric-troubleshooting.ko.md`(9~11번), `HANDOVER.md`(같은 날짜 항목).

---

## 1. 요청과 결정

| 날짜 | 요청·결정 | 반영 |
|---|---|---|
| 2026-12-04 | 많이 쓰는 DB 를 조사하고, 기존 포함 10개 이상 커넥터 구성 | 13종 선정 |
| 〃 | 13종 진행, **Linux·macOS·Windows 모두** 쓸 수 있게. Snowflake·BigQuery 는 계정을 나중에 받음 | 둘은 모의 서버·에뮬레이터로 검증 |
| 〃 | Rust 커넥터로 통일하면 조인 넘김을 잃는다 → **조인 넘김을 이식하고 모든 OS 에서 Rust 커넥터 사용** | `pushdown.rs`, 엔진 분기 변경 |
| 미정 | 이미 C 커넥터로 만든 MySQL·SQL Server 데이터소스를 Rust 판으로 옮길지 | 지금은 그대로 둠 (7장) |

## 2. 엔진 목록

| 엔진 (`ENGINE =`) | 커넥터 | 주요 매개변수 | 검증 |
|---|---|---|---|
| `postgres` | postgres_fdw | host·port·database·schema·user·password | 기존 |
| `timescaledb` | postgres_fdw (postgres 별칭) | postgres 와 같음 | TimescaleDB pg16, 하이퍼테이블 10만 행·연속 집계 |
| `mysql` (`mariadb`) | **og_mysql_fdw** (Rust) — og_connectors 가 없을 때만 mysql_fdw | host·port·database·user·password | MySQL 8.4, MariaDB 11.4 |
| `oracle` | oracle_fdw + Instant Client 23 Basic Light | host·port·service·schema·user·password | Oracle 23ai Free |
| `sqlserver` (`mssql`) | **og_sqlserver_fdw** (Rust) — 없을 때만 tds_fdw | host·port·database·schema·user·password | SQL Server 2022 |
| `databricks` | databricks_fdw (Rust) | host·warehouse_id·catalog·schema·user(token)·password(PAT) | 기존 |
| `sqlite` | og_sqlite_fdw (SQLite 내장) | database(서버 PC 의 파일 경로) | 파일(한글·JSON·BLOB·뷰) |
| `mongodb` | og_mongodb_fdw (공식 Rust 드라이버) | host·port·database·user·password·auth_source·tls | MongoDB 7 |
| `influxdb` | og_influxdb_fdw (HTTP, InfluxQL) | host·port·database(버킷)·password(토큰)·ssl | InfluxDB 2.7, 3만 점 |
| `clickhouse` | og_clickhouse_fdw (HTTP) | host·port·database·user·password·ssl | ClickHouse 24.8, 100만 행 |
| `snowflake` | og_snowflake_fdw (SQL API v2) | account·warehouse·database·schema·role·user·password(PAT 또는 PKCS#8 키) | 모의 서버 — **실계정 미검증** |
| `bigquery` | og_bigquery_fdw (REST) | project·dataset·location·password(서비스 계정 JSON 또는 토큰) | bigquery-emulator — **실계정 미검증** |
| `elasticsearch` | og_elastic_fdw (SQL 엔드포인트) | host·port·index·user·password·ssl·tls_verify | Elasticsearch 8.15 |
| `opensearch` | og_opensearch_fdw (SQL 플러그인) | elasticsearch 와 같음 | OpenSearch 2.17 (HTTPS 자체 서명) |

- 모든 엔진: `timezone` 매개변수(원천의 시간대 없는 날짜시각을 어느 시간대로 읽을지).
- 화면(데이터소스 탭 연결 폼)은 엔진을 묶음별로 보여 주고, 엔진마다 필요한 칸만 받는다(비밀 키는 여러 줄 입력란, TLS·인증서 검증 선택).
- 브리지(`src/main/fabric-bridge.js`)는 이 설치에 실제로 있는 커넥터의 엔진만 연다(`src/main/runtime.js` `fabricEngines()`).

## 3. 구조

### 3.1 og_connectors (새 확장, `fdw/og_connectors`)
- pgrx 0.19 + 이 저장소가 패치한 supabase-wrappers 0.2.4. **C 클라이언트 라이브러리 없이 Rust 만**으로 빌드 → 세 OS 같은 코드.
- 확장 하나에 FDW 10개: `og_sqlite_fdw`, `og_mongodb_fdw`, `og_influxdb_fdw`, `og_clickhouse_fdw`, `og_snowflake_fdw`, `og_bigquery_fdw`,
  `og_elastic_fdw`, `og_opensearch_fdw`, `og_mysql_fdw`, `og_sqlserver_fdw`.
- 모두 읽기 전용, `IMPORT FOREIGN SCHEMA` 지원(원천 타입 → PostgreSQL 타입은 C 커넥터와 같게 맞춤).
- 파일: `sql.rs`(SQL 원천 공통 — 방언 `Dialect`, 조건·정렬·LIMIT·집계 변환), `pushdown.rs`(조인 넘김), `core.rs`(값 변환·옵션),
  원천별 `mysql.rs`·`sqlserver.rs`·`sqlite.rs`·`clickhouse.rs`·`snowflake.rs`·`bigquery.rs`·`elastic.rs`·`influx.rs`·`mongo.rs`.
- 행은 작업 스레드가 원천에서 받아 채널로 넘긴다. 중간에 멈추면 MySQL 은 `KILL QUERY`, SQL Server 는 연결을 끊어 원천 문장도 멈춘다.
- TLS: rustls. SQL Server 드라이버가 aws-lc 를, 나머지가 ring 을 끌어와 `_PG_init` 에서 ring 을 기본값으로 지정한다.

### 3.2 원천으로 넘기는 것과 정확성 원칙
- **단일 테이블**: 조건(비교·IN·IS NULL·LIKE), ORDER BY + LIMIT, COUNT/SUM/AVG/MIN/MAX + GROUP BY. PostgreSQL 이 넘긴 조건을 한 번 더 검사한다.
- **조인**(`pushdown.rs`, 2026-12-04 이식): 같은 서버 테이블끼리의 JOIN(INNER·LEFT·RIGHT·FULL, EXISTS·NOT EXISTS)과 그 위의
  GROUP BY·집계·HAVING·ORDER BY·LIMIT 을 **한 문장**으로. 대상: MySQL/MariaDB·SQL Server·SQLite·Snowflake·BigQuery.
- 원칙: **원천의 답이 PostgreSQL 과 다를 수 있으면 넘기지 않는다** — 답은 넘김과 무관하고 전송량만 달라진다.
  - `LIKE` 의 이스케이프(`\_`, 2026-12-29): 역슬래시가 든 패턴은 `Dialect::LIKE_ESCAPE` 를 따른다. Cypher `STARTS WITH 'A_1'` 이 이 형태로 온다.
    MySQL·ClickHouse 는 그대로, SQLite·Elasticsearch 는 `ESCAPE '\'` 를 붙여 보내고, Snowflake·BigQuery·OpenSearch 는 보내지 않는다
    (Snowflake 는 기본 이스케이프가 없고, BigQuery 는 에뮬레이터로만 시험했다). SQL Server 는 원래 `LIKE` 를 보내지 않는다.
  - MySQL·SQL Server 기본 콜레이션은 대소문자·뒤 공백을 무시한다(`'Switch-03' = 'SWITCH-03'`, `'서울' = '서울 '` 이 참).
    단일 테이블에서는 텍스트 `=`·`IN` 을 거르는 용도로만 보내고(PostgreSQL 이 재검사), `<>`·텍스트 DISTINCT 는 보내지 않는다.
    조인째 넘길 때는 재검사가 없으므로 이진 비교로 보낸다:
    - MySQL: `CONVERT(x USING utf8mb4) COLLATE utf8mb4_bin` + `CHAR_LENGTH`
    - SQL Server: `CAST(x AS nvarchar(max)) COLLATE Latin1_General_BIN2` + `DATALENGTH`
    - 앞에 평범한 `=` 를 함께 두어 원천 인덱스는 그대로 쓴다.
  - 텍스트 정렬(콜레이션 순서)·실수 정렬(NaN)·산술·함수는 넘기지 않는다. AVG 는 실수만(정수 AVG 는 원천마다 자릿수가 다름).
  - SQLite 는 날짜·시각·numeric·불리언이 임의 형식 텍스트일 수 있어 그 비교는 넘기지 않는다.
  - ClickHouse(외부 조인의 NULL 처리 차이)·Elasticsearch(조인 없음)는 조인을 넘기지 않는다.
- 끄기: `SET og_connectors.pushdown = off` (조인 넘김 전체. 단일 테이블 넘김은 그대로).

### 3.3 엔진 (`sources/ontological/engine/src/fabric/mod.rs`, 패치 `patches/ontological/0011`)
- 새 엔진 분기(sqlite·mongodb·influxdb·clickhouse·snowflake·bigquery·elasticsearch·opensearch), `timescaledb` 별칭.
- MySQL·SQL Server: og_connectors 가 설치돼 있으면 og_mysql_fdw·og_sqlserver_fdw, 없을 때만 mysql_fdw·tds_fdw.
  MindsDB 엔드포인트(`mindsdb`)는 mysql_fdw 가 있으면 그것.
- mysql_fdw 로 들여올 때 `YEAR`·`TINYBLOB` 열이 `type does not exist` 로 실패하던 것: 공간 타입처럼 임시 도메인으로 들여온 뒤 smallint·bytea 로.
- 엔진 시험 `engine/tests/sql/14_fabric_statements.sql`: 모르는 엔진·필수 매개변수 누락·없는 SQLite 파일 오류와 뒷정리.

### 3.4 supabase-wrappers 패치 (`fdw/vendor/supabase-wrappers-0.2.4.patch`)
- 기존 수정에 더해 `group_by_pushable` 훅: 텍스트로 묶는 GROUP BY 를 원천이 정확히 못 할 때 넘기지 않게.

## 4. 빌드 (OS 별)

| | Rust 커넥터 (og_connectors·databricks_fdw) | C 커넥터 |
|---|---|---|
| 공통 | `bash scripts/build-connectors.sh [stage\|install]` (`build-all.sh` 가 부름) | |
| Linux | 위 스크립트 | `scripts/build-fdw-linux.sh`: mysql_fdw + MariaDB Connector/C, oracle_fdw + Instant Client 23 + libaio, tds_fdw + FreeTDS |
| macOS | 위 스크립트 (서명 `codesign -s -`) | `scripts/build-fdw.sh` (기존) |
| Windows | `scripts/win/build-windows.sh` 가 위 스크립트를 부름 (CI `.github/workflows/windows.yml`, 캐시 추가) | oracle_fdw 공식 배포 DLL + Instant Client. MySQL·SQL Server 는 Rust 판 |

- `build-connectors.sh`: crates.io 의 supabase-wrappers 0.2.4 를 받아 패치를 적용(패치가 바뀌면 다시), `cargo pgrx package` 로 SQL 파일을 만들고
  모듈은 일반 빌드로 만든다 — pgrx package 는 `--no-gc-sections` 로 링크해 쓰지 않는 코드가 남아 두 배 크기였다
  (og_connectors 30.3 → 19.3 MB, databricks_fdw 5.3 → 4.2 MB). 설치는 복사 후 이름 바꾸기(실행 중 서버는 기존 모듈 유지, 새 연결부터 새 모듈).
- 릴리스 프로필: opt-level 3, fat LTO, codegen-units 1. opt-level "s" 는 4.7 MB 작지만 스캔이 약 45% 느려 쓰지 않았다.
- 현재 크기: og_connectors 20.1 MB, databricks_fdw 4.2 MB, Linux Instant Client(`runtime/pg/lib/oracle`) 144 MB.
- THIRD_PARTY_NOTICES: `scripts/third-party-notices.py` 가 og_connectors·databricks_fdw 의 Rust 크레이트와 수정한 supabase-wrappers 도 모은다.

## 5. 시험

- `bash scripts/test-connectors.sh` — Docker 로 원천 서버를 띄워(이름 `lite-conn-*`, 127.0.0.1 만) 처음 만들 때만 데이터를 넣고,
  runtime/pg 로 만든 임시 PostgreSQL(:27499, `.cache/connectors-test`)에서 `scripts/connectors/fabric-engines.sql` 을 실행한다.
  앱 DB 는 건드리지 않는다. `--down` 은 컨테이너·임시 서버 정리.
  - 엔진마다 CREATE DATASOURCE → SHOW DATASOURCES/TABLES/COLUMNS → 가상 노드 → Cypher → 원천 간 관계(ClickHouse → SQLite) → REFRESH → DROP.
  - MySQL YEAR·SET·TINYBLOB, SQL Server DATETIME·SMALLDATETIME·TIME·uniqueidentifier 값 확인.
  - og_mysql_fdw·og_sqlserver_fdw 직접: 대소문자 정확성 검사, 10만 행 집계, 원천 간 조인, **조인 넘김 켬/끔 결과 대조 8건**(다르면 실패).
  - 시험 데이터: `scripts/connectors/seed*.{sql,js,py}`, `search-equipment.json`. Snowflake 모의 서버 `scripts/connectors/snowflake-mock.py`
    (SQL API 형태, PAT·키 쌍 JWT 검사, 202 폴링·파티션).
- 결과(2026-12-04, Linux): 전체 통과, 8.0초(컨테이너가 이미 떠 있을 때).
- Oracle 은 별도 컨테이너로 수동 확인(이 스크립트에 없음, 기존 `scripts/test-fabric-engines.sh` 에 있음).

## 6. 실측

### 6.1 데이터소스 연결 (CREATE DATASOURCE, ms)
| SQLite | TimescaleDB | MongoDB | InfluxDB | ClickHouse | Elasticsearch | OpenSearch | BigQuery* | Snowflake* | MySQL | MariaDB | SQL Server | Oracle |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 16 | 53 | 38 | 12 | 12 | 26 | 43 | 48 | 41 | 36 | 34 | 33 | 2,411 |

\* 에뮬레이터·모의 서버

### 6.2 조인 넘김 (MySQL 8.4, reading 10만 행, ms, 2회)
| 질의 | 기존 C mysql_fdw | Rust 넘김 켬 | Rust 넘김 끔 |
|---|---|---|---|
| 조인 결과 10만 행 | 598~633 | 280~305 | 330~336 |
| 조인 + GROUP BY | 102~106 | 100~102 | 208~235 |
| 조인 + ORDER BY … LIMIT 10 | 44~46 | 45~48 | 273~294 |
| Cypher 관계 질의(같은 원천, 조건, 4만 행) | — | 203~212 | 305~321 |

- 넘김 켬/끔 결과 대조 24건(MySQL 15·SQL Server 7·SQLite 2) 모두 같은 행, 23건 넘김.
- 원천이 나쁜 실행 계획을 고르면(인덱스 없는 조건) 작은 표에서 넘김이 더 느린 경우가 있다 — 예: MySQL NOT EXISTS 26 → 95 ms. 답은 같다.
- Cypher 의 `count(r)` 집계는 엔진이 계산해 넘김과 무관(1.2~1.6초).

### 6.3 기타
- SQL Server 10만 행 count·sum·avg: 원천 집계 38~40 ms (sqlcmd 직접 0.78초).
- ClickHouse 100만 행 스캔 440~460 ms, MongoDB 2만 행 65 ms (릴리스 프로필 비교 때).

## 7. 함께 고친 결함

| 결함 | 원인 | 조치 |
|---|---|---|
| MySQL `INT/BIGINT UNSIGNED` 가 int/bigint 로 들어와 큰 값 읽기 실패 | mysql_fdw 가 DATA_TYPE 만 봄(unsigned 는 COLUMN_TYPE 에) | `patches/mysql_fdw/0002` |
| MySQL `SET` 열이 있는 테이블을 통째로 건너뜀 | mysql_fdw 가 SET 미지원 | 같은 패치, text 로 |
| MySQL `YEAR`·`TINYBLOB` 열에서 `type does not exist` | mysql_fdw 가 MySQL 타입 이름 그대로 씀 | 엔진 임시 도메인 |
| Linux tds_fdw 에서 DATETIME `invalid input syntax … "Jun  1 2024 06:30:00:000PM"` | FreeTDS 기본 날짜 형식 | FreeTDS `locales.conf`(ISO 형식) 함께 설치 |
| og 커넥터 json 열 값 깨짐(`\x01…`) | json 형에 jsonb 바이너리를 넣음 | `core.rs` 수정 |
| Snowflake 타임스탬프 1µs 어긋남, NUMBER(38,0) 이 numeric | 소수 7자리 반올림, 형 매핑 | 수정 |
| og 커넥터 첫 HTTPS 사용 때 rustls 패닉 | 암호 모듈 둘 | `_PG_init` 에서 ring 지정 |
| 커넥터 모듈 크기 두 배 | pgrx package 의 `--no-gc-sections` | 빌드 방식 변경 |

## 8. 남은 일 · 결정 필요

1. **기존 MySQL·SQL Server 데이터소스**(통신 장애 프로젝트의 MariaDB 포함)는 C 커넥터 그대로다. 서버가 쓰는 FDW 는 바꿀 수 없어,
   해제 후 다시 연결해야 Rust 판이 되고 가상 노드도 다시 만들어야 한다. 옮길지 결정 필요. 그동안 C 커넥터는 계속 빌드·탑재한다.
2. **Snowflake·BigQuery 실계정 검증** — 계정을 받으면 `fabric-engines.sql` 의 t_sf·t_bq 를 실주소로 바꿔 확인.
3. **Windows·macOS 빌드 미실행** — Windows 는 CI 로만 확인 가능하고 `fdw/` 가 git 에 들어가야 한다(현재 미추적). macOS 는 `build-all.sh` 로.
4. ClickHouse·Elasticsearch 조인 넘김(ClickHouse 는 `join_use_nulls`·EXISTS 처리 필요).
5. MySQL 조인 넘김의 텍스트 이진 비교는 두 열의 콜레이션이 서로 다르면 원천이 `Illegal mix of collations` 로 거절할 수 있다(드묾). 그때는 `og_connectors.pushdown = off`.
6. 커밋 안 함.

## 9. 반영 위치와 되돌리기

- `runtime/pg` 에 반영: `ontological.so`(이전 `.cache/backup-connectors-20261204/`), `og_connectors.so`, `databricks_fdw.so`
  (이전 `.cache/databricks_fdw.so.bak-20261204b`), `mysql_fdw.so`·`oracle_fdw.so`·`tds_fdw.so`, `lib/oracle`, `lib/libsybdb.so.5`, `share/freetds`.
- 화면 `overlay/studio-frontend/src/lite/FabricDataSourcePanel.vue`(이전 `.cache/backup-connectors-20261204/FabricDataSourcePanel.vue.orig`).
- 비상 스위치: `SET og_connectors.pushdown = off`(조인 넘김), 엔진의 Rust 우선을 끄려면 og_connectors 를 빼거나 엔진 패치 0011 의 분기를 되돌린다.

## 10. 바뀐 파일

- 새 파일: `fdw/og_connectors/`, `scripts/build-connectors.sh`, `scripts/test-connectors.sh`, `scripts/connectors/`,
  `patches/ontological/0011-fabric-og-connectors-engines.patch`, `patches/mysql_fdw/0002-import-unsigned-integers-and-set-columns.patch`, 이 문서.
- 수정: `sources/ontological/engine/src/fabric/mod.rs`, `engine/tests/sql/14_fabric_statements.sql`, `fdw/vendor/supabase-wrappers-0.2.4.patch`,
  `src/main/fabric-bridge.js`, `src/main/runtime.js`, `overlay/studio-frontend/src/lite/FabricDataSourcePanel.vue`, `scripts/build-all.sh`,
  `scripts/build-fdw-linux.sh`, `scripts/win/build-windows.sh`, `scripts/third-party-notices.py`, `.github/workflows/windows.yml`,
  `HANDOVER.md`, `docs/DEVELOPMENT.ko.md`, `docs/fabric-troubleshooting.ko.md`.
