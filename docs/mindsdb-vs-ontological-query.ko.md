# MindsDB 와 Ontological DB 의 질의 처리 방식 비교 — 통신장애_br (Databricks) 기준

작성 2026-12-02, 실제 MindsDB 실측 반영 2026-12-03. 대상 프로젝트 `br-1f80f9`(통신장애_br), 데이터소스 6개(`kr_fm`·`kr_gis`·`kr_nms`·`kr_oss`·`kr_ran`·`kr_tts`)가
모두 같은 Databricks 웨어하우스(`telecom_kr_100m` 카탈로그의 `src_*` 스키마)를 가리킨다.
비교 대상 질의는 이 프로젝트에 등록된 SQL 행동(behavior) 10개를 기본 매개변수로 렌더링한 것이다.

## 1. 요약

| 항목 | MindsDB | Ontological DB (PostgreSQL + databricks_fdw) |
|---|---|---|
| 데이터소스 단위 | 데이터소스마다 MindsDB database(통합) 하나 | 데이터소스마다 PG 스키마 하나, 접속 정보가 같으면 FDW 서버 하나를 공유(`og_src_<해시>`) |
| SQL 방언 | MindsDB 파서(MySQL 계열) — `"x"` 는 **문자열** | PostgreSQL — `"x"` 는 식별자. 브리지가 `` `x` ``·대소문자 섞인 이름을 PG 식으로 고쳐 씀 |
| 한 질의가 **한 데이터소스**만 쓸 때 | 질의 전체를 원천에 보냄 | 같은 FDW 서버면 JOIN·GROUP BY 를 원격 문장 하나로 보냄(조건부) |
| **여러 데이터소스**를 JOIN 할 때 | 테이블마다 따로 가져와(조건만 넘김) MindsDB 안 DuckDB 에서 JOIN·집계 | 같은 Databricks 라면 원천에 넘길 **수 있음**. 실제로는 아래 조건 때문에 대부분 로컬(PG)에서 JOIN |
| 파싱 못 하는 구문 | 실행 불가(파서 오류) | PG 가 아는 구문은 모두 실행. 원천에 못 넘기는 식은 PG 가 로컬에서 계산 |
| 결과 정확성 | 이번 10개 중 정답 4개 · 틀린 답 1개(0행) · 실행 오류 1개 · 파싱 불가 4개 | 이번 10개 중 1개가 오류(넘김 경로 결함, §5) |

결론만 먼저 적으면,

- 이 프로젝트 행동의 대부분(10개 중 7개)은 **두 방식 모두 테이블별로 가져와 로컬에서 JOIN** 한다. 수백만 행이 원천에서 넘어오고 시간도 그 전송량에 달려 있다.
- 원천으로 통째로 넘어가는 것은 단일 스키마 질의 2개(Ontological DB), 1개(MindsDB)뿐이다.
- MindsDB 는 행동 SQL 10개 중 **4개를 파싱하지 못하고**, **1개는 틀린 답**(`"siteCode"` 를 문자열 상수로 읽음),
  **1개는 실행 오류**(`NOT IN (서브쿼리)` 결과가 비면 SQLAlchemy `AssertionError`)를 낸다. 정답은 4개뿐이다.
  지금 행동들은 PostgreSQL 문법으로 작성돼 있어서 MindsDB 로 옮기려면 다시 써야 한다.

## 2. 처리 흐름

### 2.1 MindsDB

```
행동 SQL (+ LIMIT 200)
  → MindsDB 파서 (MySQL 계열 문법)
  → 플래너: 질의에 나오는 통합(database)이 하나뿐이면 → 질의 전체를 그 통합에 보냄
            둘 이상이면 → 테이블마다 FetchDataframeStep (WHERE 조건만 넘김, 필요 열 또는 SELECT *)
  → databricks_handler: cursor.execute → fetchall() → pandas DataFrame
  → JoinStep / QueryStep: MindsDB 프로세스 안의 DuckDB 에서 JOIN·GROUP BY·윈도 함수·ORDER BY
```

- 같은 통합 안의 두 테이블이라도 질의에 다른 통합이 하나라도 섞이면 전부 테이블 단위로 쪼개진다
  (예: `impacted_circuits_summary` 의 `kr_oss.svc_path_hop` × `kr_oss.svc_circuit`).
- 서브쿼리 결과를 다른 테이블 조건에 넣을 때(`NOT IN (SELECT …)`)는 먼저 서브쿼리를 실행해 값 목록을 리터럴로 채운다.
- 근거: `robo-mindsdb` 컨테이너(MindsDB 26.1.0)의 `mindsdb/api/executor/planner/plan_join.py`(`check_single_integration`),
  `sql_query/steps/join_step.py`(DuckDB), `integrations/handlers/databricks_handler`(`fetchall` → DataFrame).

### 2.2 Ontological DB

```
행동 SQL (+ LIMIT 200)
  → Studio: run_direct_sql → 패브릭 브리지(src/main/fabric-sql.js)
      · `x`·대소문자 이름을 PG 식별자로 고침, SELECT/WITH 한 문장만, 읽기 전용, og_fabric_sql 역할
      · SELECT * FROM (<SQL> LIMIT 200) og_q LIMIT 1000 으로 감쌈
  → PostgreSQL 플래너 (외부 테이블 = kr_*.* )
      · 테이블 단위: databricks_fdw 가 WHERE(=,<,IN…)·필요 열·정렬을 원격으로 넘김
      · JOIN 단위(fdw/databricks_fdw/src/pushdown.rs): 같은 FDW 서버의 JOIN 과 그 위의 GROUP BY·집계를
        원격 문장 하나로 만드는 경로를 **비용 후보로 추가** — 플래너가 더 싸다고 볼 때만 쓰임
  → 넘기지 못한 부분은 PG 가 로컬에서 Hash/Merge Join·집계·윈도 함수
```

- 넘기지 않는 식: 산술(`l.CORE_CNT - l.USE_CORE_CNT`), 함수·`EXTRACT`·`CASE`, `text → integer` 형변환, `DISTINCT` 서브쿼리, 정수 `AVG`.
  이런 식이 JOIN 위에 걸리면 그 JOIN 은 로컬에서 한다.
- 필요한 열만 가져온다(MindsDB 는 집계식에 쓰인 열을 못 추리면 `SELECT *`).

## 3. 행동별 실행 계획

MindsDB 계획은 컨테이너 안의 실제 플래너(`plan_query`)로 뽑았다. Ontological DB 계획은 `EXPLAIN (VERBOSE)` 결과다(Studio 가 보내는 형태 그대로).

| # | 행동 | 사용 데이터소스 | MindsDB | Ontological DB |
|---|---|---|---|---|
| 1 | `FiberCable.impacted_circuits_summary` | gis, oss | 3회 가져옴 — `svc_circuit` 은 **조건 없이 `SELECT *`(400만 행)** → DuckDB JOIN | 3개 테이블 스캔, PG Hash Join (`svc_circuit` 도 조건 없음, 필요 열만) |
| 2 | `FiberCable.unprotected_circuits_by_sla` | gis, oss | 3회 (`prot_yn = FALSE` 는 넘김, 305만 행) → DuckDB | 3개 스캔, PG 로컬 JOIN |
| 3 | `FiberCable.bypass_cables` | gis, oss | 4회 (서브쿼리 먼저 실행, `tb_cbl_line` 전체 80만 행) → DuckDB. **실행 오류** — 서브쿼리 결과가 0행이라 `NOT IN ()` 을 만들다 SQLAlchemy `AssertionError` | 4개 스캔, PG 로컬 JOIN (산술식 때문에 넘김 없음) |
| 4 | `FiberCable.most_affected_cables` | tts, gis | 2회 (`tb_cbl_line` 전체) → DuckDB 윈도 함수 | 2개 스캔, PG Merge Join (`CAST(obj_ref AS INTEGER)` 는 못 넘김) |
| 5 | `FiberCable.och_protection_routes` | nms | **파싱 오류** — `string_agg(… ORDER BY …)` | 4개 스캔, PG 로컬 (단일 스키마지만 `NOT IN`·`lpad`·`string_agg` 때문에 넘김 없음) |
| 6 | `TroubleTicket.recovery_time_by_cause` | tts | **파싱 오류** — `AT TIME ZONE` | 1개 스캔(기간 조건 넘김), 집계는 PG (`EXTRACT` 때문) |
| 7 | `TroubleTicket.top_tickets_by_impacted_circuits` | tts | **파싱 오류** — `AT TIME ZONE` | **원격 JOIN 1문장** — 그러나 실행 오류(§5) |
| 8 | `Manhole.cables_through_manhole` | gis | **질의 전체를 원천으로**(단일 통합) | **원격 JOIN+GROUP BY 1문장** |
| 9 | `BaseStation.unprotected_backhaul_ratio_by_sido` | oss, ran | 2회 → DuckDB. **`"siteCode"` 를 문자열 상수로 읽어 0행(틀린 답)** | 2개 스캔, PG Merge Join, 17행(정답) |
| 10 | `TroubleTicket.high_impact_ticket_type_cause_mix` | tts | **파싱 오류** — `AT TIME ZONE` | **원격 JOIN+GROUP BY 1문장** |

참고 — 9번에서 MindsDB 가 원천에 보낸 문장:

```sql
SELECT DISTINCT 'siteCode' AS site_code, 'sidoName' AS sido FROM bts   -- 열이 아니라 문자열 상수
```

## 4. 소요시간 실측

같은 웨어하우스에서 2회씩 실행했다. 단위 초, 「1회 / 2회」.

- **Ontological DB**: `br-1f80f9` 의 PostgreSQL(:43291)에서 Studio 가 보내는 형태 그대로
  (`SELECT * FROM (<SQL> LIMIT 200) og_q LIMIT 1000`, 이름 고침 포함) 실행한 전체 시간. 2026-12-02 측정.
- **MindsDB (실제)**: `robo-mindsdb` 컨테이너(MindsDB 26.1.0)에 Databricks 처리기 의존 패키지
  (`databricks-sql-connector==4.2.3`, `databricks-sqlalchemy`)를 설치하고, 데이터소스 6개를 시험용 이름(`cmp_kr_*`, catalog `telecom_kr_100m`·schema `src_*`)으로 등록한 뒤
  HTTP API(`POST /api/sql/query`)로 행동 SQL + `LIMIT 200` 을 보낸 응답 시간. 2026-12-03 측정, 측정 뒤 시험용 데이터소스는 삭제.
- **MindsDB 재현(참고)**: 12-02 에 MindsDB 플래너 단계를 `databricks-sql-connector` → pandas → DuckDB 로 재현한 시간. 실제 MindsDB 와 결과·시간이 같은 범위로 맞았다.

| # | 행동 | Ontological DB | MindsDB (실제) | MindsDB 재현(참고) | MindsDB 가 원천에서 받은 행 수 | 결과 |
|---|---|---|---|---|---|---|
| 1 | impacted_circuits_summary | 48.5 / 32.2 | **125.9 / 90.4** | 117.6 / 99.8 | 4,247,446 | 둘 다 3행(같은 값) |
| 2 | unprotected_circuits_by_sla | 37.4 / 31.0 | 28.5 / 18.4 | 23.1 / 20.2 | 3,298,229 | 둘 다 4행 |
| 3 | bypass_cables | 41.1 / 33.6 | **실행 오류** (0.7초, `AssertionError`) | 53.0 / 48.1 (빈 목록을 조건 없음으로 고쳐 실행) | 3,895,096 | Ontological 18,248행(Studio 는 200행으로 자름) / MindsDB 오류 |
| 4 | most_affected_cables | 16.8 / 51.8 | 11.5 / 12.3 | 10.1 / 12.4 | 850,227 | 둘 다 10행 |
| 5 | och_protection_routes | 15.9 / 15.4 | 파싱 불가 | — | — | — |
| 6 | recovery_time_by_cause | 5.3 / 5.5 | 파싱 불가 | — | — | — |
| 7 | top_tickets_by_impacted_circuits | **오류** (7.6초 후) | 파싱 불가 | — | — | — |
| 8 | cables_through_manhole | 3.5 / 1.8 | 3.5 / 0.4 | 1.3 / 0.7 | 13 | 둘 다 13행 |
| 9 | unprotected_backhaul_ratio_by_sido | 7.8 / 7.9 | 8.1 / 7.4 | 6.8 / 8.9 | 254,356 | Ontological 17행 / **MindsDB 0행(오답)** |
| 10 | high_impact_ticket_type_cause_mix | 2.3 / 2.0 | 파싱 불가 | — | — | — |

MindsDB 오류 문구(원문):

- 3번: `[databricks/cmp_kr_oss]: AssertionError` — 컨테이너 로그상 `sqlalchemy/sql/coercions.py` `assert not len(element.clauses) == 0`.
  `NOT IN (SELECT svc_no … path_div = 'P')` 를 먼저 실행한 결과가 0행이라 빈 `NOT IN ()` 을 만들다 실패한다. 매개변수(케이블)에 따라 되기도 하고 안 되기도 한다.
- 5·6·7·10번: `The SQL statement cannot be parsed - …` (`string_agg … ORDER BY`, `AT TIME ZONE`).

읽는 법:

- 로컬 JOIN 인 1~4번은 **두 방식 모두 원천에서 수십만~수백만 행을 가져오는 시간이 대부분**이다. DuckDB·PG 의 JOIN 자체는 1~3초 이내.
- 1번에서 MindsDB 가 크게 느린 것은 `svc_circuit` 을 `SELECT *`(모든 열, 400만 행)로 가져오기 때문이다. Ontological DB 는 같은 400만 행이라도 필요한 3개 열만 가져온다.
- 2·4번은 MindsDB 가 더 빨랐다. Arrow 로 묶어 받는 커넥터가 databricks_fdw 의 행 단위 전달보다 빠른 것으로 보인다(같은 행 수 기준).
  4번 Ontological DB 2회차 51.8초는 편차가 크다 — 원천 응답 편차로 보이며 재측정이 필요하다.
- 원천으로 통째로 넘어간 8·10번은 두 방식 모두 1~2초대다. 즉 **넘김이 되는지가 시간을 가르는 가장 큰 요인**이다.

## 5. 이번에 확인된 문제 (Ontological DB) — 2026-12-03 수정·운영 반영

세 가지 모두 고쳐 `br-1f80f9` 운영에 반영했다(상세는 HANDOVER 「databricks_fdw 넘김 결함 3건 수정」).

1. **원격 JOIN 결과의 열 순서 불일치 — 틀린 값 또는 오류** (`top_tickets_by_impacted_circuits`) → **수정**
   - 원인: 원격 SELECT 는 경로를 만들 때의 `joinrel->reltarget` 순서로 썼는데, 계획을 만들 때는 그 사이 GROUP BY 처리가 바꿔 끼운
     최종 대상(순서가 다름, 위에 투영 노드)으로 스캔 출력을 만들었다. 값이 한 칸씩 밀려 `target_ref`(`L00617131`)를 timestamptz 로 읽다 오류가 났다.
     형이 우연히 맞으면 **오류 없이 다른 열의 값**이 나올 수 있었다.
   - 수정: 원격 SELECT 를 만든 경로의 target 으로 스캔 출력을 만들고, 열 개수가 다르면 즉시 오류를 낸다(잘못된 값을 내지 않음).
2. **LIMIT 이 넘김을 막는 경우** → **수정**
   - 원인: 넘김 경로가 「정렬 안 된 결과」로만 제시돼, LIMIT 이 있으면 PG 가 (추정 5천만 행) 정렬 비용을 피해 원천에서 정렬해 받은 두 테이블을 로컬 Merge Join 했다.
   - 수정: 쿼리가 원하는 순서를 Databricks 가 **똑같이** 낼 수 있을 때(정수·실수·날짜·시각·불리언, 정렬 규칙 C 인 문자열 — 운영 DB 가 C) ORDER BY(와 상수 LIMIT)를
     원격 문장에 넣은 「정렬된」 경로를 하나 더 제시한다. GROUP BY 위의 ORDER BY·LIMIT 도 같다. `SELECT * FROM (…) og_q LIMIT 1000` 으로 감싸도 원격 한 문장이 된다.
3. **같은 Databricks 인데도 대부분 로컬 JOIN** → **엔진 확장 + 행동 6개 다시 쓰기**
   - 엔진(FDW)에 더한 넘김: `EXISTS`·`IN (서브쿼리)`(세미 조인), `NOT EXISTS`(안티 조인), 정수·실수 `+ - *`(웨어하우스 ANSI 모드라 넘침 오류도 같음),
     검색형 `CASE`, 정수→문자열 형변환. 여전히 안 넘기는 것: `/`, numeric 산술, 함수(`EXTRACT`·`ROUND`·`string_agg` 등), `DISTINCT` 서브쿼리, `NOT IN (서브쿼리)`, 문자열→정수 형변환.
   - 행동 SQL 다시 쓰기(같은 뜻): `JOIN (SELECT DISTINCT …)` → `EXISTS`, `NOT IN (서브쿼리)` → `NOT EXISTS`(해당 열 NULL 0건 확인),
     `l.CBL_SN = CAST(obj_ref AS INTEGER)` → `CAST(l.CBL_SN AS TEXT) = obj_ref`(CB 객체 50,227건 모두 정수 표기 확인),
     `top_tickets` 는 넘길 수 없는 `ROUND(EXTRACT …)` 를 집계 바깥에서 계산. 대상: impacted_circuits_summary, unprotected_circuits_by_sla, bypass_cables,
     most_affected_cables, och_protection_routes, top_tickets_by_impacted_circuits. `behavior_create`(실행 검증)로 저장 후 재발행.
   - 그대로 둔 것: `unprotected_backhaul_ratio_by_sido`(사이트→시도 매핑에 `DISTINCT` 가 필요), `recovery_time_by_cause`(단일 테이블, `EXTRACT` 집계).

### 수정 후 실측 (Studio 행동 실행 경로 `POST …/behaviors/{name}/invoke`, 2026-12-03, 2회)

| # | 행동 | 수정 전 Ontological DB (12-02) | 수정 후 | MindsDB (실제) |
|---|---|---|---|---|
| 1 | impacted_circuits_summary | 48.5 / 32.2 | **1.5 / 1.5** | 125.9 / 90.4 |
| 2 | unprotected_circuits_by_sla | 37.4 / 31.0 | **1.5 / 1.5** | 28.5 / 18.4 |
| 3 | bypass_cables | 41.1 / 33.6 | **1.5 / 1.5** | 실행 오류 |
| 4 | most_affected_cables | 16.8 / 51.8 | **3.2 / 3.4** | 11.5 / 12.3 |
| 5 | och_protection_routes | 15.9 / 15.4 | **2.1 / 2.0** | 파싱 불가 |
| 6 | recovery_time_by_cause | 5.3 / 5.5 | 3.5 / 3.8 | 파싱 불가 |
| 7 | top_tickets_by_impacted_circuits | **오류** | **3.3 / 3.0** | 파싱 불가 |
| 8 | cables_through_manhole | 3.5 / 1.8 | 2.0 / 1.5 | 3.5 / 0.4 |
| 9 | unprotected_backhaul_ratio_by_sido | 7.8 / 7.9 | 7.4 / 6.8 | 0행(오답) |
| 10 | high_impact_ticket_type_cause_mix | 2.3 / 2.0 | 1.7 / 1.6 | 파싱 불가 |

정확성 확인(별도 시험 클러스터, 같은 웨어하우스): 새 설정 `databricks_fdw.pushdown = off`(테이블별로 가져와 로컬 조인 — 넘김 이전 방식)의 결과를 기준으로,
원래 행동 10개(Studio 형태·LIMIT 만 감싼 형태)와 다시 쓴 6개, 일반 회귀 질의 10개(세미·안티·바깥 조인, 산술·CASE, 문자열 정렬+LIMIT, OFFSET, 형변환)가
모두 같은 결과를 냈다. 예외는 `bypass_cables` 하나로, 같은 순위(동률) 안의 순서만 다르고 행 집합은 같다(동률 순서는 원래 정해져 있지 않음).

남은 한계: 넘김 경로의 비용은 행 수만 보고 행 폭은 보지 않는다. 그래서 「조인 결과가 넓어지는」 질의(티켓 열이 영향 회선 수만큼 반복되는 경우 등)는
넘겼을 때가 로컬 조인보다 느릴 수 있다(원래 `top_tickets` SQL: 넘김 18~22초, 로컬 10~13초). 이번에 다시 쓴 SQL 은 집계까지 넘어가 해당 없음.

## 6. 정리

| 관점 | MindsDB | Ontological DB |
|---|---|---|
| 여러 데이터소스 JOIN | 항상 테이블별 전송 + DuckDB | 같은 원천이면 JOIN·세미/안티 조인·GROUP BY·ORDER BY·LIMIT 까지 원천 한 문장 (식 조건에 좌우) |
| 지금 행동 SQL 호환 | 10개 중 4개 파싱 불가, 1개 오답, 1개 실행 오류 → 다시 작성 필요 | 10개 모두 정상(§5 수정 후), 8개가 원천 한 문장 |
| 전송량 | 집계식 열을 못 추리면 `SELECT *` | 필요한 열만 |
| 전송 속도(행당) | Arrow 묶음 전송 — 빠름 | 행 단위 — 같은 행 수면 더 느림 |
| 넘겨질 때 | 단일 통합 질의만 | 같은 FDW 서버의 JOIN·GROUP BY·집계 |

두 방식 모두 「원천으로 넘기지 못하면 수백만 행을 옮긴다」는 점은 같다. 통신장애_br 은 §5 수정(FDW 결함 2건·넘김 범위 확장, 행동 6개 재작성)으로
행동 10개가 1.5~7.4초가 됐다. 남은 개선 여지는 FDW 비용 추정(행 폭·행 수)이다.

## 부록 — 재현 방법

- **자연어 질문 원문과 사용된 쿼리**: [br-nl-questions-and-queries.ko.md](br-nl-questions-and-queries.ko.md) — 질문 출처·전달 형식, 질문별 Studio·MindsDB SQL 목적·형태·시간.
- **같은 자연어 질문 Studio vs MindsDB 에이전트**: [br-nl-studio-vs-mindsdb.ko.md](br-nl-studio-vs-mindsdb.ko.md) — 11개 질문의 각자 SQL·단계별 시간·답 비교, SQL 교차 실행.
- **자연어 질문별 생성 질의·소요시간**: [br-natural-language-queries.ko.md](br-natural-language-queries.ko.md) — 질의 에이전트에 Golden Question 등 11개를 보내 측정.
- **실행한 질의 전문**: [mindsdb-vs-ontological-query.queries.ko.md](mindsdb-vs-ontological-query.queries.ko.md) — 행동 10개의 원래·다시 쓴 SQL, Databricks 가 받은 원격 SQL, MindsDB 에 보낸 형태, 대조용 회귀 질의 10개, 데이터 전제 확인 질의.
- 행동 SQL: `~/.local/share/ontological-studio/projects/br-1f80f9/sessions.db` 의 `class_behaviors`(10개, 모두 `behavior_type='sql'`).
- MindsDB 계획: 컨테이너 안에서 `mindsdb.api.executor.planner.plan_query(parse_sql(sql), integrations=[kr_fm…kr_tts (type data, class_type sql)])`.
- 측정 스크립트(세션 임시 폴더, 보존 안 됨): `og_time.py`(Ontological DB), `mdb_real.py`(실제 MindsDB), `mdb_emul.py`(MindsDB 재현), `plan.py`(MindsDB 계획).
- MindsDB 컨테이너 변경(2026-12-03, 남겨 둠): `pip install databricks-sql-connector==4.2.3 databricks-sqlalchemy` 후 재시작. `pip check` 이상 없음.
  컨테이너를 다시 만들면 사라진다. 시험용 데이터소스 `cmp_kr_*` 는 삭제했다.
