# 설계 — `= (SELECT MAX(…))` 하위 쿼리 조건이 오류 없이 0행 (구현 뒤 실제에 맞춰 씀)

## 맥락

튜토리얼 예행(정원 관리 실습 원천 — Oracle `FREEPDB1` · PostgreSQL `unitplan` · MySQL `pers`/`eapv`)에서 구축 에이전트가 Studio 의 SQL 경로
(`FABRIC_BRIDGE_SQL=true` → 브리지 `text2sql/direct-sql` → `src/main/fabric-sql.js` → Ontological DB 의 외부 테이블)로 여러 원천을 잇다가
`h.c091 = (SELECT MAX(c091) FROM pers.tb33)` 가 0행이라고 보고했다. 질의 경로의 층은 넷이다.

| 층 | 무엇 | 원인인가 |
|---|---|---|
| 브리지 `fabric-sql.js` | 문장 정규화(따옴표 · 대소문자) · 읽기 전용 역할 | 아니다 — psql 로 슈퍼유저가 같은 SQL 을 바로 돌려도 0행 |
| Ontological 엔진 패치 | 데이터소스 = 외부 테이블 스키마 | 아니다 — 외부 테이블 위의 평범한 PostgreSQL 질의 |
| oracle_fdw · postgres_fdw | Oracle · PostgreSQL 원천 | 아니다 — 같은 모양이 맞게 나온다 |
| **og_connectors(`og_mysql_fdw`) + supabase-wrappers 0.2.4** | 0.1.4 의 MySQL 원천(모든 OS) | **그렇다** |

재현(실습 원천, 고치기 전 → 뒤, 기대값은 파생 테이블 모양): 두 원천 조인 0 → 713, MySQL 날짜 `=` 0 → 716, 숫자 `=` 0 → 445, 날짜 `<` 0 → 728,
PostgreSQL 값을 MySQL 조건에 0 → 1444. 상관 하위 쿼리(726), Oracle(1), PostgreSQL(13)은 전후 모두 맞다. `>` 는 우연히 맞는다(아래 원인 참고).

## 원인

상관 없는 스칼라 하위 쿼리는 PostgreSQL 이 **InitPlan** 으로 한 번 계산해 실행 파라미터(`PARAM_EXEC`, `$0`)로 넘긴다. 외부 테이블 쪽 조건
`c091 = $0` 은 wrappers 가 quals 로 뽑아 커넥터에 주고, og_connectors(`fdw/og_connectors/src/sql.rs` `deparse_qual`)는 파라미터의 `eval_value` 를 원천
SQL 의 리터럴로 쓴다.

wrappers 0.2.4 의 `begin_foreign_scan` 은 파라미터를 평가하고(`assign_parameter_value`) 곧바로 `begin_scan` 으로 원천에 질의를 보낸다. 그런데
`BeginForeignScan` 은 `ExecInitNode` 가 위 노드(예: Aggregate)를 초기화하는 **도중**에 불리고, 그 노드의 InitPlan(`prm->execPlan`)은 위 노드의
초기화가 **끝난 뒤** 붙는다. 그래서 그때의 평가는 InitPlan 을 돌리지 못하고 파라미터 자리의 초깃값 — 0(`palloc0`, NULL 아님) — 을 읽는다.
날짜면 PostgreSQL 기준일 2000-01-01 이다. 원천은 `c091 = '2000-01-01'` 에 0행을 돌려준다. 첫 행을 읽을 때(`iterate_foreign_scan`) 파라미터가 다시
평가되어 진짜 값(2026-11-30)이 되지만 질의는 이미 나간 뒤이고, PostgreSQL 이 진짜 값으로 다시 거르므로(`Filter: (h.c091 = $0)`) 남는 행이 없다.
`<` 는 `< 2000-01-01` 이라 0행, `>` 는 `> 2000-01-01` 이라 전부를 받아 다시 걸러서 우연히 맞는다. 텍스트 열은 맞게 나왔다(초깃값이 텍스트 값으로 읽히지 않아 그 조건이 원천에 보내지지
않은 것으로 보인다 — `deparse_qual` 은 값이 없으면 조건을 보내지 않는다).

```mermaid
sequenceDiagram
    participant EX as PostgreSQL 실행기
    participant AG as Aggregate (InitPlan $0 = MAX)
    participant FS as 외부 테이블 스캔 (wrappers)
    participant SRC as MySQL
    Note over EX,SRC: 고치기 전 (0.1.4)
    EX->>AG: ExecInitNode(Aggregate)
    AG->>FS: ExecInitNode → BeginForeignScan
    FS->>FS: $0 평가 — InitPlan 아직 없음 → 0 (2000-01-01)
    FS->>SRC: SELECT … WHERE c091 = '2000-01-01'
    SRC-->>FS: 0행
    AG->>AG: (초기화 끝) InitPlan 붙음
    EX->>FS: 첫 행 요청 → $0 다시 평가 → InitPlan 실행 → 2026-11-30
    FS-->>EX: 행 없음 (질의는 이미 나감) → 결과 0
    Note over EX,SRC: 고친 뒤 (wants_late_begin)
    EX->>AG: ExecInitNode(Aggregate)
    AG->>FS: BeginForeignScan — 조건에 PARAM_EXEC 가 있으니 시작하지 않음
    EX->>FS: 첫 행 요청 → $0 평가 → InitPlan 실행 → 2026-11-30
    FS->>SRC: SELECT … WHERE c091 = '2026-11-30'
    SRC-->>FS: 716행
    FS-->>EX: 716행
```

## 결정

**틀 패치에서 「실행 파라미터 조건이 있는 스캔은 첫 행에서 시작」** — `fdw/vendor/supabase-wrappers-0.2.4.patch` 의 `src/scan.rs`.

- `FdwState` 에 `started` 를 두고, `wants_late_begin()`(quals 중 `PARAM_EXEC` 파라미터가 있는가)이면 `begin_foreign_scan` 에서 시작하지 않는다.
  `start()` 가 파라미터 지문을 적고 일반 · 집계 스캔을 시작한다.
- `iterate_foreign_scan` 은 원래대로 파라미터를 평가한 뒤(이 평가가 InitPlan 을 돌린다) `started` 가 아니면 `start()` 한다. 시작 실패는 기존 처리처럼
  상태를 버리고 오류를 알린다.
- `re_scan_foreign_scan` 은 아직 시작하지 않았으면 아무것도 하지 않는다(첫 행이 그때의 값으로 시작). 시작한 뒤의 동작(지문이 바뀌면 끝내고 다시 시작,
  같으면 `re_scan`)은 그대로.
- `end_foreign_scan` 은 시작하지 않은 스캔이면 `end_scan` 을 부르지 않는다(행을 하나도 안 읽은 `LIMIT 0` 등).
- 조건은 계산한 값으로 원천에 계속 간다 — EXPLAIN 에서 원천이 716행만 돌려주고 `Rows Removed by Filter` 가 없다(증빙 `explain-after.txt`).
- `PARAM_EXTERN`(준비된 문장의 `$1`)은 실행 전에 값이 있으므로 예전처럼 `BeginForeignScan` 에서 시작한다.
- 상관 하위 쿼리(SubPlan 의 안쪽 스캔)도 `PARAM_EXEC` 라 첫 행에서 시작한다 — 예전에는 실행기 초기화 때 파라미터 초깃값으로 원천 질의를
  한 번 보낼 수 있었고(결과는 ReScan 이 버림) 그 질의가 없어진다. 결과는 전후 같다(726). 집계 푸시다운은 이미 파라미터 조건이 있으면 하지 않는다(기존 패치 `upper.rs`) — 영향 없음.

```mermaid
classDiagram
    class FdwState {
        quals: Vec~Qual~
        param_fingerprint: String
        started: bool  «새로»
        wants_late_begin() bool  «새로 — quals 에 PARAM_EXEC 가 있는가»
        start() Result  «새로 — 지문 적고 begin_scan / begin_aggregate_scan»
        begin_scan() / begin_aggregate_scan()
        re_scan() / end_scan()
    }
    class begin_foreign_scan {
        파라미터 평가
        wants_late_begin 이 아니면 start()
    }
    class iterate_foreign_scan {
        파라미터 평가(InitPlan 실행)
        started 가 아니면 start()
    }
    class re_scan_foreign_scan {
        started 가 아니면 그냥 돌아감
    }
    class end_foreign_scan {
        started 일 때만 end_scan()
    }
    begin_foreign_scan --> FdwState
    iterate_foreign_scan --> FdwState
    re_scan_foreign_scan --> FdwState
    end_foreign_scan --> FdwState
    FdwState --> og_connectors : ForeignDataWrapper (sql.rs · mongo.rs · influx.rs …)
```

이 틀 위의 커넥터 전부 — og_connectors 의 MySQL · SQL Server · SQLite · MongoDB · InfluxDB · ClickHouse · Snowflake · BigQuery · Elasticsearch ·
OpenSearch 와 databricks_fdw — 가 한 번에 고쳐진다(`deparse_qual` 처럼 `eval_value` 를 읽는 곳이 `sql.rs` · `mongo.rs` · `influx.rs` 셋).

### 고르지 않은 안

| 안 | 고르지 않은 까닭 |
|---|---|
| `PARAM_EXEC` 조건은 원천에 보내지 않는다(`deparse_qual` 에서 `None`) | 맞기는 하지만 상관 하위 쿼리가 바깥 행마다 원천 테이블 전체를 읽는다(지금은 키 조건이 원천으로 감). 큰 원천에서 성능이 무너진다 |
| og_connectors 의 `SqlFdw` · mongo · influx 각자 질의를 첫 행까지 미룬다 | 결과는 같지만 고칠 곳이 셋(+databricks_fdw)으로 나뉘고, 원인(틀의 시작 시점)은 그대로 남아 새 커넥터가 또 걸린다 |
| 브리지(`fabric-sql.js`)가 `= (SELECT …)` 를 파생 테이블로 바꿔 쓴다 | 문장을 고쳐 쓰는 일은 깨지기 쉽고(정규식 금지 규칙), 포털 · MCP 의 Cypher · 다른 SQL 경로는 그대로 틀린다 |
| 구축 에이전트에게 「하위 쿼리 대신 파생 테이블」 안내만 | 사람 · 다른 도구는 여전히 오류 없는 틀린 답을 받는다. 0.1.4 의 피하는 법으로는 문서에 남겼다 |
| supabase-wrappers 상류 새 판으로 올리기 | 이 저장소의 틀 패치(LIMIT · 집계 · 메모리 고침)를 다시 맞춰야 하는 큰 일이고, 상류에서 이 문제가 고쳐졌는지도 확인되지 않았다 — 범위 밖 |
| oracle_fdw · postgres_fdw · C 판 mysql_fdw 고치기 | 원인이 아니다(그쪽은 맞게 나온다) |

## 재사용한 것

- 틀 패치 파일과 빌드(`scripts/build-connectors.sh` — 패치가 바뀌면 다시 풀고 적용) · CI 의 커넥터 빌드 그대로. 새 빌드 단계 없음.
- 회귀 확인은 있던 두 곳에 더했다: `scripts/check-connectors-load.sh`(CI 가 패키지마다 — 서버 없이 SQLite), `scripts/connectors/fabric-engines.sql`
  (Docker 원천 전체 — 기존 `1 / (count(*) = n)::int` 단언 꼴).
- 문서는 `docs/fabric-troubleshooting.ko.md` 의 번호 절 꼴(증상 · 원인 · 조치 · 확인).

## 여러 사용자 · 여러 대

상태가 없는 실행기 안쪽의 시점 문제라 사용자 · 프로젝트 · 서버 모드와 상관없다. 스캔마다 `started` 하나가 는다. 원천에 가는 질의 수는 같거나
(InitPlan) 줄어든다(상관 하위 쿼리에서 초기화 때 보내던 질의).

## 배포 · 남는 것

- 배포 구성은 바뀌지 않는다 — 프로세스 · 포트 · 설정 그대로, 패키지 안의 커넥터 모듈(`og_connectors`, `databricks_fdw` 의 `.dylib`/`.so`/`.dll`)만 바뀐다.

- 커넥터는 Rust 확장이라 앱 패키지를 다시 만들어야 들어간다(`npm run build:runtime` 또는 `bash scripts/build-connectors.sh` → `npm run dist`, CI 는
  macOS · Windows 에서 자동). 이미 설치된 0.1.4 는 문서 12절의 우회(파생 테이블 조인 · CTE)를 쓴다.
- 로컬 확인: 이 change 의 커넥터를 macOS arm64 로 빌드해(3분) 0.1.4 런타임 사본에 넣고 실습 원천으로 확인했다. Windows · Linux · Intel 빌드는 CI 몫.
- `fabric-engines.sql` 의 `ms_initplan_date` · `cross_initplan_join`(SQL Server 가 필요)은 이 PC 에서 돌리지 못했다 — 같은 모양의 MySQL 단언은
  임시 MySQL 8.0 으로 확인했다(`mysql-connector-check.txt`).
