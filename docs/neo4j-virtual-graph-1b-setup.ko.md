# Neo4j Aura Virtual Graph에 Databricks 10억 건(telecom_kr_1b) 연결

- 작성일: 2026-12-09
- 대상 원천: 통신장애_br_10억 프로젝트와 같은 Databricks 워크스페이스의 `telecom_kr_1b` 카탈로그
- 상태: 연결과 측정을 마쳤습니다. 결과는 §0입니다. 모델은 10홉용 노드 10개·관계 10개입니다. 측정 스크립트는 `~/dataset/kr/neo4j_vg/`에 있습니다. 라벨은 §3의 `Kr*`가 아니라 자동 생성된 테이블 이름(`trbl_ticket` 등)입니다.

## 0. 측정 결과 (2026-12-09)

> 아래 표는 결함 수정 전의 첫 측정입니다. Studio 9·10홉은 이후 고쳐서 정답이 나옵니다(9홉 8.8초, 10홉 2.9초). Neo4j 가상 그래프는 측정 후 삭제했습니다. 수정 내용, 홉별 Cypher와 실행된 SQL은 [br-1b-neo4j-virtual-graph-vs-ontological.ko.md](br-1b-neo4j-virtual-graph-vs-ontological.ko.md)에 있습니다.

같은 10홉 질문(티켓 `TKT-2610-02224841`)을 Cypher로 두 곳에서 실행했습니다.

- **Neo4j**: Aura Virtual Graph → 뷰 스키마 `vg`. 관계 패턴 한 문장.
- **Studio**: 통신장애_br_10억 Bolt 게이트웨이 → 원본 스키마 6개 위의 가상 노드(`telecom_kr` 그래프). 가상 관계가 없어 속성 조인 패턴(`(i:KrSvcImpact {tkt_sn: t.tkt_sn})`)으로 썼습니다.
- 질의마다 3회 실행한 중앙값입니다. Databricks 결과 캐시를 피하려고 실행마다 값이 다른 조건(`t.tkt_sn <> 음수 난수`)을 붙였습니다.

| 홉 | 대상 | 정답 | Neo4j Virtual Graph | Studio (원본 스키마) |
|---|---|---|---|---|
| 1 | 서비스 영향 | 3 | 0.98초 · 정답 | 1.93초 · 정답 |
| 2 | 서비스 회선 | 3 | 1.11초 · 정답 | 1.92초 · 정답 |
| 3 | 경로 홉 | 10 | 1.28초 · 정답 | 2.00초 · 정답 |
| 4 | 광케이블 | 5 | 1.43초 · 정답 | 2.30초 · 정답 |
| 5 | 경유점 | 1,949 | 1.79초 · 정답 | 2.70초 · 정답 |
| 6 | 맨홀 | 1,398 | 2.06초 · 정답 | 2.78초 · 정답 |
| 7 | 관로 구간 | 1,514 | 2.15초 · 정답 | 3.04초 · 정답 |
| 8 | 같은 관로의 광케이블 | 122 | 2.74초 · 정답 | 3.20초 · 정답 |
| 9 | OCh 트레일 | 11,502 | 8.75초 · 정답 | **실행 못 함** |
| 10 | IP 링크 | 50 | 2.30초 · 정답 | **실행 못 함** |

**조건의 차이**

| | Neo4j Virtual Graph | Studio |
|---|---|---|
| 원천 구조 | 스키마 1개만 가능. 원본 6개 스키마로는 1홉까지만 됨(쉼표 입력 불가 확인) | 원본 스키마 6개 그대로 |
| 사전 작업 | Databricks에 뷰 29개(열 추가 3, 관계용 뷰 8) + 콘솔에서 노드 10·관계 10 수동 입력 | 없음(기존 프로젝트 그대로) |
| 9·10홉의 케이블 번호 변환(`L00003590` ↔ 3590) | 뷰에 미리 넣은 `cbl_sn` 열 사용 | 질의에서 변환해야 하는데 Cypher로 표현하지 못함 |

**Studio 9·10홉이 안 된 이유** (Cypher 경로의 결함, 자연어 에이전트의 SQL 경로는 12-08 측정에서 9·10홉 정답)

- `right()`·`lpad()` 함수가 없습니다(`unknown function 'right'`).
- `size(toString(x))`가 `jsonb_array_length(text)`로 컴파일돼 오류가 납니다.
- `toInteger(substring(r.cable_ref, 1)) = k.CBL_SN`은 실행되지만 조인이 원천으로 넘어가지 않아 400초를 넘겨 중단했습니다.

**Neo4j 쪽 관찰**

- 10홉 모두 SQL 한 문장으로 Databricks에 넘어갑니다(`EXPLAIN`으로 확인). 중간 노드 테이블은 빼고 관계 테이블만 조인하며, `count(DISTINCT)`·`GROUP BY`·`ORDER BY`도 SQL에 들어갑니다.
- 9홉이 느린 것은 중간 경로가 497만 행으로 늘어나기 때문입니다(같은 SQL을 Databricks에서 직접 실행하면 3.2초).
- `apoc.meta.schema()`는 33.5초가 걸렸습니다. 노드·관계마다 건수를 세는 SQL을 원천에 보냅니다.
- 첫 실행은 1.9~9.2초로 더 깁니다. 같은 질의를 반복하면 Databricks 결과 캐시로 0.5~0.9초가 됩니다.

## 1. Databricks 쪽 준비 (완료)

Virtual Graph의 데이터소스는 카탈로그 1개와 스키마 1개만 받습니다. 원천은 스키마가 6개(`src_gis`·`src_nms`·`src_ran`·`src_fm`·`src_oss`·`src_tts`)라서, 뷰만 모은 스키마 `telecom_kr_1b.vg`를 만들었습니다. 데이터는 복사하지 않습니다.

| 구분 | 수 | 내용 |
|---|---|---|
| 노드 뷰 | 21 | 원천 테이블과 같은 이름. `och_route`·`ip_link`·`ne_port`에는 케이블 번호 문자열(`L00003590`)을 정수로 바꾼 `cbl_sn` 열을 더했습니다 |
| 관계 뷰 | 8 | `rel_*`. 원천 열이 대상 노드의 키와 바로 맞지 않는 관계용입니다(시설물 유형별 경유점, 관로 양 끝, 티켓 원인 등) |

- 정의: `~/dataset/kr/neo4j_vg_views.sql`, 실행: `~/dataset/kr/neo4j_vg_views.py` (`--check`는 건수만 셉니다)
- 제거: `DROP SCHEMA telecom_kr_1b.vg CASCADE` (원천 테이블은 그대로입니다)

**검증: 10홉 정답과 일치**

티켓 `TKT-2610-02224841`로 §3의 관계와 같은 조인 키만 써서 1~10홉을 셌습니다. [10억 측정 문서](br-1b-load-build-nl-hops.ko.md)의 정답과 모두 같습니다. 시간은 Databricks 웨어하우스(2X-Small)에서 직접 실행한 값이고 결과 캐시를 피해 쟀습니다. Virtual Graph를 거친 시간이 아닙니다.

| 홉 | 대상 | 건수 | 정답 | 조인 한 문장 실행 시간 |
|---|---|---|---|---|
| 1 | 서비스 영향 | 3 | 3 | 1.4초 |
| 2 | 서비스 회선 | 3 | 3 | — |
| 3 | 경로 홉 | 10 | 10 | — |
| 4 | 광케이블 | 5 | 5 | 1.8초 |
| 5 | 경유점 | 1,949 | 1,949 | 2.0초 |
| 6 | 맨홀 | 1,398 | 1,398 | 2.6초 |
| 7 | 관로 구간 | 1,514 | 1,514 | 2.8초 |
| 8 | 같은 관로의 광케이블 | 122 | 122 | 2.9초 |
| 9 | OCh 트레일 | 11,502 | 11,502 | 3.2초 (중간 경로 497만 행) |
| 10 | IP 링크 | 50 | 50 | 3.3초 |

## 2. Aura 콘솔 절차

1. **Databricks 토큰 발급**: 사용자 메뉴 → Settings → Developer → Access tokens → Manage → Generate new token. API scope는 `sql`을 고릅니다. 적재에 쓴 토큰(`.databricks.env.new`)은 쓰기 권한이 있으므로 Aura에는 새 토큰을 넣는 편이 안전합니다.
2. **가상 그래프 생성**: Aura 콘솔 → Instances → Virtual Graphs 탭 → Create virtual graph. 이름, 클라우드, 메모리를 고릅니다.
3. **데이터소스 추가**: Add new data source → Databricks.

   | 항목 | 값 |
   |---|---|
   | Server hostname | `dbc-a437e93c-5f83.cloud.databricks.com` |
   | HTTP path | `/sql/1.0/warehouses/ae52f2585efa11d1` |
   | Catalog | `telecom_kr_1b` |
   | Schema | `vg` |
   | Token | 1에서 발급한 토큰 |

4. **그래프 모델**: Create new graph model. "Generate from Schema"를 쓰면 뷰 29개가 모두 노드로 만들어집니다. `rel_*` 노드는 지우고, 라벨과 키를 §3 표대로 고친 뒤 관계를 추가합니다. 처음부터 "Define Manually"로 §3만 입력해도 됩니다.
5. **Create Virtual Graph** 후 접속 정보를 내려받습니다. 비밀번호는 다시 볼 수 없습니다.

## 3. 그래프 모델

라벨은 Studio의 `telecom_kr` 그래프와 같게 맞췄습니다. 속성은 열 이름 그대로 씁니다("Map from table → Select all").

### 노드

| 라벨 | 뷰 | 키 |
|---|---|---|
| KrTicket | trbl_ticket | tkt_sn |
| KrSvcImpact | trbl_svc_impact | impact_sn |
| KrCircuit | svc_circuit | svc_no |
| KrPathHop | svc_path_hop | hop_sn |
| KrCable | tb_cbl_line | CBL_SN |
| KrRoutePoint | tb_cbl_route_pt | PT_SN |
| KrManhole | tb_manhole | **MH_NO** (Studio는 MH_SN) |
| KrDuctSection | tb_duct_sect | DUCT_SN |
| KrOchTrail | och_trail | och_no |
| KrIpLink | ip_link | link_no |
| KrPole | tb_pole | **POLE_NO** (Studio는 POLE_SN) |
| KrNode | tb_node | NODE_SN |
| KrNe | ne | ne_id |
| KrPort | ne_port | port_id |
| KrBts | bts | btsId |
| KrCell | bts_cell | cellId |
| KrAffectedObj | trbl_affected_obj | obj_sn |
| KrPm | pm_metric | id |
| KrCode | tb_cmm_cd | CD_SN |

- 위 10개가 10홉 질문에 필요한 노드입니다. 아래 9개는 선택입니다.
- `tb_cbl_duct`와 `och_route`는 관계의 테이블로만 씁니다.
- 맨홀과 전주의 키를 번호 문자열로 잡은 이유: 경유점과 관로가 시설물을 `MH_NO`·`POLE_NO`로 가리키기 때문입니다. 관계의 양 끝은 노드 키에 맞춰야 합니다.

### 관계 — 10홉 경로 (필수)

| # | 관계 | 테이블(뷰) | From (노드 ← 열) | To (노드 ← 열) | 관계 키 |
|---|---|---|---|---|---|
| 1 | HAS_SERVICE_IMPACT | trbl_svc_impact | KrTicket ← tkt_sn | KrSvcImpact ← impact_sn | impact_sn |
| 2 | IMPACTS_CIRCUIT | trbl_svc_impact | KrSvcImpact ← impact_sn | KrCircuit ← svc_no | impact_sn |
| 3 | HAS_PATH_HOP | svc_path_hop | KrCircuit ← svc_no | KrPathHop ← hop_sn | hop_sn |
| 4 | TRAVERSES_CABLE | svc_path_hop | KrPathHop ← hop_sn | KrCable ← cbl_sn | hop_sn |
| 5 | ROUTED_VIA_POINT | tb_cbl_route_pt | KrCable ← CBL_SN | KrRoutePoint ← PT_SN | PT_SN |
| 6 | AT_MANHOLE | rel_routept_manhole | KrRoutePoint ← PT_SN | KrManhole ← MH_NO | PT_SN |
| 7 | DUCT_ENDS_AT_MANHOLE | rel_duct_manhole | KrDuctSection ← DUCT_SN | KrManhole ← MH_NO | REL_ID |
| 8 | LAID_IN_DUCT | tb_cbl_duct | KrCable ← CBL_SN | KrDuctSection ← DUCT_SN | MAP_SN |
| 9 | OCH_ROUTED_ON_CABLE | och_route | KrOchTrail ← och_no | KrCable ← cbl_sn | route_id |
| 10 | CARRIED_BY_OCH | ip_link | KrIpLink ← link_no | KrOchTrail ← och_no | link_no |

### 관계 — 선택

| 관계 | 테이블(뷰) | From (노드 ← 열) | To (노드 ← 열) | 관계 키 |
|---|---|---|---|---|
| AT_POLE | rel_routept_pole | KrRoutePoint ← PT_SN | KrPole ← POLE_NO | PT_SN |
| AT_SITE | rel_routept_site | KrRoutePoint ← PT_SN | KrNode ← NODE_SN | PT_SN |
| CABLE_A_END | tb_cbl_line | KrCable ← CBL_SN | KrNode ← A_NODE_SN | CBL_SN |
| CABLE_Z_END | tb_cbl_line | KrCable ← CBL_SN | KrNode ← Z_NODE_SN | CBL_SN |
| CAUSED_BY_CABLE | rel_ticket_cable | KrTicket ← tkt_sn | KrCable ← cbl_sn | tkt_sn |
| CAUSED_BY_NE | rel_ticket_ne | KrTicket ← tkt_sn | KrNe ← ne_id | tkt_sn |
| HAS_AFFECTED_OBJ | trbl_affected_obj | KrTicket ← tkt_sn | KrAffectedObj ← obj_sn | obj_sn |
| LOCATED_AT | rel_ne_site | KrNe ← ne_id | KrNode ← NODE_SN | ne_id |
| HAS_PORT | ne_port | KrNe ← ne_id | KrPort ← port_id | port_id |
| PORT_ON_CABLE | ne_port | KrPort ← port_id | KrCable ← cbl_sn | port_id |
| HAS_CELL | bts_cell | KrBts ← btsId | KrCell ← cellId | cellId |
| BACKHAULED_BY | bts | KrBts ← btsId | KrNe ← csrNeId | btsId |
| HAS_METRIC | rel_ne_pm | KrNe ← ne_id | KrPm ← id | id |

- `HAS_METRIC`은 9.1억 행 테이블을 장비 이름으로 조인하는 뷰입니다. 장비나 기간 조건 없이 쓰면 웨어하우스 사용량이 큽니다.

## 4. 10홉 Cypher

Virtual Graph가 지원하는 구문만 썼습니다(고정 길이 경로, 집계, `ORDER BY`·`LIMIT`). 홉마다 앞 경로에 한 단계를 붙이고 마지막 줄만 바꿉니다.

```cypher
// 1홉 — 서비스 영향 (정답 3)
MATCH (t:KrTicket {tkt_no: 'TKT-2610-02224841'})-[:HAS_SERVICE_IMPACT]->(i:KrSvcImpact)
RETURN i.impact_nm AS impact_nm, count(DISTINCT i.impact_sn) AS n;

// 10홉 — IP 링크 (정답 50: AGG 47, CORE 3)
MATCH (t:KrTicket {tkt_no: 'TKT-2610-02224841'})-[:HAS_SERVICE_IMPACT]->(:KrSvcImpact)
      -[:IMPACTS_CIRCUIT]->(:KrCircuit)-[:HAS_PATH_HOP]->(:KrPathHop)
      -[:TRAVERSES_CABLE]->(:KrCable)-[:ROUTED_VIA_POINT]->(:KrRoutePoint)
      -[:AT_MANHOLE]->(:KrManhole)<-[:DUCT_ENDS_AT_MANHOLE]-(:KrDuctSection)
      <-[:LAID_IN_DUCT]-(:KrCable)<-[:OCH_ROUTED_ON_CABLE]-(:KrOchTrail)
      <-[:CARRIED_BY_OCH]-(l:KrIpLink)
RETURN l.link_type AS link_type, count(DISTINCT l.link_no) AS n ORDER BY n DESC;
```

| 홉 | 경로의 끝 | RETURN |
|---|---|---|
| 2 | `-[:IMPACTS_CIRCUIT]->(c:KrCircuit)` | `c.svc_type_nm, c.sla_grade, count(DISTINCT c.svc_no)` |
| 3 | `-[:HAS_PATH_HOP]->(h:KrPathHop)` | `h.path_div, count(DISTINCT h.hop_sn)` |
| 4 | `-[:TRAVERSES_CABLE]->(cb:KrCable)` | `cb.LYR_CD, count(DISTINCT cb.CBL_SN)` |
| 5 | `-[:ROUTED_VIA_POINT]->(p:KrRoutePoint)` | `p.FCLTY_TY_CD, count(DISTINCT p.PT_SN)` |
| 6 | `-[:AT_MANHOLE]->(m:KrManhole)` | `m.SGG_NM, count(DISTINCT m.MH_NO) AS n ORDER BY n DESC LIMIT 5` |
| 7 | `<-[:DUCT_ENDS_AT_MANHOLE]-(d:KrDuctSection)` | `d.RISK_GRD, count(DISTINCT d.DUCT_SN)` |
| 8 | `<-[:LAID_IN_DUCT]-(k:KrCable)` | `k.LYR_CD, count(DISTINCT k.CBL_SN)` |
| 9 | `<-[:OCH_ROUTED_ON_CABLE]-(o:KrOchTrail)` | `o.prot_type, count(DISTINCT o.och_no)` |

- 질의 앞에 `EXPLAIN`을 붙이면 Databricks로 보내는 SQL을 볼 수 있습니다.
- 9홉은 중간 경로가 497만 행까지 늘어납니다. Virtual Graph가 `count(DISTINCT)`를 SQL로 넘기지 못하고 행을 가져와 처리하면 느려집니다. 그 경우 알림 `03N97`이 나옵니다.

## 5. 제약과 주의

- **데이터소스**: 카탈로그 1개·스키마 1개. 한 가상 그래프에 원천 여러 개는 지원하지 않습니다.
- **읽기 전용**이고, 다음 구문은 오류 `42NG1`로 거절됩니다: `OPTIONAL MATCH`, `EXISTS` 하위 질의, 최단 경로, 가변 길이 경로(`*1..5`, `[:R*]`). 반복 경로는 상한이 고정된 `{1,N}` 형태만 됩니다.
- **키**: 노드 키는 단일 열이어야 하고 NULL이 없어야 합니다. 위 표의 키는 모두 단일 열입니다.
- **속성 타입**: 실행 시점에 판별합니다. `svc_circuit.w_path_cbl`(배열), `GEOM`(WKT 문자열), decimal 열에서 오류가 나면 해당 속성을 매핑에서 빼면 됩니다. 실제로 문제가 되는지는 확인하지 못했습니다.
- **Aura 비용**: 인스턴스가 켜져 있는 시간만큼 과금됩니다. 쓰지 않을 때는 일시 중지합니다. 요금제·메모리 크기별 가격은 문서에 없어 콘솔에서 확인해야 합니다.
- **Databricks 한도**: 모든 질의가 Free Edition 웨어하우스에서 실행됩니다. 1억 워크스페이스는 12-07에 무료 사용 한도로 컴퓨트가 막힌 적이 있습니다.
- **콘솔 외 방법**: Aura API(v2beta1)가 가상 그래프 생성·삭제·조회를 지원한다고 하나 명세를 확인하지 못했습니다. 데이터소스와 모델을 API로 만들 수 있는지는 문서에 없습니다.

## 6. 출처

- https://neo4j.com/docs/virtual-graph/aura/getting-started-databricks/
- https://neo4j.com/docs/virtual-graph/aura/data-sources/
- https://neo4j.com/docs/virtual-graph/aura/models/
- https://neo4j.com/docs/virtual-graph/aura/schema-specification/
- https://neo4j.com/docs/virtual-graph/aura/cypher-coverage/
- https://neo4j.com/blog/news/neo4j-virtual-graph-is-now-generally-available/
- https://neo4j.com/blog/developer/graph-and-lakehouse-friends-at-last/
