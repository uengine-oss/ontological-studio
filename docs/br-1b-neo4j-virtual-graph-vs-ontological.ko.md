# 통신장애_br_10억 — Neo4j Virtual Graph와 Ontological DB의 10홉 Cypher 비교

[10억 건 측정](br-1b-load-build-nl-hops.ko.md)과 같은 원천(Databricks `telecom_kr_1b`), 같은 티켓(`TKT-2610-02224841`), 같은 10홉 질문을 **Cypher**로 두 곳에서 실행하고, 각 Cypher가 Databricks에서 어떤 SQL로 실행됐는지 기록했습니다. 측정일 2026-12-09.

- 10억 건 측정 문서는 자연어 에이전트(SQL 경로)의 결과이고, 이 문서는 Cypher 경로의 결과입니다.
- Neo4j 연결 절차와 그래프 모델은 [neo4j-virtual-graph-1b-setup.ko.md](neo4j-virtual-graph-1b-setup.ko.md)에 있습니다.

## 0. 요약

- **정확성**: 두 쪽 모두 10/10이고, 그룹별 건수까지 같습니다(§2-1).
- **응답 시간**: 10홉 합계 Neo4j 24.6초, Ontological DB 30.4초입니다. 9홉은 8.75초 대 8.82초로 같습니다.
- **웨어하우스 안의 실행 시간**은 Ontological DB가 같거나 짧습니다(합계 17.2초 대 20.1초). 남은 차이는 웨어하우스 밖의 고정 시간(질의당 약 1.3초 대 0.4초)입니다.
- **Ontological DB는 처음에 9·10홉을 실행하지 못했습니다.** 결함 네 가지를 고쳐 지금의 값이 됐습니다(§4). 9홉은 실행 못 함 → 44.0초 → 8.8초입니다.
- **원천 구조**: Neo4j는 스키마 1개만 연결할 수 있어 뷰 29개를 미리 만들었습니다. Ontological DB는 원본 스키마 6개를 그대로 씁니다. 스키마 개수는 속도에 영향이 없었습니다(§5).

## 1. 측정 조건

| | Neo4j Virtual Graph | Ontological DB (Studio) |
|---|---|---|
| 실행 경로 | Aura Virtual Graph(Bolt) → JDBC → Databricks | Studio Bolt 게이트웨이 → Ontological DB → databricks_fdw(Statement Execution API) → Databricks |
| 원천 | 뷰 스키마 `telecom_kr_1b.vg` (뷰 29개) | 원본 스키마 6개 (`src_gis`·`src_nms`·`src_ran`·`src_fm`·`src_oss`·`src_tts`) |
| 그래프 모델 | 노드 10개·관계 10개를 콘솔에서 입력 | 가상 노드 21개(`telecom_kr` 그래프), 가상 관계 없음 |
| Cypher 형태 | 관계 패턴 한 문장 | 속성 조인 패턴(`(i:KrSvcImpact {tkt_sn: t.tkt_sn})`) |
| 케이블 번호 변환(9·10홉) | 뷰에 미리 넣은 `cbl_sn` 열 | 질의에서 `'L' + right('00000000' + toString(k.CBL_SN), 8)` |

- 웨어하우스는 같은 Serverless Starter Warehouse(2X-Small)입니다.
- 질의마다 3회 실행한 중앙값입니다. Databricks 결과 캐시를 피하려고 실행마다 값이 다른 조건(`t.tkt_sn <> 음수 난수`)을 붙였습니다.
- Ontological DB의 값은 §4의 수정을 모두 반영한 뒤 통신장애_br_10억 프로젝트에서 잰 것입니다.

## 2. 결과

| 홉 | 대상 | 정답 | Neo4j 응답 | Neo4j 웨어하우스 | Ontological DB 응답 | Ontological DB 웨어하우스 | 원천에서 받은 행 (Neo4j / Ontological DB) |
|---|---|---|---|---|---|---|---|
| 1 | 서비스 영향 | 3 | 0.98초 | 0.63초 | 1.97초 | 0.63초 | 1 / 1 |
| 2 | 서비스 회선 | 3 | 1.11초 | 0.75초 | 1.90초 | 0.63초 | 1 / 1 |
| 3 | 경로 홉 | 10 | 1.28초 | 0.93초 | 2.00초 | 0.73초 | 1 / 1 |
| 4 | 광케이블 | 5 | 1.43초 | 1.08초 | 2.10초 | 0.85초 | 4 / 4 |
| 5 | 경유점 | 1,949 | 1.79초 | 1.40초 | 2.74초 | 1.16초 | 3 / 3 |
| 6 | 맨홀 | 1,398 | 2.06초 | 1.65초 | 2.49초 | 1.19초 | 17 / 17 |
| 7 | 관로 구간 | 1,514 | 2.15초 | 1.79초 | 2.70초 | 1.42초 | 3 / 3 |
| 8 | 같은 관로의 광케이블 | 122 | 2.74초 | 2.19초 | 2.78초 | 1.50초 | 5 / 5 |
| 9 | OCh 트레일 | 11,502 | 8.75초 | 7.76초 | 8.82초 | 7.51초 | 2 / 2 |
| 10 | IP 링크 | 50 | 2.30초 | 1.92초 | 2.87초 | 1.59초 | 2 / 2 |
| | **합계** | | **24.6초** | 20.1초 | **30.4초** | 17.2초 | |

- 「응답」은 Bolt 클라이언트에서 잰 시간, 「웨어하우스」는 Databricks가 기록한 문장 총 시간입니다.
- 「원천에서 받은 행」은 Databricks가 각 엔진에 돌려준 행 수입니다. 양쪽 모두 집계까지 원천에서 실행하므로 그룹 수와 같습니다.
- **웨어하우스 시간은 모든 홉에서 Ontological DB가 같거나 짧습니다.** SQL 형태의 차이(§5)에서 옵니다.
- **웨어하우스 밖의 시간**(응답 − 웨어하우스)은 Neo4j 0.35~0.56초(9홉 0.99초), Ontological DB 1.25~1.58초입니다. Ontological DB는 Statement Execution API의 요청·상태 확인·결과 수신이 문장마다 들어갑니다. 1~8홉·10홉의 차이는 여기서 나옵니다.

### 2-1. 최종 결과는 같습니다

10홉 전체를 그룹별 건수까지 대조했습니다.

| 홉 | 대상 | 그룹 수 (Neo4j / Ontological DB) | 합계 (Neo4j / Ontological DB) | 그룹별 건수 | 판정 |
|---|---|---|---|---|---|
| 1 | 서비스 영향 | 1 / 1 | 3 / 3 | 서비스중단 3 | 일치 |
| 2 | 서비스 회선 | 1 / 1 | 3 / 3 | 기지국백홀 3 | 일치 |
| 3 | 경로 홉 | 1 / 1 | 10 / 10 | W 10 | 일치 |
| 4 | 광케이블 | 4 / 4 | 5 / 5 | BH 2, AC 1, BB 1, MT 1 | 일치 |
| 5 | 경유점 | 3 / 3 | 1,949 / 1,949 | MH 1,398, PL 541, ST 10 | 일치 |
| 6 | 맨홀 | 17 / 17 | 1,398 / 1,398 | 금산군 153, 정읍시 143, 전주시 129, 신안군 117, 진도군 116 외 12곳 | 일치 |
| 7 | 관로 구간 | 3 / 3 | 1,514 / 1,514 | C 759, B 536, A 219 | 일치 |
| 8 | 같은 관로의 광케이블 | 5 / 5 | 122 / 122 | DS 88, BH 20, MT 8, AC 3, BB 3 | 일치 |
| 9 | OCh 트레일 | 2 / 2 | 11,502 / 11,502 | NONE 6,764, 1+1 4,738 | 일치 |
| 10 | IP 링크 | 2 / 2 | 50 / 50 | AGG 47, CORE 3 | 일치 |

- Ontological DB는 Bolt로 받은 최종 결과입니다.
- Neo4j는 질의 이력에 남은 SQL을 Databricks에서 다시 실행한 결과입니다(가상 그래프 삭제 후 대조). 이 값은 측정 때 Neo4j가 Bolt로 돌려준 합계·상위 5개 그룹과도 같습니다.

### 2-2. Ontological DB의 수정 단계별 응답 시간

| 홉 | 처음 | 결함 3건 수정 후 (§4 ①~③) | 집계 넘김 후 (§4 ④) | 받은 행: 수정 전 → 후 | Neo4j |
|---|---|---|---|---|---|
| 1 | 1.93초 | 2.02초 | **1.97초** | 3 → 1 | 0.98초 |
| 2 | 1.92초 | 1.87초 | **1.90초** | 3 → 1 | 1.11초 |
| 3 | 2.00초 | 2.04초 | **2.00초** | 10 → 1 | 1.28초 |
| 4 | 2.30초 | 2.12초 | **2.10초** | 10 → 4 | 1.43초 |
| 5 | 2.70초 | 2.76초 | **2.74초** | 3,134 → 3 | 1.79초 |
| 6 | 2.78초 | 2.98초 | **2.49초** | 1,838 → 17 | 2.06초 |
| 7 | 3.04초 | 3.29초 | **2.70초** | 3,818 → 3 | 2.15초 |
| 8 | 3.20초 | 3.28초 | **2.78초** | 4,036 → 5 | 2.74초 |
| 9 | 실행 못 함 | 44.04초 | **8.82초** | 4,971,200 → 2 | 8.75초 |
| 10 | 실행 못 함 | 3.92초 | **2.87초** | 19,980 → 2 | 2.30초 |
| 합계 | — | 68.3초 | **30.4초** | | 24.6초 |

- 「받은 행」은 Databricks가 Ontological DB에 돌려준 행 수입니다. 집계 넘김 전에는 조인된 행을 모두 받아 PostgreSQL에서 셌고, 지금은 그룹당 1행을 받습니다. 어느 단계에서나 최종 답은 같았습니다.
- 받는 행이 큰 9홉(497만 행)과 10홉(2만 행)에서 차이가 큽니다. 1~4홉은 받는 행이 원래 적어 변화가 없습니다.

## 3. 홉별 Cypher와 실행된 SQL

- SQL은 Databricks 질의 이력(`/api/2.0/sql/history/queries`)에 남은 문장 그대로입니다. Neo4j는 클라이언트 `neo4j-virtualgraph`, Studio는 `ureq`(databricks_fdw)로 기록됩니다.
- 읽기 쉽게 줄만 바꿨고, 결과 캐시를 피하려고 붙인 조건(`t.tkt_sn <> 음수 난수`)은 Cypher와 SQL 양쪽에서 뺐습니다.
- 「웨어하우스」는 Databricks가 기록한 문장 총 시간(3회 중앙값), 「원천에서 받은 행」은 Databricks가 그 엔진에 돌려준 행 수입니다.
- Ontological DB의 SQL은 §4의 수정을 모두 반영한 뒤의 것입니다. `COUNT(DISTINCT …)`가 두 번 나오는 것은 결과 열과 정렬 열을 따로 만들기 때문입니다.

### 1홉 — 서비스 영향 (정답 3)

| | 응답 시간 | 웨어하우스 | 원천에서 받은 행 |
|---|---|---|---|
| Neo4j Virtual Graph | 0.98초 | 0.63초 | 1 |
| Ontological DB (Studio) | 1.97초 | 0.63초 | 1 |

**Neo4j Virtual Graph** — Cypher

```cypher
MATCH (t:trbl_ticket {tkt_no: 'TKT-2610-02224841'})-[:HAS_SERVICE_IMPACT]->(i:trbl_svc_impact)
RETURN i.impact_nm AS g, count(DISTINCT i.impact_sn) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT
  `i`.`impact_nm` AS `g`,
  count(distinct `i`.`impact_sn`) AS `n`
FROM `vg`.`trbl_ticket` AS `t`
JOIN `vg`.`trbl_svc_impact` AS `unnamed0` ON `unnamed0`.`tkt_sn` = `t`.`tkt_sn`
JOIN `vg`.`trbl_svc_impact` AS `i` ON `i`.`impact_sn` = `unnamed0`.`impact_sn`
WHERE `t`.`tkt_no` = ? /*no*/
GROUP BY `i`.`impact_nm`
ORDER BY `n` DESC NULLS FIRST
```

**Ontological DB (Studio)** — Cypher

```cypher
MATCH (t:KrTicket {tkt_no: 'TKT-2610-02224841'}),
      (i:KrSvcImpact {tkt_sn: t.tkt_sn})
RETURN i.impact_nm AS g, count(DISTINCT i.impact_sn) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT r7.`impact_nm`, COUNT(DISTINCT r7.`impact_sn`), COUNT(DISTINCT r7.`impact_sn`)
FROM `telecom_kr_1b`.`src_tts`.`trbl_ticket` r5
JOIN `telecom_kr_1b`.`src_tts`.`trbl_svc_impact` r7 ON (r5.`tkt_sn` = r7.`tkt_sn`)
WHERE (r5.`tkt_no` = 'TKT-2610-02224841')
GROUP BY r7.`impact_nm`
```

### 2홉 — 서비스 회선 (정답 3)

| | 응답 시간 | 웨어하우스 | 원천에서 받은 행 |
|---|---|---|---|
| Neo4j Virtual Graph | 1.11초 | 0.75초 | 1 |
| Ontological DB (Studio) | 1.90초 | 0.63초 | 1 |

**Neo4j Virtual Graph** — Cypher

```cypher
MATCH (t:trbl_ticket {tkt_no: 'TKT-2610-02224841'})-[:HAS_SERVICE_IMPACT]->(i:trbl_svc_impact)
      -[:IMPACTS_CIRCUIT]->(c:svc_circuit)
RETURN c.svc_type_nm AS g, count(DISTINCT c.svc_no) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT
  `c`.`svc_type_nm` AS `g`,
  count(distinct `c`.`svc_no`) AS `n`
FROM `vg`.`trbl_ticket` AS `t`
JOIN `vg`.`trbl_svc_impact` AS `unnamed0` ON `unnamed0`.`tkt_sn` = `t`.`tkt_sn`
JOIN `vg`.`trbl_svc_impact` AS `unnamed1` ON `unnamed1`.`impact_sn` = `unnamed0`.`impact_sn`
JOIN `vg`.`svc_circuit` AS `c` ON `c`.`svc_no` = `unnamed1`.`svc_no`
WHERE `t`.`tkt_no` = ? /*no*/
GROUP BY `c`.`svc_type_nm`
ORDER BY `n` DESC NULLS FIRST
```

**Ontological DB (Studio)** — Cypher

```cypher
MATCH (t:KrTicket {tkt_no: 'TKT-2610-02224841'}),
      (i:KrSvcImpact {tkt_sn: t.tkt_sn}),
      (c:KrCircuit {svc_no: i.svc_no})
RETURN c.svc_type_nm AS g, count(DISTINCT c.svc_no) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT r11.`svc_type_nm`, COUNT(DISTINCT r11.`svc_no`), COUNT(DISTINCT r11.`svc_no`)
FROM `telecom_kr_1b`.`src_tts`.`trbl_ticket` r7
JOIN `telecom_kr_1b`.`src_tts`.`trbl_svc_impact` r9 ON (r7.`tkt_sn` = r9.`tkt_sn`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_circuit` r11 ON (r9.`svc_no` = r11.`svc_no`)
WHERE (r7.`tkt_no` = 'TKT-2610-02224841')
GROUP BY r11.`svc_type_nm`
```

### 3홉 — 경로 홉 (정답 10)

| | 응답 시간 | 웨어하우스 | 원천에서 받은 행 |
|---|---|---|---|
| Neo4j Virtual Graph | 1.28초 | 0.93초 | 1 |
| Ontological DB (Studio) | 2.00초 | 0.73초 | 1 |

**Neo4j Virtual Graph** — Cypher

```cypher
MATCH (t:trbl_ticket {tkt_no: 'TKT-2610-02224841'})-[:HAS_SERVICE_IMPACT]->(i:trbl_svc_impact)
      -[:IMPACTS_CIRCUIT]->(c:svc_circuit)-[:HAS_PATH_HOP]->(h:svc_path_hop)
RETURN h.path_div AS g, count(DISTINCT h.hop_sn) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT
  `h`.`path_div` AS `g`,
  count(distinct `h`.`hop_sn`) AS `n`
FROM `vg`.`trbl_ticket` AS `t`
JOIN `vg`.`trbl_svc_impact` AS `unnamed0` ON `unnamed0`.`tkt_sn` = `t`.`tkt_sn`
JOIN `vg`.`trbl_svc_impact` AS `unnamed1` ON `unnamed1`.`impact_sn` = `unnamed0`.`impact_sn`
JOIN `vg`.`svc_path_hop` AS `unnamed2` ON `unnamed2`.`svc_no` = `unnamed1`.`svc_no`
JOIN `vg`.`svc_path_hop` AS `h` ON `h`.`hop_sn` = `unnamed2`.`hop_sn`
WHERE `t`.`tkt_no` = ? /*no*/
GROUP BY `h`.`path_div`
ORDER BY `n` DESC NULLS FIRST
```

**Ontological DB (Studio)** — Cypher

```cypher
MATCH (t:KrTicket {tkt_no: 'TKT-2610-02224841'}),
      (i:KrSvcImpact {tkt_sn: t.tkt_sn}),
      (c:KrCircuit {svc_no: i.svc_no}),
      (h:KrPathHop {svc_no: c.svc_no})
RETURN h.path_div AS g, count(DISTINCT h.hop_sn) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT r15.`path_div`, COUNT(DISTINCT r15.`hop_sn`), COUNT(DISTINCT r15.`hop_sn`)
FROM `telecom_kr_1b`.`src_tts`.`trbl_ticket` r9
JOIN `telecom_kr_1b`.`src_tts`.`trbl_svc_impact` r11 ON (r9.`tkt_sn` = r11.`tkt_sn`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_circuit` r13 ON (r11.`svc_no` = r13.`svc_no`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_path_hop` r15 ON (r13.`svc_no` = r15.`svc_no`)
WHERE (r9.`tkt_no` = 'TKT-2610-02224841')
GROUP BY r15.`path_div`
```

### 4홉 — 광케이블 (정답 5)

| | 응답 시간 | 웨어하우스 | 원천에서 받은 행 |
|---|---|---|---|
| Neo4j Virtual Graph | 1.43초 | 1.08초 | 4 |
| Ontological DB (Studio) | 2.10초 | 0.85초 | 4 |

**Neo4j Virtual Graph** — Cypher

```cypher
MATCH (t:trbl_ticket {tkt_no: 'TKT-2610-02224841'})-[:HAS_SERVICE_IMPACT]->(i:trbl_svc_impact)
      -[:IMPACTS_CIRCUIT]->(c:svc_circuit)-[:HAS_PATH_HOP]->(h:svc_path_hop)
      -[:TRAVERSES_CABLE]->(cb:tb_cbl_line)
RETURN cb.LYR_CD AS g, count(DISTINCT cb.CBL_SN) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT
  `cb`.`LYR_CD` AS `g`,
  count(distinct `cb`.`CBL_SN`) AS `n`
FROM `vg`.`trbl_ticket` AS `t`
JOIN `vg`.`trbl_svc_impact` AS `unnamed0` ON `unnamed0`.`tkt_sn` = `t`.`tkt_sn`
JOIN `vg`.`trbl_svc_impact` AS `unnamed1` ON `unnamed1`.`impact_sn` = `unnamed0`.`impact_sn`
JOIN `vg`.`svc_path_hop` AS `unnamed2` ON `unnamed2`.`svc_no` = `unnamed1`.`svc_no`
JOIN `vg`.`svc_path_hop` AS `unnamed3` ON `unnamed3`.`hop_sn` = `unnamed2`.`hop_sn`
JOIN `vg`.`tb_cbl_line` AS `cb` ON `cb`.`CBL_SN` = `unnamed3`.`cbl_sn`
WHERE `t`.`tkt_no` = ? /*no*/
GROUP BY `cb`.`LYR_CD`
ORDER BY `n` DESC NULLS FIRST
```

**Ontological DB (Studio)** — Cypher

```cypher
MATCH (t:KrTicket {tkt_no: 'TKT-2610-02224841'}),
      (i:KrSvcImpact {tkt_sn: t.tkt_sn}),
      (c:KrCircuit {svc_no: i.svc_no}),
      (h:KrPathHop {svc_no: c.svc_no}),
      (cb:KrCable {CBL_SN: h.cbl_sn})
RETURN cb.LYR_CD AS g, count(DISTINCT cb.CBL_SN) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT r19.`LYR_CD`, COUNT(DISTINCT r19.`CBL_SN`), COUNT(DISTINCT r19.`CBL_SN`)
FROM `telecom_kr_1b`.`src_tts`.`trbl_ticket` r11
JOIN `telecom_kr_1b`.`src_tts`.`trbl_svc_impact` r13 ON (r11.`tkt_sn` = r13.`tkt_sn`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_circuit` r15 ON (r13.`svc_no` = r15.`svc_no`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_path_hop` r17 ON (r15.`svc_no` = r17.`svc_no`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_line` r19 ON (r17.`cbl_sn` = r19.`CBL_SN`)
WHERE (r11.`tkt_no` = 'TKT-2610-02224841')
GROUP BY r19.`LYR_CD`
```

### 5홉 — 경유점 (정답 1,949)

| | 응답 시간 | 웨어하우스 | 원천에서 받은 행 |
|---|---|---|---|
| Neo4j Virtual Graph | 1.79초 | 1.40초 | 3 |
| Ontological DB (Studio) | 2.74초 | 1.16초 | 3 |

**Neo4j Virtual Graph** — Cypher

```cypher
MATCH (t:trbl_ticket {tkt_no: 'TKT-2610-02224841'})-[:HAS_SERVICE_IMPACT]->(i:trbl_svc_impact)
      -[:IMPACTS_CIRCUIT]->(c:svc_circuit)-[:HAS_PATH_HOP]->(h:svc_path_hop)
      -[:TRAVERSES_CABLE]->(cb:tb_cbl_line)-[:ROUTED_VIA_POINT]->(p:tb_cbl_route_pt)
RETURN p.FCLTY_TY_CD AS g, count(DISTINCT p.PT_SN) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT
  `p`.`FCLTY_TY_CD` AS `g`,
  count(distinct `p`.`PT_SN`) AS `n`
FROM `vg`.`trbl_ticket` AS `t`
JOIN `vg`.`trbl_svc_impact` AS `unnamed0` ON `unnamed0`.`tkt_sn` = `t`.`tkt_sn`
JOIN `vg`.`trbl_svc_impact` AS `unnamed1` ON `unnamed1`.`impact_sn` = `unnamed0`.`impact_sn`
JOIN `vg`.`svc_path_hop` AS `unnamed2` ON `unnamed2`.`svc_no` = `unnamed1`.`svc_no`
JOIN `vg`.`svc_path_hop` AS `unnamed3` ON `unnamed3`.`hop_sn` = `unnamed2`.`hop_sn`
JOIN `vg`.`tb_cbl_route_pt` AS `unnamed4` ON `unnamed4`.`CBL_SN` = `unnamed3`.`cbl_sn`
JOIN `vg`.`tb_cbl_route_pt` AS `p` ON `p`.`PT_SN` = `unnamed4`.`PT_SN`
WHERE `t`.`tkt_no` = ? /*no*/
GROUP BY `p`.`FCLTY_TY_CD`
ORDER BY `n` DESC NULLS FIRST
```

**Ontological DB (Studio)** — Cypher

```cypher
MATCH (t:KrTicket {tkt_no: 'TKT-2610-02224841'}),
      (i:KrSvcImpact {tkt_sn: t.tkt_sn}),
      (c:KrCircuit {svc_no: i.svc_no}),
      (h:KrPathHop {svc_no: c.svc_no}),
      (cb:KrCable {CBL_SN: h.cbl_sn}),
      (p:KrRoutePoint {CBL_SN: cb.CBL_SN})
RETURN p.FCLTY_TY_CD AS g, count(DISTINCT p.PT_SN) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT r23.`FCLTY_TY_CD`, COUNT(DISTINCT r23.`PT_SN`), COUNT(DISTINCT r23.`PT_SN`)
FROM `telecom_kr_1b`.`src_tts`.`trbl_ticket` r13
JOIN `telecom_kr_1b`.`src_tts`.`trbl_svc_impact` r15 ON (r13.`tkt_sn` = r15.`tkt_sn`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_circuit` r17 ON (r15.`svc_no` = r17.`svc_no`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_path_hop` r19 ON (r17.`svc_no` = r19.`svc_no`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_line` r21 ON (r19.`cbl_sn` = r21.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_route_pt` r23 ON (r21.`CBL_SN` = r23.`CBL_SN`)
WHERE (r13.`tkt_no` = 'TKT-2610-02224841')
GROUP BY r23.`FCLTY_TY_CD`
```

### 6홉 — 맨홀 (정답 1,398)

| | 응답 시간 | 웨어하우스 | 원천에서 받은 행 |
|---|---|---|---|
| Neo4j Virtual Graph | 2.06초 | 1.65초 | 17 |
| Ontological DB (Studio) | 2.49초 | 1.19초 | 17 |

**Neo4j Virtual Graph** — Cypher

```cypher
MATCH (t:trbl_ticket {tkt_no: 'TKT-2610-02224841'})-[:HAS_SERVICE_IMPACT]->(i:trbl_svc_impact)
      -[:IMPACTS_CIRCUIT]->(c:svc_circuit)-[:HAS_PATH_HOP]->(h:svc_path_hop)
      -[:TRAVERSES_CABLE]->(cb:tb_cbl_line)-[:ROUTED_VIA_POINT]->(p:tb_cbl_route_pt)
      -[:AT_MANHOLE]->(m:tb_manhole)
RETURN m.SGG_NM AS g, count(DISTINCT m.MH_NO) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT
  `m`.`SGG_NM` AS `g`,
  count(distinct `m`.`MH_NO`) AS `n`
FROM `vg`.`trbl_ticket` AS `t`
JOIN `vg`.`trbl_svc_impact` AS `unnamed0` ON `unnamed0`.`tkt_sn` = `t`.`tkt_sn`
JOIN `vg`.`trbl_svc_impact` AS `unnamed1` ON `unnamed1`.`impact_sn` = `unnamed0`.`impact_sn`
JOIN `vg`.`svc_path_hop` AS `unnamed2` ON `unnamed2`.`svc_no` = `unnamed1`.`svc_no`
JOIN `vg`.`svc_path_hop` AS `unnamed3` ON `unnamed3`.`hop_sn` = `unnamed2`.`hop_sn`
JOIN `vg`.`tb_cbl_route_pt` AS `unnamed4` ON `unnamed4`.`CBL_SN` = `unnamed3`.`cbl_sn`
JOIN `vg`.`rel_routept_manhole` AS `unnamed5` ON `unnamed5`.`PT_SN` = `unnamed4`.`PT_SN`
JOIN `vg`.`tb_manhole` AS `m` ON `m`.`MH_NO` = `unnamed5`.`MH_NO`
WHERE `t`.`tkt_no` = ? /*no*/
GROUP BY `m`.`SGG_NM`
ORDER BY `n` DESC NULLS FIRST
```

**Ontological DB (Studio)** — Cypher

```cypher
MATCH (t:KrTicket {tkt_no: 'TKT-2610-02224841'}),
      (i:KrSvcImpact {tkt_sn: t.tkt_sn}),
      (c:KrCircuit {svc_no: i.svc_no}),
      (h:KrPathHop {svc_no: c.svc_no}),
      (cb:KrCable {CBL_SN: h.cbl_sn}),
      (p:KrRoutePoint {CBL_SN: cb.CBL_SN}),
      (m:KrManhole {MH_NO: p.FCLTY_NO})
RETURN m.SGG_NM AS g, count(DISTINCT m.MH_NO) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT r27.`SGG_NM`, COUNT(DISTINCT r27.`MH_NO`), COUNT(DISTINCT r27.`MH_NO`)
FROM `telecom_kr_1b`.`src_tts`.`trbl_ticket` r15
JOIN `telecom_kr_1b`.`src_tts`.`trbl_svc_impact` r17 ON (r15.`tkt_sn` = r17.`tkt_sn`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_circuit` r19 ON (r17.`svc_no` = r19.`svc_no`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_path_hop` r21 ON (r19.`svc_no` = r21.`svc_no`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_line` r23 ON (r21.`cbl_sn` = r23.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_route_pt` r25 ON (r23.`CBL_SN` = r25.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_manhole` r27 ON (r25.`FCLTY_NO` = r27.`MH_NO`)
WHERE (r15.`tkt_no` = 'TKT-2610-02224841')
GROUP BY r27.`SGG_NM`
```

### 7홉 — 관로 구간 (정답 1,514)

| | 응답 시간 | 웨어하우스 | 원천에서 받은 행 |
|---|---|---|---|
| Neo4j Virtual Graph | 2.15초 | 1.79초 | 3 |
| Ontological DB (Studio) | 2.70초 | 1.42초 | 3 |

**Neo4j Virtual Graph** — Cypher

```cypher
MATCH (t:trbl_ticket {tkt_no: 'TKT-2610-02224841'})-[:HAS_SERVICE_IMPACT]->(i:trbl_svc_impact)
      -[:IMPACTS_CIRCUIT]->(c:svc_circuit)-[:HAS_PATH_HOP]->(h:svc_path_hop)
      -[:TRAVERSES_CABLE]->(cb:tb_cbl_line)-[:ROUTED_VIA_POINT]->(p:tb_cbl_route_pt)
      -[:AT_MANHOLE]->(m:tb_manhole)<-[:DUCT_ENDS_AT_MANHOLE]-(d:tb_duct_sect)
RETURN d.RISK_GRD AS g, count(DISTINCT d.DUCT_SN) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT
  `d`.`RISK_GRD` AS `g`,
  count(distinct `d`.`DUCT_SN`) AS `n`
FROM `vg`.`trbl_ticket` AS `t`
JOIN `vg`.`trbl_svc_impact` AS `unnamed0` ON `unnamed0`.`tkt_sn` = `t`.`tkt_sn`
JOIN `vg`.`trbl_svc_impact` AS `unnamed1` ON `unnamed1`.`impact_sn` = `unnamed0`.`impact_sn`
JOIN `vg`.`svc_path_hop` AS `unnamed2` ON `unnamed2`.`svc_no` = `unnamed1`.`svc_no`
JOIN `vg`.`svc_path_hop` AS `unnamed3` ON `unnamed3`.`hop_sn` = `unnamed2`.`hop_sn`
JOIN `vg`.`tb_cbl_route_pt` AS `unnamed4` ON `unnamed4`.`CBL_SN` = `unnamed3`.`cbl_sn`
JOIN `vg`.`rel_routept_manhole` AS `unnamed5` ON `unnamed5`.`PT_SN` = `unnamed4`.`PT_SN`
JOIN `vg`.`rel_duct_manhole` AS `unnamed6` ON `unnamed6`.`MH_NO` = `unnamed5`.`MH_NO`
JOIN `vg`.`tb_duct_sect` AS `d` ON `d`.`DUCT_SN` = `unnamed6`.`DUCT_SN`
WHERE `t`.`tkt_no` = ? /*no*/
GROUP BY `d`.`RISK_GRD`
ORDER BY `n` DESC NULLS FIRST
```

**Ontological DB (Studio)** — Cypher

```cypher
MATCH (t:KrTicket {tkt_no: 'TKT-2610-02224841'}),
      (i:KrSvcImpact {tkt_sn: t.tkt_sn}),
      (c:KrCircuit {svc_no: i.svc_no}),
      (h:KrPathHop {svc_no: c.svc_no}),
      (cb:KrCable {CBL_SN: h.cbl_sn}),
      (p:KrRoutePoint {CBL_SN: cb.CBL_SN}),
      (m:KrManhole {MH_NO: p.FCLTY_NO}),
      (d:KrDuctSection)
WHERE (d.FROM_FCLTY_NO = m.MH_NO OR d.TO_FCLTY_NO = m.MH_NO)
RETURN d.RISK_GRD AS g, count(DISTINCT d.DUCT_SN) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT r31.`RISK_GRD`, COUNT(DISTINCT r31.`DUCT_SN`), COUNT(DISTINCT r31.`DUCT_SN`)
FROM `telecom_kr_1b`.`src_tts`.`trbl_ticket` r17
JOIN `telecom_kr_1b`.`src_tts`.`trbl_svc_impact` r19 ON (r17.`tkt_sn` = r19.`tkt_sn`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_circuit` r21 ON (r19.`svc_no` = r21.`svc_no`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_path_hop` r23 ON (r21.`svc_no` = r23.`svc_no`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_line` r25 ON (r23.`cbl_sn` = r25.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_route_pt` r27 ON (r25.`CBL_SN` = r27.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_manhole` r29 ON (r27.`FCLTY_NO` = r29.`MH_NO`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_duct_sect` r31 ON ((r31.`FROM_FCLTY_NO` = r29.`MH_NO`) OR (r31.`TO_FCLTY_NO` = r29.`MH_NO`))
WHERE (r17.`tkt_no` = 'TKT-2610-02224841')
GROUP BY r31.`RISK_GRD`
```

### 8홉 — 같은 관로의 광케이블 (정답 122)

| | 응답 시간 | 웨어하우스 | 원천에서 받은 행 |
|---|---|---|---|
| Neo4j Virtual Graph | 2.74초 | 2.19초 | 5 |
| Ontological DB (Studio) | 2.78초 | 1.50초 | 5 |

**Neo4j Virtual Graph** — Cypher

```cypher
MATCH (t:trbl_ticket {tkt_no: 'TKT-2610-02224841'})-[:HAS_SERVICE_IMPACT]->(i:trbl_svc_impact)
      -[:IMPACTS_CIRCUIT]->(c:svc_circuit)-[:HAS_PATH_HOP]->(h:svc_path_hop)
      -[:TRAVERSES_CABLE]->(cb:tb_cbl_line)-[:ROUTED_VIA_POINT]->(p:tb_cbl_route_pt)
      -[:AT_MANHOLE]->(m:tb_manhole)<-[:DUCT_ENDS_AT_MANHOLE]-(d:tb_duct_sect)
      <-[:LAID_IN_DUCT]-(k:tb_cbl_line)
RETURN k.LYR_CD AS g, count(DISTINCT k.CBL_SN) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT
  `k`.`LYR_CD` AS `g`,
  count(distinct `k`.`CBL_SN`) AS `n`
FROM `vg`.`trbl_ticket` AS `t`
JOIN `vg`.`trbl_svc_impact` AS `unnamed0` ON `unnamed0`.`tkt_sn` = `t`.`tkt_sn`
JOIN `vg`.`trbl_svc_impact` AS `unnamed1` ON `unnamed1`.`impact_sn` = `unnamed0`.`impact_sn`
JOIN `vg`.`svc_path_hop` AS `unnamed2` ON `unnamed2`.`svc_no` = `unnamed1`.`svc_no`
JOIN `vg`.`svc_path_hop` AS `unnamed3` ON `unnamed3`.`hop_sn` = `unnamed2`.`hop_sn`
JOIN `vg`.`tb_cbl_route_pt` AS `unnamed4` ON `unnamed4`.`CBL_SN` = `unnamed3`.`cbl_sn`
JOIN `vg`.`rel_routept_manhole` AS `unnamed5` ON `unnamed5`.`PT_SN` = `unnamed4`.`PT_SN`
JOIN `vg`.`rel_duct_manhole` AS `unnamed6` ON `unnamed6`.`MH_NO` = `unnamed5`.`MH_NO`
JOIN `vg`.`tb_cbl_duct` AS `unnamed7` ON `unnamed7`.`DUCT_SN` = `unnamed6`.`DUCT_SN`
JOIN `vg`.`tb_cbl_line` AS `k` ON `k`.`CBL_SN` = `unnamed7`.`CBL_SN`
WHERE `t`.`tkt_no` = ? /*no*/
GROUP BY `k`.`LYR_CD`
ORDER BY `n` DESC NULLS FIRST
```

**Ontological DB (Studio)** — Cypher

```cypher
MATCH (t:KrTicket {tkt_no: 'TKT-2610-02224841'}),
      (i:KrSvcImpact {tkt_sn: t.tkt_sn}),
      (c:KrCircuit {svc_no: i.svc_no}),
      (h:KrPathHop {svc_no: c.svc_no}),
      (cb:KrCable {CBL_SN: h.cbl_sn}),
      (p:KrRoutePoint {CBL_SN: cb.CBL_SN}),
      (m:KrManhole {MH_NO: p.FCLTY_NO}),
      (d:KrDuctSection),
      (x:KrCableDuct {DUCT_SN: d.DUCT_SN}), (k:KrCable {CBL_SN: x.CBL_SN})
WHERE (d.FROM_FCLTY_NO = m.MH_NO OR d.TO_FCLTY_NO = m.MH_NO)
RETURN k.LYR_CD AS g, count(DISTINCT k.CBL_SN) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT r39.`LYR_CD`, COUNT(DISTINCT r39.`CBL_SN`), COUNT(DISTINCT r39.`CBL_SN`)
FROM `telecom_kr_1b`.`src_tts`.`trbl_ticket` r21
JOIN `telecom_kr_1b`.`src_tts`.`trbl_svc_impact` r23 ON (r21.`tkt_sn` = r23.`tkt_sn`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_circuit` r25 ON (r23.`svc_no` = r25.`svc_no`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_path_hop` r27 ON (r25.`svc_no` = r27.`svc_no`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_line` r29 ON (r27.`cbl_sn` = r29.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_route_pt` r31 ON (r29.`CBL_SN` = r31.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_manhole` r33 ON (r31.`FCLTY_NO` = r33.`MH_NO`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_duct_sect` r35 ON ((r35.`FROM_FCLTY_NO` = r33.`MH_NO`) OR (r35.`TO_FCLTY_NO` = r33.`MH_NO`))
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_duct` r37 ON (r35.`DUCT_SN` = r37.`DUCT_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_line` r39 ON (r37.`CBL_SN` = r39.`CBL_SN`)
WHERE (r21.`tkt_no` = 'TKT-2610-02224841')
GROUP BY r39.`LYR_CD`
```

### 9홉 — OCh 트레일 (정답 11,502)

| | 응답 시간 | 웨어하우스 | 원천에서 받은 행 |
|---|---|---|---|
| Neo4j Virtual Graph | 8.75초 | 7.76초 | 2 |
| Ontological DB (Studio) | 8.82초 | 7.51초 | 2 |

**Neo4j Virtual Graph** — Cypher

```cypher
MATCH (t:trbl_ticket {tkt_no: 'TKT-2610-02224841'})-[:HAS_SERVICE_IMPACT]->(i:trbl_svc_impact)
      -[:IMPACTS_CIRCUIT]->(c:svc_circuit)-[:HAS_PATH_HOP]->(h:svc_path_hop)
      -[:TRAVERSES_CABLE]->(cb:tb_cbl_line)-[:ROUTED_VIA_POINT]->(p:tb_cbl_route_pt)
      -[:AT_MANHOLE]->(m:tb_manhole)<-[:DUCT_ENDS_AT_MANHOLE]-(d:tb_duct_sect)
      <-[:LAID_IN_DUCT]-(k:tb_cbl_line)<-[:OCH_ROUTED_ON_CABLE]-(o:och_trail)
RETURN o.prot_type AS g, count(DISTINCT o.och_no) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT
  `o`.`prot_type` AS `g`,
  count(distinct `o`.`och_no`) AS `n`
FROM `vg`.`trbl_ticket` AS `t`
JOIN `vg`.`trbl_svc_impact` AS `unnamed0` ON `unnamed0`.`tkt_sn` = `t`.`tkt_sn`
JOIN `vg`.`trbl_svc_impact` AS `unnamed1` ON `unnamed1`.`impact_sn` = `unnamed0`.`impact_sn`
JOIN `vg`.`svc_path_hop` AS `unnamed2` ON `unnamed2`.`svc_no` = `unnamed1`.`svc_no`
JOIN `vg`.`svc_path_hop` AS `unnamed3` ON `unnamed3`.`hop_sn` = `unnamed2`.`hop_sn`
JOIN `vg`.`tb_cbl_route_pt` AS `unnamed4` ON `unnamed4`.`CBL_SN` = `unnamed3`.`cbl_sn`
JOIN `vg`.`rel_routept_manhole` AS `unnamed5` ON `unnamed5`.`PT_SN` = `unnamed4`.`PT_SN`
JOIN `vg`.`rel_duct_manhole` AS `unnamed6` ON `unnamed6`.`MH_NO` = `unnamed5`.`MH_NO`
JOIN `vg`.`tb_cbl_duct` AS `unnamed7` ON `unnamed7`.`DUCT_SN` = `unnamed6`.`DUCT_SN`
JOIN `vg`.`och_route` AS `unnamed8` ON `unnamed8`.`cbl_sn` = `unnamed7`.`CBL_SN`
JOIN `vg`.`och_trail` AS `o` ON `o`.`och_no` = `unnamed8`.`och_no`
WHERE `t`.`tkt_no` = ? /*no*/
GROUP BY `o`.`prot_type`
ORDER BY `n` DESC NULLS FIRST
```

**Ontological DB (Studio)** — Cypher

```cypher
MATCH (t:KrTicket {tkt_no: 'TKT-2610-02224841'}),
      (i:KrSvcImpact {tkt_sn: t.tkt_sn}),
      (c:KrCircuit {svc_no: i.svc_no}),
      (h:KrPathHop {svc_no: c.svc_no}),
      (cb:KrCable {CBL_SN: h.cbl_sn}),
      (p:KrRoutePoint {CBL_SN: cb.CBL_SN}),
      (m:KrManhole {MH_NO: p.FCLTY_NO}),
      (d:KrDuctSection),
      (x:KrCableDuct {DUCT_SN: d.DUCT_SN}), (k:KrCable {CBL_SN: x.CBL_SN}),
      (r:KrOchRoute), (o:KrOchTrail {och_no: r.och_no})
WHERE (d.FROM_FCLTY_NO = m.MH_NO OR d.TO_FCLTY_NO = m.MH_NO)
  AND r.cable_ref = 'L' + right('00000000' + toString(k.CBL_SN), 8)
RETURN o.prot_type AS g, count(DISTINCT o.och_no) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT r47.`prot_type`, COUNT(DISTINCT r47.`och_no`), COUNT(DISTINCT r47.`och_no`)
FROM `telecom_kr_1b`.`src_tts`.`trbl_ticket` r25
JOIN `telecom_kr_1b`.`src_tts`.`trbl_svc_impact` r27 ON (r25.`tkt_sn` = r27.`tkt_sn`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_circuit` r29 ON (r27.`svc_no` = r29.`svc_no`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_path_hop` r31 ON (r29.`svc_no` = r31.`svc_no`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_line` r33 ON (r31.`cbl_sn` = r33.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_route_pt` r35 ON (r33.`CBL_SN` = r35.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_manhole` r37 ON (r35.`FCLTY_NO` = r37.`MH_NO`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_duct_sect` r39 ON ((r39.`FROM_FCLTY_NO` = r37.`MH_NO`) OR (r39.`TO_FCLTY_NO` = r37.`MH_NO`))
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_duct` r41 ON (r39.`DUCT_SN` = r41.`DUCT_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_line` r43 ON (r41.`CBL_SN` = r43.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_nms`.`och_route` r45 ON (('L' || right(('00000000' || CAST(r43.`CBL_SN` AS STRING)), 8)) = r45.`cable_ref`)
JOIN `telecom_kr_1b`.`src_nms`.`och_trail` r47 ON (r45.`och_no` = r47.`och_no`)
WHERE (r25.`tkt_no` = 'TKT-2610-02224841')
GROUP BY r47.`prot_type`
```

### 10홉 — IP 링크 (정답 50)

| | 응답 시간 | 웨어하우스 | 원천에서 받은 행 |
|---|---|---|---|
| Neo4j Virtual Graph | 2.30초 | 1.92초 | 2 |
| Ontological DB (Studio) | 2.87초 | 1.59초 | 2 |

**Neo4j Virtual Graph** — Cypher

```cypher
MATCH (t:trbl_ticket {tkt_no: 'TKT-2610-02224841'})-[:HAS_SERVICE_IMPACT]->(i:trbl_svc_impact)
      -[:IMPACTS_CIRCUIT]->(c:svc_circuit)-[:HAS_PATH_HOP]->(h:svc_path_hop)
      -[:TRAVERSES_CABLE]->(cb:tb_cbl_line)-[:ROUTED_VIA_POINT]->(p:tb_cbl_route_pt)
      -[:AT_MANHOLE]->(m:tb_manhole)<-[:DUCT_ENDS_AT_MANHOLE]-(d:tb_duct_sect)
      <-[:LAID_IN_DUCT]-(k:tb_cbl_line)<-[:OCH_ROUTED_ON_CABLE]-(o:och_trail)
      <-[:CARRIED_BY_OCH]-(l:ip_link)
RETURN l.link_type AS g, count(DISTINCT l.link_no) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT
  `l`.`link_type` AS `g`,
  count(distinct `l`.`link_no`) AS `n`
FROM `vg`.`trbl_ticket` AS `t`
JOIN `vg`.`trbl_svc_impact` AS `unnamed0` ON `unnamed0`.`tkt_sn` = `t`.`tkt_sn`
JOIN `vg`.`trbl_svc_impact` AS `unnamed1` ON `unnamed1`.`impact_sn` = `unnamed0`.`impact_sn`
JOIN `vg`.`svc_path_hop` AS `unnamed2` ON `unnamed2`.`svc_no` = `unnamed1`.`svc_no`
JOIN `vg`.`svc_path_hop` AS `unnamed3` ON `unnamed3`.`hop_sn` = `unnamed2`.`hop_sn`
JOIN `vg`.`tb_cbl_route_pt` AS `unnamed4` ON `unnamed4`.`CBL_SN` = `unnamed3`.`cbl_sn`
JOIN `vg`.`rel_routept_manhole` AS `unnamed5` ON `unnamed5`.`PT_SN` = `unnamed4`.`PT_SN`
JOIN `vg`.`rel_duct_manhole` AS `unnamed6` ON `unnamed6`.`MH_NO` = `unnamed5`.`MH_NO`
JOIN `vg`.`tb_cbl_duct` AS `unnamed7` ON `unnamed7`.`DUCT_SN` = `unnamed6`.`DUCT_SN`
JOIN `vg`.`och_route` AS `unnamed8` ON `unnamed8`.`cbl_sn` = `unnamed7`.`CBL_SN`
JOIN `vg`.`ip_link` AS `unnamed9` ON `unnamed9`.`och_no` = `unnamed8`.`och_no`
JOIN `vg`.`ip_link` AS `l` ON `l`.`link_no` = `unnamed9`.`link_no`
WHERE `t`.`tkt_no` = ? /*no*/
GROUP BY `l`.`link_type`
ORDER BY `n` DESC NULLS FIRST
```

**Ontological DB (Studio)** — Cypher

```cypher
MATCH (t:KrTicket {tkt_no: 'TKT-2610-02224841'}),
      (i:KrSvcImpact {tkt_sn: t.tkt_sn}),
      (c:KrCircuit {svc_no: i.svc_no}),
      (h:KrPathHop {svc_no: c.svc_no}),
      (cb:KrCable {CBL_SN: h.cbl_sn}),
      (p:KrRoutePoint {CBL_SN: cb.CBL_SN}),
      (m:KrManhole {MH_NO: p.FCLTY_NO}),
      (d:KrDuctSection),
      (x:KrCableDuct {DUCT_SN: d.DUCT_SN}), (k:KrCable {CBL_SN: x.CBL_SN}),
      (r:KrOchRoute), (o:KrOchTrail {och_no: r.och_no}),
      (l:KrIpLink {och_no: o.och_no})
WHERE (d.FROM_FCLTY_NO = m.MH_NO OR d.TO_FCLTY_NO = m.MH_NO)
  AND r.cable_ref = 'L' + right('00000000' + toString(k.CBL_SN), 8)
RETURN l.link_type AS g, count(DISTINCT l.link_no) AS n ORDER BY n DESC
```

실행된 SQL

```sql
SELECT r51.`link_type`, COUNT(DISTINCT r51.`link_no`), COUNT(DISTINCT r51.`link_no`)
FROM `telecom_kr_1b`.`src_tts`.`trbl_ticket` r27
JOIN `telecom_kr_1b`.`src_tts`.`trbl_svc_impact` r29 ON (r27.`tkt_sn` = r29.`tkt_sn`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_circuit` r31 ON (r29.`svc_no` = r31.`svc_no`)
JOIN `telecom_kr_1b`.`src_oss`.`svc_path_hop` r33 ON (r31.`svc_no` = r33.`svc_no`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_line` r35 ON (r33.`cbl_sn` = r35.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_route_pt` r37 ON (r35.`CBL_SN` = r37.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_manhole` r39 ON (r37.`FCLTY_NO` = r39.`MH_NO`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_duct_sect` r41 ON ((r41.`FROM_FCLTY_NO` = r39.`MH_NO`) OR (r41.`TO_FCLTY_NO` = r39.`MH_NO`))
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_duct` r43 ON (r41.`DUCT_SN` = r43.`DUCT_SN`)
JOIN `telecom_kr_1b`.`src_gis`.`tb_cbl_line` r45 ON (r43.`CBL_SN` = r45.`CBL_SN`)
JOIN `telecom_kr_1b`.`src_nms`.`och_route` r47 ON (('L' || right(('00000000' || CAST(r45.`CBL_SN` AS STRING)), 8)) = r47.`cable_ref`)
JOIN `telecom_kr_1b`.`src_nms`.`och_trail` r49 ON (r47.`och_no` = r49.`och_no`)
JOIN `telecom_kr_1b`.`src_nms`.`ip_link` r51 ON (r49.`och_no` = r51.`och_no`)
WHERE (r27.`tkt_no` = 'TKT-2610-02224841')
GROUP BY r51.`link_type`
```

## 4. 이번에 고친 결함 (Ontological DB)

9·10홉은 광채널 경로의 케이블 번호(`L00003590`)와 케이블 테이블의 일련번호(3590)를 맞춰야 합니다. 처음에는 이 변환을 Cypher로 쓰지 못했고(①~③), 쓰게 된 뒤에는 집계가 원천으로 넘어가지 않았습니다(④).

| # | 결함 | 수정 | 위치 |
|---|---|---|---|
| ① | `left()`·`right()`·`ltrim()`·`rtrim()`·`lpad()`·`rpad()`가 없음(`unknown function 'right'`) | 여섯 함수를 추가했습니다. `apoc.text.lpad`·`apoc.text.rpad` 이름도 받습니다 | `engine/src/cypher/compile.rs` |
| ② | `size(toString(x))`가 `jsonb_array_length(text)`로 컴파일돼 오류 | 문자열이면 `char_length`로 컴파일합니다. 타입을 실행 때 알 수 있는 값(선언 안 된 속성, UNWIND 원소)은 문자열·리스트를 실행 시점에 가립니다 | 같은 파일 |
| ③ | `toInteger(substring(r.cable_ref, 1)) = k.CBL_SN` 같은 식 조인이 원천으로 넘어가지 않음(테이블을 통째로 받아 로컬 조인, 400초 초과) | databricks_fdw가 `substring`·`left`·`right`·`lpad`·`rpad`·`char_length`·`||`와 문자열 → 정수 변환을 Databricks SQL로 보냅니다. 위치·길이가 상수일 때만 보냅니다 | `fdw/databricks_fdw/src/pushdown.rs` |
| ④ | 조인 위의 집계가 원천으로 넘어가지 않음. 결과 열을 `to_jsonb(열)`로 감싸 컴파일해서, 묶음 키가 Databricks SQL로 옮길 수 없는 식이 됨 | 타입이 선언된 속성은 열 그대로 내보냅니다. JSON 변환은 한 단계 위(RETURN의 `jsonb_build_object`, WITH의 `to_jsonb`)에서 하므로 결과는 같습니다 | `engine/src/cypher/compile.rs` (`build_core`) |

**④의 전후 (2홉이 컴파일된 SQL의 안쪽)**

```sql
-- 전: 묶음 키가 to_jsonb(열) → 조인까지만 원천으로, GROUP BY는 PostgreSQL에서
SELECT to_jsonb(n3.p_svc_type_nm) AS c0, count(DISTINCT n3.p_svc_no) AS c1 ... GROUP BY to_jsonb(n3.p_svc_type_nm)
-- 후: 열 그대로 → 조인·집계 전체가 원천으로
SELECT n3.p_svc_type_nm AS c0, count(DISTINCT n3.p_svc_no) AS c1 ... GROUP BY n3.p_svc_type_nm
```

- 열 그대로 내보내는 타입: `text`·정수·`numeric`·실수·`bool`·`date`·`timestamp`·`timestamptz`·`uuid`. `jsonb` 등 그 밖의 타입, `_id`, 선언되지 않은 속성은 전과 같습니다.
- `ORDER BY <별칭>`과 `DISTINCT`도 열을 직접 보게 됩니다. 원격 테이블에서 정렬·중복 제거가 원천으로 넘어갈 수 있는 형태입니다(이번에 따로 측정하지는 않았습니다).

**검증**

| 대상 | 결과 |
|---|---|
| 새 회귀 시험 `23_string_functions.sql` (①②③) | 수정 전 엔진에서 실패(`unknown function 'left'`), 수정 후 통과 |
| 새 회귀 시험 `24_plain_columns_in_projection.sql` (④) | 컴파일 형태 검사는 수정 전 실패·수정 후 통과. 결과 검사(타입별 표현, NULL, 정렬, DISTINCT, WITH, UNION)는 수정 전후 모두 통과 |
| 기존 SQL 회귀 시험 | 수정 전후 출력 동일. ④에서 달라진 것은 컴파일된 SQL을 출력하는 한 줄(`02_cypher`)뿐 |
| Databricks에서 넘기는 함수·변환의 값 | PostgreSQL과 같음을 직접 실행해 확인. 잘못된 숫자 문자열은 양쪽 모두 오류 |
| 임시 PostgreSQL + 실제 Databricks | 10홉 모두 문장 하나로 집계까지 넘어가고 결과 일치 |
| 통신장애_br_10억 프로젝트(런타임 반영 후) | 1~10홉 정답, §2의 값 |

**반영**

- 패치: `patches/ontological/0015-cypher-string-functions.patch`(①②), `0016-cypher-plain-columns-in-projection.patch`(④), 스냅숏 `sources/ontological`
- 런타임: `runtime/pg/lib/postgresql/ontological.so`, `databricks_fdw.so` 교체. 이전 파일은 `.cache/ontological.so.bak-20261209-pre0015`, `.cache/ontological.so.bak-20261209-pre0016`, `.cache/databricks_fdw.so.bak-20261209`
- SQL 객체는 바뀌지 않아 마이그레이션이 없습니다. 새 연결부터 적용됩니다. 통신장애_br_10억은 유휴 연결을 끊어 바로 적용했고, 서비스는 재시작하지 않았습니다.
- 커밋하지 않았습니다. 상류 ontological-db에도 아직 넣지 않았습니다.

## 5. SQL로 본 차이

| | Neo4j Virtual Graph | Ontological DB |
|---|---|---|
| 조인 대상 | 관계의 테이블만 조인하고 중간 노드 테이블은 뺍니다. 끝 노드는 관계 테이블과 한 번 더 조인합니다(10홉: 테이블 12개) | 패턴에 쓴 노드 테이블을 조인합니다(10홉: 테이블 13개) |
| 집계 | `count(DISTINCT)`·`GROUP BY`·`ORDER BY`를 SQL에 넣습니다 | `COUNT(DISTINCT)`·`GROUP BY`를 SQL에 넣습니다. 정렬은 그룹 수만큼의 행을 PostgreSQL에서 합니다 |
| 조건 값 | JDBC 매개변수(`?`) | SQL 리터럴 |
| 테이블 이름 | `vg`.`테이블` (스키마 1개, 뷰) | `카탈로그`.`스키마`.`테이블` (스키마 4개를 한 문장에서 조인) |
| 케이블 번호 변환 | 뷰 정의 안에서 `try_cast(substr(cable_ref, 2) AS INT)` | 조인 조건에 `'L' || right('00000000' || CAST(CBL_SN AS STRING), 8)` |

- Neo4j의 SQL은 같은 테이블을 두 번 조인하는 곳이 있습니다(1홉의 `trbl_svc_impact`). 관계(`HAS_SERVICE_IMPACT`)와 끝 노드(`trbl_svc_impact`)가 같은 테이블이어서입니다. 웨어하우스 시간이 조금 긴 이유로 보이지만 따로 분리해 재지는 않았습니다.
- **스키마 1개와 여러 개의 차이는 속도에 영향이 없습니다.** 같은 SQL을 원본 스키마 4개와 `vg` 1개로 Databricks에서 직접 실행하면 1·4·8·10홉에서 1.56/1.50초, 1.82/1.88초, 2.72/2.64초, 2.54/2.81초입니다(5회 중앙값). 차이는 Neo4j가 원본 구조를 그대로 연결하지 못한다는 점입니다.

## 6. 남은 과제

| 내용 | 영향 |
|---|---|
| 웨어하우스 밖 고정 시간 약 1.3초(Neo4j 약 0.4초) | 1~8홉·10홉에서 0.04~1.0초 느린 원인. Statement Execution API의 요청·상태 확인·결과 수신 구간 |
| og_connectors(다른 8개 엔진)의 변환기에는 문자열 함수 넘김(③)이 없음 | Databricks 외 원천에서는 식 조인이 넘어가지 않습니다. ④는 엔진 수정이라 모든 원천에 적용됩니다 |
| `toInteger('abc')`가 null이 아니라 오류 | Neo4j와 동작이 다릅니다(이번에 바꾸지 않음) |
| 상류 ontological-db 미반영, 커밋 전 | 패치 0015·0016은 Studio에만 있습니다 |

## 7. 재현

- 측정 스크립트: `~/dataset/kr/neo4j_vg/vg_hops_nc.py`(Neo4j), `studio_hops.py`(Studio Bolt), `qhist.py`(Databricks 질의 이력)
- 접속 정보: `~/dataset/kr/.neo4j-vg.env`, `~/dataset/kr/.databricks.env.new`
- 뷰 스키마: `~/dataset/kr/neo4j_vg_views.sql`
- Neo4j 가상 그래프는 측정 후 삭제했습니다. 다시 재려면 [연결 절차](neo4j-virtual-graph-1b-setup.ko.md)대로 새로 만들어야 합니다.
