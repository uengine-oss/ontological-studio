# 통신장애_br — 자연어 질문과 사용된 쿼리

같은 자연어 질문을 Studio 질의 에이전트와 MindsDB 에이전트에 보냈다. 이 문서는 질문을 어떻게 만들고 보냈는지, 각 쪽이 어떤 쿼리를 썼는지를 정리한다.
시간·답 비교는 [Studio vs MindsDB](br-nl-studio-vs-mindsdb.ko.md)에 있다. 측정일은 2026-12-03 이다.

## 1. 질문을 어떻게 만들었나

- **출처 두 가지:**
  - **Golden Question 8개:** 온톨로지 행동 10개에 저장된 `golden_question` 을 그대로 썼다. 두 쌍은 질문이 같아 8개다(`bypass_cables`=`och_protection_routes`, `top_tickets_by_impacted_circuits`=`high_impact_ticket_type_cause_mix`).
    2번만 원문에 대상이 없어(「특정 광케이블(CBL_SN)」) 끝에 「CBL_SN 1 기준으로 알려줘.」를 붙였다.
  - **과거 채팅 질문 3개:** br-1f80f9 질의 모드에서 사용자가 실제로 입력한 문장을 그대로 썼다. 수정 전 기록과 비교하려는 목적이다.
- **덧붙인 지시 없음:** 두 시스템 모두 질문 문장만 보냈다. 「SQL 을 써라」「행동을 써라」 같은 지시는 넣지 않았다. 각 시스템의 기본 프롬프트·도구만 쓰였다.
- **전달 형식:**
  - **Studio:** 질문마다 새 대화를 `POST /api/sessions?title=[측정] <id>&mode=act` 로 만들었다. 그다음 `GET /api/stream?prompt=<질문>&session_id=<id>&mode=act` 로 질의·액션 모드로 보냈다.
  - **MindsDB:** 에이전트 `og_cmp_agent` 를 하나 만들었다. 모델은 `{"provider":"anthropic","model_name":"claude-opus-5-5"}`, 데이터는 `data.tables` 에 Studio 바인딩과 같은 16개 테이블이다.
    질문마다 `POST /api/projects/mindsdb/agents/og_cmp_agent/completions/stream` 에 본문 `{"messages":[{"question":"<질문>","answer":null}]}` 로 보냈다. 이전 질문의 이력은 넣지 않았다.
- **쿼리를 만드는 주체:**
  - **Studio:** 에이전트가 `ontology_graph_schema` → `ontology_get_datasource_schema`(클래스별 열) 로 구조를 본 뒤 `ontology_query_datasource_sql` 로 SQL 을 보낸다. 시스템이 `LIMIT` 을 붙이고 PostgreSQL(databricks_fdw)이 실행한다.
  - **MindsDB:** 질문마다 16개 테이블의 데이터 카탈로그를 만든다. LLM 이 실행 계획을 세우고 탐색 SQL → 최종 SQL 을 만들며, MindsDB 가 Databricks 로 실행한다.

## 2. 질문 원문 목록

| # | 보낸 질문(원문 그대로) | 출처 | 대응 행동 |
|---|---|---|---|
| 1 | CBL_SN 1번 백본이 끊기면 영향받는 서비스는 몇 회선인가? | Golden Question | `impacted_circuits_summary` |
| 2 | 특정 광케이블(CBL_SN)이 끊기면 그 케이블을 지나는 서비스 회선 중 보호절체가 없는(prot_yn=false) 회선은 몇 개이고, SLA 등급별로는 어떻게 나뉘는가? CBL_SN 1 기준으로 알려줘. | Golden Question — 원문에 「CBL_SN 1 기준으로 알려줘.」 추가 | `unprotected_circuits_by_sla` |
| 3 | CBL_SN 1번 백본이 끊길 때 우회 경로로 사용 할 수 있는 회선은? | Golden Question | `bypass_cables (och_protection_routes 와 질문 같음)` |
| 4 | 장애 티켓에 영향 객체로 가장 자주 오른 케이블 상위 10개는 무엇이고, 그 케이블들의 설치일자와 하천 횡단 여부는? | Golden Question | `most_affected_cables` |
| 5 | 2026년 10월 장애 티켓의 원인구분(cause_div)별 평균 복구시간은 얼마이고, 가장 오래 걸린 원인은 무엇인가? | Golden Question | `recovery_time_by_cause` |
| 6 | 2026년 10월 영향받은 서비스 회선 수가 가장 많았던 장애 티켓 상위 10건의 장애유형과 원인구분은? | Golden Question | `top_tickets_by_impacted_circuits (high_impact_ticket_type_cause_mix 와 질문 같음)` |
| 7 | 맨홀 MH-SEL01-000716을 지나는 광케이블은 어떤 것들인가? | Golden Question | `cables_through_manhole` |
| 8 | 시도별로 기지국백홀 회선 중 보호절체가 없는 회선의 비율은 어떻게 되는가? | Golden Question | `unprotected_backhaul_ratio_by_sido` |
| 9 | CBL_SN 1, 996, 8067, 96367~96371, 96668~96672 가 끊겼을때 영향받는 서비스 알려줘. | 과거 채팅(질의 모드, 사용자 입력) | `-` |
| 10 | 제주 메트로 링의 케이블 67이 끊기면, 장비 JJU01-0000032-RDM01과 JJU01-0000488-RDM01 사이에 이 케이블을 지나지 않는 경로가 있나? 가장 짧은 경로는 어떤 장비와 케이블을 거치나? | 과거 채팅(질의 모드, 사용자 입력) | `-` |
| 11 | 백본 케이블 3번(서대문구센터국사2 ↔ 중구센터국사, 노드 2 ↔ 3)이 끊기면, 이 케이블을 지나지 않는 가장 짧은 우회 경로는? | 과거 채팅(질의 모드, 사용자 입력, 12-02 207.6초 기록) | `-` |

## 3. 질문별 사용된 쿼리

- **처리:** 운영 DB 에서 `EXPLAIN` 으로 확인한 Ontological DB 의 처리 방식이다. 「원천 1문장」은 Databricks 로 한 문장에 넘어간 경우다.
- **MindsDB 의 목적:** MindsDB 에이전트가 SQL 마다 남긴 설명을 우리말로 옮긴 것이다.

### 1. CBL_SN 1번 백본이 끊기면 영향받는 서비스는 몇 회선인가?

**Studio** — 총 41.0초, SQL 2건

| # | 목적 | 테이블 | 형태 | 시간 | 결과 | 처리 |
|---|---|---|---|---|---|---|
| 1 | 현용(W) 경로로 CBL 1 을 지나는 회선 수 — 보호여부·보호방식별 ROLLUP | svc_path_hop, svc_circuit | JOIN·집계 | 7.82초 | 6행 | 원천 1문장 |
| 2 | CBL 1 케이블 정보 | tb_cbl_line | 단순 조회 | 9.14초 | 1행 | 단일 테이블 |

**MindsDB** — 총 38.9초(카탈로그 13.8 + 계획 12.3), SQL 2건

| # | 단계 | 목적 | 테이블 | 형태 | 시간 | 결과 |
|---|---|---|---|---|---|---|
| 1 | 탐색 | CBL 1 을 지나는 회선 수를 현용/예비별로 | svc_path_hop | 집계 | 0.78초 | 성공 |
| 2 | 최종 | CBL 1 단절 영향 회선 — 회선상태×보호여부별 | svc_path_hop, svc_circuit | JOIN·집계 | 0.87초 | 성공 |

<details><summary>SQL 전문</summary>

Studio 1

```sql
SELECT c.prot_yn, c.prot_mthd, COUNT(DISTINCT c.svc_no) AS circuit_cnt FROM kr_oss.svc_path_hop h JOIN kr_oss.svc_circuit c ON c.svc_no = h.svc_no WHERE h.cbl_sn = 1 AND h.path_div = 'W' GROUP BY ROLLUP(c.prot_yn, c.prot_mthd) ORDER BY c.prot_yn, c.prot_mthd
```

Studio 2

```sql
SELECT "CBL_SN", "CBL_NM", "LYR_CD", "RING_NM", "USE_YN" FROM kr_gis.tb_cbl_line WHERE "CBL_SN" = 1
```

MindsDB 1

```sql
SELECT h.path_div, COUNT(DISTINCT h.svc_no) AS svc_cnt, COUNT(*) AS hop_rows FROM kr_oss.svc_path_hop h WHERE h.cbl_sn = 1 GROUP BY h.path_div
```

MindsDB 2

```sql
SELECT c.svc_stat_cd, c.prot_yn, COUNT(DISTINCT h.svc_no) AS svc_cnt
FROM kr_oss.svc_path_hop h
JOIN kr_oss.svc_circuit c ON c.svc_no = h.svc_no
WHERE h.cbl_sn = 1 AND h.path_div = 'W'
GROUP BY c.svc_stat_cd, c.prot_yn
ORDER BY svc_cnt DESC
```

</details>

### 2. 특정 광케이블(CBL_SN)이 끊기면 그 케이블을 지나는 서비스 회선 중 보호절체가 없는(prot_yn=false) 회선은 몇 개이고, SLA 등급별로는 어떻게 나뉘는가? CBL_SN 1 기준으로 알려줘.

**Studio** — 총 31.3초, SQL 2건

| # | 목적 | 테이블 | 형태 | 시간 | 결과 | 처리 |
|---|---|---|---|---|---|---|
| 1 | CBL 1 경유 회선 — 보호여부×SLA 등급별, 현용/예비 구분 | svc_path_hop, svc_circuit | JOIN·집계 | 3.29초 | 8행 | 원천 1문장 |
| 2 | 비보호 회선의 서비스 상태별 수 | svc_path_hop, svc_circuit | JOIN·집계 | 2.38초 | 3행 | 원천 1문장 |

**MindsDB** — 총 39.2초(카탈로그 14.0 + 계획 10.2), SQL 2건

| # | 단계 | 목적 | 테이블 | 형태 | 시간 | 결과 |
|---|---|---|---|---|---|---|
| 1 | 탐색 | CBL 1 경유 홉을 현용/예비별로 | svc_path_hop | 집계 | 0.67초 | 성공 |
| 2 | 최종 | CBL 1 경유 비보호 회선의 SLA 등급별 수 | svc_path_hop, svc_circuit | JOIN·집계 | 0.95초 | 성공 |

<details><summary>SQL 전문</summary>

Studio 1

```sql
SELECT c.prot_yn, c.sla_grade, COUNT(DISTINCT c.svc_no) AS circuits,
       COUNT(DISTINCT CASE WHEN h.path_div='W' THEN c.svc_no END) AS on_working,
       COUNT(DISTINCT CASE WHEN h.path_div='P' THEN c.svc_no END) AS on_protect
FROM kr_oss.svc_path_hop h JOIN kr_oss.svc_circuit c ON c.svc_no = h.svc_no
WHERE h.cbl_sn = 1
GROUP BY c.prot_yn, c.sla_grade
ORDER BY c.prot_yn, c.sla_grade
```

Studio 2

```sql
SELECT c.svc_stat_cd, COUNT(DISTINCT c.svc_no) AS circuits
FROM kr_oss.svc_path_hop h JOIN kr_oss.svc_circuit c ON c.svc_no = h.svc_no
WHERE h.cbl_sn = 1 AND c.prot_yn = false
GROUP BY c.svc_stat_cd
```

MindsDB 1

```sql
SELECT path_div, COUNT(*) AS hop_rows, COUNT(DISTINCT svc_no) AS svc_cnt FROM kr_oss.svc_path_hop WHERE cbl_sn = 1 GROUP BY path_div
```

MindsDB 2

```sql
SELECT c.sla_grade AS sla_grade,
       COUNT(DISTINCT c.svc_no) AS unprotected_svc_cnt,
       COUNT(DISTINCT CASE WHEN c.svc_stat_cd = '사용중' THEN c.svc_no END) AS unprotected_active_svc_cnt
FROM (SELECT DISTINCT h.svc_no AS svc_no
      FROM kr_oss.svc_path_hop AS h
      WHERE h.cbl_sn = 1 AND h.path_div = 'W') AS s
JOIN kr_oss.svc_circuit AS c ON c.svc_no = s.svc_no
WHERE c.prot_yn = FALSE
GROUP BY c.sla_grade
ORDER BY unprotected_svc_cnt DESC
```

</details>

### 3. CBL_SN 1번 백본이 끊길 때 우회 경로로 사용 할 수 있는 회선은?

**Studio** — 총 161.1초, SQL 6건

| # | 목적 | 테이블 | 형태 | 시간 | 결과 | 처리 |
|---|---|---|---|---|---|---|
| 1 | 우회 케이블별 회선 수 — 현용이 CBL 1 이고 예비가 CBL 1 을 안 지나는 회선의 예비 경로 케이블 | svc_path_hop | CTE·JOIN·집계·NOT IN | 25.32초 | 500행 | 테이블 3개 받아 로컬 |
| 2 | 보호여부·방식별로 예비 경로 유무·예비가 CBL 1 경유인지 집계 | svc_path_hop, svc_circuit | CTE·JOIN·집계·EXISTS | 83.02초 | 오류 | 오류 |
| 3 | 현용 회선 수·예비 경로 보유 수·예비도 CBL 1 경유 수·우회 케이블 수 한 줄 요약 | svc_path_hop | CTE·JOIN·집계·NOT IN | 32.11초 | 1행 | 테이블 4개 받아 로컬 |
| 4 | 상위 우회 케이블 10개 정보(이름·용량·코어) | tb_cbl_line | 단순 조회 | 32.45초 | 성공 | 단일 테이블 |
| 5 | 광계층: CBL 1 을 현용으로 쓰는 OCh 의 보호 경로 케이블 목록(CTE) | och_route | CTE·JOIN·집계·NOT IN | 0.08초 | 오류 | 오류 |
| 6 | 광계층: 같은 내용을 서브쿼리로 다시 작성 | och_route | 집계·NOT IN | 0.24초 | 오류 | 오류 |

**MindsDB** — 총 70.1초(카탈로그 13.8 + 계획 19.8), SQL 3건

| # | 단계 | 목적 | 테이블 | 형태 | 시간 | 결과 |
|---|---|---|---|---|---|---|
| 1 | 탐색 | CBL 1 정보와 양 끝 노드 | tb_cbl_line, tb_node | JOIN | 0.94초 | 성공 |
| 2 | 탐색 | CBL 1 을 뺀 운용 중 백본 케이블 목록 | tb_cbl_line | 단순 조회 | 0.49초 | 성공 |
| 3 | 최종 | CBL 1 우회 경로 후보 케이블(LLM 이 고른 번호)과 관로 공유 여부 | tb_cbl_line, tb_cbl_duct | JOIN·집계 | 0.89초 | 성공 |

<details><summary>SQL 전문</summary>

Studio 1

```sql
WITH w AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn=1),
pbad AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='P' AND cbl_sn=1),
ok AS (SELECT svc_no FROM w WHERE svc_no NOT IN (SELECT svc_no FROM pbad))
SELECT h.cbl_sn AS bypass_cbl_sn, COUNT(DISTINCT h.svc_no) AS protected_circuit_cnt
FROM kr_oss.svc_path_hop h JOIN ok ON ok.svc_no=h.svc_no
WHERE h.path_div='P' AND h.cbl_sn IS NOT NULL AND h.cbl_sn<>1
GROUP BY h.cbl_sn ORDER BY protected_circuit_cnt DESC
```

Studio 2

```sql
WITH w AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn=1)
SELECT c.prot_yn, c.prot_mthd,
 COUNT(*) AS circuit_cnt,
 SUM(CASE WHEN EXISTS (SELECT 1 FROM kr_oss.svc_path_hop p WHERE p.svc_no=c.svc_no AND p.path_div='P') THEN 1 ELSE 0 END) AS has_p_path,
 SUM(CASE WHEN EXISTS (SELECT 1 FROM kr_oss.svc_path_hop p WHERE p.svc_no=c.svc_no AND p.path_div='P' AND p.cbl_sn=1) THEN 1 ELSE 0 END) AS p_uses_cbl1
FROM kr_oss.svc_circuit c JOIN w ON w.svc_no=c.svc_no
GROUP BY c.prot_yn, c.prot_mthd
```

Studio 3

```sql
WITH w AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn=1),
p AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='P'),
pbad AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='P' AND cbl_sn=1)
SELECT (SELECT COUNT(*) FROM w) AS w_circuits,
 (SELECT COUNT(*) FROM w JOIN p USING (svc_no)) AS with_p_path,
 (SELECT COUNT(*) FROM w JOIN pbad USING (svc_no)) AS p_also_on_cbl1,
 (SELECT COUNT(DISTINCT h.cbl_sn) FROM kr_oss.svc_path_hop h JOIN w USING (svc_no) WHERE h.path_div='P' AND h.cbl_sn<>1 AND h.svc_no NOT IN (SELECT svc_no FROM pbad)) AS bypass_cable_cnt
```

Studio 4

```sql
SELECT CBL_SN, CBL_NM, LYR_CD, RING_NM, A_NE_NM, Z_NE_NM, CAPA_CD, CORE_CNT, USE_CORE_CNT, USE_YN FROM kr_gis.tb_cbl_line WHERE CBL_SN IN (1,71,114,116,84,105,102,99,95,80,112) ORDER BY CBL_SN
```

Studio 5

```sql
WITH w AS (SELECT DISTINCT och_no FROM kr_nms.och_route WHERE path_role='W' AND cable_ref='L00000001'),
pbad AS (SELECT DISTINCT och_no FROM kr_nms.och_route WHERE path_role='P' AND cable_ref='L00000001')
SELECT r.och_no, COUNT(*) AS p_hop_cnt, STRING_AGG(r.cable_ref, ' > ' ORDER BY r.hop_seq) AS p_route_cables
FROM kr_nms.och_route r JOIN w USING (och_no)
WHERE r.path_role='P' AND r.och_no NOT IN (SELECT och_no FROM pbad)
GROUP BY r.och_no ORDER BY r.och_no
```

Studio 6

```sql
SELECT r.och_no, COUNT(*) AS p_hop_cnt, STRING_AGG(r.cable_ref, ' > ' ORDER BY r.hop_seq) AS p_route_cables
FROM kr_nms.och_route r
WHERE r.path_role='P'
 AND r.och_no IN (SELECT w.och_no FROM kr_nms.och_route w WHERE w.path_role='W' AND w.cable_ref='L00000001')
 AND r.och_no NOT IN (SELECT b.och_no FROM kr_nms.och_route b WHERE b.path_role='P' AND b.cable_ref='L00000001')
GROUP BY r.och_no ORDER BY r.och_no
```

MindsDB 1

```sql
SELECT l.CBL_SN, l.CBL_NM, l.LYR_CD, l.RING_NM, l.A_NODE_SN, a.NODE_NM AS a_node_nm, l.Z_NODE_SN, z.NODE_NM AS z_node_nm, l.ROUTE_LEN_M, l.CORE_CNT, l.USE_CORE_CNT, l.CAPA_CD, l.USE_YN FROM kr_gis.tb_cbl_line l LEFT JOIN kr_gis.tb_node a ON a.NODE_SN = l.A_NODE_SN LEFT JOIN kr_gis.tb_node z ON z.NODE_SN = l.Z_NODE_SN WHERE l.CBL_SN = 1
```

MindsDB 2

```sql
SELECT l.CBL_SN, l.CBL_NM, l.RING_NM, l.A_NODE_SN, l.Z_NODE_SN, l.ROUTE_LEN_M, l.CORE_CNT, l.USE_CORE_CNT, (l.CORE_CNT - l.USE_CORE_CNT) AS spare_core, l.CAPA_CD FROM kr_gis.tb_cbl_line l WHERE l.LYR_CD = 'BB' AND l.USE_YN = 'Y' AND l.CBL_SN <> 1 ORDER BY l.CBL_SN
```

MindsDB 3

```sql
SELECT
  l.CBL_SN,
  l.CBL_NM,
  CASE WHEN l.CBL_SN IN (2, 7, 6, 4) THEN 'A(주경로)'
       WHEN l.CBL_SN IN (43, 44, 45, 46) THEN 'B(대안)'
       ELSE 'A/B 공통' END AS detour_path,
  l.A_NODE_SN,
  l.Z_NODE_SN,
  l.ROUTE_LEN_M,
  (l.CORE_CNT - l.USE_CORE_CNT) AS spare_core,
  l.CAPA_CD,
  COUNT(DISTINCT d1.DUCT_SN) AS shared_duct_with_cbl1
FROM kr_gis.tb_cbl_line l
LEFT JOIN kr_gis.tb_cbl_duct d ON d.CBL_SN = l.CBL_SN
LEFT JOIN kr_gis.tb_cbl_duct d1 ON d1.DUCT_SN = d.DUCT_SN AND d1.CBL_SN = 1
WHERE l.CBL_SN IN (2, 7, 6, 4, 3, 43, 44, 45, 46)
GROUP BY l.CBL_SN, l.CBL_NM, l.A_NODE_SN, l.Z_NODE_SN, l.ROUTE_LEN_M, l.CORE_CNT, l.USE_CORE_CNT, l.CAPA_CD
ORDER BY detour_path, l.CBL_SN
```

</details>

### 4. 장애 티켓에 영향 객체로 가장 자주 오른 케이블 상위 10개는 무엇이고, 그 케이블들의 설치일자와 하천 횡단 여부는?

**Studio** — 총 34.4초, SQL 3건

| # | 목적 | 테이블 | 형태 | 시간 | 결과 | 처리 |
|---|---|---|---|---|---|---|
| 1 | 케이블(obj_div=CB)별 장애 티켓 수 순위 | trbl_affected_obj | 집계 | 3.98초 | 20행 | 단일 테이블 + 로컬 집계 |
| 2 | 티켓 수별 케이블 분포(동률 규모) | trbl_affected_obj | 집계 | 2.45초 | 4행 | 원천 1문장 |
| 3 | 상위 10개 케이블의 설치일자·하천횡단·교량 | tb_cbl_line | 단순 조회 | 2.82초 | 10행 | 단일 테이블 |

**MindsDB** — 총 50.6초(카탈로그 17.0 + 계획 9.4), SQL 2건

| # | 단계 | 목적 | 테이블 | 형태 | 시간 | 결과 |
|---|---|---|---|---|---|---|
| 1 | 탐색 | obj_div 값과 obj_ref 형식 탐색 | trbl_affected_obj | 집계 | 0.48초 | 성공 |
| 2 | 최종 | 티켓 수 상위 10개 케이블과 설치일자·하천횡단 | trbl_affected_obj, tb_cbl_line | JOIN·집계 | 10.97초 | 성공 |

<details><summary>SQL 전문</summary>

Studio 1

```sql
SELECT obj_ref, COUNT(DISTINCT tkt_sn) AS ticket_cnt, COUNT(*) AS obj_rows FROM kr_tts.trbl_affected_obj WHERE obj_div = 'CB' GROUP BY obj_ref ORDER BY ticket_cnt DESC, CAST(obj_ref AS INTEGER)
```

Studio 2

```sql
SELECT ticket_cnt, COUNT(*) AS cable_cnt FROM (SELECT obj_ref, COUNT(DISTINCT tkt_sn) AS ticket_cnt FROM kr_tts.trbl_affected_obj WHERE obj_div = 'CB' GROUP BY obj_ref) t GROUP BY ticket_cnt ORDER BY ticket_cnt DESC
```

Studio 3

```sql
SELECT "CBL_SN", "CBL_NM", "LYR_CD", "INSTL_YMD", "RIVER_CROSS_YN", "BRDG_NM" FROM kr_gis.tb_cbl_line WHERE "CBL_SN" IN (256729,393513,21512,85303,136342,139897,144653,191804,217366,236073) ORDER BY "CBL_SN"
```

MindsDB 1

```sql
SELECT obj_div, COUNT(*) AS cnt, MIN(obj_ref) AS min_ref, MAX(obj_ref) AS max_ref FROM kr_tts.trbl_affected_obj GROUP BY obj_div
```

MindsDB 2

```sql
SELECT t.cbl_sn AS cbl_sn, c.CBL_NM AS cbl_nm, t.ticket_cnt AS ticket_cnt, c.INSTL_YMD AS instl_ymd, c.RIVER_CROSS_YN AS river_cross_yn
FROM (
  SELECT CAST(a.obj_ref AS INTEGER) AS cbl_sn, COUNT(DISTINCT a.tkt_sn) AS ticket_cnt
  FROM kr_tts.trbl_affected_obj a
  WHERE a.obj_div = 'CB'
  GROUP BY CAST(a.obj_ref AS INTEGER)
  ORDER BY ticket_cnt DESC
  LIMIT 10
) t
LEFT JOIN kr_gis.tb_cbl_line c ON c.CBL_SN = t.cbl_sn
ORDER BY t.ticket_cnt DESC, t.cbl_sn
```

</details>

### 5. 2026년 10월 장애 티켓의 원인구분(cause_div)별 평균 복구시간은 얼마이고, 가장 오래 걸린 원인은 무엇인가?

**Studio** — 총 22.7초, SQL 1건

| # | 목적 | 테이블 | 형태 | 시간 | 결과 | 처리 |
|---|---|---|---|---|---|---|
| 1 | 10월 원인구분별 티켓 수·복구/미복구·평균/최대 복구시간 | trbl_ticket | 집계 | 4.33초 | 3행 | 단일 테이블 + 로컬 집계 |

**MindsDB** — 총 31.4초(카탈로그 14.0 + 계획 4.6), SQL 2건

| # | 단계 | 목적 | 테이블 | 형태 | 시간 | 결과 |
|---|---|---|---|---|---|---|
| 1 | 탐색 | 10월 원인구분별 티켓 수·미복구 수 | trbl_ticket | 집계 | 0.48초 | 성공 |
| 2 | 최종 | 10월 원인구분별 평균 복구시간 | trbl_ticket | 집계 | 0.56초 | 성공 |

<details><summary>SQL 전문</summary>

Studio 1

```sql
SELECT cause_div,
       COUNT(*) AS ticket_cnt,
       COUNT(recov_dt) AS recovered_cnt,
       COUNT(*) - COUNT(recov_dt) AS open_cnt,
       ROUND(AVG(EXTRACT(EPOCH FROM (recov_dt - occur_dt)) / 60.0)::numeric, 1) AS avg_recovery_min,
       ROUND(AVG(EXTRACT(EPOCH FROM (recov_dt - occur_dt)) / 3600.0)::numeric, 2) AS avg_recovery_hour,
       ROUND(MAX(EXTRACT(EPOCH FROM (recov_dt - occur_dt)) / 60.0)::numeric, 1) AS max_recovery_min
FROM kr_tts.trbl_ticket
WHERE occur_dt >= TIMESTAMPTZ '2026-10-01 00:00:00+09'
  AND occur_dt <  TIMESTAMPTZ '2026-11-01 00:00:00+09'
GROUP BY cause_div
ORDER BY avg_recovery_min DESC NULLS LAST
```

MindsDB 1

```sql
SELECT cause_div, COUNT(*) AS tkt_cnt, SUM(CASE WHEN recov_dt IS NULL THEN 1 ELSE 0 END) AS null_recov_cnt FROM kr_tts.trbl_ticket WHERE occur_dt >= '2026-10-01' AND occur_dt < '2026-11-01' GROUP BY cause_div ORDER BY tkt_cnt DESC
```

MindsDB 2

```sql
SELECT cause_div,
       COUNT(*) AS tkt_cnt,
       ROUND(AVG(TIMESTAMPDIFF(MINUTE, occur_dt, recov_dt)), 1) AS avg_recov_min,
       ROUND(AVG(TIMESTAMPDIFF(MINUTE, occur_dt, recov_dt)) / 60.0, 2) AS avg_recov_hour
FROM kr_tts.trbl_ticket
WHERE occur_dt >= '2026-10-01' AND occur_dt < '2026-11-01'
  AND recov_dt IS NOT NULL
  AND recov_dt >= occur_dt
GROUP BY cause_div
ORDER BY avg_recov_min DESC
```

</details>

### 6. 2026년 10월 영향받은 서비스 회선 수가 가장 많았던 장애 티켓 상위 10건의 장애유형과 원인구분은?

**Studio** — 총 41.7초, SQL 2건

| # | 목적 | 테이블 | 형태 | 시간 | 결과 | 처리 |
|---|---|---|---|---|---|---|
| 1 | 10월 티켓별 영향 회선 수 + 동률 수·지속시간(윈도 함수) | trbl_ticket, trbl_svc_impact | CTE·JOIN·집계·윈도 | 4.64초 | 성공 | 원천 1문장 |
| 2 | 영향 300회선 티켓의 장애유형×원인구분 분포 | trbl_ticket, trbl_svc_impact | CTE·JOIN·집계 | 2.31초 | 7행 | 원천 1문장 |

**MindsDB** — 총 33.4초(카탈로그 17.4 + 계획 5.1), SQL 1건

| # | 단계 | 목적 | 테이블 | 형태 | 시간 | 결과 |
|---|---|---|---|---|---|---|
| 1 | 최종 | 10월 영향 회선 수 상위 10개 티켓의 장애유형·원인구분 | trbl_ticket, trbl_svc_impact | JOIN·집계 | 0.82초 | 성공 |

<details><summary>SQL 전문</summary>

Studio 1

```sql
WITH t AS (
  SELECT tk.tkt_sn, tk.tkt_no, tk.trbl_ty_nm, tk.cause_div, tk.target_ref, tk.occur_dt, tk.recov_dt, tk.stat_nm,
         COUNT(DISTINCT si.svc_no) AS impacted_cnt
  FROM kr_tts.trbl_ticket tk
  JOIN kr_tts.trbl_svc_impact si ON si.tkt_sn = tk.tkt_sn
  WHERE tk.occur_dt >= TIMESTAMPTZ '2026-10-01 00:00:00+09' AND tk.occur_dt < TIMESTAMPTZ '2026-11-01 00:00:00+09'
  GROUP BY tk.tkt_sn, tk.tkt_no, tk.trbl_ty_nm, tk.cause_div, tk.target_ref, tk.occur_dt, tk.recov_dt, tk.stat_nm
)
SELECT tkt_no, trbl_ty_nm, cause_div, impacted_cnt,
       COUNT(*) OVER (PARTITION BY impacted_cnt) AS same_cnt_tickets,
       COUNT(*) OVER () AS total_tickets_with_impact,
       occur_dt, recov_dt, stat_nm, target_ref,
       ROUND(EXTRACT(EPOCH FROM (COALESCE(recov_dt, NOW()) - occur_dt))/60) AS duration_min
FROM t
ORDER BY impacted_cnt DESC, (recov_dt IS NULL) DESC, COALESCE(recov_dt, NOW()) - occur_dt DESC
```

Studio 2

```sql
WITH t AS (
  SELECT tk.tkt_sn, tk.trbl_ty_nm, tk.cause_div, COUNT(DISTINCT si.svc_no) AS c
  FROM kr_tts.trbl_ticket tk JOIN kr_tts.trbl_svc_impact si ON si.tkt_sn = tk.tkt_sn
  WHERE tk.occur_dt >= TIMESTAMPTZ '2026-10-01 00:00:00+09' AND tk.occur_dt < TIMESTAMPTZ '2026-11-01 00:00:00+09'
  GROUP BY tk.tkt_sn, tk.trbl_ty_nm, tk.cause_div HAVING COUNT(DISTINCT si.svc_no) >= 300)
SELECT trbl_ty_nm, cause_div, COUNT(*) AS ticket_cnt FROM t GROUP BY trbl_ty_nm, cause_div ORDER BY ticket_cnt DESC
```

MindsDB 1

```sql
SELECT t.tkt_sn, t.tkt_no, t.trbl_ty_nm, t.cause_div, t.occur_dt, COUNT(DISTINCT i.svc_no) AS affected_svc_cnt
FROM kr_tts.trbl_ticket t
JOIN kr_tts.trbl_svc_impact i ON t.tkt_sn = i.tkt_sn
WHERE CAST(t.occur_dt AS TIMESTAMP) >= CAST('2026-10-01' AS TIMESTAMP)
  AND CAST(t.occur_dt AS TIMESTAMP) < CAST('2026-11-01' AS TIMESTAMP)
GROUP BY t.tkt_sn, t.tkt_no, t.trbl_ty_nm, t.cause_div, t.occur_dt
ORDER BY affected_svc_cnt DESC
LIMIT 10;
```

</details>

### 7. 맨홀 MH-SEL01-000716을 지나는 광케이블은 어떤 것들인가?

**Studio** — 총 35.1초, SQL 1건

| # | 목적 | 테이블 | 형태 | 시간 | 결과 | 처리 |
|---|---|---|---|---|---|---|
| 1 | 맨홀 경로점(tb_cbl_route_pt)으로 지나는 케이블과 상세 | tb_cbl_route_pt, tb_cbl_line | JOIN | 2.94초 | 성공 | 원천 1문장 |

**MindsDB** — 총 44.1초(카탈로그 15.9 + 계획 10.1), SQL 2건

| # | 단계 | 목적 | 테이블 | 형태 | 시간 | 결과 |
|---|---|---|---|---|---|---|
| 1 | 탐색 | 맨홀 정보와 경로점 케이블 | tb_manhole, tb_cbl_route_pt | 단순 조회 | 0.69초 | 성공 |
| 2 | 최종 | 맨홀을 지나는 케이블 목록과 상세(경로점 + 관로) | tb_cbl_line, tb_cbl_route_pt, tb_cbl_duct, tb_duct_sect | JOIN | 1.06초 | 성공 |

<details><summary>SQL 전문</summary>

Studio 1

```sql
SELECT c."CBL_SN", c."CBL_NM", c."LYR_CD", c."RING_NM", c."CORE_CNT", c."USE_CORE_CNT", c."INSTL_YMD", c."USE_YN", p."PT_SEQ", p."FCLTY_NM", p."JC_YN"
FROM kr_gis.tb_cbl_route_pt p JOIN kr_gis.tb_cbl_line c ON c."CBL_SN" = p."CBL_SN"
WHERE p."FCLTY_TY_CD" = 'MH' AND p."FCLTY_NO" = 'MH-SEL01-000716'
ORDER BY c."CBL_SN"
```

MindsDB 1

```sql
SELECT 'manhole' AS src, m.MH_SN AS sn, m.MH_NO AS ref, m.CBL_CNT AS cnt, m.SGG_NM AS info FROM kr_gis.tb_manhole m WHERE m.MH_NO = 'MH-SEL01-000716'
UNION ALL
SELECT 'route_pt' AS src, p.CBL_SN AS sn, p.FCLTY_NO AS ref, p.PT_SEQ AS cnt, p.FCLTY_TY_CD AS info FROM kr_gis.tb_cbl_route_pt p WHERE p.FCLTY_NO = 'MH-SEL01-000716'
```

MindsDB 2

```sql
SELECT l.CBL_SN, l.CBL_NM, l.LYR_CD, l.RING_NM, l.A_NE_NM, l.Z_NE_NM, l.CBL_SPEC, l.CORE_CNT, l.USE_CORE_CNT, l.ROUTE_LEN_M, l.INSTL_TY_CD, l.USE_YN
FROM kr_gis.tb_cbl_line l
JOIN (
  SELECT p.CBL_SN AS CBL_SN FROM kr_gis.tb_cbl_route_pt p WHERE p.FCLTY_NO = 'MH-SEL01-000716'
  UNION
  SELECT cd.CBL_SN AS CBL_SN
  FROM kr_gis.tb_cbl_duct cd
  JOIN kr_gis.tb_duct_sect d ON cd.DUCT_SN = d.DUCT_SN
  WHERE d.FROM_FCLTY_NO = 'MH-SEL01-000716' OR d.TO_FCLTY_NO = 'MH-SEL01-000716'
) c ON l.CBL_SN = c.CBL_SN
ORDER BY l.CBL_SN
```

</details>

### 8. 시도별로 기지국백홀 회선 중 보호절체가 없는 회선의 비율은 어떻게 되는가?

**Studio** — 총 35.6초, SQL 2건

| # | 목적 | 테이블 | 형태 | 시간 | 결과 | 처리 |
|---|---|---|---|---|---|---|
| 1 | 시도별 기지국백홀 회선 수·비보호 수·비율(bts 조인) | svc_circuit, bts | JOIN·집계 | 5.3초 | 17행 | 원천 1문장 |
| 2 | 전국 백홀 합계·NULL·사이트 수 점검 | svc_circuit | 집계 | 4.41초 | 1행 | 단일 테이블 |

**MindsDB** — 총 50.5초(카탈로그 14.5 + 계획 8.5), SQL 2건

| # | 단계 | 목적 | 테이블 | 형태 | 시간 | 결과 |
|---|---|---|---|---|---|---|
| 1 | 탐색 | 백홀 회선의 보호여부×보호방식 조합 탐색 | svc_circuit | 집계 | 0.52초 | 성공 |
| 2 | 최종 | 시도별 백홀 회선 비보호 비율 | svc_circuit, bts | JOIN·집계 | 12.9초 | 성공 |

<details><summary>SQL 전문</summary>

Studio 1

```sql
SELECT b."sidoName" AS sido, COUNT(DISTINCT c.svc_no) AS backhaul_cnt, COUNT(DISTINCT CASE WHEN c.prot_yn = false THEN c.svc_no END) AS unprotected_cnt, ROUND(100.0 * COUNT(DISTINCT CASE WHEN c.prot_yn = false THEN c.svc_no END) / COUNT(DISTINCT c.svc_no), 1) AS unprotected_pct FROM kr_oss.svc_circuit c JOIN kr_ran.bts b ON c.a_site_cd = b."siteCode" WHERE c.svc_type_nm = '기지국백홀' GROUP BY b."sidoName" ORDER BY unprotected_pct DESC
```

Studio 2

```sql
SELECT COUNT(*) AS total_backhaul, SUM(CASE WHEN prot_yn = false THEN 1 ELSE 0 END) AS unprot, SUM(CASE WHEN prot_yn IS NULL THEN 1 ELSE 0 END) AS null_prot, COUNT(DISTINCT a_site_cd) AS sites FROM kr_oss.svc_circuit WHERE svc_type_nm = '기지국백홀'
```

MindsDB 1

```sql
SELECT sc.prot_yn, sc.prot_mthd, COUNT(*) AS cnt FROM kr_oss.svc_circuit sc WHERE sc.svc_type_nm = '기지국백홀' GROUP BY sc.prot_yn, sc.prot_mthd ORDER BY cnt DESC
```

MindsDB 2

```sql
SELECT COALESCE(b.sidoName, '(매칭불가)') AS sido_name,
       COUNT(*) AS total_backhaul_circuits,
       SUM(CASE WHEN sc.prot_yn = False OR sc.prot_mthd = '없음' THEN 1 ELSE 0 END) AS unprotected_circuits,
       ROUND(100.0 * SUM(CASE WHEN sc.prot_yn = False OR sc.prot_mthd = '없음' THEN 1 ELSE 0 END) / COUNT(*), 2) AS unprotected_ratio_pct
FROM kr_oss.svc_circuit sc
LEFT JOIN (
    SELECT bts.siteCode AS siteCode, MAX(bts.sidoName) AS sidoName
    FROM kr_ran.bts bts
    GROUP BY bts.siteCode
) b ON sc.a_site_cd = b.siteCode
WHERE sc.svc_type_nm = '기지국백홀'
GROUP BY COALESCE(b.sidoName, '(매칭불가)')
ORDER BY unprotected_ratio_pct DESC
```

</details>

### 9. CBL_SN 1, 996, 8067, 96367~96371, 96668~96672 가 끊겼을때 영향받는 서비스 알려줘.

**Studio** — 총 162.4초, SQL 5건

| # | 목적 | 테이블 | 형태 | 시간 | 결과 | 처리 |
|---|---|---|---|---|---|---|
| 1 | 13개 케이블 정보 | tb_cbl_line | 단순 조회 | 1.38초 | 13행 | 단일 테이블 |
| 2 | 회선별 현용/예비 단절 여부로 결과 분류(CTE·bool_or) | svc_path_hop, svc_circuit | CTE·JOIN·집계 | 60.12초 | 오류 | 오류 |
| 3 | 13개 케이블 경유 홉·회선 수(현용/예비) | svc_path_hop | 집계 | 1.78초 | 2행 | 원천 1문장 |
| 4 | 서비스유형×보호여부×예비도 단절 여부별 회선·가입자 수 | svc_path_hop, svc_circuit | CTE·JOIN·집계 | 50.45초 | 11행 | 테이블 3개 받아 로컬 |
| 5 | 케이블별 현용 회선 수 | svc_path_hop | 집계 | 1.75초 | 4행 | 원천 1문장 |

**MindsDB** — 총 70.4초(카탈로그 13.8 + 계획 11.4), SQL 3건

| # | 단계 | 목적 | 테이블 | 형태 | 시간 | 결과 |
|---|---|---|---|---|---|---|
| 1 | 탐색 | 13개 케이블 경유 홉·회선 수 | svc_path_hop | 집계 | 0.8초 | 성공 |
| 2 | 최종 | 영향 분류 요약(형 불일치로 실패) | svc_path_hop, svc_circuit | CTE·JOIN·집계 | 0.82초 | 오류 |
| 3 | 최종 | 영향 분류 요약(형변환 고쳐 재실행) | svc_path_hop, svc_circuit | CTE·JOIN·집계 | 1.09초 | 성공 |

<details><summary>SQL 전문</summary>

Studio 1

```sql
SELECT "CBL_SN", "CBL_NM", "LYR_CD", "RING_NM", "USE_YN" FROM kr_gis.tb_cbl_line WHERE "CBL_SN" IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672) ORDER BY "CBL_SN"
```

Studio 2

```sql
WITH cut AS (SELECT unnest(ARRAY[1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672]) AS cbl_sn),
c AS (
  SELECT h.svc_no,
         bool_or(h.path_div='W' AND h.cbl_sn IN (SELECT cbl_sn FROM cut)) AS w_hit,
         bool_or(h.path_div='P' AND h.cbl_sn IN (SELECT cbl_sn FROM cut)) AS p_hit,
         bool_or(h.path_div='P') AS has_p
  FROM kr_oss.svc_path_hop h
  WHERE h.svc_no IN (SELECT svc_no FROM kr_oss.svc_path_hop WHERE cbl_sn IN (SELECT cbl_sn FROM cut))
  GROUP BY h.svc_no)
SELECT s.svc_type_nm, s.prot_yn, s.prot_mthd,
       CASE WHEN NOT c.w_hit THEN '예비경로만 경유(현용 무영향)'
            WHEN s.prot_yn AND c.has_p AND NOT c.p_hit THEN '절체로 우회'
            ELSE '서비스 단절' END AS outcome,
       count(*) AS circuit_cnt, sum(s.sub_cnt) AS sub_cnt
FROM c JOIN kr_oss.svc_circuit s ON s.svc_no=c.svc_no
GROUP BY 1,2,3,4 ORDER BY 4,1,2,3
```

Studio 3

```sql
SELECT path_div, count(*) AS hop_cnt, count(DISTINCT svc_no) AS svc_cnt FROM kr_oss.svc_path_hop WHERE cbl_sn IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672) GROUP BY path_div
```

Studio 4

```sql
WITH w AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672)),
p AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='P' AND cbl_sn IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672))
SELECT s.svc_type_nm, s.prot_yn, s.prot_mthd, (p.svc_no IS NOT NULL) AS p_also_cut,
       count(*) AS circuit_cnt, sum(s.sub_cnt) AS sub_cnt
FROM w JOIN kr_oss.svc_circuit s ON s.svc_no=w.svc_no LEFT JOIN p ON p.svc_no=w.svc_no
GROUP BY 1,2,3,4 ORDER BY 1,2,3,4
```

Studio 5

```sql
SELECT cbl_sn, count(DISTINCT svc_no) AS w_svc_cnt FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672) GROUP BY cbl_sn ORDER BY cbl_sn
```

MindsDB 1

```sql
SELECT h.cbl_sn, h.path_div, COUNT(*) AS hop_cnt, COUNT(DISTINCT h.svc_no) AS svc_cnt
FROM kr_oss.svc_path_hop h
WHERE h.cbl_sn IN (1, 996, 8067, 96367, 96368, 96369, 96370, 96371, 96668, 96669, 96670, 96671, 96672)
GROUP BY h.cbl_sn, h.path_div
ORDER BY h.cbl_sn, h.path_div
```

MindsDB 2

```sql
WITH cut AS (
    SELECT h.svc_no,
           MAX(CASE WHEN h.path_div = 'W' THEN 1 ELSE 0 END) AS w_cut,
           MAX(CASE WHEN h.path_div = 'P' THEN 1 ELSE 0 END) AS p_cut
    FROM kr_oss.svc_path_hop h
    WHERE h.cbl_sn IN (1, 996, 8067, 96367, 96368, 96369, 96370, 96371, 96668, 96669, 96670, 96671, 96672)
    GROUP BY h.svc_no
),
classified AS (
    SELECT c.svc_no,
           s.svc_type_nm,
           s.sla_grade,
           s.svc_stat_cd,
           s.bw_kbps,
           CASE
               WHEN c.w_cut = 1 AND c.p_cut = 1 THEN '1.완전장애(W+P 동시단절)'
               WHEN c.w_cut = 1 AND (s.prot_yn = 0 OR s.prot_yn IS NULL) THEN '1.완전장애(비보호)'
               WHEN c.w_cut = 1 AND s.prot_yn = 1 THEN '2.보호절체(P경로로 우회)'
               WHEN c.w_cut = 0 AND c.p_cut = 1 THEN '3.보호경로상실(서비스 정상)'
               ELSE '9.기타'
           END AS impact_class
    FROM cut c
    JOIN kr_oss.svc_circuit s ON s.svc_no = c.svc_no
)
SELECT classified.impact_class,
       classified.svc_type_nm,
       classified.svc_stat_cd,
       COUNT(*) AS svc_cnt,
       SUM(CASE WHEN classified.sla_grade = 'P' THEN 1 ELSE 0 END) AS sla_p_cnt,
       SUM(classified.bw_kbps) / 1000000.0 AS total_bw_gbps
FROM classified
GROUP BY classified.impact_class, classified.svc_type_nm, classified.svc_stat_cd
ORDER BY classified.impact_class, svc_cnt DESC
```

MindsDB 3

```sql
WITH cut AS (
    SELECT h.svc_no,
           MAX(CASE WHEN h.path_div = 'W' THEN 1 ELSE 0 END) AS w_cut,
           MAX(CASE WHEN h.path_div = 'P' THEN 1 ELSE 0 END) AS p_cut
    FROM kr_oss.svc_path_hop h
    WHERE h.cbl_sn IN (1, 996, 8067, 96367, 96368, 96369, 96370, 96371, 96668, 96669, 96670, 96671, 96672)
    GROUP BY h.svc_no
),
classified AS (
    SELECT c.svc_no,
           s.svc_type_nm,
           s.sla_grade,
           s.svc_stat_cd,
           s.bw_kbps,
           CASE
               WHEN c.w_cut = 1 AND c.p_cut = 1 THEN '1.완전장애(W+P 동시단절)'
               WHEN c.w_cut = 1 AND COALESCE(CAST(s.prot_yn AS INT), 0) = 0 THEN '1.완전장애(비보호)'
               WHEN c.w_cut = 1 AND CAST(s.prot_yn AS INT) = 1 THEN '2.보호절체(P경로로 우회)'
               WHEN c.w_cut = 0 AND c.p_cut = 1 THEN '3.보호경로상실(서비스 정상)'
               ELSE '9.기타'
           END AS impact_class
    FROM cut c
    JOIN kr_oss.svc_circuit s ON s.svc_no = c.svc_no
)
SELECT classified.impact_class,
       classified.svc_type_nm,
       classified.svc_stat_cd,
       COUNT(*) AS svc_cnt,
       SUM(CASE WHEN classified.sla_grade = 'P' THEN 1 ELSE 0 END) AS sla_p_cnt,
       SUM(classified.bw_kbps) / 1000000.0 AS total_bw_gbps
FROM classified
GROUP BY classified.impact_class, classified.svc_type_nm, classified.svc_stat_cd
ORDER BY classified.impact_class, svc_cnt DESC
```

</details>

### 10. 제주 메트로 링의 케이블 67이 끊기면, 장비 JJU01-0000032-RDM01과 JJU01-0000488-RDM01 사이에 이 케이블을 지나지 않는 경로가 있나? 가장 짧은 경로는 어떤 장비와 케이블을 거치나?

**Studio** — 총 170.8초, SQL 4건

| # | 목적 | 테이블 | 형태 | 시간 | 결과 | 처리 |
|---|---|---|---|---|---|---|
| 1 | 제주 링·케이블 67·두 장비에 걸친 케이블 목록 | tb_cbl_line | 단순 조회 | 23.32초 | 성공 | 단일 테이블 |
| 2 | 제주 링별 케이블 목록 요약 | tb_cbl_line | 집계 | 10.4초 | 3행 | 단일 테이블 + 로컬 집계 |
| 3 | 재귀 CTE 로 두 장비 사이 경로 탐색(전국 케이블) | tb_cbl_line | 재귀·JOIN | 60.16초 | 오류 | 오류 |
| 4 | 재귀 CTE 로 경로 탐색(제주 장비로 범위 축소) | tb_cbl_line | 재귀·JOIN | 21.83초 | 1행 | 재귀(로컬) |

**MindsDB** — 총 63.4초(카탈로그 17.9 + 계획 13.1), SQL 3건

| # | 단계 | 목적 | 테이블 | 형태 | 시간 | 결과 |
|---|---|---|---|---|---|---|
| 1 | 탐색 | 케이블 67 정보 | tb_cbl_line | 단순 조회 | 0.49초 | 성공 |
| 2 | 탐색 | 운용 중 제주 메트로·백본 케이블 목록 | tb_cbl_line | 단순 조회 | 0.5초 | 성공 |
| 3 | 최종 | 최단 우회 경로(LLM 이 고른 케이블을 순서대로 나열) | tb_cbl_line | 단순 조회 | 0.48초 | 성공 |

<details><summary>SQL 전문</summary>

Studio 1

```sql
SELECT "CBL_SN","CBL_NM","LYR_CD","RING_NM","A_NODE_SN","Z_NODE_SN","A_NE_NM","Z_NE_NM","ROUTE_LEN_M","CBL_LEN_M","USE_YN" FROM kr_gis.tb_cbl_line WHERE "RING_NM" LIKE '%JJU%' OR "RING_NM" LIKE '%제주%' OR "CBL_SN"=67 OR "A_NE_NM" IN ('JJU01-0000032-RDM01','JJU01-0000488-RDM01') OR "Z_NE_NM" IN ('JJU01-0000032-RDM01','JJU01-0000488-RDM01') ORDER BY "CBL_SN"
```

Studio 2

```sql
SELECT "RING_NM", count(*) AS cnt, string_agg("CBL_SN"::text, ',' ORDER BY "CBL_SN") AS cbls FROM kr_gis.tb_cbl_line WHERE "RING_NM" IN ('JJU-METRO-RING','JJU-METRO-UP') OR ("RING_NM"='KR-BACKBONE-RING' AND ("A_NE_NM" LIKE 'JJU%' OR "Z_NE_NM" LIKE 'JJU%')) GROUP BY "RING_NM"
```

Studio 3

```sql
WITH RECURSIVE e AS (
  SELECT "CBL_SN" c, "A_NE_NM" a, "Z_NE_NM" z, "ROUTE_LEN_M" l FROM kr_gis.tb_cbl_line WHERE "CBL_SN"<>67 AND "USE_YN"='Y'
  UNION ALL SELECT "CBL_SN", "Z_NE_NM", "A_NE_NM", "ROUTE_LEN_M" FROM kr_gis.tb_cbl_line WHERE "CBL_SN"<>67 AND "USE_YN"='Y'),
p AS (
  SELECT 'JJU01-0000032-RDM01'::text node, ARRAY['JJU01-0000032-RDM01']::text[] nodes, ARRAY[]::int[] cbls, 0::float len, 0 hops
  UNION ALL
  SELECT e.z, p.nodes||e.z, p.cbls||e.c, p.len+e.l, p.hops+1 FROM p JOIN e ON e.a=p.node
  WHERE NOT e.z = ANY(p.nodes) AND p.hops<7 AND p.node<>'JJU01-0000488-RDM01')
SELECT hops, round(len::numeric,1) route_len_m, array_to_string(nodes,' > ') path_nodes, array_to_string(cbls,' > ') path_cbls
FROM p WHERE node='JJU01-0000488-RDM01' ORDER BY hops, len
```

Studio 4

```sql
WITH RECURSIVE e AS (
  SELECT "CBL_SN" c, "A_NE_NM" a, "Z_NE_NM" z, "ROUTE_LEN_M" l FROM kr_gis.tb_cbl_line WHERE "CBL_SN"<>67 AND "USE_YN"='Y' AND "A_NE_NM" LIKE 'JJU%' AND "Z_NE_NM" LIKE 'JJU%'
  UNION ALL SELECT "CBL_SN", "Z_NE_NM", "A_NE_NM", "ROUTE_LEN_M" FROM kr_gis.tb_cbl_line WHERE "CBL_SN"<>67 AND "USE_YN"='Y' AND "A_NE_NM" LIKE 'JJU%' AND "Z_NE_NM" LIKE 'JJU%'),
p AS (
  SELECT 'JJU01-0000032-RDM01'::text node, ARRAY['JJU01-0000032-RDM01']::text[] nodes, ARRAY[]::int[] cbls, 0::float len, 0 hops
  UNION ALL
  SELECT e.z, p.nodes||e.z, p.cbls||e.c, p.len+e.l, p.hops+1 FROM p JOIN e ON e.a=p.node
  WHERE NOT e.z = ANY(p.nodes) AND p.hops<8 AND p.node<>'JJU01-0000488-RDM01')
SELECT hops, round(len::numeric,1) route_len_m, array_to_string(nodes,' > ') path_nodes, array_to_string(cbls,' > ') path_cbls
FROM p WHERE node='JJU01-0000488-RDM01' ORDER BY hops, len
```

MindsDB 1

```sql
SELECT CBL_SN, CBL_NM, LYR_CD, RING_NM, A_NODE_SN, Z_NODE_SN, A_NE_NM, Z_NE_NM, ROUTE_LEN_M, USE_YN FROM kr_gis.tb_cbl_line WHERE CBL_SN = 67
```

MindsDB 2

```sql
SELECT CBL_SN, CBL_NM, LYR_CD, RING_NM, A_NODE_SN, Z_NODE_SN, A_NE_NM, Z_NE_NM, ROUTE_LEN_M, USE_YN FROM kr_gis.tb_cbl_line WHERE USE_YN = 'Y' AND (RING_NM = 'JJU-METRO-RING' OR (A_NE_NM LIKE 'JJU%' AND Z_NE_NM LIKE 'JJU%' AND LYR_CD IN ('BB','MT'))) ORDER BY CBL_SN LIMIT 500
```

MindsDB 3

```sql
SELECT CASE CBL_SN WHEN 48 THEN 1 WHEN 525 THEN 2 WHEN 524 THEN 3 WHEN 523 THEN 4 WHEN 522 THEN 5 WHEN 980 THEN 99 END AS hop_seq, CBL_SN, CBL_NM, LYR_CD, RING_NM, A_NE_NM, Z_NE_NM, ROUTE_LEN_M FROM kr_gis.tb_cbl_line WHERE CBL_SN IN (48, 525, 524, 523, 522, 980) AND USE_YN = 'Y' ORDER BY hop_seq
```

</details>

### 11. 백본 케이블 3번(서대문구센터국사2 ↔ 중구센터국사, 노드 2 ↔ 3)이 끊기면, 이 케이블을 지나지 않는 가장 짧은 우회 경로는?

**Studio** — 총 59.0초, SQL 6건

| # | 목적 | 테이블 | 형태 | 시간 | 결과 | 처리 |
|---|---|---|---|---|---|---|
| 1 | 계층·사용여부별 케이블 수(백본 규모 확인) | tb_cbl_line | 집계 | 6.85초 | 11행 | 단일 테이블 + 로컬 집계 |
| 2 | 케이블 3 정보와 양 끝 국사 | tb_cbl_line, tb_node | JOIN | 7.79초 | 1행 | 원천 1문장 |
| 3 | 재귀 CTE 로 노드 2→3 경로(케이블 3 제외) | tb_cbl_line | 재귀·JOIN | 0.17초 | 오류 | 오류 |
| 4 | 같은 재귀 CTE, 형 맞춰 재실행 — 경로·총길이 | tb_cbl_line | 재귀·JOIN | 3.35초 | 10행 | 재귀(로컬) |
| 5 | 경로 후보 케이블 상세 | tb_cbl_line, tb_node | JOIN | 2.08초 | 9행 | 원천 1문장 |
| 6 | 홉 수별 경로 개수 | tb_cbl_line | 재귀·JOIN·집계 | 3.36초 | 1행 | 재귀(로컬) |

**MindsDB** — 총 53.8초(카탈로그 15.1 + 계획 10.3), SQL 2건

| # | 단계 | 목적 | 테이블 | 형태 | 시간 | 결과 |
|---|---|---|---|---|---|---|
| 1 | 탐색 | 케이블 3 을 뺀 백본 간선 목록(노드 이름 포함) | tb_cbl_line, tb_node | JOIN | 0.7초 | 성공 |
| 2 | 최종 | 최단 우회 경로(LLM 이 고른 케이블을 순서대로 나열) | tb_cbl_line, tb_node | JOIN | 0.7초 | 성공 |

<details><summary>SQL 전문</summary>

Studio 1

```sql
SELECT LYR_CD, USE_YN, COUNT(*) AS cnt, SUM(CASE WHEN CBL_SN=3 THEN 1 ELSE 0 END) AS has3 FROM kr_gis.tb_cbl_line GROUP BY LYR_CD, USE_YN
```

Studio 2

```sql
SELECT c.CBL_SN, c.CBL_NM, c.LYR_CD, c.RING_NM, c.A_NODE_SN, a.NODE_NM AS a_nm, c.Z_NODE_SN, z.NODE_NM AS z_nm, c.ROUTE_LEN_M, c.CBL_LEN_M, c.USE_YN FROM kr_gis.tb_cbl_line c JOIN kr_gis.tb_node a ON a.NODE_SN=c.A_NODE_SN JOIN kr_gis.tb_node z ON z.NODE_SN=c.Z_NODE_SN WHERE c.CBL_SN=3
```

Studio 3

```sql
WITH RECURSIVE e AS (
  SELECT CBL_SN, A_NODE_SN AS u, Z_NODE_SN AS v, ROUTE_LEN_M AS len FROM kr_gis.tb_cbl_line WHERE LYR_CD='BB' AND USE_YN='Y' AND CBL_SN<>3
  UNION ALL
  SELECT CBL_SN, Z_NODE_SN, A_NODE_SN, ROUTE_LEN_M FROM kr_gis.tb_cbl_line WHERE LYR_CD='BB' AND USE_YN='Y' AND CBL_SN<>3
), p AS (
  SELECT v AS node, CAST(',2,' || v || ',' AS VARCHAR(2000)) AS nodes, CAST(CBL_SN AS VARCHAR(2000)) AS cables, len AS total, 1 AS hops FROM e WHERE u=2
  UNION ALL
  SELECT e.v, CAST(p.nodes || e.v || ',' AS VARCHAR(2000)), CAST(p.cables || '>' || e.CBL_SN AS VARCHAR(2000)), p.total + e.len, p.hops+1
  FROM p JOIN e ON e.u = p.node
  WHERE p.node <> 3 AND p.hops < 8 AND p.nodes NOT LIKE '%,' || e.v || ',%'
)
SELECT nodes, cables, hops, ROUND(total/1000.0,1) AS total_km FROM p WHERE node=3 ORDER BY total
```

Studio 4

```sql
WITH RECURSIVE e AS (
  SELECT CBL_SN, A_NODE_SN AS u, Z_NODE_SN AS v, CAST(ROUTE_LEN_M AS NUMERIC) AS len FROM kr_gis.tb_cbl_line WHERE LYR_CD='BB' AND USE_YN='Y' AND CBL_SN<>3
  UNION ALL
  SELECT CBL_SN, Z_NODE_SN, A_NODE_SN, CAST(ROUTE_LEN_M AS NUMERIC) FROM kr_gis.tb_cbl_line WHERE LYR_CD='BB' AND USE_YN='Y' AND CBL_SN<>3
), p AS (
  SELECT v AS node, CAST(',2,' || v || ',' AS TEXT) AS nodes, CAST(CBL_SN AS TEXT) AS cables, CAST(len AS NUMERIC) AS total, 1 AS hops FROM e WHERE u=2
  UNION ALL
  SELECT e.v, CAST(p.nodes || e.v || ',' AS TEXT), CAST(p.cables || '>' || e.CBL_SN AS TEXT), CAST(p.total + e.len AS NUMERIC), p.hops+1
  FROM p JOIN e ON e.u = p.node
  WHERE p.node <> 3 AND p.hops < 8 AND p.nodes NOT LIKE '%,' || e.v || ',%'
)
SELECT nodes, cables, hops, ROUND(total/1000.0,1) AS total_km FROM p WHERE node=3 ORDER BY total, hops
```

Studio 5

```sql
SELECT c.CBL_SN, c.CBL_NM, c.A_NODE_SN, a.NODE_NM AS a_nm, c.Z_NODE_SN, z.NODE_NM AS z_nm, ROUND(c.ROUTE_LEN_M/1000.0,1) AS route_km, c.CORE_CNT, c.USE_CORE_CNT, c.RIVER_CROSS_YN FROM kr_gis.tb_cbl_line c JOIN kr_gis.tb_node a ON a.NODE_SN=c.A_NODE_SN JOIN kr_gis.tb_node z ON z.NODE_SN=c.Z_NODE_SN WHERE c.CBL_SN IN (1,2,7,6,4,43,44,45,46) ORDER BY c.CBL_SN
```

Studio 6

```sql
WITH RECURSIVE e AS (
  SELECT CBL_SN, A_NODE_SN AS u, Z_NODE_SN AS v FROM kr_gis.tb_cbl_line WHERE LYR_CD='BB' AND USE_YN='Y' AND CBL_SN<>3
  UNION ALL
  SELECT CBL_SN, Z_NODE_SN, A_NODE_SN FROM kr_gis.tb_cbl_line WHERE LYR_CD='BB' AND USE_YN='Y' AND CBL_SN<>3
), p AS (
  SELECT v AS node, CAST(',2,' || v || ',' AS TEXT) AS nodes, 1 AS hops FROM e WHERE u=2
  UNION ALL
  SELECT e.v, CAST(p.nodes || e.v || ',' AS TEXT), p.hops+1 FROM p JOIN e ON e.u = p.node
  WHERE p.node <> 3 AND p.hops < 5 AND p.nodes NOT LIKE '%,' || e.v || ',%'
)
SELECT hops, COUNT(*) AS path_cnt FROM p WHERE node=3 GROUP BY hops ORDER BY hops
```

MindsDB 1

```sql
SELECT l.CBL_SN, l.CBL_NM, l.A_NODE_SN, l.Z_NODE_SN, l.ROUTE_LEN_M, l.RING_NM, a.NODE_NM AS A_NODE_NM, a.SIDO_NM AS A_SIDO, z.NODE_NM AS Z_NODE_NM, z.SIDO_NM AS Z_SIDO FROM kr_gis.tb_cbl_line l LEFT JOIN kr_gis.tb_node a ON a.NODE_SN = l.A_NODE_SN LEFT JOIN kr_gis.tb_node z ON z.NODE_SN = l.Z_NODE_SN WHERE l.LYR_CD = 'BB' AND l.USE_YN = 'Y' AND l.CBL_SN <> 3 ORDER BY l.CBL_SN
```

MindsDB 2

```sql
SELECT CASE l.CBL_SN WHEN 1 THEN 1 WHEN 2 THEN 2 WHEN 7 THEN 3 WHEN 6 THEN 4 WHEN 4 THEN 5 END AS hop_seq, l.CBL_SN, l.CBL_NM, l.A_NODE_SN, a.NODE_NM AS A_NODE_NM, a.SIDO_NM AS A_SIDO, l.Z_NODE_SN, z.NODE_NM AS Z_NODE_NM, z.SIDO_NM AS Z_SIDO, l.ROUTE_LEN_M, l.RING_NM FROM kr_gis.tb_cbl_line l LEFT JOIN kr_gis.tb_node a ON a.NODE_SN = l.A_NODE_SN LEFT JOIN kr_gis.tb_node z ON z.NODE_SN = l.Z_NODE_SN WHERE l.LYR_CD = 'BB' AND l.USE_YN = 'Y' AND l.CBL_SN IN (1, 2, 7, 6, 4) ORDER BY hop_seq
```

</details>

## 4. 쿼리 사용 경향

| | Studio | MindsDB |
|---|---|---|
| SQL 수(11문항) | 34건(실패 6) | 24건(실패 1) |
| 문항당 | 1~6건 — 확인용 조회를 여러 번, 오류 나면 범위를 좁혀 재시도 | 1~3건 — 탐색 0~2건 + 최종 1건 |
| 자주 쓴 형태 | CTE + `SELECT DISTINCT` + `NOT IN`, `ROLLUP`, 윈도 함수, 재귀 CTE(경로) | 단일 JOIN·집계, CTE, 경로는 `CASE` 로 케이블 번호 나열 |
| 경로 계산 | DB 재귀 SQL 로 계산(10·11번) | 케이블 목록을 받아 LLM 이 추론 |
| 행동(behavior) 사용 | 0건 — 행동이 있는 8문항도 모두 SQL 을 직접 작성 | 해당 없음 |
| 실패 원인 | 시간초과 3(브리지 2·DB 문장 1), 범위 검사 결함(OCh) 2, 재귀 CTE 형 불일치 1 | Databricks 형 불일치 1(`prot_yn = 0`, BOOLEAN 과 정수 비교) — 에이전트가 `CAST(prot_yn AS INT)` 로 고쳐 재실행 |
