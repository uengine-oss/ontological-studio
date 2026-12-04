# 통신장애_br — 실행한 질의 전문

[MindsDB vs Ontological DB 비교 문서](mindsdb-vs-ontological-query.ko.md)에서 측정·대조할 때 실제로 실행한 질의를 모았다.
프로젝트 `br-1f80f9`, 원천은 Databricks 웨어하우스 카탈로그 `telecom_kr_100m`(로컬 스키마 `kr_gis`·`kr_oss`·`kr_tts`·`kr_nms`·`kr_ran`·`kr_fm`). 2026-12-03 기준.

## 1. 질의가 원천에 닿기까지

행동 하나를 실행하면 질의가 세 단계를 거친다.

1. **행동 SQL**: `class_behaviors.sql_template` 의 `{{인자}}` 에 값을 넣고 끝에 `LIMIT n` 을 붙인다. n 은 행동의 `max_rows`(200)와 전역 상한 `datasource_max_rows`(100) 중 작은 값이라 지금은 100 이다. 측정에는 모두 **기본 인자**를 썼다(`"arguments": {}`).
2. **PostgreSQL 에 보내는 형태**(`src/main/fabric-sql.js`):
   - 대소문자가 섞인 원천 열 이름에 따옴표를 붙인다(`l.CBL_SN` → `l."CBL_SN"`).
   - `SELECT * FROM (<행동 SQL>\n) og_q LIMIT 1000` 으로 감싼다.
   - 세션 설정은 `search_path = kr_gis, kr_oss, kr_tts, kr_nms, kr_ran, kr_fm`, `TimeZone = 'Asia/Seoul'` 이다.
3. **Databricks 가 받는 원격 SQL**: databricks_fdw 가 넘길 수 있는 부분만 원격 문장으로 만든다. 나머지(JOIN·집계·함수)는 PostgreSQL 이 로컬에서 처리한다.

예 — `impacted_circuits_summary` 를 PostgreSQL 에 보낸 형태:

```sql
SELECT * FROM (SELECT l."CBL_SN" AS cbl_sn, l."CBL_NM" AS cable_name, c.prot_yn, c.prot_mthd, COUNT(*) AS circuit_cnt
FROM kr_gis.tb_cbl_line l
CROSS JOIN kr_oss.svc_circuit c
WHERE l."CBL_SN" = 1
  AND EXISTS (SELECT 1 FROM kr_oss.svc_path_hop h WHERE h.svc_no = c.svc_no AND h.cbl_sn = 1 AND h.path_div = 'W')
GROUP BY l."CBL_SN", l."CBL_NM", c.prot_yn, c.prot_mthd
ORDER BY circuit_cnt DESC LIMIT 100
) og_q LIMIT 1000
```

측정 시점에 따른 형태 차이:
- **수정 전 측정(12-02, 본문 §4)과 정확성 대조(이 문서 §4):** 위 형태(안쪽 `LIMIT 200`)를 psql 로 PostgreSQL 에 직접 보냈다.
- **수정 후 측정(12-03, 본문 §5):** Studio 실행 API `POST /api/schema/classes/{클래스}/behaviors/{행동}/invoke` 를 그대로 호출했다. 이때 안쪽 LIMIT 은 100 이다.

아래 각 행동의 원격 SQL 은 수정 후 운영 DB(`:43291`)에서 `EXPLAIN (VERBOSE, COSTS OFF)` 로 뽑은 것이다.

## 2. 행동 10개

### 1. `impacted_circuits_summary` (FiberCable) — **다시 씀**

인자 `cbl_sn=1` · 결과 3행

**원래 행동 SQL**(수정 전 측정·MindsDB 측정에 사용)

```sql
SELECT l.CBL_SN AS cbl_sn, l.CBL_NM AS cable_name, c.prot_yn, c.prot_mthd, COUNT(*) AS circuit_cnt
FROM kr_gis.tb_cbl_line l
JOIN (SELECT DISTINCT svc_no, cbl_sn FROM kr_oss.svc_path_hop WHERE cbl_sn = 1 AND path_div = 'W') h ON h.cbl_sn = l.CBL_SN
JOIN kr_oss.svc_circuit c ON c.svc_no = h.svc_no
WHERE l.CBL_SN = 1
GROUP BY l.CBL_SN, l.CBL_NM, c.prot_yn, c.prot_mthd
ORDER BY circuit_cnt DESC
```

**다시 쓴 행동 SQL**(지금 Studio 가 실행)

```sql
SELECT l.CBL_SN AS cbl_sn, l.CBL_NM AS cable_name, c.prot_yn, c.prot_mthd, COUNT(*) AS circuit_cnt
FROM kr_gis.tb_cbl_line l
CROSS JOIN kr_oss.svc_circuit c
WHERE l.CBL_SN = 1
  AND EXISTS (SELECT 1 FROM kr_oss.svc_path_hop h WHERE h.svc_no = c.svc_no AND h.cbl_sn = 1 AND h.path_div = 'W')
GROUP BY l.CBL_SN, l.CBL_NM, c.prot_yn, c.prot_mthd
ORDER BY circuit_cnt DESC LIMIT 100
```

**Databricks 가 받은 원격 SQL**(원격 1문장)

```sql
SELECT r1.`CBL_SN`, r1.`CBL_NM`, r2.`prot_yn`, r2.`prot_mthd`, COUNT(*) FROM `telecom_kr_100m`.`src_oss`.`svc_circuit` r2 JOIN `telecom_kr_100m`.`src_gis`.`tb_cbl_line` r1 ON TRUE WHERE (EXISTS (SELECT 1 FROM `telecom_kr_100m`.`src_oss`.`svc_path_hop` r4 WHERE (r2.`svc_no` = r4.`svc_no`) AND (r4.`cbl_sn` = 1) AND (r4.`path_div` = 'W'))) AND (r1.`CBL_SN` = 1) GROUP BY r1.`CBL_SN`, r1.`CBL_NM`, r2.`prot_yn`, r2.`prot_mthd` ORDER BY COUNT(*) DESC NULLS FIRST LIMIT 100
```

### 2. `unprotected_circuits_by_sla` (FiberCable) — **다시 씀**

인자 `cbl_sn=1` · 결과 4행

**원래 행동 SQL**(수정 전 측정·MindsDB 측정에 사용)

```sql
SELECT l.CBL_SN AS cbl_sn, l.CBL_NM AS cable_name, c.sla_grade, COUNT(*) AS unprotected_circuit_cnt
FROM kr_gis.tb_cbl_line l
JOIN (SELECT DISTINCT svc_no, cbl_sn FROM kr_oss.svc_path_hop WHERE cbl_sn = 1 AND path_div = 'W') h ON h.cbl_sn = l.CBL_SN
JOIN kr_oss.svc_circuit c ON c.svc_no = h.svc_no
WHERE l.CBL_SN = 1 AND c.prot_yn = false
GROUP BY l.CBL_SN, l.CBL_NM, c.sla_grade
ORDER BY c.sla_grade
```

**다시 쓴 행동 SQL**(지금 Studio 가 실행)

```sql
SELECT l.CBL_SN AS cbl_sn, l.CBL_NM AS cable_name, c.sla_grade, COUNT(*) AS unprotected_circuit_cnt
FROM kr_gis.tb_cbl_line l
CROSS JOIN kr_oss.svc_circuit c
WHERE l.CBL_SN = 1 AND c.prot_yn = false
  AND EXISTS (SELECT 1 FROM kr_oss.svc_path_hop h WHERE h.svc_no = c.svc_no AND h.cbl_sn = 1 AND h.path_div = 'W')
GROUP BY l.CBL_SN, l.CBL_NM, c.sla_grade
ORDER BY c.sla_grade LIMIT 100
```

**Databricks 가 받은 원격 SQL**(원격 1문장)

```sql
SELECT r1.`CBL_SN`, r1.`CBL_NM`, r2.`sla_grade`, COUNT(*) FROM `telecom_kr_100m`.`src_oss`.`svc_circuit` r2 JOIN `telecom_kr_100m`.`src_gis`.`tb_cbl_line` r1 ON TRUE WHERE (NOT r2.`prot_yn`) AND (EXISTS (SELECT 1 FROM `telecom_kr_100m`.`src_oss`.`svc_path_hop` r4 WHERE (r2.`svc_no` = r4.`svc_no`) AND (r4.`cbl_sn` = 1) AND (r4.`path_div` = 'W'))) AND (r1.`CBL_SN` = 1) GROUP BY r1.`CBL_SN`, r1.`CBL_NM`, r2.`sla_grade` ORDER BY r2.`sla_grade` ASC NULLS LAST LIMIT 100
```

### 3. `bypass_cables` (FiberCable) — **다시 씀**

인자 `cbl_sn=1` · 결과 100행

**원래 행동 SQL**(수정 전 측정·MindsDB 측정에 사용)

```sql
SELECT p.cbl_sn AS bypass_cbl_sn, l.CBL_NM AS bypass_cable_name, l.LYR_CD AS layer, l.RING_NM AS ring_name, l.CAPA_CD AS capacity, l.CORE_CNT - l.USE_CORE_CNT AS spare_cores, COUNT(DISTINCT p.svc_no) AS protected_circuit_cnt
FROM kr_oss.svc_path_hop p
JOIN (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE cbl_sn = 1 AND path_div = 'W') w ON w.svc_no = p.svc_no
JOIN kr_gis.tb_cbl_line l ON l.CBL_SN = p.cbl_sn
WHERE p.path_div = 'P' AND p.cbl_sn <> 1
  AND p.svc_no NOT IN (SELECT svc_no FROM kr_oss.svc_path_hop WHERE cbl_sn = 1 AND path_div = 'P')
GROUP BY p.cbl_sn, l.CBL_NM, l.LYR_CD, l.RING_NM, l.CAPA_CD, l.CORE_CNT, l.USE_CORE_CNT
ORDER BY protected_circuit_cnt DESC
```

**다시 쓴 행동 SQL**(지금 Studio 가 실행)

```sql
SELECT p.cbl_sn AS bypass_cbl_sn, l.CBL_NM AS bypass_cable_name, l.LYR_CD AS layer, l.RING_NM AS ring_name, l.CAPA_CD AS capacity, l.CORE_CNT - l.USE_CORE_CNT AS spare_cores, COUNT(DISTINCT p.svc_no) AS protected_circuit_cnt
FROM kr_oss.svc_path_hop p
JOIN kr_gis.tb_cbl_line l ON l.CBL_SN = p.cbl_sn
WHERE p.path_div = 'P' AND p.cbl_sn <> 1
  AND EXISTS (SELECT 1 FROM kr_oss.svc_path_hop w WHERE w.svc_no = p.svc_no AND w.cbl_sn = 1 AND w.path_div = 'W')
  AND NOT EXISTS (SELECT 1 FROM kr_oss.svc_path_hop x WHERE x.svc_no = p.svc_no AND x.cbl_sn = 1 AND x.path_div = 'P')
GROUP BY p.cbl_sn, l.CBL_NM, l.LYR_CD, l.RING_NM, l.CAPA_CD, l.CORE_CNT, l.USE_CORE_CNT
ORDER BY protected_circuit_cnt DESC LIMIT 100
```

**Databricks 가 받은 원격 SQL**(원격 1문장)

```sql
SELECT r1.`cbl_sn`, r2.`CBL_NM`, r2.`LYR_CD`, r2.`RING_NM`, r2.`CAPA_CD`, (r2.`CORE_CNT` - r2.`USE_CORE_CNT`), COUNT(DISTINCT r1.`svc_no`), r2.`CORE_CNT`, r2.`USE_CORE_CNT` FROM `telecom_kr_100m`.`src_oss`.`svc_path_hop` r1 JOIN `telecom_kr_100m`.`src_gis`.`tb_cbl_line` r2 ON (r1.`cbl_sn` = r2.`CBL_SN`) WHERE (r1.`cbl_sn` <> 1) AND (r1.`path_div` = 'P') AND (EXISTS (SELECT 1 FROM `telecom_kr_100m`.`src_oss`.`svc_path_hop` r4 WHERE (r1.`svc_no` = r4.`svc_no`) AND (r4.`cbl_sn` = 1) AND (r4.`path_div` = 'W'))) AND (NOT EXISTS (SELECT 1 FROM `telecom_kr_100m`.`src_oss`.`svc_path_hop` r5 WHERE (r5.`svc_no` = r1.`svc_no`) AND (r5.`cbl_sn` = 1) AND (r5.`path_div` = 'P'))) GROUP BY r1.`cbl_sn`, r2.`CBL_NM`, r2.`LYR_CD`, r2.`RING_NM`, r2.`CAPA_CD`, r2.`CORE_CNT`, r2.`USE_CORE_CNT` ORDER BY COUNT(DISTINCT r1.`svc_no`) DESC NULLS FIRST LIMIT 100
```

### 4. `most_affected_cables` (FiberCable) — **다시 씀**

인자 `top_n=10` · 결과 10행

**원래 행동 SQL**(수정 전 측정·MindsDB 측정에 사용)

```sql
SELECT * FROM (
  SELECT g.*, RANK() OVER (ORDER BY g.ticket_cnt DESC) AS rnk,
         COUNT(*) OVER (PARTITION BY g.ticket_cnt) AS same_cnt_cables,
         ROW_NUMBER() OVER (ORDER BY g.ticket_cnt DESC, g.cbl_sn) AS rn
  FROM (SELECT l."CBL_SN" AS cbl_sn, l."CBL_NM" AS cable_name, l."LYR_CD" AS layer,
               COUNT(DISTINCT o.tkt_sn) AS ticket_cnt,
               l."INSTL_YMD" AS install_ymd, l."RIVER_CROSS_YN" AS river_cross_yn, l."BRDG_NM" AS bridge_name
        FROM kr_tts.trbl_affected_obj o
        JOIN kr_gis.tb_cbl_line l ON l."CBL_SN" = CAST(o.obj_ref AS INTEGER)
        WHERE o.obj_div = 'CB'
        GROUP BY l."CBL_SN", l."CBL_NM", l."LYR_CD", l."INSTL_YMD", l."RIVER_CROSS_YN", l."BRDG_NM") g) r
WHERE r.rn <= 10
ORDER BY r.rn
```

**다시 쓴 행동 SQL**(지금 Studio 가 실행)

```sql
SELECT * FROM (
  SELECT g.*, RANK() OVER (ORDER BY g.ticket_cnt DESC) AS rnk,
         COUNT(*) OVER (PARTITION BY g.ticket_cnt) AS same_cnt_cables,
         ROW_NUMBER() OVER (ORDER BY g.ticket_cnt DESC, g.cbl_sn) AS rn
  FROM (SELECT l."CBL_SN" AS cbl_sn, l."CBL_NM" AS cable_name, l."LYR_CD" AS layer,
               COUNT(DISTINCT o.tkt_sn) AS ticket_cnt,
               l."INSTL_YMD" AS install_ymd, l."RIVER_CROSS_YN" AS river_cross_yn, l."BRDG_NM" AS bridge_name
        FROM kr_tts.trbl_affected_obj o
        JOIN kr_gis.tb_cbl_line l ON CAST(l."CBL_SN" AS TEXT) = o.obj_ref
        WHERE o.obj_div = 'CB'
        GROUP BY l."CBL_SN", l."CBL_NM", l."LYR_CD", l."INSTL_YMD", l."RIVER_CROSS_YN", l."BRDG_NM") g) r
WHERE r.rn <= 10
ORDER BY r.rn LIMIT 100
```

**Databricks 가 받은 원격 SQL**(원격 1문장)

```sql
SELECT r2.`CBL_SN`, r2.`CBL_NM`, r2.`LYR_CD`, COUNT(DISTINCT r1.`tkt_sn`), r2.`INSTL_YMD`, r2.`RIVER_CROSS_YN`, r2.`BRDG_NM` FROM `telecom_kr_100m`.`src_tts`.`trbl_affected_obj` r1 JOIN `telecom_kr_100m`.`src_gis`.`tb_cbl_line` r2 ON (r1.`obj_ref` = CAST(r2.`CBL_SN` AS STRING)) WHERE (r1.`obj_div` = 'CB') GROUP BY r2.`CBL_SN`, r2.`CBL_NM`, r2.`LYR_CD`, r2.`INSTL_YMD`, r2.`RIVER_CROSS_YN`, r2.`BRDG_NM`
```

### 5. `och_protection_routes` (FiberCable) — **다시 씀**

인자 `cbl_sn=1` · 결과 100행

**원래 행동 SQL**(수정 전 측정·MindsDB 측정에 사용)

```sql
SELECT t.och_no, t.och_name, t.prot_type, t.ring_name, t.rate_mbps, COUNT(*) AS p_hop_cnt, string_agg(r.cable_ref, ',' ORDER BY r.hop_seq) AS p_route_cables
FROM kr_nms.och_route r
JOIN kr_nms.och_trail t ON t.och_no = r.och_no
WHERE r.path_role = 'P'
  AND r.och_no IN (SELECT och_no FROM kr_nms.och_route WHERE path_role = 'W' AND cable_ref = 'L' || lpad(CAST(1 AS TEXT), 8, '0'))
  AND r.och_no NOT IN (SELECT och_no FROM kr_nms.och_route WHERE path_role = 'P' AND cable_ref = 'L' || lpad(CAST(1 AS TEXT), 8, '0'))
GROUP BY t.och_no, t.och_name, t.prot_type, t.ring_name, t.rate_mbps
ORDER BY t.rate_mbps DESC, t.och_no
```

**다시 쓴 행동 SQL**(지금 Studio 가 실행)

```sql
SELECT t.och_no, t.och_name, t.prot_type, t.ring_name, t.rate_mbps, COUNT(*) AS p_hop_cnt, string_agg(r.cable_ref, ',' ORDER BY r.hop_seq) AS p_route_cables
FROM kr_nms.och_route r
JOIN kr_nms.och_trail t ON t.och_no = r.och_no
WHERE r.path_role = 'P'
  AND EXISTS (SELECT 1 FROM kr_nms.och_route w WHERE w.och_no = r.och_no AND w.path_role = 'W' AND w.cable_ref = 'L' || lpad(CAST(1 AS TEXT), 8, '0'))
  AND NOT EXISTS (SELECT 1 FROM kr_nms.och_route x WHERE x.och_no = r.och_no AND x.path_role = 'P' AND x.cable_ref = 'L' || lpad(CAST(1 AS TEXT), 8, '0'))
GROUP BY t.och_no, t.och_name, t.prot_type, t.ring_name, t.rate_mbps
ORDER BY t.rate_mbps DESC, t.och_no LIMIT 100
```

**Databricks 가 받은 원격 SQL**(원격 1문장)

```sql
SELECT r1.`cable_ref`, r1.`hop_seq`, r2.`och_no`, r2.`och_name`, r2.`prot_type`, r2.`ring_name`, r2.`rate_mbps` FROM `telecom_kr_100m`.`src_nms`.`och_route` r1 JOIN `telecom_kr_100m`.`src_nms`.`och_trail` r2 ON (r1.`och_no` = r2.`och_no`) WHERE (r1.`path_role` = 'P') AND (EXISTS (SELECT 1 FROM `telecom_kr_100m`.`src_nms`.`och_route` r4 WHERE (r2.`och_no` = r4.`och_no`) AND (r4.`path_role` = 'W') AND (r4.`cable_ref` = 'L00000001'))) AND (NOT EXISTS (SELECT 1 FROM `telecom_kr_100m`.`src_nms`.`och_route` r5 WHERE (r5.`och_no` = r1.`och_no`) AND (r5.`path_role` = 'P') AND (r5.`cable_ref` = 'L00000001'))) ORDER BY r2.`rate_mbps` DESC NULLS FIRST, r2.`och_no` ASC NULLS LAST, r2.`och_name` ASC NULLS LAST, r2.`prot_type` ASC NULLS LAST, r2.`ring_name` ASC NULLS LAST, r1.`hop_seq` ASC NULLS LAST
```

### 6. `recovery_time_by_cause` (TroubleTicket) — 변경 없음

인자 `start_date='2026-10-01', end_date='2026-11-01'` · 결과 3행

**행동 SQL**(수정 전후 같음)

```sql
SELECT cause_div, COUNT(*) AS ticket_cnt, COUNT(recov_dt) AS recovered_cnt, COUNT(*) - COUNT(recov_dt) AS open_cnt,
       ROUND(CAST(AVG(EXTRACT(EPOCH FROM (recov_dt - occur_dt)) / 60.0) AS NUMERIC), 1) AS avg_recovery_min,
       ROUND(CAST(AVG(EXTRACT(EPOCH FROM (recov_dt - occur_dt)) / 3600.0) AS NUMERIC), 2) AS avg_recovery_hour,
       ROUND(CAST(MAX(EXTRACT(EPOCH FROM (recov_dt - occur_dt)) / 60.0) AS NUMERIC), 1) AS max_recovery_min
FROM kr_tts.trbl_ticket
WHERE occur_dt >= CAST('2026-10-01' AS TIMESTAMP) AT TIME ZONE 'Asia/Seoul'
  AND occur_dt < CAST('2026-11-01' AS TIMESTAMP) AT TIME ZONE 'Asia/Seoul'
GROUP BY cause_div
ORDER BY avg_recovery_min DESC LIMIT 100
```

**Databricks 로 넘어가는 부분**(테이블별 스캔 — 나머지는 PostgreSQL 이 처리)

- `kr_tts.trbl_ticket`: 열 `cause_div`, `recov_dt`, `occur_dt`; 조건 `((trbl_ticket.occur_dt >= '2026-10-01 00:00:00+09'::timestamp with time zone) AND (trbl_ticket.occur_dt < '2026-11-01 00:00:00+09'::timestamp with time zone))`

### 7. `top_tickets_by_impacted_circuits` (TroubleTicket) — **다시 씀**

인자 `start_date='2026-10-01', end_date='2026-11-01', top_n=10` · 결과 10행

**원래 행동 SQL**(수정 전 측정·MindsDB 측정에 사용)

```sql
SELECT r.rn, r.tkt_no, r.trbl_ty_nm, r.cause_div, r.impacted_circuit_cnt, r.same_cnt_tickets, r.duration_min, r.target_ref
FROM (SELECT g.*, COUNT(*) OVER (PARTITION BY g.impacted_circuit_cnt) AS same_cnt_tickets,
             ROW_NUMBER() OVER (ORDER BY g.impacted_circuit_cnt DESC, g.duration_min DESC NULLS FIRST, g.tkt_no) AS rn
      FROM (SELECT t.tkt_no, t.trbl_ty_nm, t.cause_div, t.target_ref,
                   ROUND(CAST(EXTRACT(EPOCH FROM (t.recov_dt - t.occur_dt)) / 60.0 AS NUMERIC), 1) AS duration_min,
                   COUNT(DISTINCT i.svc_no) AS impacted_circuit_cnt
            FROM kr_tts.trbl_svc_impact i
            JOIN kr_tts.trbl_ticket t ON t.tkt_sn = i.tkt_sn
            WHERE t.occur_dt >= CAST('2026-10-01' AS TIMESTAMP) AT TIME ZONE 'Asia/Seoul'
              AND t.occur_dt < CAST('2026-11-01' AS TIMESTAMP) AT TIME ZONE 'Asia/Seoul'
            GROUP BY t.tkt_no, t.trbl_ty_nm, t.cause_div, t.target_ref, t.recov_dt, t.occur_dt) g) r
WHERE r.rn <= 10
ORDER BY r.rn
```

**다시 쓴 행동 SQL**(지금 Studio 가 실행)

```sql
SELECT r.rn, r.tkt_no, r.trbl_ty_nm, r.cause_div, r.impacted_circuit_cnt, r.same_cnt_tickets, r.duration_min, r.target_ref
FROM (SELECT d.*, COUNT(*) OVER (PARTITION BY d.impacted_circuit_cnt) AS same_cnt_tickets,
             ROW_NUMBER() OVER (ORDER BY d.impacted_circuit_cnt DESC, d.duration_min DESC NULLS FIRST, d.tkt_no) AS rn
      FROM (SELECT g.tkt_no, g.trbl_ty_nm, g.cause_div, g.target_ref, g.impacted_circuit_cnt,
                   ROUND(CAST(EXTRACT(EPOCH FROM (g.recov_dt - g.occur_dt)) / 60.0 AS NUMERIC), 1) AS duration_min
            FROM (SELECT t.tkt_no, t.trbl_ty_nm, t.cause_div, t.target_ref, t.recov_dt, t.occur_dt,
                         COUNT(DISTINCT i.svc_no) AS impacted_circuit_cnt
                  FROM kr_tts.trbl_svc_impact i
                  JOIN kr_tts.trbl_ticket t ON t.tkt_sn = i.tkt_sn
                  WHERE t.occur_dt >= CAST('2026-10-01' AS TIMESTAMP) AT TIME ZONE 'Asia/Seoul'
                    AND t.occur_dt < CAST('2026-11-01' AS TIMESTAMP) AT TIME ZONE 'Asia/Seoul'
                  GROUP BY t.tkt_no, t.trbl_ty_nm, t.cause_div, t.target_ref, t.recov_dt, t.occur_dt) g) d) r
WHERE r.rn <= 10
ORDER BY r.rn LIMIT 100
```

**Databricks 가 받은 원격 SQL**(원격 1문장)

```sql
SELECT r2.`tkt_no`, r2.`trbl_ty_nm`, r2.`cause_div`, r2.`target_ref`, r2.`recov_dt`, r2.`occur_dt`, COUNT(DISTINCT r1.`svc_no`) FROM `telecom_kr_100m`.`src_tts`.`trbl_svc_impact` r1 JOIN `telecom_kr_100m`.`src_tts`.`trbl_ticket` r2 ON (r1.`tkt_sn` = r2.`tkt_sn`) WHERE (r2.`occur_dt` >= timestamp_micros(1790780400000000)) AND (r2.`occur_dt` < timestamp_micros(1793458800000000)) GROUP BY r2.`tkt_no`, r2.`trbl_ty_nm`, r2.`cause_div`, r2.`target_ref`, r2.`recov_dt`, r2.`occur_dt`
```

### 8. `cables_through_manhole` (Manhole) — 변경 없음

인자 `mh_no='MH-SEL01-000716'` · 결과 13행

**행동 SQL**(수정 전후 같음)

```sql
SELECT p."FCLTY_NO" AS mh_no, l."CBL_SN" AS cbl_sn, l."CBL_NM" AS cable_name, l."LYR_CD" AS layer, l."RING_NM" AS ring_name, l."CBL_SPEC" AS cable_spec, l."CORE_CNT" AS core_cnt, l."INSTL_YMD" AS install_ymd, l."RIVER_CROSS_YN" AS river_cross_yn, l."USE_YN" AS use_yn, MIN(p."PT_SEQ") AS pt_seq
FROM kr_gis.tb_cbl_route_pt p
JOIN kr_gis.tb_cbl_line l ON l."CBL_SN" = p."CBL_SN"
WHERE p."FCLTY_NO" = 'MH-SEL01-000716'
GROUP BY p."FCLTY_NO", l."CBL_SN", l."CBL_NM", l."LYR_CD", l."RING_NM", l."CBL_SPEC", l."CORE_CNT", l."INSTL_YMD", l."RIVER_CROSS_YN", l."USE_YN"
ORDER BY l."CBL_SN" LIMIT 100
```

**Databricks 가 받은 원격 SQL**(원격 1문장)

```sql
SELECT r1.`FCLTY_NO`, r2.`CBL_SN`, r2.`CBL_NM`, r2.`LYR_CD`, r2.`RING_NM`, r2.`CBL_SPEC`, r2.`CORE_CNT`, r2.`INSTL_YMD`, r2.`RIVER_CROSS_YN`, r2.`USE_YN`, MIN(r1.`PT_SEQ`) FROM `telecom_kr_100m`.`src_gis`.`tb_cbl_route_pt` r1 JOIN `telecom_kr_100m`.`src_gis`.`tb_cbl_line` r2 ON (r1.`CBL_SN` = r2.`CBL_SN`) WHERE (r1.`FCLTY_NO` = 'MH-SEL01-000716') GROUP BY r1.`FCLTY_NO`, r2.`CBL_SN`, r2.`CBL_NM`, r2.`LYR_CD`, r2.`RING_NM`, r2.`CBL_SPEC`, r2.`CORE_CNT`, r2.`INSTL_YMD`, r2.`RIVER_CROSS_YN`, r2.`USE_YN` ORDER BY r2.`CBL_SN` ASC NULLS LAST LIMIT 100
```

### 9. `unprotected_backhaul_ratio_by_sido` (BaseStation) — 변경 없음

인자 `(인자 없음)` · 결과 17행

**행동 SQL**(수정 전후 같음)

```sql
SELECT b.sido, COUNT(*) AS backhaul_cnt,
       SUM(CASE WHEN c.prot_yn = false THEN 1 ELSE 0 END) AS unprotected_cnt,
       ROUND(100.0 * SUM(CASE WHEN c.prot_yn = false THEN 1 ELSE 0 END) / COUNT(*), 2) AS unprotected_pct
FROM kr_oss.svc_circuit c
JOIN (SELECT DISTINCT "siteCode" AS site_code, "sidoName" AS sido FROM kr_ran.bts) b ON b.site_code = c.a_site_cd
WHERE c.svc_type_nm = '기지국백홀'
GROUP BY b.sido
ORDER BY unprotected_pct DESC LIMIT 100
```

**Databricks 로 넘어가는 부분**(테이블별 스캔 — 나머지는 PostgreSQL 이 처리)

- `kr_oss.svc_circuit c`: 열 `prot_yn`, `a_site_cd`, `svc_type_nm`; 조건 `(c.svc_type_nm = '기지국백홀'::text)`
- `kr_ran.bts`: 열 `siteCode`, `sidoName`; 조건 없음(전체 행)

### 10. `high_impact_ticket_type_cause_mix` (TroubleTicket) — 변경 없음

인자 `start_date='2026-10-01', end_date='2026-11-01', min_impacted=300` · 결과 7행

**행동 SQL**(수정 전후 같음)

```sql
SELECT g.trbl_ty_nm, g.cause_div, COUNT(*) AS ticket_cnt, MIN(g.n) AS min_impacted, MAX(g.n) AS max_impacted
FROM (SELECT t.tkt_sn, t.trbl_ty_nm, t.cause_div, COUNT(DISTINCT i.svc_no) AS n
      FROM kr_tts.trbl_svc_impact i
      JOIN kr_tts.trbl_ticket t ON t.tkt_sn = i.tkt_sn
      WHERE t.occur_dt >= CAST('2026-10-01' AS TIMESTAMP) AT TIME ZONE 'Asia/Seoul'
        AND t.occur_dt < CAST('2026-11-01' AS TIMESTAMP) AT TIME ZONE 'Asia/Seoul'
      GROUP BY t.tkt_sn, t.trbl_ty_nm, t.cause_div) g
WHERE g.n >= 300
GROUP BY g.trbl_ty_nm, g.cause_div
ORDER BY ticket_cnt DESC LIMIT 100
```

**Databricks 가 받은 원격 SQL**(원격 1문장)

```sql
SELECT r2.`tkt_sn`, r2.`trbl_ty_nm`, r2.`cause_div`, COUNT(DISTINCT r1.`svc_no`) FROM `telecom_kr_100m`.`src_tts`.`trbl_svc_impact` r1 JOIN `telecom_kr_100m`.`src_tts`.`trbl_ticket` r2 ON (r1.`tkt_sn` = r2.`tkt_sn`) WHERE (r2.`occur_dt` >= timestamp_micros(1790780400000000)) AND (r2.`occur_dt` < timestamp_micros(1793458800000000)) GROUP BY r2.`tkt_sn`, r2.`trbl_ty_nm`, r2.`cause_div` HAVING (COUNT(DISTINCT r1.`svc_no`) >= 300)
```

## 3. MindsDB 에 보낸 질의

- **대상:** MindsDB 26.1.0(컨테이너 `robo-mindsdb`) HTTP API `POST http://127.0.0.1:47334/api/sql/query`, 본문 `{"query": "<SQL>"}`.
- **데이터소스:** 같은 Databricks 웨어하우스를 가리키는 시험용 `cmp_kr_fm`·`cmp_kr_gis`·`cmp_kr_nms`·`cmp_kr_oss`·`cmp_kr_ran`·`cmp_kr_tts`(engine `databricks`)를 만들었고, 측정이 끝난 뒤 삭제했다.
- **질의:** §2 의 **원래 행동 SQL**(기본 인자)을 그대로 쓰되 스키마 접두어 `kr_xxx.` 를 `cmp_kr_xxx.` 로 바꾸고 끝에 ` LIMIT 200` 을 붙였다. 2회 실행했다.

예:

```sql
SELECT p."FCLTY_NO" AS mh_no, l."CBL_SN" AS cbl_sn, l."CBL_NM" AS cable_name, l."LYR_CD" AS layer, l."RING_NM" AS ring_name, l."CBL_SPEC" AS cable_spec, l."CORE_CNT" AS core_cnt, l."INSTL_YMD" AS install_ymd, l."RIVER_CROSS_YN" AS river_cross_yn, l."USE_YN" AS use_yn, MIN(p."PT_SEQ") AS pt_seq
FROM cmp_kr_gis.tb_cbl_route_pt p
JOIN cmp_kr_gis.tb_cbl_line l ON l."CBL_SN" = p."CBL_SN"
WHERE p."FCLTY_NO" = 'MH-SEL01-000716'
GROUP BY p."FCLTY_NO", l."CBL_SN", l."CBL_NM", l."LYR_CD", l."RING_NM", l."CBL_SPEC", l."CORE_CNT", l."INSTL_YMD", l."RIVER_CROSS_YN", l."USE_YN"
ORDER BY l."CBL_SN" LIMIT 200
```

## 4. 정확성 대조에 쓴 질의

시험 클러스터는 런타임 PostgreSQL 복사본이다(포트 55432, 같은 웨어하우스, 새 .so). 질의마다 다음 설정을 앞에 붙였다.

```sql
SET search_path = kr_gis, kr_oss, kr_tts, kr_nms, kr_ran, kr_fm;
SET TimeZone = 'Asia/Seoul';
SET statement_timeout = '600s';
SET databricks_fdw.pushdown = off;   -- 기준: 테이블별로 가져와 로컬에서 처리
-- 또는 on                            -- 비교 대상: 원천 넘김
```

- **기준:** `pushdown = off` 로 실행한 결과.
- **비교 대상:** `on` 으로 실행한 결과. 비교 형태는 다음 세 가지다.
  - **(a) Studio 형태:** §1 의 감싼 형태, 안쪽 `LIMIT 200`.
  - **(b) 바깥 LIMIT 만:** 안쪽 LIMIT 없이 `SELECT * FROM (<행동 SQL>\n) og_q LIMIT 1000`.
  - **(c) 다시 쓴 SQL:** Studio 형태로 감쌌다(6개).
- **판정:** 행 순서까지 같은지 먼저 보고, 다르면 행 집합이 같은지 따로 봤다.
- **원격 문장 수:** 같은 질의의 `EXPLAIN` 에서 `Remote SQL` 개수로 셌다.

### 회귀 질의 10개

행동과 별개로, 새로 넘기는 구문이 결과를 바꾸지 않는지 보려고 만든 질의다. 모두 `on` 에서 원격 1문장이었고 `off` 결과와 같았다.

1. **semi_in_subquery** — IN (서브쿼리) → 세미 조인

```sql
SELECT t.och_no, t.och_name FROM kr_nms.och_trail t WHERE t.och_no IN (SELECT r.och_no FROM kr_nms.och_route r WHERE r.cable_ref = 'L00000001') ORDER BY t.och_no
```

2. **anti_not_exists** — NOT EXISTS → 안티 조인

```sql
SELECT count(*) FROM kr_nms.och_trail t WHERE NOT EXISTS (SELECT 1 FROM kr_nms.och_route r WHERE r.och_no = t.och_no AND r.path_role = 'P')
```

3. **semi_then_join** — 세미 조인 뒤 일반 JOIN + GROUP BY + LIMIT

```sql
SELECT t.ring_name, count(*) FROM kr_nms.och_trail t JOIN kr_nms.ne n ON n.ne_id = t.a_ne_id WHERE EXISTS (SELECT 1 FROM kr_nms.och_route r WHERE r.och_no = t.och_no AND r.path_role = 'W') GROUP BY t.ring_name ORDER BY 2 DESC, 1 LIMIT 5
```

4. **left_join_null_side** — LEFT JOIN 의 NULL 쪽 조건

```sql
SELECT t.och_no, r.hop_seq FROM kr_nms.och_trail t LEFT JOIN kr_nms.och_route r ON r.och_no = t.och_no AND r.path_role = 'X' WHERE t.och_no < 20 ORDER BY 1, 2
```

5. **arith_case_group** — 산술·CASE 를 담은 집계

```sql
SELECT l."LYR_CD", sum(l."CORE_CNT" - l."USE_CORE_CNT") AS spare, sum(CASE WHEN l."RIVER_CROSS_YN" = 'Y' THEN 1 ELSE 0 END) AS river, count(*) FROM kr_gis.tb_cbl_line l JOIN kr_gis.tb_node n ON n."NODE_SN" = l."A_NODE_SN" GROUP BY l."LYR_CD" ORDER BY 1
```

6. **case_null_else** — ELSE 없는 CASE(NULL)·곱셈

```sql
SELECT l."CBL_SN", CASE WHEN l."BRDG_NM" IS NULL THEN 'none' END AS b, l."CORE_CNT" * 2 AS c2 FROM kr_gis.tb_cbl_line l JOIN kr_gis.tb_node n ON n."NODE_SN" = l."A_NODE_SN" WHERE l."CBL_SN" < 50 ORDER BY 1
```

7. **text_order_limit** — 문자열 정렬 + LIMIT

```sql
SELECT n."NODE_NM", l."CBL_SN" FROM kr_gis.tb_cbl_line l JOIN kr_gis.tb_node n ON n."NODE_SN" = l."A_NODE_SN" ORDER BY n."NODE_NM" DESC, l."CBL_SN" LIMIT 15
```

8. **text_order_limit_wrapped** — Studio 처럼 바깥 LIMIT 으로 감싼 정렬·집계

```sql
SELECT * FROM (SELECT n."NODE_NM", count(*) AS c FROM kr_gis.tb_cbl_line l JOIN kr_gis.tb_node n ON n."NODE_SN" = l."A_NODE_SN" GROUP BY n."NODE_NM" ORDER BY n."NODE_NM" LIMIT 20) q LIMIT 1000
```

9. **int_text_cast_join** — 정수→문자열 형변환 조인

```sql
SELECT count(*), count(DISTINCT o.tkt_sn) FROM kr_tts.trbl_affected_obj o JOIN kr_gis.tb_cbl_line l ON CAST(l."CBL_SN" AS TEXT) = o.obj_ref WHERE o.obj_div = 'CB'
```

10. **offset_limit_join** — OFFSET + LIMIT

```sql
SELECT t.och_no, r.hop_seq FROM kr_nms.och_trail t JOIN kr_nms.och_route r ON r.och_no = t.och_no ORDER BY t.och_no, r.hop_seq, r.path_role LIMIT 7 OFFSET 5
```

## 5. 데이터 전제 확인 질의

같은 뜻으로 다시 쓸 수 있는지 판단하려고 운영 DB 에서 실행한 질의다. 2026-12-03 에 다시 실행해도 결과가 같았다(4개 합계 9.1초).

```sql
SELECT count(*) FROM kr_oss.svc_path_hop WHERE svc_no IS NULL;    -- 0 : NOT IN → NOT EXISTS 가 같은 뜻
SELECT count(*) FROM kr_nms.och_route WHERE och_no IS NULL;       -- 0 : 같은 이유
SELECT count(*), count(*) FILTER (WHERE obj_ref !~ '^[0-9]+$')
  FROM kr_tts.trbl_affected_obj WHERE obj_div = 'CB';             -- 50227 | 0 : 모두 정수 표기
SELECT count(*) FROM (SELECT "siteCode" FROM kr_ran.bts
  GROUP BY "siteCode" HAVING count(DISTINCT "sidoName") > 1) x;   -- 0 : 사이트마다 시도 하나
```
