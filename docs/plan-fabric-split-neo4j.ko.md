# 데이터 패브릭 분리와 그래프 저장소 선택(Neo4j / Ontological) 계획

작성 2026-12-28, 같은 날 2차 수정(접속만 분리 → **확장까지 분리**). 상태: **1·2단계 완료**. 2단계의 엔진은 별도 분기(`ontological-db`의 `work/fabric-split`)에만 있고, Studio는 아직 기존 엔진의 패브릭을 쓴다(3단계에서 교체, §5).
관련 문서: [저장 구조 검토안](ontological-db-storage-review.ko.md)의 「graph DB와 data fabric 분리」, `ontological-db`의 ADR-029.
구조 그림과 비교표(한 페이지, 로컬 산출물, git 제외): [데이터 패브릭 분리와 그래프 저장소 선택](../.archify/explainer-fabric-split-20261228-154236/fabric-split.html).

## 1. 결론

데이터 패브릭을 독립 PostgreSQL 확장 `og_fabric`으로 분리한다. 그래프 저장소는 Ontological DB와 Neo4j 중에서 고른다.

| 모드 | 그래프 저장소 | PostgreSQL에 설치하는 것 |
|---|---|---|
| 통합(기본, 기능은 현재와 같음) | Ontological DB | `ontological` + `og_fabric` + 커넥터 |
| Neo4j | 외부 Neo4j | `og_fabric` + 커넥터. **`ontological`, `vector`, Bolt 게이트웨이, 포털은 필요 없음** |

> 1차 판에서는 "패브릭만 떼어낼 수 없다"고 보고 확장 분할을 보류했다. `engine/src/fabric` 전체를 한 덩어리로 본 잘못된 판단이었다. 그 안에는 서로 다른 두 계층이 있고, 데이터소스 계층은 그래프 엔진에 의존하지 않는다.

## 2. 분리선

| 계층 | 내용 | 그래프 엔진 의존 | 소속 |
|---|---|---|---|
| 데이터소스 | 등록·가져오기·갱신·삭제, 읽기 전용 보호, `SHOW DATASOURCES/TABLES/COLUMNS/ROWS`, SQL 조회 | 없음(`mod.rs` 1,742줄 중 약 1,150줄) | **`og_fabric`** |
| 가상 노드·가상 관계 | 테이블을 노드 타입으로 노출, Cypher→SQL 컴파일 | 타입 카탈로그, 컴파일러 | `ontological`에 유지 |

두 확장의 접점은 **테이블 이름** 하나다. `og_fabric`이 만든 `erp.supplier`는 일반 테이블처럼 보이고, `ontological`은 그 이름만 받아 가상 노드를 만든다.

- `og_fabric`은 `ontological`을 알지 못한다.
- `ontological`은 `og_fabric`이 없어도 설치·동작한다.

## 3. 시험 결과

데이터소스 계층을 추출해 임시 확장으로 빌드하고, 별도 PostgreSQL에서 실행했다. 추출하면서 바꾼 것은 카탈로그 스키마 이름과 그래프 카탈로그를 읽던 질의 2개(8줄)뿐이다.

| 시험 | 결과 |
|---|---|
| `ontological`이 없는 DB에서 데이터소스 등록 | 통과 |
| 두 원천을 잇는 조인 | 1,071행, 원천에서 직접 계산한 값과 일치 |
| 조인·집계를 원천에서 실행 | 유지됨 |
| 원천 쓰기 거부, 새 테이블 갱신, 사용 중인 데이터소스 삭제 거부 | 통과 |
| 두 확장을 함께 설치, **그래프 엔진은 수정하지 않음** | 가상 노드 3개와 가상 관계 2개의 Cypher가 같은 1,071행 반환 |
| 저장 노드와 원천 행을 한 Cypher로 연결 | 통과 |

원천은 PostgreSQL 두 개로 시험했다. 다른 커넥터는 구현 중에 시험한다.

Neo4j 쪽 확인(1차 판): Neo4j 5에서 Studio 대표 질의 22건 통과(APOC 필요), `fault-10` 온톨로지(클래스 22, 관계 35) 발행 정상.

## 4. Neo4j 모드에서 달라지는 것

| 기능 | Neo4j 모드 | 처리 |
|---|---|---|
| 온톨로지 구축·발행, 엔터티, 문서·벡터 검색 | 동작 | 접속 시 APOC 확인 |
| 데이터소스, 클래스 바인딩, behavior | 동작(SQL 경로) | 현재 바인딩 112건이 모두 이 경로다. 지금은 `FABRIC_BRIDGE_SQL`이 기본 꺼짐이므로 이 모드에서는 기본 켜짐으로 한다 |
| 가상 노드 Cypher(`fabric:` 바인딩) | 사용 불가 | 현재 사용 0건. SQL 바인딩으로 대체. Cypher로 원천을 읽어야 하면 §4-1의 2·3안 |
| **시점 조회(`as_of`, `known_at`)** | **Neo4j가 조건을 무시하고 현재 값을 반환** | 오류로 거부 |
| **「전체 삭제」(`/api/neo4j/clear-all`)** | **접속한 DB의 모든 노드를 삭제** | Studio가 만든 라벨만 삭제. 기존 데이터가 있는 DB는 접속 시 경고 |
| 상위 클래스로 조회 | 하위 클래스가 자동 포함되지 않음 | 적재 시 상위 라벨을 함께 부여 |
| 포털, Platform 발행 | 사용 불가 | 화면에서 숨김 |
| 프로젝트 분리 | Community 판은 인스턴스당 DB 1개 | 프로젝트마다 접속 정보를 둠 |

### 4-1. 일반 Neo4j에서 원천 데이터를 사용하는 방법 (2026-12-28 시험)

여기서 Neo4j는 데이터를 직접 저장하는 일반 제품이다(Virtual Graph 아님). Community 5.26.24, `og_fabric`만 설치한 PostgreSQL, PostgreSQL 원천 2개(발주 50만 행, 출하 50만 행)로 시험했다. 질문은 "위험 등급이 높은 공급사 100곳의 발주 건수와 출하 수량"이며, 세 방법 모두 정답(5,000건, 15,300개)과 일치했다.

| 방법 | 응답 시간(중앙값) | Cypher 한 문장 | 원천의 최신 값 | 필요한 것 |
|---|---|---|---|---|
| **1. Studio 경로**: Neo4j에서 키 조회 → 패브릭 SQL | 235ms | 아니요(2단계) | 예 | 없음 |
| 2. Neo4j가 패브릭을 직접 조회(`apoc.load.jdbc`) | 243ms(키를 묶어 1회), 2,577ms(공급사마다 1회) | 예 | 예 | APOC Extended, JDBC 드라이버 |
| 3. 원천을 Neo4j에 적재 | 11ms(사전 적재 14.7초/100만 행) | 예, 일반 `MATCH` | 아니요(적재 시점) | 주기적 적재 |

- 원천과 Neo4j가 같은 서버에 있는 시험이다. Databricks 원천은 웨어하우스 왕복 시간이 더해진다.
- 1안은 Studio 백엔드와 브리지의 실제 코드로 실행했다. 브리지는 카탈로그 이름 한 곳만 바꾼 사본이다. 쓰기는 거부됐다.
- 데이터소스 목록 화면은 오류가 난다. 브리지가 `SHOW DATASOURCES`를 Neo4j로 보내기 때문이며 3단계에서 해결한다.
- 2안의 `apoc.dv.queryAndLink`는 원천 행을 가상 노드로 표시하지만, 이어지는 `MATCH`로는 탐색되지 않는다(50건 연결, 0건 조회). 우리 가상 노드를 대체하지 못한다.
- 2안은 Neo4j 설정에 패브릭 접속 정보를 두어야 하고, APOC Extended는 Neo4j 공식 지원이 아닌 커뮤니티 관리 프로젝트다. AuraDB는 APOC Core 일부만 제공하므로 2안을 쓸 수 없을 것으로 보인다(직접 시험하지 않음).
- Studio 에이전트의 읽기 전용 Cypher 검사가 `CALL`을 거부하므로(`tools.py` `_READONLY_CYPHER_FORBIDDEN`), 2안은 에이전트가 사용할 수 없다.
- Studio에는 클래스를 「적재」(materialized)와 「가상」(virtual) 중에서 고르는 설정이 이미 있어 1안과 3안을 클래스별로 섞을 수 있다. 다만 「적재」로 바꾸면 바인딩과 behavior가 삭제된다(§4-2). 원천을 주기적으로 적재하는 기능은 확인하지 못했다.

**권장**: 1안을 기본으로 하고, 여러 단계를 Cypher로 탐색해야 하는 테이블만 3안으로 적재한다. 2안은 제품 기능으로 제공하지 않는다.

### 4-2. 적재 후 질의 흐름의 변화 (2026-12-28 시험)

같은 환경에서 Studio 백엔드의 실제 함수(`entity_fetch`, `behavior_invoke`, `graph_cypher`, `query_datasource_sql`, `resolve_entity`)를 세 상태로 실행했다.

- **조회 경로는 바인딩의 유무로 결정된다.** 바인딩이 있으면 SQL, 없으면 Cypher다(`tools.py` `entity_fetch`). 에이전트 지침도 `virtual`이면 SQL, `materialized`이면 Cypher로 안내한다.
- **바인딩을 유지한 채 적재하면 흐름이 바뀌지 않는다.** 조건 조회와 이름 검색은 계속 원천을 읽고, 적재한 노드는 직접 작성한 Cypher에서만 사용된다.

| 질의 | 적재 전(가상) | 적재 후, 바인딩 해제 |
|---|---|---|
| 여러 단계 질문 | Cypher + SQL, 261ms | Cypher 1회, 360ms(질의 자체 8ms) |
| 조건 조회 | SQL, 14ms | Cypher, 3ms |
| 범위 조건(`{"gte": …}`) | 50건 | **오류 없이 0건** |
| 묶음(`group_by`) | 공급사별 건수 | **묶음을 무시하고 개별 행 반환** |
| behavior | 실행, 19ms | 실행 불가(바인딩과 함께 삭제) |
| 이름 검색 `S14`(재순위 서비스 없음) | 1순위 | 5순위 밖 |
| 원천에 1건 추가한 직후 | 51건 | 50건 |

- 360ms 중 340ms는 `graph_cypher`가 매번 호출하는 `db.schema.nodeTypeProperties()`다. 노드 200개일 때는 도구 전체가 23ms였다.
- 범위 조건과 묶음의 결함은 `_materialized_fetch`(`patches/studio-backend/0014`)에 있다. **Ontological DB에서도 재현된다**(기본 프로젝트의 적재 클래스 49개, 읽기 요청으로 확인).
  - 숫자 속성의 범위 조건: 24건 모두 오류(`invalid input syntax for type double precision`).
  - 문자로 저장된 날짜의 범위 조건: 46건 모두 오류 없이 0건.
  - 묶음: 24건 모두 무시하고 개별 행 반환. 없는 속성으로 조회해도 오류 없이 0건.
- **수정함(2026-12-28, 실행 중인 Studio에는 미반영)**: `patches/studio-backend/0024`. 위 표의 두 결함은 수정 전 결과다. 수정 후에는 Ontological DB와 Neo4j 5 Community 모두 정답과 일치한다.
- MCP 도구 `ontology_list_entities`의 `criteria`가 쓰는 `entity_search`도 같은 결함이 있어 `0025`에서 수정했다. 결과 10건 제한도 없앴다(MCP 최대 결과 수까지).

적재 기능(3안)을 제공하려면 다음이 필요하다. 개발 시간은 산정하지 않았다.

1. 조회 위치(원천 또는 적재본)를 바인딩과 별도 설정으로 분리해 behavior를 유지한다.
2. `_materialized_fetch`에 범위 조건과 묶음을 추가한다. → 완료(`0024`, `0025`).
3. 속성 목록을 보관해 재사용한다. 여러 단계 질문이 약 20ms로 줄어들 것으로 예상한다.
4. 답변에 적재 시각을 표시한다. behavior는 최신 값을, 적재본은 이전 값을 반환할 수 있다.

## 5. 단계

작업 시간은 Claude가 작업할 때의 추정이며 Linux 빌드·시험을 포함한다. macOS·Windows는 CI 빌드 시간이 추가된다.

### 1단계. `og_fabric` 확장 — 완료(2026-12-28)
- `fdw/og_fabric`에 추가한다. 커넥터와 같은 빌드 스크립트(`build-connectors.sh`)로 세 OS에서 빌드된다.
- 데이터소스 계층과 해당 문장 해석을 옮기고, 카탈로그는 `fabric` 스키마에 둔다.
- 삭제 거부 메시지는 뷰 이름과 그 뷰의 주석을 표시한다. 노드 타입 이름은 2단계 엔진부터 나온다(`og_data.n_3 (node type fab.Item)`). 그 전 엔진에서는 `og_data.n_3`만 나온다.
- 완료 기준: `ontological` 없는 PostgreSQL에서 커넥터 시험 통과. 기존 `test-fabric-engines.sh`는 가상 노드를 쓰므로, 같은 원천을 SQL로 시험하는 `test-connectors.sh --fabric`을 추가해 확인했다.
- 결과: 원천 13종(SQLite, TimescaleDB, MongoDB, InfluxDB, ClickHouse, Elasticsearch, OpenSearch, BigQuery 에뮬레이터, MySQL, MariaDB, SQL Server, Oracle, Snowflake 모의 서버) 모두 정답 일치, 쓰기 4종 거부, 원천 4개 조인 9ms. Databricks는 모의 서버에서 등록·조회만 확인했다.
- 수정하지 않은 `ontological`과 함께 설치: 엔진의 패브릭 시험 3개(13, 14, 18) 통과. 같은 Cypher가 기존 등록 방식과 `og_fabric`에서 모두 약 20ms, 답 일치.
- 엔진과 다르게 한 것: 일반 뷰와 구체화 뷰가 읽는 데이터소스의 삭제·재등록을 거부한다(엔진은 가상 노드만 확인하고 일반 뷰는 함께 삭제). 감사 기록은 변경 문장만 남긴다. `SHOW`는 읽기 전용 트랜잭션에서도 실행된다.
- macOS·Windows 빌드는 확인하지 않았다(CI에서 확인).

### 0.1.5 분기와의 관계 — 병합하지 않고 `main` 기준으로 진행(2026-12-28 사용자 결정)
- `origin/feat/release-0-1-5-relinfer`(0.1.5, `main`에 미병합)는 2단계에서 제거한 코드를 크게 바꿨다. `fabric/mod.rs`·`sqlish.rs` 변경과 새 파일 `profile.rs`·`query.rs`를 합쳐 약 2,350줄이다.
- **나중에 이 분기를 병합할 때 다음 기능은 엔진이 아니라 `og_fabric`으로 옮겨야 한다.**
  - 원천 암호를 키체인·Vault 참조로 저장, `ALTER DATASOURCE … SET CREDENTIALS`(3단계의 접속 정보 변경 기능), `SHOW CREDENTIALS`
  - `SHOW COLUMN STATS`, `SHOW VALUE OVERLAP`, 읽기 전용 원천 SQL `QUERY FABRIC`, 원천 테이블 종류·기본 키 조회
- `main`과의 충돌은 11개 파일 83곳이고, 78곳이 엔진과 Bolt다(`cypher/compile.rs` 49곳). Studio 백엔드 패치 번호도 `0018`~`0025`가 겹친다.

### 2단계. 그래프 엔진 정리 — 완료(2026-12-28)
- 위치: `~/ontological-db-fabric-split`, 분기 `work/fabric-split`(기준 상류 `main` `884c94c`). 상류와 Studio에는 반영하지 않았다. 3단계 전에 반영하면 Studio의 데이터소스 기능이 끊긴다.
- 제거: 데이터소스의 등록·갱신·삭제 함수 5개와 `og_catalog.datasource`. 엔진의 패브릭 코드가 2,684줄에서 1,536줄로 줄었다.
- 전달: `CREATE DATASOURCE` 등의 문장은 그대로 쓴다. `og_fabric`이 있으면 넘기고, 없으면 `CREATE EXTENSION og_fabric`을 안내하는 오류를 낸다. 결과 열은 이전과 같다(`SHOW TABLES`의 `virtual_node`, `SHOW COLUMNS`의 `key`는 엔진이 덧붙인다). 비밀번호는 바인드 값으로만 넘긴다.
- 접점은 엔진의 `fabric/source.rs` 파일 하나다. 결정과 접점 목록은 `ontological-db`의 ADR-030에 있다.
- `og_fabric`에 추가: 뷰 `fabric.source_table`(테이블이 속한 데이터소스와 시간대), 조회만 허용한 역할이 데이터소스를 바꾸지 못하게 하는 권한, 삭제 거부·갱신 경고를 뷰마다 한 줄로 묶은 문구.
- `og_fabric` 없이도 가상 노드는 동작한다(직접 만든 외부 테이블이나 일반 테이블 위에). 시험 13·14·18을 이 조건으로 바꾸고, 두 확장이 함께 필요한 내용은 64·65로 나눴다.
- 시험(배포 설정 빌드): 두 확장을 함께 설치하면 SQL 시험 67개 모두 통과, 엔진만 설치하면 66개 통과·2개 건너뜀(백업·복원 시험 포함). 두 확장이 있는 DB의 덤프·복원도 답과 등록 정보가 같다.
- 실제 원천 12종(컨테이너와 모의 서버) 위에서 두 확장으로 등록, `SHOW`, 가상 노드의 Cypher 조회, 원천 간 관계, 갱신, 삭제가 모두 통과했다(`TEST_PG=<위치> bash scripts/test-connectors.sh`). Databricks와 Oracle은 이 시험에 없다.
- 응답 시간(PostgreSQL 원천, 5만 건, 25회 중앙값의 2회 측정 범위, 답은 모두 일치):

| 질의 | 수정 전 | 수정 후 |
|---|---|---|
| 키 1건 | 0.44~0.55ms | 0.43~0.44ms |
| 범위 60건 | 0.77~0.78ms | 0.76~0.83ms |
| 관계 조인 100건 | 2.4~2.8ms | 2.2~2.5ms |
| 묶음 집계 5만 건 | 11.2~11.5ms | 11.6~11.9ms |
| `SHOW TABLES` | 0.46ms | 0.64ms |
| `SHOW COLUMNS` | 0.50~0.54ms | 1.15~1.18ms |
| `SHOW ROWS` | 0.58ms | 0.61~0.68ms |

- 발견(이전부터 있던 결함, 수정하지 않음): `sql-gateway`를 통한 `CREATE DATASOURCE`는 실패한다(`there is no parameter $1`). Studio는 이 경로를 쓰지 않는다.

### 3단계. Studio 연결과 기존 DB 이관 (약 1.5~2시간)
- 패브릭 브리지의 데이터소스 요청을 Bolt 대신 `og_fabric`으로 직접 보낸다. 브리지의 HTTP 형식은 유지하므로 Studio 백엔드는 바뀌지 않는다.
- `fabric-sql.js`, `postgres.js`, `platform-publish/ogp_export/fabric.py`의 카탈로그 참조를 변경한다.
- 접속 정보 변경(비밀번호 등)을 재등록 없이 처리하는 문장을 추가한다. `og_fabric`은 뷰가 읽는 데이터소스의 재등록을 거부하므로 필요하다. 현재 엔진은 이때 일반 뷰를 경고 없이 삭제한다.
- `SHOW TABLES`의 `virtual_node`, `SHOW COLUMNS`의 `key` 열은 그래프 정보이므로 `og_fabric`에 없다. 통합 모드에서는 엔진을 거치면 덧붙는다(2단계). 브리지가 `og_fabric`을 직접 호출하는 요청에서는 브리지가 채운다.
- 2단계 엔진을 `patches/ontological`로 가져오고 `runtime/pg`에 두 확장을 함께 넣는다. 엔진 교체와 DB 이관은 같은 시점에 해야 한다.
- 이관 SQL `ontological-0006`: 데이터소스 목록과 쓰기 거부 트리거를 옮긴다. 외부 테이블, 서버, 가상 노드는 그대로 둔다.
- 완료 기준: 프로젝트 DB **사본**에서 이관 전후의 답과 응답 시간을 비교한 뒤 실제 DB에 적용.

### 4단계. Neo4j 모드 (약 2~3시간)
- 프로젝트별 저장소 선택, 접속 확인, §4의 처리 항목 전부.
- 새 프로젝트에만 제공한다.
- 완료 기준: `fault-10` 사본을 두 모드로 실행해 골든 퀘스천의 답이 일치하고 응답 시간을 함께 기록.

## 6. 위험

- **기존 프로젝트 DB 이관**: 프로젝트 DB가 11개다. 사본 시험과 백업 후 하나씩 적용한다.
- **상류 저장소**: 2단계는 `ontological-db`를 변경한다. 같은 엔진을 쓰는 Ontologic Platform도 반영 시점에 `og_fabric` 설치가 필요하다.
- **계층 규칙**: "Studio는 Bolt와 관리 API만 쓴다"는 규칙에 "데이터소스는 패브릭 브리지가 `og_fabric`을 직접 호출한다"를 추가해야 한다.

## 7. 결정이 필요한 사항

- [x] **`og_fabric`의 위치.** 이 저장소의 `fdw/og_fabric`(1단계에서 권장안대로 적용). 커넥터와 빌드·배포가 같다. 별도 저장소는 인터페이스가 안정된 뒤 검토한다.
- [ ] **Neo4j 제공 방식.** 권장: 사용자가 운영하는 Neo4j에 접속만 한다. 4단계 전까지 정하면 된다.

## 8. 확인하지 못한 것

- 기존 DB의 이관은 시험하지 않았다.
- Neo4j에서 엔터티 추출, 문서 색인, kinetic-action, 코드 앱은 시험하지 않았다.
- Neo4j 2026.x, Enterprise, AuraDB는 시험하지 않았다. 3안의 증분 적재와 삭제 반영도 설계하지 않았다.
