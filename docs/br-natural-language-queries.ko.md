# 통신장애_br — 자연어 질문별 생성 질의와 소요시간

Studio 의 질의 에이전트(질의·액션 모드)에 자연어 질문을 보내, 에이전트가 **실제로 만든 SQL**과 **단계별 소요시간**을 기록했다.
측정일 2026-12-03, 프로젝트 `br-1f80f9`(원천 Databricks), databricks_fdw 결함 수정 반영 후([비교 문서 §5](mindsdb-vs-ontological-query.ko.md)).

- **방법:** 질문마다 새 대화(`POST /api/sessions`, 제목 `[측정] …`)를 만들었다. 그다음 `GET /api/stream?mode=act` 로 질문을 보내고 SSE 이벤트를 시각과 함께 저장했다.
  도구 시간은 `tool_start`→`tool_result` 간격이다. 에이전트가 SQL 을 동시에 2건 보내면 시간이 겹친다.
- **질문:** ① Golden Question 8개(행동 10개의 질문 — 두 쌍은 질문이 같아 8개). ② 과거 채팅에 있던 질문 3개.
- **모델:** claude-opus-5-5. 질문 사이에 대화 맥락은 이어지지 않는다(모두 새 대화).
- **처리 형태:** 운영 DB 에서 같은 SQL 을 `EXPLAIN` 해 분류했다. 「원천 1문장」은 조인·집계까지 Databricks 한 문장으로 넘어간 경우다.

## 1. 요약

| # | 질문 | 응답 총시간 | SQL 건수(성공/오류) | SQL 실행 합계 | 그 외(LLM 추론·스키마 조회) | 비용 |
|---|---|---|---|---|---|---|
| 1 | CBL_SN 1번 백본이 끊기면 영향받는 서비스는 몇 회선인가? | **41.0초** | 2 (2/0) | 9.8초 | 31.2초 | $0.41 |
| 2 | 특정 광케이블(CBL_SN)이 끊기면 그 케이블을 지나는 서비스 회선 중 보호절체가 없는(prot_yn=fa… | **31.3초** | 2 (2/0) | 5.7초 | 25.6초 | $0.39 |
| 3 | CBL_SN 1번 백본이 끊길 때 우회 경로로 사용 할 수 있는 회선은? | **161.1초** | 6 (3/3) | 119.4초 | 41.7초 | $0.55 |
| 4 | 장애 티켓에 영향 객체로 가장 자주 오른 케이블 상위 10개는 무엇이고, 그 케이블들의 설치일자와 하천 횡단… | **34.4초** | 3 (3/0) | 7.8초 | 26.6초 | $0.43 |
| 5 | 2026년 10월 장애 티켓의 원인구분(cause_div)별 평균 복구시간은 얼마이고, 가장 오래 걸린 원인… | **22.7초** | 1 (1/0) | 4.3초 | 18.4초 | $0.36 |
| 6 | 2026년 10월 영향받은 서비스 회선 수가 가장 많았던 장애 티켓 상위 10건의 장애유형과 원인구분은? | **41.7초** | 2 (2/0) | 7.0초 | 34.7초 | $0.46 |
| 7 | 맨홀 MH-SEL01-000716을 지나는 광케이블은 어떤 것들인가? | **35.1초** | 1 (1/0) | 2.9초 | 32.2초 | $0.42 |
| 8 | 시도별로 기지국백홀 회선 중 보호절체가 없는 회선의 비율은 어떻게 되는가? | **35.6초** | 2 (2/0) | 9.7초 | 25.9초 | $0.41 |
| 9 | CBL_SN 1, 996, 8067, 96367~96371, 96668~96672 가 끊겼을때 영향받는 서비… | **162.4초** | 5 (4/1) | 115.5초 | 46.9초 | $0.54 |
| 10 | 제주 메트로 링의 케이블 67이 끊기면, 장비 JJU01-0000032-RDM01과 JJU01-0000488… | **170.8초** | 4 (3/1) | 115.7초 | 55.1초 | $0.61 |
| 11 | 백본 케이블 3번(서대문구센터국사2 ↔ 중구센터국사, 노드 2 ↔ 3)이 끊기면, 이 케이블을 지나지 않는 … | **59.0초** | 6 (5/1) | 18.4초 | 40.6초 | $0.54 |

## 2. 질문별 상세

### 1. CBL_SN 1번 백본이 끊기면 영향받는 서비스는 몇 회선인가?

- 대응 행동: `impacted_circuits_summary` — 에이전트는 행동을 쓰지 않고 SQL 을 직접 만들었다.
- 응답 총시간 **41.0초**, SQL 2건 실행 합계 9.8초
- 도구 순서: Bash(0.46s) → graph_schema(0.18s) → resolve_entity(10.85s) → get_datasource_schema(0.1s) → get_datasource_schema(0.09s) → get_datasource_schema(0.1s) → query_datasource_sql(7.82s) → query_datasource_sql(9.14s)

**SQL 1** — 7.82초 · 6행 · 원천 1문장

```sql
SELECT c.prot_yn, c.prot_mthd, COUNT(DISTINCT c.svc_no) AS circuit_cnt FROM kr_oss.svc_path_hop h JOIN kr_oss.svc_circuit c ON c.svc_no = h.svc_no WHERE h.cbl_sn = 1 AND h.path_div = 'W' GROUP BY ROLLUP(c.prot_yn, c.prot_mthd) ORDER BY c.prot_yn, c.prot_mthd
```

**SQL 2** — 9.14초 · 1행 · 단일 테이블 조회

```sql
SELECT "CBL_SN", "CBL_NM", "LYR_CD", "RING_NM", "USE_YN" FROM kr_gis.tb_cbl_line WHERE "CBL_SN" = 1
```

**답변 첫 문단:** CBL_SN 1번 백본이 끊기면 **영향받는 서비스 회선은 247,445회선**입니다. 이 케이블을 현용(W) 경로로 지나는 회선을 회선번호(svc_no) 기준으로 중복 없이 센 값입니다.

### 2. 특정 광케이블(CBL_SN)이 끊기면 그 케이블을 지나는 서비스 회선 중 보호절체가 없는(prot_yn=false) 회선은 몇 개이고, SLA 등급별로는 어떻게 나뉘는가? CBL_SN 1 기준으로 알려줘.

- 대응 행동: `unprotected_circuits_by_sla` — 에이전트는 행동을 쓰지 않고 SQL 을 직접 만들었다.
- 응답 총시간 **31.3초**, SQL 2건 실행 합계 5.7초
- 도구 순서: Bash(0.46s) → graph_schema(0.2s) → get_datasource_schema(0.08s) → get_datasource_schema(0.07s) → query_datasource_sql(3.29s) → query_datasource_sql(2.38s)

**SQL 1** — 3.29초 · 8행 · 원천 1문장

```sql
SELECT c.prot_yn, c.sla_grade, COUNT(DISTINCT c.svc_no) AS circuits,
       COUNT(DISTINCT CASE WHEN h.path_div='W' THEN c.svc_no END) AS on_working,
       COUNT(DISTINCT CASE WHEN h.path_div='P' THEN c.svc_no END) AS on_protect
FROM kr_oss.svc_path_hop h JOIN kr_oss.svc_circuit c ON c.svc_no = h.svc_no
WHERE h.cbl_sn = 1
GROUP BY c.prot_yn, c.sla_grade
ORDER BY c.prot_yn, c.sla_grade
```

**SQL 2** — 2.38초 · 3행 · 원천 1문장

```sql
SELECT c.svc_stat_cd, COUNT(DISTINCT c.svc_no) AS circuits
FROM kr_oss.svc_path_hop h JOIN kr_oss.svc_circuit c ON c.svc_no = h.svc_no
WHERE h.cbl_sn = 1 AND c.prot_yn = false
GROUP BY c.svc_stat_cd
```

**답변 첫 문단:** CBL_SN 1이 끊기면 그 케이블을 지나는 회선 중 보호절체가 없는(`prot_yn=false`) 회선은 **188,618개**입니다. SLA 등급별로는 아래와 같습니다.

### 3. CBL_SN 1번 백본이 끊길 때 우회 경로로 사용 할 수 있는 회선은?

- 대응 행동: `bypass_cables` — 에이전트는 행동을 쓰지 않고 SQL 을 직접 만들었다.
- 응답 총시간 **161.1초**, SQL 6건 실행 합계 119.4초
- 도구 순서: Bash(0.43s) → graph_schema(0.18s) → get_datasource_schema(0.08s) → get_datasource_schema(0.1s) → get_datasource_schema(0.12s) → query_datasource_sql(25.32s) → query_datasource_sql(83.02s) → query_datasource_sql(32.11s) → query_datasource_sql(32.45s) → query_datasource_sql(0.08s) → query_datasource_sql(0.24s)

**SQL 1** — 25.32초 · 500행 · 테이블 3개 따로 받아 로컬 처리

```sql
WITH w AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn=1),
pbad AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='P' AND cbl_sn=1),
ok AS (SELECT svc_no FROM w WHERE svc_no NOT IN (SELECT svc_no FROM pbad))
SELECT h.cbl_sn AS bypass_cbl_sn, COUNT(DISTINCT h.svc_no) AS protected_circuit_cnt
FROM kr_oss.svc_path_hop h JOIN ok ON ok.svc_no=h.svc_no
WHERE h.path_div='P' AND h.cbl_sn IS NOT NULL AND h.cbl_sn<>1
GROUP BY h.cbl_sn ORDER BY protected_circuit_cnt DESC
```

**SQL 2** — 83.02초 · **오류** · 오류

> 오류: 데이터소스 실행 서비스에 연결할 수 없습니다: timed out

```sql
WITH w AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn=1)
SELECT c.prot_yn, c.prot_mthd,
 COUNT(*) AS circuit_cnt,
 SUM(CASE WHEN EXISTS (SELECT 1 FROM kr_oss.svc_path_hop p WHERE p.svc_no=c.svc_no AND p.path_div='P') THEN 1 ELSE 0 END) AS has_p_path,
 SUM(CASE WHEN EXISTS (SELECT 1 FROM kr_oss.svc_path_hop p WHERE p.svc_no=c.svc_no AND p.path_div='P' AND p.cbl_sn=1) THEN 1 ELSE 0 END) AS p_uses_cbl1
FROM kr_oss.svc_circuit c JOIN w ON w.svc_no=c.svc_no
GROUP BY c.prot_yn, c.prot_mthd
```

**SQL 3** — 32.11초 · 1행 · 테이블 4개 따로 받아 로컬 처리

```sql
WITH w AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn=1),
p AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='P'),
pbad AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='P' AND cbl_sn=1)
SELECT (SELECT COUNT(*) FROM w) AS w_circuits,
 (SELECT COUNT(*) FROM w JOIN p USING (svc_no)) AS with_p_path,
 (SELECT COUNT(*) FROM w JOIN pbad USING (svc_no)) AS p_also_on_cbl1,
 (SELECT COUNT(DISTINCT h.cbl_sn) FROM kr_oss.svc_path_hop h JOIN w USING (svc_no) WHERE h.path_div='P' AND h.cbl_sn<>1 AND h.svc_no NOT IN (SELECT svc_no FROM pbad)) AS bypass_cable_cnt
```

**SQL 4** — 32.45초 · 성공 · 단일 테이블 조회

```sql
SELECT CBL_SN, CBL_NM, LYR_CD, RING_NM, A_NE_NM, Z_NE_NM, CAPA_CD, CORE_CNT, USE_CORE_CNT, USE_YN FROM kr_gis.tb_cbl_line WHERE CBL_SN IN (1,71,114,116,84,105,102,99,95,80,112) ORDER BY CBL_SN
```

**SQL 5** — 0.08초 · **오류** · 오류

> 오류: 온톨로지에 바인딩되지 않은 테이블을 참조합니다: och_route. 허용 테이블: bts, ip_link, kr_gis.tb_cbl_duct, kr_gis.tb_cbl_line, kr_gis.tb_cbl_route_pt, kr_gis.tb_duct_sect, kr_gis.tb_node, kr_nms.och_route, kr_nms.och_trail, kr_oss.svc_circuit, kr_

```sql
WITH w AS (SELECT DISTINCT och_no FROM kr_nms.och_route WHERE path_role='W' AND cable_ref='L00000001'),
pbad AS (SELECT DISTINCT och_no FROM kr_nms.och_route WHERE path_role='P' AND cable_ref='L00000001')
SELECT r.och_no, COUNT(*) AS p_hop_cnt, STRING_AGG(r.cable_ref, ' > ' ORDER BY r.hop_seq) AS p_route_cables
FROM kr_nms.och_route r JOIN w USING (och_no)
WHERE r.path_role='P' AND r.och_no NOT IN (SELECT och_no FROM pbad)
GROUP BY r.och_no ORDER BY r.och_no
```

**SQL 6** — 0.24초 · **오류** · 오류

> 오류: 온톨로지에 바인딩되지 않은 테이블을 참조합니다: och_route. 허용 테이블: bts, ip_link, kr_gis.tb_cbl_duct, kr_gis.tb_cbl_line, kr_gis.tb_cbl_route_pt, kr_gis.tb_duct_sect, kr_gis.tb_node, kr_nms.och_route, kr_nms.och_trail, kr_oss.svc_circuit, kr_

```sql
SELECT r.och_no, COUNT(*) AS p_hop_cnt, STRING_AGG(r.cable_ref, ' > ' ORDER BY r.hop_seq) AS p_route_cables
FROM kr_nms.och_route r
WHERE r.path_role='P'
 AND r.och_no IN (SELECT w.och_no FROM kr_nms.och_route w WHERE w.path_role='W' AND w.cable_ref='L00000001')
 AND r.och_no NOT IN (SELECT b.och_no FROM kr_nms.och_route b WHERE b.path_role='P' AND b.cable_ref='L00000001')
GROUP BY r.och_no ORDER BY r.och_no
```

**답변 첫 문단:** 회선 계층 우회 케이블은 집계했습니다. 지금은 광계층(OCh 트레일) 보호 경로를 확인하고 있습니다.CBL_SN 1번 백본이 끊기면 회선 단위로 우회할 수 있는 것은 **예비(P) 경로를 가진 58,827회선**입니다. 이 회선들은 예비 경로가 1번 케이블을 지나지 않으므로 메트로 링 케이블 쪽으로 돌아갈 수 있습니다. 나머지 188,618회선은 예비 경로가 없어 이 데이터만으로는 우회 길이 확인되지 않습니다.

### 4. 장애 티켓에 영향 객체로 가장 자주 오른 케이블 상위 10개는 무엇이고, 그 케이블들의 설치일자와 하천 횡단 여부는?

- 대응 행동: `most_affected_cables` — 에이전트는 행동을 쓰지 않고 SQL 을 직접 만들었다.
- 응답 총시간 **34.4초**, SQL 3건 실행 합계 7.8초
- 도구 순서: Bash(0.48s) → graph_schema(0.19s) → get_datasource_schema(0.09s) → get_datasource_schema(0.1s) → query_datasource_sql(3.98s) → query_datasource_sql(2.45s) → query_datasource_sql(2.82s)

**SQL 1** — 3.98초 · 20행 · 단일 테이블 + 로컬 집계

```sql
SELECT obj_ref, COUNT(DISTINCT tkt_sn) AS ticket_cnt, COUNT(*) AS obj_rows FROM kr_tts.trbl_affected_obj WHERE obj_div = 'CB' GROUP BY obj_ref ORDER BY ticket_cnt DESC, CAST(obj_ref AS INTEGER)
```

**SQL 2** — 2.45초 · 4행 · 원천 1문장

```sql
SELECT ticket_cnt, COUNT(*) AS cable_cnt FROM (SELECT obj_ref, COUNT(DISTINCT tkt_sn) AS ticket_cnt FROM kr_tts.trbl_affected_obj WHERE obj_div = 'CB' GROUP BY obj_ref) t GROUP BY ticket_cnt ORDER BY ticket_cnt DESC
```

**SQL 3** — 2.82초 · 10행 · 단일 테이블 조회

```sql
SELECT "CBL_SN", "CBL_NM", "LYR_CD", "INSTL_YMD", "RIVER_CROSS_YN", "BRDG_NM" FROM kr_gis.tb_cbl_line WHERE "CBL_SN" IN (256729,393513,21512,85303,136342,139897,144653,191804,217366,236073) ORDER BY "CBL_SN"
```

**답변 첫 문단:** Ties are large; count tie size.장애 티켓에 가장 많이 오른 케이블은 4건씩 오른 2개뿐입니다. 3건인 케이블이 34개라서 상위 10개는 하나로 딱 떨어지지 않습니다. 아래 표의 3~10위는 3건짜리 34개 가운데 CBL_SN이 작은 순서로 8개를 고른 것입니다.

### 5. 2026년 10월 장애 티켓의 원인구분(cause_div)별 평균 복구시간은 얼마이고, 가장 오래 걸린 원인은 무엇인가?

- 대응 행동: `recovery_time_by_cause` — 에이전트는 행동을 쓰지 않고 SQL 을 직접 만들었다.
- 응답 총시간 **22.7초**, SQL 1건 실행 합계 4.3초
- 도구 순서: Bash(0.47s) → graph_schema(0.2s) → get_datasource_schema(0.1s) → query_datasource_sql(4.33s)

**SQL 1** — 4.33초 · 3행 · 단일 테이블 + 로컬 집계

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

**답변 첫 문단:** 2026년 10월에는 **국사** 원인의 평균 복구시간이 **97.5분(약 1.63시간)**으로 가장 길었습니다. 다만 2위인 장비(97.2분)와 0.3분밖에 차이 나지 않아 사실상 같은 수준입니다.

### 6. 2026년 10월 영향받은 서비스 회선 수가 가장 많았던 장애 티켓 상위 10건의 장애유형과 원인구분은?

- 대응 행동: `top_tickets_by_impacted_circuits` — 에이전트는 행동을 쓰지 않고 SQL 을 직접 만들었다.
- 응답 총시간 **41.7초**, SQL 2건 실행 합계 7.0초
- 도구 순서: Bash(0.48s) → graph_schema(0.17s) → get_datasource_schema(0.11s) → get_datasource_schema(0.1s) → query_datasource_sql(4.64s) → query_datasource_sql(2.31s)

**SQL 1** — 4.64초 · 성공 · 원천 1문장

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

**SQL 2** — 2.31초 · 7행 · 원천 1문장

```sql
WITH t AS (
  SELECT tk.tkt_sn, tk.trbl_ty_nm, tk.cause_div, COUNT(DISTINCT si.svc_no) AS c
  FROM kr_tts.trbl_ticket tk JOIN kr_tts.trbl_svc_impact si ON si.tkt_sn = tk.tkt_sn
  WHERE tk.occur_dt >= TIMESTAMPTZ '2026-10-01 00:00:00+09' AND tk.occur_dt < TIMESTAMPTZ '2026-11-01 00:00:00+09'
  GROUP BY tk.tkt_sn, tk.trbl_ty_nm, tk.cause_div HAVING COUNT(DISTINCT si.svc_no) >= 300)
SELECT trbl_ty_nm, cause_div, COUNT(*) AS ticket_cnt FROM t GROUP BY trbl_ty_nm, cause_div ORDER BY ticket_cnt DESC
```

**답변 첫 문단:** 단순한 "상위 10건"으로는 답하기 어렵습니다. 2026년 10월(KST)에 영향 회선이 **최대치인 300회선으로 같은 티켓이 361건**이기 때문입니다. 영향 기록이 티켓당 300건까지만 저장되어 있어서, 큰 장애는 모두 300에서 잘려 같은 값이 됩니다. 그래서 동률은 **장애 지속시간(복구일시 − 발생일시)이 긴 순서**로 정렬해 10건을 골랐습니다. 이 10건은 361건 중 하나의 예시일 뿐입니다.

### 7. 맨홀 MH-SEL01-000716을 지나는 광케이블은 어떤 것들인가?

- 대응 행동: `cables_through_manhole` — 에이전트는 행동을 쓰지 않고 SQL 을 직접 만들었다.
- 응답 총시간 **35.1초**, SQL 1건 실행 합계 2.9초
- 도구 순서: graph_schema(0.19s) → resolve_entity(6.05s) → get_datasource_schema(0.1s) → get_datasource_schema(0.09s) → query_datasource_sql(2.94s)

**SQL 1** — 2.94초 · 성공 · 원천 1문장

```sql
SELECT c."CBL_SN", c."CBL_NM", c."LYR_CD", c."RING_NM", c."CORE_CNT", c."USE_CORE_CNT", c."INSTL_YMD", c."USE_YN", p."PT_SEQ", p."FCLTY_NM", p."JC_YN"
FROM kr_gis.tb_cbl_route_pt p JOIN kr_gis.tb_cbl_line c ON c."CBL_SN" = p."CBL_SN"
WHERE p."FCLTY_TY_CD" = 'MH' AND p."FCLTY_NO" = 'MH-SEL01-000716'
ORDER BY c."CBL_SN"
```

**답변 첫 문단:** 맨홀 **MH-SEL01-000716**을 지나는 광케이블은 **13개**이고, 모두 사용 중(`USE_YN='Y'`)입니다. 백본 1개, 액세스 1개, 분배 11개입니다.

### 8. 시도별로 기지국백홀 회선 중 보호절체가 없는 회선의 비율은 어떻게 되는가?

- 대응 행동: `unprotected_backhaul_ratio_by_sido` — 에이전트는 행동을 쓰지 않고 SQL 을 직접 만들었다.
- 응답 총시간 **35.6초**, SQL 2건 실행 합계 9.7초
- 도구 순서: Bash(0.49s) → graph_schema(0.18s) → get_datasource_schema(0.09s) → get_datasource_schema(0.1s) → query_datasource_sql(5.3s) → query_datasource_sql(4.41s)

**SQL 1** — 5.3초 · 17행 · 원천 1문장

```sql
SELECT b."sidoName" AS sido, COUNT(DISTINCT c.svc_no) AS backhaul_cnt, COUNT(DISTINCT CASE WHEN c.prot_yn = false THEN c.svc_no END) AS unprotected_cnt, ROUND(100.0 * COUNT(DISTINCT CASE WHEN c.prot_yn = false THEN c.svc_no END) / COUNT(DISTINCT c.svc_no), 1) AS unprotected_pct FROM kr_oss.svc_circuit c JOIN kr_ran.bts b ON c.a_site_cd = b."siteCode" WHERE c.svc_type_nm = '기지국백홀' GROUP BY b."sidoName" ORDER BY unprotected_pct DESC
```

**SQL 2** — 4.41초 · 1행 · 단일 테이블 조회

```sql
SELECT COUNT(*) AS total_backhaul, SUM(CASE WHEN prot_yn = false THEN 1 ELSE 0 END) AS unprot, SUM(CASE WHEN prot_yn IS NULL THEN 1 ELSE 0 END) AS null_prot, COUNT(DISTINCT a_site_cd) AS sites FROM kr_oss.svc_circuit WHERE svc_type_nm = '기지국백홀'
```

**답변 첫 문단:** 시도별로 보면 기지국백홀 회선 중 **약 91%**가 보호절체 없이 운용되고 있습니다. 가장 높은 광주광역시(91.4%)와 가장 낮은 대전광역시(90.2%)의 차이는 1.2%p에 불과해서, 특정 지역의 문제라기보다 전국에서 비슷한 수준입니다.

### 9. CBL_SN 1, 996, 8067, 96367~96371, 96668~96672 가 끊겼을때 영향받는 서비스 알려줘.

- 대응 행동: `과거 채팅 질문`
- 응답 총시간 **162.4초**, SQL 5건 실행 합계 115.5초
- 과거 기록(12-01 무렵, 시간 기록 이전): SQL 24건 중 4건이 「데이터소스 실행 서비스에 연결할 수 없습니다: timed out」.
- 도구 순서: Bash(0.48s) → graph_schema(0.18s) → get_datasource_schema(0.08s) → get_datasource_schema(0.11s) → get_datasource_schema(0.11s) → query_datasource_sql(1.38s) → query_datasource_sql(60.12s) → query_datasource_sql(1.78s) → query_datasource_sql(50.45s) → query_datasource_sql(1.75s)

**SQL 1** — 1.38초 · 13행 · 단일 테이블 조회

```sql
SELECT "CBL_SN", "CBL_NM", "LYR_CD", "RING_NM", "USE_YN" FROM kr_gis.tb_cbl_line WHERE "CBL_SN" IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672) ORDER BY "CBL_SN"
```

**SQL 2** — 60.12초 · **오류** · 오류

> 오류: canceling statement due to statement timeout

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

**SQL 3** — 1.78초 · 2행 · 원천 1문장

```sql
SELECT path_div, count(*) AS hop_cnt, count(DISTINCT svc_no) AS svc_cnt FROM kr_oss.svc_path_hop WHERE cbl_sn IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672) GROUP BY path_div
```

**SQL 4** — 50.45초 · 11행 · 테이블 3개 따로 받아 로컬 처리

```sql
WITH w AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672)),
p AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='P' AND cbl_sn IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672))
SELECT s.svc_type_nm, s.prot_yn, s.prot_mthd, (p.svc_no IS NOT NULL) AS p_also_cut,
       count(*) AS circuit_cnt, sum(s.sub_cnt) AS sub_cnt
FROM w JOIN kr_oss.svc_circuit s ON s.svc_no=w.svc_no LEFT JOIN p ON p.svc_no=w.svc_no
GROUP BY 1,2,3,4 ORDER BY 1,2,3,4
```

**SQL 5** — 1.75초 · 4행 · 원천 1문장

```sql
SELECT cbl_sn, count(DISTINCT svc_no) AS w_svc_cnt FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672) GROUP BY cbl_sn ORDER BY cbl_sn
```

**답변 첫 문단:** 서비스 회선 24.8만 건이 현용 경로로 이 케이블들을 지나는 것을 확인했습니다. 지금은 서비스 유형별·보호절체별로 나눠 집계하고 있습니다.## 13개 케이블이 동시에 끊길 때 영향받는 서비스

### 10. 제주 메트로 링의 케이블 67이 끊기면, 장비 JJU01-0000032-RDM01과 JJU01-0000488-RDM01 사이에 이 케이블을 지나지 않는 경로가 있나? 가장 짧은 경로는 어떤 장비와 케이블을 거치나?

- 대응 행동: `과거 채팅 질문`
- 응답 총시간 **170.8초**, SQL 4건 실행 합계 115.7초
- 과거 기록(시간 기록 이전): SQL 3건, 경로 계산은 결과 없이 종료.
- 도구 순서: Bash(0.49s) → graph_schema(0.22s) → get_datasource_schema(0.09s) → get_datasource_schema(0.08s) → get_datasource_schema(0.1s) → get_datasource_schema(0.1s) → query_datasource_sql(23.32s) → query_datasource_sql(10.4s) → query_datasource_sql(60.16s) → query_datasource_sql(21.83s)

**SQL 1** — 23.32초 · 성공 · 단일 테이블 조회

```sql
SELECT "CBL_SN","CBL_NM","LYR_CD","RING_NM","A_NODE_SN","Z_NODE_SN","A_NE_NM","Z_NE_NM","ROUTE_LEN_M","CBL_LEN_M","USE_YN" FROM kr_gis.tb_cbl_line WHERE "RING_NM" LIKE '%JJU%' OR "RING_NM" LIKE '%제주%' OR "CBL_SN"=67 OR "A_NE_NM" IN ('JJU01-0000032-RDM01','JJU01-0000488-RDM01') OR "Z_NE_NM" IN ('JJU01-0000032-RDM01','JJU01-0000488-RDM01') ORDER BY "CBL_SN"
```

**SQL 2** — 10.4초 · 3행 · 단일 테이블 + 로컬 집계

```sql
SELECT "RING_NM", count(*) AS cnt, string_agg("CBL_SN"::text, ',' ORDER BY "CBL_SN") AS cbls FROM kr_gis.tb_cbl_line WHERE "RING_NM" IN ('JJU-METRO-RING','JJU-METRO-UP') OR ("RING_NM"='KR-BACKBONE-RING' AND ("A_NE_NM" LIKE 'JJU%' OR "Z_NE_NM" LIKE 'JJU%')) GROUP BY "RING_NM"
```

**SQL 3** — 60.16초 · **오류** · 오류

> 오류: 데이터소스 실행 서비스에 연결할 수 없습니다: timed out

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

**SQL 4** — 21.83초 · 1행 · 재귀(로컬)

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

**답변 첫 문단:** 케이블 67을 뺀 상태로 두 장비 사이의 우회 경로를 계산하고 있습니다. 먼저 남은 링 구간을 확인합니다.**네, 우회 경로가 있습니다.** 케이블 67(제주시센터국사–제주시1국사 메트로, 396.5 m)이 끊겨도 두 ROADM은 링을 반대 방향으로 돌아서 연결됩니다. 제주 장비만 놓고 보면 이 경로가 유일하고, 그래서 가장 짧은 경로이기도 합니다.

### 11. 백본 케이블 3번(서대문구센터국사2 ↔ 중구센터국사, 노드 2 ↔ 3)이 끊기면, 이 케이블을 지나지 않는 가장 짧은 우회 경로는?

- 대응 행동: `과거 채팅 질문`
- 응답 총시간 **59.0초**, SQL 6건 실행 합계 18.4초
- **과거 기록(12-02, 수정 전): 1차 응답 207.6초(SQL 3건 모두 시간초과·연결 실패), 「다시 조회해봐」 391.3초(SQL 7건 중 5건 60초 시간초과).** 이번 59.0초.
- 도구 순서: Bash(0.52s) → graph_schema(0.21s) → get_datasource_schema(0.11s) → get_datasource_schema(0.1s) → query_datasource_sql(6.85s) → query_datasource_sql(7.79s) → query_datasource_sql(0.17s) → query_datasource_sql(3.35s) → query_datasource_sql(2.08s) → query_datasource_sql(3.36s)

**SQL 1** — 6.85초 · 11행 · 단일 테이블 + 로컬 집계

```sql
SELECT LYR_CD, USE_YN, COUNT(*) AS cnt, SUM(CASE WHEN CBL_SN=3 THEN 1 ELSE 0 END) AS has3 FROM kr_gis.tb_cbl_line GROUP BY LYR_CD, USE_YN
```

**SQL 2** — 7.79초 · 1행 · 원천 1문장

```sql
SELECT c.CBL_SN, c.CBL_NM, c.LYR_CD, c.RING_NM, c.A_NODE_SN, a.NODE_NM AS a_nm, c.Z_NODE_SN, z.NODE_NM AS z_nm, c.ROUTE_LEN_M, c.CBL_LEN_M, c.USE_YN FROM kr_gis.tb_cbl_line c JOIN kr_gis.tb_node a ON a.NODE_SN=c.A_NODE_SN JOIN kr_gis.tb_node z ON z.NODE_SN=c.Z_NODE_SN WHERE c.CBL_SN=3
```

**SQL 3** — 0.17초 · **오류** · 오류

> 오류: recursive query "p" column 4 has type numeric(10,1) in non-recursive term but type numeric overall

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

**SQL 4** — 3.35초 · 10행 · 재귀(로컬)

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

**SQL 5** — 2.08초 · 9행 · 원천 1문장

```sql
SELECT c.CBL_SN, c.CBL_NM, c.A_NODE_SN, a.NODE_NM AS a_nm, c.Z_NODE_SN, z.NODE_NM AS z_nm, ROUND(c.ROUTE_LEN_M/1000.0,1) AS route_km, c.CORE_CNT, c.USE_CORE_CNT, c.RIVER_CROSS_YN FROM kr_gis.tb_cbl_line c JOIN kr_gis.tb_node a ON a.NODE_SN=c.A_NODE_SN JOIN kr_gis.tb_node z ON z.NODE_SN=c.Z_NODE_SN WHERE c.CBL_SN IN (1,2,7,6,4,43,44,45,46) ORDER BY c.CBL_SN
```

**SQL 6** — 3.36초 · 1행 · 재귀(로컬)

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

**답변 첫 문단:** Postgres라 재귀 CTE가 동작합니다. 타입만 맞춰 다시 돌립니다.## 우회 최단 경로: 케이블 1 → 2 → 7 → 6 → 4, 총 455.6 km

## 3. 관찰

1. **응답시간의 대부분은 SQL 이 아니라 에이전트 추론이다.** 빠른 질문(22~42초)에서 SQL 실행 합계는 3~10초다.
   나머지는 스키마 조회와 LLM 추론(5~9회 호출)이다.
2. **에이전트는 행동(behavior)을 부르지 않고 SQL 을 직접 만든다.** 그래서 행동을 원천 넘김이 되도록 다시 쓴 효과가 자연어 질의에는 바로 이어지지 않는다.
   에이전트 SQL 이 `SELECT DISTINCT` CTE·`NOT IN (서브쿼리)`·`LEFT JOIN … IS NULL` 같은 형태면 테이블별로 가져와 로컬에서 처리해 느려진다.
   느린 예: 우회 경로 25~83초, 다중 단절 50~60초.
   반대로 조인+집계만 있는 SQL 은 원천 1문장으로 넘어가 2~8초다(1·2·6·7·8번).
3. **60초 상한에 걸린 SQL 이 있다.** 「데이터소스 실행 서비스에 연결할 수 없습니다: timed out」은 브리지 호출 시간초과, `canceling statement due to statement timeout` 은 DB 문장 시간초과다.
   재귀 경로 탐색(제주)과 서브쿼리가 많은 집계(다중 단절, 우회)에서 발생했고, 에이전트는 범위를 좁혀 다시 물었다.
4. **Studio 결함 1건 — 보조 테이블만으로 바인딩된 테이블을 쓰는 SQL 이 거부된다.**
   - 바인딩의 보조 테이블(`extra_tables`)은 `"kr_nms.och_route"` 처럼 스키마가 붙은 문자열로 저장돼 있다. 허용 목록을 만들 때(`scope_from_bindings` → `allowed_tables`) 이 문자열이 그대로 들어간다.
   - 반면 SQL 에서 뽑은 이름은 스키마를 떼어(`_bare_table_name`) `och_route` 가 된다. 둘이 같지 않으니 「바인딩되지 않은 테이블」로 거부된다(질문 3, SQL 5·6).
   - 어떤 클래스의 **주 테이블**(`table_name`)이기도 한 테이블(`svc_circuit`·`och_trail` 등)은 스키마 없는 이름도 목록에 있어 통과한다. 그래서 보조 테이블로만 쓰이는 `och_route`·`tb_cbl_duct` 만 막힌다.
   - 행동 실행은 이 검사를 거치지 않는다.
5. **같은 질문의 수정 전후:** 「백본 케이블 3번 우회 경로」는 수정 전 207.6초 + 재질의 391.3초(대부분 시간초과)에서 이번 59.0초로 줄었다(SQL 6건 중 5건 성공).

## 4. 재현

- 실행 스크립트(세션 임시 폴더): `nl_run.py`(대화 생성·질문 전송·SSE 저장), `nl_parse.py`(도구 호출·시간 추출), `gen_nl_doc.py`(이 문서 생성).
- 측정용 대화 11개는 Studio 대화 목록에 `[측정] <id>` 로 남아 있다. 필요 없으면 지워도 된다.
