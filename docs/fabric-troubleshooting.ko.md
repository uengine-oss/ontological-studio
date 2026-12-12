# 패브릭(데이터소스) 오류 정리 — 증상 · 원인 · 조치 · 예방

이기종 원천(MariaDB·PostgreSQL)을 붙여 온톨로지를 만들다 실제로 겪은 오류를 모았다. 다시 생길 수 있는 것은
엔진·브리지·화면을 고쳐 막았고(패치 `patches/ontological/0006-…`), 구조상 못 막는 것은 피하는 법을 적었다.
2026-11-10, Linux 서버 모드(systemd `ontological-studio`, UI :27080 · 브리지 :27900 · Ontological DB :27432) 기준.

| # | 증상 (화면/로그 문구) | 상태 |
|---|---|---|
| 1 | 엔진 목록에 MySQL·MariaDB 가 없음, "이 설치에는 mysql 커넥터가 없습니다" | 빌드 수정 |
| 2 | 연결 시 `type "linestring" does not exist`, `schema "src_oss" does not exist` | 엔진 수정 |
| 3 | 질의 때 `operator does not exist: text = integer` | 엔진 수정 (생성 시 거부) |
| 4 | 미리보기 HTTP 501 또는 "가상 노드가 없습니다" / 행동·바인딩 "SQL 검증 실패 (HTTP 501)" | 엔진+브리지 수정 (SHOW ROWS, `FABRIC_BRIDGE_SQL`) |
| 5 | 복합키 테이블을 가상 노드로 못 만듦 | 피하는 법 |
| 6 | MariaDB DATETIME 이 9시간 어긋남 | 엔진+화면 수정 (원천 시간대) |
| 7 | 엔진 교체 중 서비스가 죽음 | 절차 |
| 8 | 고친 엔진이 다시 빌드하면 사라짐 | 절차 |
| 9 | SQL Server `invalid input syntax for type timestamp: "Jun  1 2024 06:30:00:000PM"` (Linux tds_fdw) | 빌드 수정 |
| 10 | MySQL·SQL Server 에서 `name = 'switch-03'` 이 `Switch-03`·`SWITCH-03` 까지 돌려줌 (C 커넥터) | Rust 커넥터로 통일 |
| 11 | og_connectors 를 처음 쓸 때 `Could not automatically determine the process-level CryptoProvider` | 커넥터 수정 |
| 12 | 조인 조건 · WHERE 의 `= (SELECT MAX(…) FROM …)` 이 오류 없이 0행 (MySQL · SQL Server · SQLite 등 og_connectors 원천) | 커넥터 수정 (0.1.4 는 피하는 법) |

---

## 1. Linux 에 mysql_fdw 가 없다

- **증상**: 데이터소스 연결 창에서 MySQL · MariaDB 가 "이 설치에 없음"으로 비활성. 브리지가 `engines: ["postgres"]` 만 알린다.
- **원인**: `scripts/build-fdw.sh` 가 macOS 전용(Homebrew 경로)이라 Linux 빌드에서는 커넥터를 건너뛰었다.
- **조치**: `scripts/build-fdw-linux.sh` 추가 — MariaDB Connector/C 3.4.11(시스템 OpenSSL, 클라이언트 플러그인 정적)을
  `.cache/fdw-linux` 에 빌드하고 mysql_fdw 가 `$PG_PREFIX/lib/libmariadb.so.3` 를 절대 경로로 열게 한다.
  `build-all.sh` 의 Linux 분기가 이것을 부른다.
- **확인**: `curl -s :27900/fabric-bridge/fabric/overview` 와 연결 창의 엔진 목록.

## 2. 원천 고유 타입이 IMPORT 를 깨뜨린다 (공간 타입, YEAR·SET, PostgreSQL ENUM)

- **증상**
  - MariaDB: `type "linestring" does not exist` (GEOMETRY/POINT/LINESTRING… 컬럼)
  - PostgreSQL: `schema "src_oss" does not exist` / `type "src_oss.svc_type" does not exist` (사용자 정의 ENUM 컬럼)
- **원인**: `IMPORT FOREIGN SCHEMA` 가 원천 타입 이름을 그대로 로컬 DDL 에 쓴다. mysql_fdw 는 ENUM 은 text 로 바꾸지만
  공간 타입은 이름 그대로, postgres_fdw 는 ENUM 을 `원격스키마.타입` 으로 적는다. 로컬에 그 타입이 없으니 실패.
- **조치 (엔진 `fabric/mod.rs` `import_schema`)**
  - mysql: 공간 타입 이름의 임시 `bytea` 도메인을 만들어 들여온 뒤 컬럼을 `bytea`(WKB) 로 바꾸고 도메인을 지운다.
    같은 방법으로 `YEAR`→smallint, `TINYBLOB`→bytea(2026-12-04, `type "year" does not exist` — Linux 의 C mysql_fdw).
    `SET` 열이 있는 테이블은 mysql_fdw 가 아예 건너뛰었다("skipping import … SET columns are not supported") → `patches/mysql_fdw/0002` 로 text.
    Windows 의 og_mysql_fdw 는 처음부터 이 타입들을 PostgreSQL 형으로 들여온다.
  - postgres: 원천 `pg_enum` 을 읽어(임시 외부 테이블) 같은 이름의 text 도메인으로 들여온 뒤, 데이터소스 스키마에 같은
    값의 로컬 ENUM 을 만들고 컬럼(배열 포함)을 그 타입으로 바꾼다. 데이터소스를 지우면 그 ENUM 도 함께 지운다.
- **남는 한계**: 공간 컬럼은 bytea 로만 읽힌다(좌표 연산 불가). 좌표가 필요하면 원천에 위경도 숫자 컬럼을 두거나
  뷰 노드에서 바꾼다.

## 3. 타입이 다른 속성끼리 관계를 만들면 질의 때 터진다

- **증상**: 관계는 만들어지는데, 그 관계를 지나는 모든 질의가 `operator does not exist: text = integer` 로 실패.
- **원인**: 가상 관계는 `a.prop = b.prop` 등가 조인이다. `'00031'`(CHAR) 와 `31`(INT), `'L00031'` 와 `31` 처럼
  표현이 다른 키는 비교 연산자가 없다. 예전에는 생성 때 검사하지 않아 원인이 질의 쪽에서야 드러났다.
- **조치 (엔진)**: `og_create_virtual_rel` 이 두 속성의 타입 계열(number / date-time / text …)을 비교해 다르면 거부한다.
  화면에는 "두 속성의 타입이 달라 … 뷰 노드를 만들고 그 속성으로 이으세요" 로 보인다.
- **피하는 법**: 한쪽을 변환한 **뷰 노드**를 만들고 그 속성으로 잇는다.
  ```sql
  CREATE VIRTUAL NODE AffectedCable IN telecom KEY obj_sn AS
    SELECT obj_sn, obj_ref::int AS cbl_sn FROM telecom_tts.trbl_affected_obj WHERE obj_div = 'CB'
  CREATE VIRTUAL RELATIONSHIP AFFECTS IN telecom FROM AffectedCable(cbl_sn) TO GisCable(CBL_SN)
  ```
  (위 두 문장은 이 데이터셋에서 실행해 확인했다.) 배열(`integer[]`)과 스칼라, 시간 구간(티켓↔알람 시간창)도 등가 조인이 아니므로 같은 방식(뷰 노드에서 `unnest`·조건)으로 푼다.

## 4. 미리보기가 501 이거나 "가상 노드가 없습니다"

- **증상**: Studio 데이터소스 화면의 미리보기가 `HTTP 501 — 이 패키지에서는 원천 DB에 임의 SQL을 보내지 않습니다`, 또는
  데이터소스 탭에서 빈 표 + "가상 노드가 없습니다".
- **원인**: 브리지는 설계상 패브릭 **문장**만 보낸다(HANDOVER §6). 그런데 테이블을 읽는 문장이 가상 노드(Cypher)뿐이라,
  KEY 를 고르기 전(=내용을 보기 전)에는 볼 방법이 없었다. MindsDB 문장·스키마 지정 SQL 로 우회해도 같은 501 이다.
- **조치**
  - 엔진: 패브릭 문장 `SHOW ROWS FROM <데이터소스>.<테이블> [LIMIT n]` 추가 (읽기 전용, n ≤ 200, 등록된 데이터소스의 테이블만).
  - 브리지: 가상 노드가 없는 테이블의 미리보기를 `SHOW ROWS` 로 돌려준다(컬럼 순서는 `SHOW COLUMNS`). 임의 SQL 경로는 여전히 없다.
- **가상 노드가 있어도 501 인 것**: Studio 구축 에이전트의 `datasource_query_preview`, `behavior_create`(SQL 템플릿 검증),
  클래스 바인딩 검증, `datasource_view_create`(MindsDB 식 뷰)는 가상 노드가 아니라 SQL 로 원천을 읽는다
  (`text2sql/direct-sql`, `POST /api/query`). 기본 설정에서는 브리지가 이를 501 로 막는다. 로그: `backend.log` 의
  `POST …/fabric-bridge/text2sql/direct-sql "501"`, 에이전트 쪽 문구는 "SQL 검증 실패 — 실행 실패 (HTTP 501)".
  - `OG_STUDIO_ALLOW_RAW_SQL=1` 은 **포털**(`/api/sql`, 슈퍼유저 풀)의 스위치다. 브리지와 무관하고, 켜면 포털에 슈퍼유저 SQL 이 열리므로 쓰지 않는다.
  - **조치**: 사용자 데이터 폴더의 `studio.env` 에 `FABRIC_BRIDGE_SQL=true` (+ `FABRIC_BRIDGE_SQL_TIMEZONE=Asia/Seoul`) → 서비스 재시작.
    브리지(`src/main/fabric-sql.js`)가 그 SQL 을 Ontological DB 안에서 데이터소스 외부 테이블 위에 실행한다.
    - 실행 역할 `og_fabric_sql`: 데이터소스 스키마 읽기 + `mindsdb` 스키마의 뷰 소유만. `og_catalog`·사용자 매핑·역할 전환은 거부(확인함).
    - `SELECT`/`WITH` 한 문장, 읽기 전용 트랜잭션, 시간 상한, 최대 1000행. `CREATE/DROP VIEW mindsdb.<이름>` 만 받는다.
    - 테이블은 `<데이터소스>.<테이블>` 또는 이름만(모든 데이터소스 스키마를 search_path 로 찾음). MindsDB 식 `` `x` `` 와
      `SELECT * FROM `ds` ( … )` 를 받고, MariaDB 대문자 이름(`TB_CBL_LINE`, `CBL_SN`)은 따옴표 없이 써도 맞춰 준다.
    - 문법은 **PostgreSQL** 이다(MySQL 함수 `DATE_FORMAT` 등은 안 됨). 오류는 엔진 메시지 그대로 돌아간다.
    - 데이터소스를 다시 등록하면(외부 테이블 재생성) 그 위의 `mindsdb` 뷰는 함께 지워진다 → 뷰를 다시 만든다.
  - **시간대**: 세션 시간대가 `FABRIC_BRIDGE_SQL_TIMEZONE` 이다. `CURRENT_DATE - 1`("어제")·`now()` 와 MariaDB `DATETIME`(KST 벽시계,
    외부 테이블에서는 시간대 없는 `timestamp`)이 같은 시계로 비교된다. UTC 로 두면 00~09시 KST 에 "어제"가 하루 어긋난다.
- **여전히 Cypher 만 되는 것**: 가상 노드 미리보기·질의. 위 스위치를 끄면 Studio 의 SQL 기능은 다시 501 이다.

## 5. 복합키 테이블은 가상 노드 KEY 를 못 고른다

- **증상**: `CREATE VIRTUAL NODE … KEY a` 로 만들면 같은 id 의 행이 겹쳐 하나만 보이거나, KEY 로 쓸 단일 컬럼이 없다.
- **원인**: 노드 id 는 KEY 컬럼 하나로 만든다(`og_make_id`). (CBL_SN, PT_SEQ) 같은 복합 PK 는 표현할 수 없다.
- **피하는 법** (둘 중 하나)
  - 원천에 대리키를 둔다: MariaDB `… INT NOT NULL AUTO_INCREMENT UNIQUE`, PostgreSQL `… GENERATED BY DEFAULT AS IDENTITY UNIQUE`.
  - 원천을 못 바꾸면 뷰 노드로 키를 만든다: `CREATE VIRTUAL NODE RoutePt KEY pt_key AS SELECT "CBL_SN" || '-' || "PT_SEQ" AS pt_key, … FROM telecom_gis."TB_CBL_ROUTE_PT"`.

## 6. 시간대 없는 날짜시각이 9시간 어긋난다

- **증상**: MariaDB `DATETIME 2026-11-08 18:00:00`(KST 벽시계)이 노드에서 `2026-11-08T18:00:00Z` 로 보인다 — 9시간 늦음.
  같은 사건을 PostgreSQL `TIMESTAMPTZ` 쪽과 비교하면 어긋난다.
- **원인**: `DATETIME`(그리고 PostgreSQL `timestamp`)에는 시간대가 없다. 노드 속성은 `timestamptz` 라 변환할 때
  Ontological 서버 시간대(`Etc/UTC`)로 해석했다.
- **조치**: 데이터소스 매개변수 `timezone` (IANA 이름, 예 `Asia/Seoul`).
  - 엔진: 연결 때 `pg_timezone_names` 로 검증(오타는 `unknown timezone '…'` 로 거부), 가상 노드 뷰가 시간대 없는 컬럼을
    `col AT TIME ZONE '<tz>'` 로 읽는다.
  - 화면: 연결 창 「원천 시간대」 칸. 비우면 예전처럼 UTC.
- **이미 등록된 데이터소스**: 매개변수는 연결 때만 정해진다. 가상 노드를 지우고 다시 연결 → 노드를 다시 만든다
  (데이터셋 쪽은 `python3 register_ontological.py --recreate`).
- **확인**: `FmPm.measure_dt` 가 원천 `18:00`(KST) → `09:00Z`.

## 7. 엔진(.so) 교체 중 서비스가 죽는다

- **증상**: `cargo pgrx install` 중이나 직후 PostgreSQL 백엔드가 SIGBUS/SIGSEGV, 서비스 재시작.
- **원인**: `install` 은 사용 중인 `ontological.so` 를 제자리에서 덮어쓴다. 이미 매핑된 파일이 바뀌면 그 프로세스가 죽는다.
- **절차**
  ```bash
  cd ~/ontological-studio && source scripts/env.sh && export CARGO_TARGET_DIR=$CACHE/target
  (cd vendor/ontological/engine && cargo pgrx package --no-default-features --features pg16 --pg-config "$PG_PREFIX/bin/pg_config")
  PKG=$CACHE/target/release/ontological-pg16$ROOT/runtime/pg; LIB=runtime/pg/lib/postgresql
  B=.cache/backup-$(date +%Y%m%d%H%M%S); mkdir -p $B && cp $LIB/ontological.so $B/      # 되돌릴 것
  cp $PKG/lib/postgresql/ontological.so $LIB/.ontological.so.new && mv $LIB/.ontological.so.new $LIB/ontological.so
  cp $PKG/share/postgresql/extension/ontological--0.1.0.sql runtime/pg/share/postgresql/extension/
  sudo systemctl restart ontological-studio
  ```
  `mv` 는 새 inode 로 바꾸므로 돌던 프로세스는 옛 파일을 계속 본다. 재시작 뒤 확장의 C 함수를 `fmgr_c_validator` 로 훑어
  심볼이 다 있는지 본다. 생성된 SQL 이 설치본과 주석만 다르면 `ALTER EXTENSION` 은 필요 없다.
  주석 말고도 다르면(테이블 컬럼·함수 인자) 확장 버전이 같아도 카탈로그를 맞춰야 한다 — `scripts/migrations/` 의 SQL 을
  새 `.so` 를 넣은 직후·재시작 전에 슈퍼유저로 실행한다. 함수 인자 수가 바뀐 채로 두면 새 `.so` 가 옛 정의로 불려 잘못 읽는다.
  예: 2026-11-10 상류 main 으로 올리며 `og_grant`·`og_revoke` 에 graph 인자, `og_catalog.grantee.graph` 추가(`ontological-0001-…`).

## 8. 고친 엔진이 다시 빌드하면 사라진다

- **원인**: `vendor/ontological` 은 생성물이다. `fetch-sources.sh` 가 원본(없으면 `sources/` 스냅숏) + `patches/ontological/*.patch` 로 매번 다시 만든다.
- **절차**: `vendor/` 에서 고치고 빌드·확인한 뒤
  1. 같은 파일을 `sources/ontological/…` 에 복사,
  2. `git show HEAD:sources/…`(a) 와 고친 것(b)으로 `diff -ruN a b > patches/ontological/00NN-….patch`,
  3. a 에 패치를 다시 대어 b 와 같은지 확인.
  지금 패치: `0006-fabric-import-types-show-rows-timezone-rel-typecheck.patch` (§2·§3·§4·§6).

---

## 9. SQL Server 의 DATETIME 이 날짜로 읽히지 않는다 (Linux tds_fdw)

- **증상**: `DATETIME`·`SMALLDATETIME` 열을 읽으면 `invalid input syntax for type timestamp: "Jun  1 2024 06:30:00:000PM"`. DATE·DATETIME2 는 정상.
- **원인**: DB-Library 는 이 두 형을 문자열로 바꿔 넘기는데, 그 형식이 FreeTDS `locales.conf` 의 `date format` 이다. FreeTDS 기본값은 PostgreSQL 이 못 읽는다.
- **조치**: `build-fdw-linux.sh` 가 FreeTDS 를 `--sysconfdir=$PG_PREFIX/share/freetds` 로 빌드하고 그 자리에 `%Y-%m-%d %H:%M:%S.%z`(%z = 밀리초) 형식 파일을 둔다.
  Windows 판(og_sqlserver_fdw, Rust)은 TDS 값을 직접 해석해 이 문제가 없다.
- **확인**: `SELECT legacy_at FROM <ds>.equipment` 가 `2024-06-01 18:30:00.997` 처럼 나온다(DATETIME 은 1/300초 단위라 밀리초가 반올림된다).

## 10. 대소문자 무시 콜레이션 — 같은 조건, 다른 결과?

- **증상(없어야 정상)**: MySQL 기본 `utf8mb4_0900_ai_ci`, SQL Server 기본 `SQL_Latin1_General_CP1_CI_AS` 는 `'switch-03' = 'SWITCH-03'`, `'서울' = '서울 '` 을 참으로 본다.
- **설계**: og_mysql_fdw·og_sqlserver_fdw 는 텍스트 `=`·`IN` 을 원천으로 넘기되(원천 결과가 정답을 포함하는 상위 집합) PostgreSQL 이 같은 조건으로 한 번 더 거른다.
  원천 결과가 정답보다 작아질 수 있는 `<>`·`NOT IN`, 텍스트 GROUP BY·DISTINCT·MIN/MAX 는 넘기지 않는다. 그래서 답은 PostgreSQL 과 같다.
  조인째 넘길 때(PostgreSQL 이 다시 검사하지 않음)는 텍스트 `=`·GROUP BY 를 이진 콜레이션 + 길이 비교로 보낸다(MySQL `utf8mb4_bin` +
  `CHAR_LENGTH`, SQL Server `Latin1_General_BIN2` + `DATALENGTH`).
  C 판 mysql_fdw·tds_fdw 는 원천 콜레이션대로 비교한다. 2026-12-04 부터 엔진이 모든 OS 에서 Rust 판을 쓰므로 새 데이터소스는 OS 와 상관없이
  같은 답이다. 그 전에 만든 MySQL·SQL Server 데이터소스는 C 커넥터 그대로다 — 바꾸려면 해제 후 다시 연결한다(가상 노드도 다시 만들어야 함).
- **확인**: `scripts/connectors/fabric-engines.sql` 의 `my_exact_text`·`ms_exact_text`.

## 11. 두 개의 TLS 암호 모듈

- **증상**: og_connectors 의 HTTPS 원천(OpenSearch·Snowflake·BigQuery)을 처음 쓸 때 rustls 패닉 `Could not automatically determine the process-level CryptoProvider`.
- **원인**: SQL Server 드라이버(tiberius → tokio-rustls)가 aws-lc 를, 나머지가 ring 을 끌어와 rustls 가 기본값을 고르지 못한다.
- **조치**: `_PG_init` 에서 ring 을 프로세스 기본값으로 설치(`fdw/og_connectors/src/lib.rs`).

## 12. `= (SELECT MAX(…))` 하위 쿼리가 오류 없이 0행

- **증상**: Studio 의 SQL 경로(`FABRIC_BRIDGE_SQL=true`, 구축 에이전트의 질의 미리보기 · 행동 SQL)에서 여러 원천을 잇는 질의의 조인 조건에
  `h.c091 = (SELECT MAX(c091) FROM pers.tb33)` 처럼 **상관 없는 스칼라 하위 쿼리**를 쓰면 결과가 0행이다. 오류는 없다. 같은 뜻의 파생 테이블
  조인(`JOIN (SELECT MAX(c091) AS d FROM pers.tb33) m ON h.c091 = m.d`)은 맞게 나온다. 2026-12-13 튜토리얼 예행(정원 관리 실습 원천)에서 구축
  에이전트가 보고했다. `=` 만이 아니라 `<`·`<=` 도 0행이고(`>` 는 우연히 맞음), 숫자 · 날짜 열에서 난다.
- **어디서 나는가**: MySQL(`og_mysql_fdw`) 처럼 og_connectors 가 읽는 원천의 외부 테이블 쪽 조건에서만 난다 — SQL Server · SQLite · MongoDB · InfluxDB 등
  같은 틀을 쓰는 원천도 같다. Oracle(oracle_fdw) · PostgreSQL(postgres_fdw) 쪽 조건은 맞다. 하위 쿼리가 어느 원천을 읽는지는 상관없다(PostgreSQL 의
  MAX 를 MySQL 조건에 써도 0행). 상관 하위 쿼리(`WHERE x.c001 = h.c001`)와 브리지의 문장 정규화(`fabric-sql.js`)는 원인이 아니다.
- **원인**: 하위 쿼리의 값은 PostgreSQL 이 InitPlan 으로 계산해 실행 파라미터(`$0`)로 넘긴다. og_connectors 가 올라탄 supabase-wrappers 0.2.4 는
  `BeginForeignScan` 에서 그 파라미터를 평가하고 곧바로 원천에 질의를 보내는데, 이때는 위 노드의 InitPlan 이 아직 초기화되지 않아 파라미터 자리의
  초깃값(0 — 날짜면 2000-01-01)이 읽힌다. 원천은 `c091 = '2000-01-01'` 로 0행을 돌려주고, 첫 행을 읽을 때 파라미터가 제대로 다시 평가되지만 질의는
  이미 나간 뒤다. PostgreSQL 이 진짜 값으로 다시 거르므로 남는 행이 없다. `EXPLAIN (ANALYZE, VERBOSE)` 에서 외부 테이블 스캔의
  `Wrappers: quals = [… eval_value: … Date(9830) …]`(실행 뒤에는 맞는 값)인데 `actual rows=0` 이고 `Rows Removed by Filter` 가 없다 —
  원천이 아무것도 돌려주지 않았다는 뜻이다. 증빙: `openspec/changes/fabric-subquery-join-empty/specs/fabric-connectors/e2e/`.
- **조치**: `fdw/vendor/supabase-wrappers-0.2.4.patch` — 조건에 실행 파라미터(`PARAM_EXEC`)가 있는 스캔은 `BeginForeignScan` 에서 시작하지 않고
  첫 행을 읽을 때(파라미터를 평가한 뒤) 시작한다(`wants_late_begin`). 조건은 그대로 원천으로 간다(푸시다운 유지). 상관 하위 쿼리처럼 다시 읽는(ReScan)
  스캔도 첫 행 전에는 시작하지 않으므로, 예전처럼 쓸모없는 첫 질의(`= 0`)가 원천에 가지 않는다. 고친 커넥터는 다음 패키지(`npm run build:runtime` 또는
  `bash scripts/build-connectors.sh`)부터 들어간다.
- **0.1.4 에서 피하는 법**: 하위 쿼리를 파생 테이블 조인이나 CTE 로 쓴다 — `JOIN (SELECT MAX(c091) AS d FROM pers.tb33) m ON h.c091 = m.d`.
  상관 없는 하위 쿼리만 해당하고, 상관 하위 쿼리 · 리터럴 비교 · `IN (…)` 목록은 그대로 써도 된다.
- **확인**: `bash scripts/check-connectors-load.sh <runtime/pg>` 의 `ok og_connectors: a restriction with an InitPlan's value …`(SQLite, 서버 없이 —
  CI 가 패키지마다 돌린다. 임시 클러스터 포트는 `CHECK_PG_PORT`, 기본 27599), `scripts/connectors/fabric-engines.sql` 의 `lite_initplan_*` · `my_initplan_*` · `ms_initplan_date` · `cross_initplan_join`.

## 참고: 구조상 한계 (오류처럼 보이지만 설계)

- **발행**: 구축 대화에서 "발행해 줘" 라고 해야 질의가 된다(HANDOVER §5-3).
- **클래스 이름은 전역**: 예제 온톨로지와 같은 이름(Customer·Shipment·Supplier)을 쓰면 인스턴스가 섞인다. 접두어를 붙인다.
- **원천 수준 가상 노드에는 관계를 미리 만들지 않는다**: 시스템 간 관계 발견이 온톨로지 구축의 시험 대상이면,
  관계는 구축 단계에서 만든다(§3 의 타입 검사가 잘못된 조인을 걸러 준다).
- **예전 스택(ontology-studio :15173 + data-fabric :8004)** 은 카탈로그가 따로다. 거기 등록한 것은 :27080 에 안 보인다.
