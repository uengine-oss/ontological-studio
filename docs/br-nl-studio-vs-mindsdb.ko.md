# 통신장애_br — 같은 자연어 질문, Studio vs MindsDB

같은 자연어 질문 11개를 **Studio 질의 에이전트**(Ontological DB)와 **MindsDB 에이전트**에 보내 비교했다.
비교 항목은 각자 만든 SQL, 단계별 소요시간, 답이다. 측정일 2026-12-03, 원천은 같은 Databricks 웨어하우스(`telecom_kr_100m`)다.
Studio 쪽 상세는 [자연어 질문별 생성 질의](br-natural-language-queries.ko.md)에, 질문 원문과 쿼리 대조표는 [질문과 사용된 쿼리](br-nl-questions-and-queries.ko.md)에 있다.

## 0. 조건

| | Studio | MindsDB 26.1.0 |
|---|---|---|
| LLM | claude-opus-5-5 (Claude CLI) | claude-opus-5-5 (Anthropic API) |
| 볼 수 있는 테이블 | 온톨로지 바인딩 16개 + 클래스·관계·열 설명 | 같은 16개 테이블(`data.tables`), 설명 없음 |
| 실행 경로 | 에이전트 → `ontology_query_datasource_sql` → PostgreSQL + databricks_fdw | 에이전트(pydantic-ai) → MindsDB SQL → databricks 핸들러 |
| 답 형식 | 한국어 설명 + 표 + 근거 | 마지막 SQL 의 결과 표(설명 없음, text 모드) |
| 질문마다 | 새 대화 | 같은 에이전트, 대화 이력 없음 |

MindsDB 를 Claude 로 돌리려고 측정용 컨테이너(`robo-mindsdb`)에 두 가지를 고쳤다(백업 `.bak-20261203`).
1. **pydantic-ai 1.77:** 출력 도구를 쓸 때 `tool_choice: any` 를 강제한다. claude-opus-5-5·sonnet-5-5 는 이를 거부(400)하므로, 이 두 모델일 때는 `auto` 를 보내게 했다.
2. **MindsDB `sql_toolkit`:** Databricks 핸들러는 테이블 목록 열 이름을 대문자(`TABLE_NAME`)로 준다. 에이전트는 소문자 `table_name` 을 찾고, 없으면 첫 열(스키마 이름)을 테이블로 착각한다. 그래서 「No tables found」로 에이전트를 만들 수 없었다(MindsDB 결함). 열 이름을 소문자로 맞추게 했다.
   - 실행 코드는 `/mindsdb/mindsdb` 쪽 사본이다. `/venv` 쪽 사본은 바이트코드 검사를 하지 않는 `.pyc` 라 고쳐도 반영되지 않았다.

## 1. 요약 (초)

| # | 질문 | Studio 총시간 | Studio SQL (건·합계) | MindsDB 총시간 | MindsDB SQL (건·합계) | MindsDB 카탈로그·계획 | 답 |
|---|---|---|---|---|---|---|---|
| 1 | CBL_SN 1번 백본이 끊기면 영향받는 서비스는 몇 회선인가… | **41.0** | 2건(0 오류) · 9.8 | **38.9** | 2건(0 오류) · 1.6 | 13.8 + 12.3 | 같음 |
| 2 | 특정 광케이블(CBL_SN)이 끊기면 그 케이블을 지나는 서비… | **31.3** | 2건(0 오류) · 5.7 | **39.2** | 2건(0 오류) · 1.6 | 14.0 + 10.2 | 같음 |
| 3 | CBL_SN 1번 백본이 끊길 때 우회 경로로 사용 할 수 있… | **161.1** | 6건(3 오류) · 119.4 | **70.1** | 3건(0 오류) · 2.3 | 13.8 + 19.8 | **해석이 다름** |
| 4 | 장애 티켓에 영향 객체로 가장 자주 오른 케이블 상위 10개는… | **34.4** | 3건(0 오류) · 7.8 | **50.6** | 2건(0 오류) · 11.5 | 17.0 + 9.4 | 같음 |
| 5 | 2026년 10월 장애 티켓의 원인구분(cause_div)별 … | **22.7** | 1건(0 오류) · 4.3 | **31.4** | 2건(0 오류) · 1.0 | 14.0 + 4.6 | 거의 같음 |
| 6 | 2026년 10월 영향받은 서비스 회선 수가 가장 많았던 장애… | **41.7** | 2건(0 오류) · 7.0 | **33.4** | 1건(0 오류) · 0.8 | 17.4 + 5.1 | **다름** |
| 7 | 맨홀 MH-SEL01-000716을 지나는 광케이블은 어떤 것… | **35.1** | 1건(0 오류) · 2.9 | **44.1** | 2건(0 오류) · 1.8 | 15.9 + 10.1 | 같음 |
| 8 | 시도별로 기지국백홀 회선 중 보호절체가 없는 회선의 비율은 어… | **35.6** | 2건(0 오류) · 9.7 | **50.5** | 2건(0 오류) · 13.4 | 14.5 + 8.5 | 같음 |
| 9 | CBL_SN 1, 996, 8067, 96367~96371, … | **162.4** | 5건(1 오류) · 115.5 | **70.4** | 3건(1 오류) · 2.7 | 13.8 + 11.4 | 같음 |
| 10 | 제주 메트로 링의 케이블 67이 끊기면, 장비 JJU01-00… | **170.8** | 4건(1 오류) · 115.7 | **63.4** | 3건(0 오류) · 1.5 | 17.9 + 13.1 | 같음(방식 다름) |
| 11 | 백본 케이블 3번(서대문구센터국사2 ↔ 중구센터국사, 노드 2… | **59.0** | 6건(1 오류) · 18.4 | **53.8** | 2건(0 오류) · 1.4 | 15.1 + 10.3 | 같음(방식 다름) |
| | **합계** | **795** | | **546** | | | |

- MindsDB 의 「카탈로그」는 질문마다 16개 테이블의 열 정보와 표본을 다시 모으는 단계다(13.8~17.9초). 「계획」은 LLM 이 실행 계획을 세우는 단계다(4.6~19.8초).
- Studio 의 SQL 외 시간은 스키마 도구 호출과 LLM 추론(5~9회)이다.

## 2. 시간 차이의 원인 — 같은 SQL 을 서로 바꿔 실행

에이전트가 만든 SQL 을 상대 엔진에서도 실행했다(2026-12-03, 1회).

| SQL | 원래 시간 | MindsDB 에서 | Ontological DB 에서 |
|---|---|---|---|
| Studio h1 SQL4 | Studio 50.45s | 2.0초, 11행 | 53.27초, 11행 |
| Studio g03 SQL1 | Studio 25.32s | 1.08초, 0행 **← 오답(0행)** | 15.87초, 500행 |
| Studio g03 SQL3 | Studio 32.11s | 오류: The SQL statement cannot be parsed - WITH w AS (SELECT DISTI… | 4.13초, 1행 |
| MindsDB h1 final | MindsDB 1.09s | 1.06초, 27행 | 76.96초, 27행 |
| MindsDB g02 final | MindsDB 0.95s | 1.94초, 4행 | 17.7초, 4행 |
| MindsDB g08 final | MindsDB 12.9s | 14.27초, 17행 | (정규화 실패로 미측정) |

- **MindsDB 는 테이블이 모두 같은 데이터소스(같은 Databricks)에 있으면 SQL 전체를 Databricks 로 넘긴다.** CTE·`DISTINCT` 서브쿼리·윈도 함수가 있어도 1~2초다.
  데이터소스를 넘나들 때만(4번 `kr_tts`×`kr_gis`, 8번 `kr_oss`×`kr_ran`) 테이블별로 가져와 DuckDB 에서 조인해 11~14초가 걸렸다.
- **Ontological DB 는 FDW 가 넘길 수 있는 모양만 넘긴다.** 그래서 CTE 집계 뒤 조인, `DISTINCT` 서브쿼리 조인, `NOT IN` 이 있으면 테이블을 따로 받아 로컬에서 처리한다(16~77초).
  같은 서버 안의 JOIN·세미/안티 조인·GROUP BY 는 넘어가지만, 에이전트가 쓰는 SQL 은 더 다양하다.
- **대신 MindsDB 는 정확성 문제가 있다.**
  - Studio 의 우회 케이블 SQL(CTE + `NOT IN (SELECT … FROM CTE)`)을 MindsDB 에서 실행하면 **오류 없이 0행**이 나온다. Ontological DB 는 500행(LIMIT 상한까지, Studio 답의 우회 케이블 18,248개와 맞음)이다.
  - CTE 3개짜리 SQL 은 파싱하지 못한다.
  - 행동 SQL 비교([§4](mindsdb-vs-ontological-query.ko.md))에서도 4개가 파싱 불가, 1개가 오답이었다.
  - 다만 MindsDB 에이전트는 자기가 만든 SQL 이 파싱·실행되도록 고쳐 쓰므로(h1 에서 1회 재작성), 이번 11개 질문의 답에는 영향이 없었다.

## 3. 관찰

1. **총 응답시간은 MindsDB 가 짧다(합계 Studio 795초, MindsDB 546초).** 차이는 SQL 실행에서 난다. Studio 가 오래 걸린 3개 질문(우회·다중 단절·제주 경로)은 SQL 만 115~119초였고, MindsDB 는 1~2초였다.
   빠른 질문끼리는 비슷하거나 Studio 가 짧다. MindsDB 는 질문마다 카탈로그(약 15초)와 계획(약 10초)에 25초 안팎을 쓴다.
2. **경로 질문을 푸는 방식이 다르다.** 「끊기면 가장 짧은 우회 경로」를 Studio 는 재귀 CTE 로 DB 에서 계산했다.
   MindsDB 는 케이블 목록(50~500행)을 받아 LLM 이 머릿속으로 경로를 찾고, 마지막 SQL 은 고른 케이블 번호를 `CASE` 로 나열할 뿐이다. 이번에는 답이 같았다.
   그러나 그래프가 커지면(케이블 수천 개) MindsDB 방식은 검증할 수 없는 추론이 된다.
3. **답의 질이 다르다.** Studio 는 동률(6번 300회선 361건), 데이터 상한, 보호방식의 의미를 설명하고 근거를 붙인다.
   MindsDB 는 마지막 SQL 의 표만 돌려준다. 6번은 동률을 무시한 임의의 10건이다. 3번은 질문을 행동 정의와 다르게 해석했다.
4. **Ontological DB 개선 방향:** 문장의 모든 외부 테이블이 같은 Databricks 서버면 문장 전체(CTE·서브쿼리 포함)를 원격 SQL 로 바꿔 넘긴다. MindsDB 가 하는 방식이다.
   그러면 에이전트 SQL 도 1~2초대가 된다. FDW 의 경로 단위 넘김으로는 CTE·`DISTINCT` 서브쿼리·윈도 함수를 다 덮기 어렵다.

## 4. 질문별 SQL

### 1. CBL_SN 1번 백본이 끊기면 영향받는 서비스는 몇 회선인가?

**답 비교:** 같음 — 총 247,445회선. Studio 는 보호방식별, MindsDB 는 회선상태×보호여부별로 나눔

#### Studio — 총 41.0초, SQL 2건

<details><summary>SQL 1 — 7.82초 · 6행</summary>

```sql
SELECT c.prot_yn, c.prot_mthd, COUNT(DISTINCT c.svc_no) AS circuit_cnt FROM kr_oss.svc_path_hop h JOIN kr_oss.svc_circuit c ON c.svc_no = h.svc_no WHERE h.cbl_sn = 1 AND h.path_div = 'W' GROUP BY ROLLUP(c.prot_yn, c.prot_mthd) ORDER BY c.prot_yn, c.prot_mthd
```
</details>

<details><summary>SQL 2 — 9.14초 · 1행</summary>

```sql
SELECT "CBL_SN", "CBL_NM", "LYR_CD", "RING_NM", "USE_YN" FROM kr_gis.tb_cbl_line WHERE "CBL_SN" = 1
```
</details>

#### MindsDB — 총 38.9초 (카탈로그 13.8, 계획 12.3), SQL 2건

<details><summary>실행 계획(LLM)</summary>

```text
Data sources: kr_oss.svc_path_hop (main table; each hop of a service path with its cbl_sn, linking cables to services), kr_oss.svc_circuit (service details: prot_yn, svc_stat_cd, w_path_cbl), kr_gis.tb_cbl_line (only to confirm CBL_SN 1 is the backbone cable '종로구센터국사-서대문구센터국사2 백본').

Step 1: Confirm CBL_SN = 1 exists in kr_gis.tb_cbl_line. In kr_oss.svc_path_hop, look at rows with cbl_sn = 1 and list the distinct path_div values (e.g. W = working, P = protection).

Step 2: Count distinct svc_no in kr_oss.svc_path_hop where cbl_sn = 1, split by path_div. The main answer is the number of distinct services whose working path (W) uses cable 1. As a check, join to kr_oss.svc_circuit on svc_no and break the count down by svc_stat_cd and prot_yn, to see how many services are in use and how many are protected and could switch over. If svc_path_hop returns nothing, fall back to matching 1 as a whole token in kr_oss.svc_circuit.w_path_cbl, so values like 10 or 793383 are not counted by mistake.

Step 3: Report the total number of distinct affected circuits, with the breakdown: working vs protection path, and in-use vs suspended services.

Estimated steps: 3
```
</details>

<details><summary>SQL 1 (탐색) — 0.78초 · 성공</summary>

```sql
SELECT h.path_div, COUNT(DISTINCT h.svc_no) AS svc_cnt, COUNT(*) AS hop_rows FROM kr_oss.svc_path_hop h WHERE h.cbl_sn = 1 GROUP BY h.path_div
```
</details>

<details><summary>SQL 2 (최종) — 0.87초 · 성공</summary>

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

**답 비교:** 같음 — B 143,896 · P 20,359 · G 12,296 · S 12,067 (합 188,618)

#### Studio — 총 31.3초, SQL 2건

<details><summary>SQL 1 — 3.29초 · 8행</summary>

```sql
SELECT c.prot_yn, c.sla_grade, COUNT(DISTINCT c.svc_no) AS circuits,
       COUNT(DISTINCT CASE WHEN h.path_div='W' THEN c.svc_no END) AS on_working,
       COUNT(DISTINCT CASE WHEN h.path_div='P' THEN c.svc_no END) AS on_protect
FROM kr_oss.svc_path_hop h JOIN kr_oss.svc_circuit c ON c.svc_no = h.svc_no
WHERE h.cbl_sn = 1
GROUP BY c.prot_yn, c.sla_grade
ORDER BY c.prot_yn, c.sla_grade
```
</details>

<details><summary>SQL 2 — 2.38초 · 3행</summary>

```sql
SELECT c.svc_stat_cd, COUNT(DISTINCT c.svc_no) AS circuits
FROM kr_oss.svc_path_hop h JOIN kr_oss.svc_circuit c ON c.svc_no = h.svc_no
WHERE h.cbl_sn = 1 AND c.prot_yn = false
GROUP BY c.svc_stat_cd
```
</details>

#### MindsDB — 총 39.2초 (카탈로그 14.0, 계획 10.2), SQL 2건

<details><summary>실행 계획(LLM)</summary>

```text
Data sources:
- kr_oss.svc_path_hop: lists the cable hops each service runs over. cbl_sn links to CBL_SN, and path_div marks the path type (W = working).
- kr_oss.svc_circuit: service details, including svc_no, prot_yn, sla_grade and svc_stat_cd.
- kr_gis.tb_cbl_line (optional): confirms that CBL_SN = 1 exists, giving its name and route.

Step 1 (exploration): In kr_oss.svc_path_hop, filter to cbl_sn = 1. Count the rows and the distinct svc_no values, and list the distinct path_div values. This shows whether services cross the cable on the working path (W), the protection path, or both. If no rows come back, use kr_oss.svc_circuit.w_path_cbl as a fallback. It is a text array like "[793383 3877 956]", so match 1 as a whole token, not a substring.

Step 2 (final query): Build the set of distinct svc_no values from kr_oss.svc_path_hop where cbl_sn = 1. Use only the working path (path_div = 'W') so we count services that actually go down when the cable is cut. Join this set to kr_oss.svc_circuit on svc_no. Keep only rows where prot_yn is false (stored as tinyint, so prot_yn = 0). Optionally also exclude services that are not active by checking svc_stat_cd (for example, keep only '사용중', meaning "in use"), and say which choice was made.
- Group by sla_grade and count distinct svc_no in each grade.
- Add the overall total, either with a ROLLUP or by summing the grade counts.
- For context, it can also help to report the total number of services crossing the cable, including protecte
```
</details>

<details><summary>SQL 1 (탐색) — 0.67초 · 성공</summary>

```sql
SELECT path_div, COUNT(*) AS hop_rows, COUNT(DISTINCT svc_no) AS svc_cnt FROM kr_oss.svc_path_hop WHERE cbl_sn = 1 GROUP BY path_div
```
</details>

<details><summary>SQL 2 (최종) — 0.95초 · 성공</summary>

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

**답 비교:** **해석이 다름** — Studio: 회선의 예비(P) 경로가 쓰는 케이블(행동 정의와 같음, 58,827회선·18,248케이블). MindsDB: 백본 링에서 돌아가는 케이블 경로 후보(2·7·6·4 / 43~46)를 LLM 이 골라 나열

#### Studio — 총 161.1초, SQL 6건

<details><summary>SQL 1 — 25.32초 · 500행</summary>

```sql
WITH w AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn=1),
pbad AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='P' AND cbl_sn=1),
ok AS (SELECT svc_no FROM w WHERE svc_no NOT IN (SELECT svc_no FROM pbad))
SELECT h.cbl_sn AS bypass_cbl_sn, COUNT(DISTINCT h.svc_no) AS protected_circuit_cnt
FROM kr_oss.svc_path_hop h JOIN ok ON ok.svc_no=h.svc_no
WHERE h.path_div='P' AND h.cbl_sn IS NOT NULL AND h.cbl_sn<>1
GROUP BY h.cbl_sn ORDER BY protected_circuit_cnt DESC
```
</details>

<details><summary>SQL 2 — 83.02초 · 오류</summary>

오류: 데이터소스 실행 서비스에 연결할 수 없습니다: timed out

```sql
WITH w AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn=1)
SELECT c.prot_yn, c.prot_mthd,
 COUNT(*) AS circuit_cnt,
 SUM(CASE WHEN EXISTS (SELECT 1 FROM kr_oss.svc_path_hop p WHERE p.svc_no=c.svc_no AND p.path_div='P') THEN 1 ELSE 0 END) AS has_p_path,
 SUM(CASE WHEN EXISTS (SELECT 1 FROM kr_oss.svc_path_hop p WHERE p.svc_no=c.svc_no AND p.path_div='P' AND p.cbl_sn=1) THEN 1 ELSE 0 END) AS p_uses_cbl1
FROM kr_oss.svc_circuit c JOIN w ON w.svc_no=c.svc_no
GROUP BY c.prot_yn, c.prot_mthd
```
</details>

<details><summary>SQL 3 — 32.11초 · 1행</summary>

```sql
WITH w AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn=1),
p AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='P'),
pbad AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='P' AND cbl_sn=1)
SELECT (SELECT COUNT(*) FROM w) AS w_circuits,
 (SELECT COUNT(*) FROM w JOIN p USING (svc_no)) AS with_p_path,
 (SELECT COUNT(*) FROM w JOIN pbad USING (svc_no)) AS p_also_on_cbl1,
 (SELECT COUNT(DISTINCT h.cbl_sn) FROM kr_oss.svc_path_hop h JOIN w USING (svc_no) WHERE h.path_div='P' AND h.cbl_sn<>1 AND h.svc_no NOT IN (SELECT svc_no FROM pbad)) AS bypass_cable_cnt
```
</details>

<details><summary>SQL 4 — 32.45초 · 성공</summary>

```sql
SELECT CBL_SN, CBL_NM, LYR_CD, RING_NM, A_NE_NM, Z_NE_NM, CAPA_CD, CORE_CNT, USE_CORE_CNT, USE_YN FROM kr_gis.tb_cbl_line WHERE CBL_SN IN (1,71,114,116,84,105,102,99,95,80,112) ORDER BY CBL_SN
```
</details>

<details><summary>SQL 5 — 0.08초 · 오류</summary>

오류: 온톨로지에 바인딩되지 않은 테이블을 참조합니다: och_route. 허용 테이블: bts, ip_link, kr_gis.tb_cbl_duct, kr_gis.tb_cbl_line, kr_gis.tb_cbl_route_pt, kr_gis.tb_duct_sect, kr_gis.tb_node, kr_nms.och_route, kr_nms.och_trail, kr_

```sql
WITH w AS (SELECT DISTINCT och_no FROM kr_nms.och_route WHERE path_role='W' AND cable_ref='L00000001'),
pbad AS (SELECT DISTINCT och_no FROM kr_nms.och_route WHERE path_role='P' AND cable_ref='L00000001')
SELECT r.och_no, COUNT(*) AS p_hop_cnt, STRING_AGG(r.cable_ref, ' > ' ORDER BY r.hop_seq) AS p_route_cables
FROM kr_nms.och_route r JOIN w USING (och_no)
WHERE r.path_role='P' AND r.och_no NOT IN (SELECT och_no FROM pbad)
GROUP BY r.och_no ORDER BY r.och_no
```
</details>

<details><summary>SQL 6 — 0.24초 · 오류</summary>

오류: 온톨로지에 바인딩되지 않은 테이블을 참조합니다: och_route. 허용 테이블: bts, ip_link, kr_gis.tb_cbl_duct, kr_gis.tb_cbl_line, kr_gis.tb_cbl_route_pt, kr_gis.tb_duct_sect, kr_gis.tb_node, kr_nms.och_route, kr_nms.och_trail, kr_

```sql
SELECT r.och_no, COUNT(*) AS p_hop_cnt, STRING_AGG(r.cable_ref, ' > ' ORDER BY r.hop_seq) AS p_route_cables
FROM kr_nms.och_route r
WHERE r.path_role='P'
 AND r.och_no IN (SELECT w.och_no FROM kr_nms.och_route w WHERE w.path_role='W' AND w.cable_ref='L00000001')
 AND r.och_no NOT IN (SELECT b.och_no FROM kr_nms.och_route b WHERE b.path_role='P' AND b.cable_ref='L00000001')
GROUP BY r.och_no ORDER BY r.och_no
```
</details>

#### MindsDB — 총 70.1초 (카탈로그 13.8, 계획 19.8), SQL 3건

<details><summary>실행 계획(LLM)</summary>

```text
Goal: find backbone cables that can carry traffic between the two end nodes of CBL_SN 1 if that cable is cut, and check that the detour is physically separate from CBL_SN 1.

Step 1: Get the details of CBL_SN 1 from kr_gis.tb_cbl_line: A_NODE_SN, Z_NODE_SN, RING_NM, LYR_CD, CORE_CNT, USE_CORE_CNT, CAPA_CD and USE_YN. The sample shows node 1 (종로구센터국사) to node 2 (서대문구센터국사2) on KR-BACKBONE-RING. Join kr_gis.tb_node to get the node names.

Step 2: Pull every active backbone cable from kr_gis.tb_cbl_line where LYR_CD='BB' and USE_YN='Y', excluding CBL_SN 1. Keep CBL_SN, CBL_NM, RING_NM, A_NODE_SN, Z_NODE_SN, ROUTE_LEN_M, CORE_CNT, USE_CORE_CNT and CAPA_CD. The backbone set should be small, so this list is the graph to search.

Step 3: Find the detour paths in that list.
(a) Direct parallel cables: cables that connect node 1 and node 2 in either direction.
(b) Two-hop paths: a cable from node 1 to some node X plus a cable from X to node 2, in either direction.
(c) If neither exists, follow the rest of the KR-BACKBONE-RING (and the KR-BACKBONE-MESH links) the other way around, joining cables node by node until the path reaches node 2.
For each candidate, report the spare cores (CORE_CNT minus USE_CORE_CNT), the total route length and the capacity.

Step 4 (optional): Check physical diversity. Join kr_gis.tb_cbl_duct to kr_gis.tb_duct_sect to see whether any candidate cable shares a DUCT_SN or SRLG_NO with CBL_SN 1. A cable that shares one would fail with CBL_SN 1, so drop it or flag
```
</details>

<details><summary>SQL 1 (탐색) — 0.94초 · 성공</summary>

```sql
SELECT l.CBL_SN, l.CBL_NM, l.LYR_CD, l.RING_NM, l.A_NODE_SN, a.NODE_NM AS a_node_nm, l.Z_NODE_SN, z.NODE_NM AS z_node_nm, l.ROUTE_LEN_M, l.CORE_CNT, l.USE_CORE_CNT, l.CAPA_CD, l.USE_YN FROM kr_gis.tb_cbl_line l LEFT JOIN kr_gis.tb_node a ON a.NODE_SN = l.A_NODE_SN LEFT JOIN kr_gis.tb_node z ON z.NODE_SN = l.Z_NODE_SN WHERE l.CBL_SN = 1
```
</details>

<details><summary>SQL 2 (탐색) — 0.49초 · 성공</summary>

```sql
SELECT l.CBL_SN, l.CBL_NM, l.RING_NM, l.A_NODE_SN, l.Z_NODE_SN, l.ROUTE_LEN_M, l.CORE_CNT, l.USE_CORE_CNT, (l.CORE_CNT - l.USE_CORE_CNT) AS spare_core, l.CAPA_CD FROM kr_gis.tb_cbl_line l WHERE l.LYR_CD = 'BB' AND l.USE_YN = 'Y' AND l.CBL_SN <> 1 ORDER BY l.CBL_SN
```
</details>

<details><summary>SQL 3 (최종) — 0.89초 · 성공</summary>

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

**답 비교:** 같음 — 4건 2개(256729·393513), 3건 34개. 동률 안 순서도 CBL_SN 순으로 같음

#### Studio — 총 34.4초, SQL 3건

<details><summary>SQL 1 — 3.98초 · 20행</summary>

```sql
SELECT obj_ref, COUNT(DISTINCT tkt_sn) AS ticket_cnt, COUNT(*) AS obj_rows FROM kr_tts.trbl_affected_obj WHERE obj_div = 'CB' GROUP BY obj_ref ORDER BY ticket_cnt DESC, CAST(obj_ref AS INTEGER)
```
</details>

<details><summary>SQL 2 — 2.45초 · 4행</summary>

```sql
SELECT ticket_cnt, COUNT(*) AS cable_cnt FROM (SELECT obj_ref, COUNT(DISTINCT tkt_sn) AS ticket_cnt FROM kr_tts.trbl_affected_obj WHERE obj_div = 'CB' GROUP BY obj_ref) t GROUP BY ticket_cnt ORDER BY ticket_cnt DESC
```
</details>

<details><summary>SQL 3 — 2.82초 · 10행</summary>

```sql
SELECT "CBL_SN", "CBL_NM", "LYR_CD", "INSTL_YMD", "RIVER_CROSS_YN", "BRDG_NM" FROM kr_gis.tb_cbl_line WHERE "CBL_SN" IN (256729,393513,21512,85303,136342,139897,144653,191804,217366,236073) ORDER BY "CBL_SN"
```
</details>

#### MindsDB — 총 50.6초 (카탈로그 17.0, 계획 9.4), SQL 2건

<details><summary>실행 계획(LLM)</summary>

```text
Data sources:
- kr_tts.trbl_affected_obj: holds the objects affected by each trouble ticket. A row with obj_div='CB' is a cable, and its obj_ref is a numeric CBL_SN stored as text, e.g. '558906'.
- kr_gis.tb_cbl_line: the cable master table. It has CBL_SN, CBL_NM, INSTL_YMD (install date) and RIVER_CROSS_YN (river crossing flag).

Step 1 (exploration): Check the distinct obj_div values in kr_tts.trbl_affected_obj and confirm that 'CB' means cable. Also check whether CB obj_ref values are always numeric CBL_SN values or sometimes use the 'L00…' cable ref format.

Step 2 (final query): Filter kr_tts.trbl_affected_obj to obj_div='CB'. Group by obj_ref and count the distinct tkt_sn values (the number of tickets each cable appears in). Order by that count descending and keep the top 10.
- Join the result to kr_gis.tb_cbl_line on CBL_SN = CAST(obj_ref AS integer), or compare both as text. Use a LEFT JOIN so cables that are missing from the master table still appear.
- Return the cable number, CBL_NM, ticket count, INSTL_YMD and RIVER_CROSS_YN.
- Optionally format INSTL_YMD (YYYYMMDD) as a date.
- If MindsDB can't join across the two databases in one step, run the top-10 aggregation first. Then look up the 10 CBL_SN values in kr_gis.tb_cbl_line with an IN list.

Step 3: Present the results in a table.

Estimated steps: 3
```
</details>

<details><summary>SQL 1 (탐색) — 0.48초 · 성공</summary>

```sql
SELECT obj_div, COUNT(*) AS cnt, MIN(obj_ref) AS min_ref, MAX(obj_ref) AS max_ref FROM kr_tts.trbl_affected_obj GROUP BY obj_div
```
</details>

<details><summary>SQL 2 (최종) — 10.97초 · 성공</summary>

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

**답 비교:** 거의 같음 — 국사 97.5분 최장으로 같음. 선로 평균 70.2분(Studio, 초 단위) vs 70.0분(MindsDB, TIMESTAMPDIFF 분 단위 절사). 기간 경계: Studio 는 KST, MindsDB 는 문자열 비교(Databricks 세션 시간대 UTC)

#### Studio — 총 22.7초, SQL 1건

<details><summary>SQL 1 — 4.33초 · 3행</summary>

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
</details>

#### MindsDB — 총 31.4초 (카탈로그 14.0, 계획 4.6), SQL 2건

<details><summary>실행 계획(LLM)</summary>

```text
Data source: kr_tts.trbl_ticket (columns cause_div, occur_dt, recov_dt).

Step 1: Look at the distinct cause_div values in kr_tts.trbl_ticket for tickets with occur_dt in October 2026 (from 2026-10-01 up to, but not including, 2026-11-01). For each value, also count the tickets and check how many have a NULL recov_dt, so we know which tickets can't be used to calculate recovery time.

Step 2: Write the final query. Keep October 2026 tickets where recov_dt is not null and is later than or equal to occur_dt. Group by cause_div. For each group, return the ticket count and the average recovery time in minutes (TIMESTAMPDIFF in minutes between occur_dt and recov_dt), and also convert that average to hours. Sort by average recovery time, longest first. The first row is the cause with the longest average recovery time.

Final answer: list the average recovery time for each cause_div (장비, 선로, etc.) and name the slowest cause.

Estimated steps: 2
```
</details>

<details><summary>SQL 1 (탐색) — 0.48초 · 성공</summary>

```sql
SELECT cause_div, COUNT(*) AS tkt_cnt, SUM(CASE WHEN recov_dt IS NULL THEN 1 ELSE 0 END) AS null_recov_cnt FROM kr_tts.trbl_ticket WHERE occur_dt >= '2026-10-01' AND occur_dt < '2026-11-01' GROUP BY cause_div ORDER BY tkt_cnt DESC
```
</details>

<details><summary>SQL 2 (최종) — 0.56초 · 성공</summary>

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

**답 비교:** **다름** — 300회선 동률 티켓이 361건. Studio 는 동률을 알리고 지속시간 순으로 10건, MindsDB 는 동률 처리 없이 임의 10건(발생시각 UTC 표시)

#### Studio — 총 41.7초, SQL 2건

<details><summary>SQL 1 — 4.64초 · 성공</summary>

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
</details>

<details><summary>SQL 2 — 2.31초 · 7행</summary>

```sql
WITH t AS (
  SELECT tk.tkt_sn, tk.trbl_ty_nm, tk.cause_div, COUNT(DISTINCT si.svc_no) AS c
  FROM kr_tts.trbl_ticket tk JOIN kr_tts.trbl_svc_impact si ON si.tkt_sn = tk.tkt_sn
  WHERE tk.occur_dt >= TIMESTAMPTZ '2026-10-01 00:00:00+09' AND tk.occur_dt < TIMESTAMPTZ '2026-11-01 00:00:00+09'
  GROUP BY tk.tkt_sn, tk.trbl_ty_nm, tk.cause_div HAVING COUNT(DISTINCT si.svc_no) >= 300)
SELECT trbl_ty_nm, cause_div, COUNT(*) AS ticket_cnt FROM t GROUP BY trbl_ty_nm, cause_div ORDER BY ticket_cnt DESC
```
</details>

#### MindsDB — 총 33.4초 (카탈로그 17.4, 계획 5.1), SQL 1건

<details><summary>실행 계획(LLM)</summary>

```text
Data sources: kr_tts.trbl_ticket (ticket info: tkt_sn, tkt_no, trbl_ty_nm = 장애유형, cause_div = 원인구분, occur_dt) and kr_tts.trbl_svc_impact (tkt_sn, svc_no = affected service circuits).

Step 1: Build the final query. Join kr_tts.trbl_ticket to kr_tts.trbl_svc_impact on tkt_sn. Keep only tickets whose occur_dt falls in October 2026 (from 2026-10-01 up to, but not including, 2026-11-01). Group by tkt_sn, tkt_no, trbl_ty_nm and cause_div. Count distinct svc_no as the number of affected service circuits. Sort by that count in descending order and return the top 10. Include occur_dt and the count in the output for context.
Step 2: If needed, check that the result looks reasonable. Ties at 10th place are possible, so mention them if they occur. Present a table with ticket number, 장애유형 (fault type), 원인구분 (cause category) and affected circuit count. Optionally, summarize how often each fault type and cause category appears among the top 10.

Estimated steps: 2
```
</details>

<details><summary>SQL 1 (최종) — 0.82초 · 성공</summary>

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

**답 비교:** 같음 — 13개 케이블. MindsDB 는 관로(duct) 경유까지 UNION 으로 더함(결과 동일)

#### Studio — 총 35.1초, SQL 1건

<details><summary>SQL 1 — 2.94초 · 성공</summary>

```sql
SELECT c."CBL_SN", c."CBL_NM", c."LYR_CD", c."RING_NM", c."CORE_CNT", c."USE_CORE_CNT", c."INSTL_YMD", c."USE_YN", p."PT_SEQ", p."FCLTY_NM", p."JC_YN"
FROM kr_gis.tb_cbl_route_pt p JOIN kr_gis.tb_cbl_line c ON c."CBL_SN" = p."CBL_SN"
WHERE p."FCLTY_TY_CD" = 'MH' AND p."FCLTY_NO" = 'MH-SEL01-000716'
ORDER BY c."CBL_SN"
```
</details>

#### MindsDB — 총 44.1초 (카탈로그 15.9, 계획 10.1), SQL 2건

<details><summary>실행 계획(LLM)</summary>

```text
질문: 맨홀 MH-SEL01-000716을 지나는 광케이블 목록 찾기

사용할 데이터:
- kr_gis.tb_manhole: 맨홀이 존재하는지 확인하고 CBL_CNT 값을 대조용으로 확인
- kr_gis.tb_duct_sect: FROM_FCLTY_NO 또는 TO_FCLTY_NO가 이 맨홀인 관로 구간
- kr_gis.tb_cbl_duct: 관로(DUCT_SN)와 케이블(CBL_SN)의 매핑
- kr_gis.tb_cbl_route_pt: 케이블 경로점 중 FCLTY_NO가 이 맨홀인 것 (교차 확인용)
- kr_gis.tb_cbl_line: 케이블 상세 정보 (CBL_NM, LYR_CD, RING_NM, A_NE_NM/Z_NE_NM, CBL_SPEC, CORE_CNT, ROUTE_LEN_M, USE_YN)

단계:
Step 1: kr_gis.tb_manhole에서 MH_NO = 'MH-SEL01-000716'인 행을 조회해 맨홀이 있는지 확인하고 CBL_CNT와 위치를 확인합니다. 같은 단계에서 kr_gis.tb_cbl_route_pt의 FCLTY_NO = 'MH-SEL01-000716'인 행을 조회해 경로점 테이블에 이 맨홀이 나오는지 보고 CBL_SN 목록을 얻습니다.
Step 2: 최종 쿼리로 kr_gis.tb_duct_sect에서 FROM_FCLTY_NO 또는 TO_FCLTY_NO가 이 맨홀인 관로 구간을 찾습니다. 이를 DUCT_SN으로 kr_gis.tb_cbl_duct와 조인해 CBL_SN을 구합니다. 여기에 Step 1의 경로점 CBL_SN을 UNION으로 합치고 중복을 제거합니다. 그 결과를 kr_gis.tb_cbl_line과 CBL_SN으로 조인해 케이블 이름, 계층, 링, A/Z 장비, 규격, 코어 수, 길이, 사용 여부를 가져옵니다. 필요하면 어떤 관로 구간을 지나는지도 함께 표시합니다.
Step 3: 결과 개수를 맨홀의 CBL_CNT와 비교한 뒤, 케이블 목록을 한국어로 정리해 답합니다.

Estimated steps: 3
```
</details>

<details><summary>SQL 1 (탐색) — 0.69초 · 성공</summary>

```sql
SELECT 'manhole' AS src, m.MH_SN AS sn, m.MH_NO AS ref, m.CBL_CNT AS cnt, m.SGG_NM AS info FROM kr_gis.tb_manhole m WHERE m.MH_NO = 'MH-SEL01-000716'
UNION ALL
SELECT 'route_pt' AS src, p.CBL_SN AS sn, p.FCLTY_NO AS ref, p.PT_SEQ AS cnt, p.FCLTY_TY_CD AS info FROM kr_gis.tb_cbl_route_pt p WHERE p.FCLTY_NO = 'MH-SEL01-000716'
```
</details>

<details><summary>SQL 2 (최종) — 1.06초 · 성공</summary>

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

**답 비교:** 같음 — 광주 91.41% … 대전 90.2%, 17개 시도

#### Studio — 총 35.6초, SQL 2건

<details><summary>SQL 1 — 5.3초 · 17행</summary>

```sql
SELECT b."sidoName" AS sido, COUNT(DISTINCT c.svc_no) AS backhaul_cnt, COUNT(DISTINCT CASE WHEN c.prot_yn = false THEN c.svc_no END) AS unprotected_cnt, ROUND(100.0 * COUNT(DISTINCT CASE WHEN c.prot_yn = false THEN c.svc_no END) / COUNT(DISTINCT c.svc_no), 1) AS unprotected_pct FROM kr_oss.svc_circuit c JOIN kr_ran.bts b ON c.a_site_cd = b."siteCode" WHERE c.svc_type_nm = '기지국백홀' GROUP BY b."sidoName" ORDER BY unprotected_pct DESC
```
</details>

<details><summary>SQL 2 — 4.41초 · 1행</summary>

```sql
SELECT COUNT(*) AS total_backhaul, SUM(CASE WHEN prot_yn = false THEN 1 ELSE 0 END) AS unprot, SUM(CASE WHEN prot_yn IS NULL THEN 1 ELSE 0 END) AS null_prot, COUNT(DISTINCT a_site_cd) AS sites FROM kr_oss.svc_circuit WHERE svc_type_nm = '기지국백홀'
```
</details>

#### MindsDB — 총 50.5초 (카탈로그 14.5, 계획 8.5), SQL 2건

<details><summary>실행 계획(LLM)</summary>

```text
Data sources:
- kr_oss.svc_circuit: the circuits. Use svc_type_nm = '기지국백홀' to pick base station backhaul circuits, prot_yn and prot_mthd for protection status, and a_site_cd for the base station site.
- kr_ran.bts: maps a site to its province (sidoName) through siteCode, which matches svc_circuit.a_site_cd. As a fallback, ext_attr.bts_id in svc_circuit can be matched to bts.btsId.

Step 1: Look at the protection columns in kr_oss.svc_circuit, limited to svc_type_nm = '기지국백홀'. Check the distinct combinations of prot_yn and prot_mthd (for example, False with '없음'), and check the distinct values of svc_stat_cd. This tells me how to define "no protection switching": prot_yn = False, or prot_mthd = '없음'. If the two columns disagree, the definition needs to be decided.

Step 2: Check how well the join works. Count how many backhaul circuits find a match when a_site_cd is joined to kr_ran.bts.siteCode. Make sure siteCode is unique in bts so rows are not duplicated; if it is not unique, use DISTINCT siteCode and sidoName. If many circuits do not match, use the bts_id from ext_attr instead.

Step 3: Write the final query. Join the backhaul circuits to bts, group by sidoName, and return for each province:
- the total number of circuits
- the number with no protection (prot_yn false / prot_mthd '없음')
- the ratio as a percentage, rounded, which is the unprotected count divided by the total, times 100

Sort by ratio, highest first. Also report any circuits whose province could not be mat
```
</details>

<details><summary>SQL 1 (탐색) — 0.52초 · 성공</summary>

```sql
SELECT sc.prot_yn, sc.prot_mthd, COUNT(*) AS cnt FROM kr_oss.svc_circuit sc WHERE sc.svc_type_nm = '기지국백홀' GROUP BY sc.prot_yn, sc.prot_mthd ORDER BY cnt DESC
```
</details>

<details><summary>SQL 2 (최종) — 12.9초 · 성공</summary>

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

**답 비교:** 같음 — W+P 동시 단절 15 · 비보호 188,980 · 절체 58,925 (합 247,920)

#### Studio — 총 162.4초, SQL 5건

<details><summary>SQL 1 — 1.38초 · 13행</summary>

```sql
SELECT "CBL_SN", "CBL_NM", "LYR_CD", "RING_NM", "USE_YN" FROM kr_gis.tb_cbl_line WHERE "CBL_SN" IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672) ORDER BY "CBL_SN"
```
</details>

<details><summary>SQL 2 — 60.12초 · 오류</summary>

오류: canceling statement due to statement timeout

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
</details>

<details><summary>SQL 3 — 1.78초 · 2행</summary>

```sql
SELECT path_div, count(*) AS hop_cnt, count(DISTINCT svc_no) AS svc_cnt FROM kr_oss.svc_path_hop WHERE cbl_sn IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672) GROUP BY path_div
```
</details>

<details><summary>SQL 4 — 50.45초 · 11행</summary>

```sql
WITH w AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672)),
p AS (SELECT DISTINCT svc_no FROM kr_oss.svc_path_hop WHERE path_div='P' AND cbl_sn IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672))
SELECT s.svc_type_nm, s.prot_yn, s.prot_mthd, (p.svc_no IS NOT NULL) AS p_also_cut,
       count(*) AS circuit_cnt, sum(s.sub_cnt) AS sub_cnt
FROM w JOIN kr_oss.svc_circuit s ON s.svc_no=w.svc_no LEFT JOIN p ON p.svc_no=w.svc_no
GROUP BY 1,2,3,4 ORDER BY 1,2,3,4
```
</details>

<details><summary>SQL 5 — 1.75초 · 4행</summary>

```sql
SELECT cbl_sn, count(DISTINCT svc_no) AS w_svc_cnt FROM kr_oss.svc_path_hop WHERE path_div='W' AND cbl_sn IN (1,996,8067,96367,96368,96369,96370,96371,96668,96669,96670,96671,96672) GROUP BY cbl_sn ORDER BY cbl_sn
```
</details>

#### MindsDB — 총 70.4초 (카탈로그 13.8, 계획 11.4), SQL 3건

<details><summary>실행 계획(LLM)</summary>

```text
Goal: find the services that would be affected if cables CBL_SN 1, 996, 8067, 96367~96371 and 96668~96672 were cut. That is 13 cables in total.

Data sources:
- kr_gis.tb_cbl_line: cable details such as name, layer and ring.
- kr_oss.svc_path_hop: the cable (cbl_sn) used by each hop of a service path. path_div separates the working path (W) from the protection path (P).
- kr_oss.svc_circuit: service details such as name, type, customer, bandwidth, SLA, protection, status and endpoints. Its w_path_cbl column can be used to cross-check.

Step 1 (exploration): Look up the 13 CBL_SN values in kr_gis.tb_cbl_line to confirm they exist and get their names. In the same step, check the distinct path_div values in kr_oss.svc_path_hop to confirm the working/protection codes.

Step 2: In kr_oss.svc_path_hop, find all hops whose cbl_sn is one of the 13 cables. Group by svc_no and path_div. This shows which services have their working path, protection path, or both running through a cut cable.

Step 3: Join the result to kr_oss.svc_circuit on svc_no. Pull circuit_id, svc_nm, svc_type_nm, cust_nm, bw_kbps, sla_grade, prot_yn, prot_mthd and svc_stat_cd. Then classify the impact:
- Full outage: the service has no protection, or both its working and protection paths are cut.
- Switched to protection: only the working path is cut and the protection path is intact.
- Protection lost only: only the protection path is cut.
Optionally exclude services that are not active (for example, status 일시정지, 
```
</details>

<details><summary>SQL 1 (탐색) — 0.8초 · 성공</summary>

```sql
SELECT h.cbl_sn, h.path_div, COUNT(*) AS hop_cnt, COUNT(DISTINCT h.svc_no) AS svc_cnt
FROM kr_oss.svc_path_hop h
WHERE h.cbl_sn IN (1, 996, 8067, 96367, 96368, 96369, 96370, 96371, 96668, 96669, 96670, 96671, 96672)
GROUP BY h.cbl_sn, h.path_div
ORDER BY h.cbl_sn, h.path_div
```
</details>

<details><summary>SQL 2 (최종) — 0.82초 · 오류</summary>

오류: Error executing SQL query: An error occurred while executing a derived query on the external database during processing of your original SQL query.

Database Details:
- Name: kr_oss
- Type: databricks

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
</details>

<details><summary>SQL 3 (최종) — 1.09초 · 성공</summary>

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

**답 비교:** 같음(방식 다름) — 48→525→524→523→522. Studio 는 재귀 SQL 로 계산, MindsDB 는 케이블 목록을 받아 LLM 이 경로를 추론하고 마지막 SQL 은 고른 케이블을 CASE 로 나열

#### Studio — 총 170.8초, SQL 4건

<details><summary>SQL 1 — 23.32초 · 성공</summary>

```sql
SELECT "CBL_SN","CBL_NM","LYR_CD","RING_NM","A_NODE_SN","Z_NODE_SN","A_NE_NM","Z_NE_NM","ROUTE_LEN_M","CBL_LEN_M","USE_YN" FROM kr_gis.tb_cbl_line WHERE "RING_NM" LIKE '%JJU%' OR "RING_NM" LIKE '%제주%' OR "CBL_SN"=67 OR "A_NE_NM" IN ('JJU01-0000032-RDM01','JJU01-0000488-RDM01') OR "Z_NE_NM" IN ('JJU01-0000032-RDM01','JJU01-0000488-RDM01') ORDER BY "CBL_SN"
```
</details>

<details><summary>SQL 2 — 10.4초 · 3행</summary>

```sql
SELECT "RING_NM", count(*) AS cnt, string_agg("CBL_SN"::text, ',' ORDER BY "CBL_SN") AS cbls FROM kr_gis.tb_cbl_line WHERE "RING_NM" IN ('JJU-METRO-RING','JJU-METRO-UP') OR ("RING_NM"='KR-BACKBONE-RING' AND ("A_NE_NM" LIKE 'JJU%' OR "Z_NE_NM" LIKE 'JJU%')) GROUP BY "RING_NM"
```
</details>

<details><summary>SQL 3 — 60.16초 · 오류</summary>

오류: 데이터소스 실행 서비스에 연결할 수 없습니다: timed out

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
</details>

<details><summary>SQL 4 — 21.83초 · 1행</summary>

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
</details>

#### MindsDB — 총 63.4초 (카탈로그 17.9, 계획 13.1), SQL 3건

<details><summary>실행 계획(LLM)</summary>

```text
Data sources: kr_gis.tb_cbl_line is the main source. It is the fiber cable graph: each cable has CBL_SN, A_NE_NM, Z_NE_NM, A_NODE_SN, Z_NODE_SN, RING_NM, LYR_CD, ROUTE_LEN_M and USE_YN. kr_nms.ne is optional and only needed to confirm the equipment (NE) names or sites. kr_gis.tb_node is also optional, for showing node and site names.

Step 1: Look up cable 67 in kr_gis.tb_cbl_line (CBL_SN = 67). Check its RING_NM (for example, a Jeju metro ring value), its two end NEs (A_NE_NM and Z_NE_NM), ROUTE_LEN_M and USE_YN. This confirms it is the Jeju metro ring cable and gives the exact ring name value.

Step 2: Pull every active cable (USE_YN = 'Y') in kr_gis.tb_cbl_line whose A_NE_NM or Z_NE_NM starts with 'JJU', or whose RING_NM is the Jeju ring found in Step 1. Get CBL_SN, CBL_NM, RING_NM, LYR_CD, A_NE_NM, Z_NE_NM, A_NODE_SN, Z_NODE_SN and ROUTE_LEN_M. Including all Jeju cables, not only the ring, catches detours through other layers. The list should be small. Check that JJU01-0000032-RDM01 and JJU01-0000488-RDM01 both appear as cable endpoints. If they don't, check kr_nms.ne for the exact ne_name and site_code. Also treat NEs that share a site or node (for example, RDM01 and RDM02 at the same site) as possibly linked inside the site.

Step 3: Build an undirected graph from the Step 2 edges, with NEs as nodes and cables as edges weighted by ROUTE_LEN_M, and remove CBL_SN 67. Run a shortest-path search (Dijkstra, or BFS for fewest hops) from JJU01-0000032-RDM01 to JJU01-0000488-RD
```
</details>

<details><summary>SQL 1 (탐색) — 0.49초 · 성공</summary>

```sql
SELECT CBL_SN, CBL_NM, LYR_CD, RING_NM, A_NODE_SN, Z_NODE_SN, A_NE_NM, Z_NE_NM, ROUTE_LEN_M, USE_YN FROM kr_gis.tb_cbl_line WHERE CBL_SN = 67
```
</details>

<details><summary>SQL 2 (탐색) — 0.5초 · 성공</summary>

```sql
SELECT CBL_SN, CBL_NM, LYR_CD, RING_NM, A_NODE_SN, Z_NODE_SN, A_NE_NM, Z_NE_NM, ROUTE_LEN_M, USE_YN FROM kr_gis.tb_cbl_line WHERE USE_YN = 'Y' AND (RING_NM = 'JJU-METRO-RING' OR (A_NE_NM LIKE 'JJU%' AND Z_NE_NM LIKE 'JJU%' AND LYR_CD IN ('BB','MT'))) ORDER BY CBL_SN LIMIT 500
```
</details>

<details><summary>SQL 3 (최종) — 0.48초 · 성공</summary>

```sql
SELECT CASE CBL_SN WHEN 48 THEN 1 WHEN 525 THEN 2 WHEN 524 THEN 3 WHEN 523 THEN 4 WHEN 522 THEN 5 WHEN 980 THEN 99 END AS hop_seq, CBL_SN, CBL_NM, LYR_CD, RING_NM, A_NE_NM, Z_NE_NM, ROUTE_LEN_M FROM kr_gis.tb_cbl_line WHERE CBL_SN IN (48, 525, 524, 523, 522, 980) AND USE_YN = 'Y' ORDER BY hop_seq
```
</details>

### 11. 백본 케이블 3번(서대문구센터국사2 ↔ 중구센터국사, 노드 2 ↔ 3)이 끊기면, 이 케이블을 지나지 않는 가장 짧은 우회 경로는?

**답 비교:** 같음(방식 다름) — 1→2→7→6→4. Studio 는 재귀 SQL(총 455.6 km, 2·3순위까지), MindsDB 는 백본 50개 목록을 받아 LLM 이 추론

#### Studio — 총 59.0초, SQL 6건

<details><summary>SQL 1 — 6.85초 · 11행</summary>

```sql
SELECT LYR_CD, USE_YN, COUNT(*) AS cnt, SUM(CASE WHEN CBL_SN=3 THEN 1 ELSE 0 END) AS has3 FROM kr_gis.tb_cbl_line GROUP BY LYR_CD, USE_YN
```
</details>

<details><summary>SQL 2 — 7.79초 · 1행</summary>

```sql
SELECT c.CBL_SN, c.CBL_NM, c.LYR_CD, c.RING_NM, c.A_NODE_SN, a.NODE_NM AS a_nm, c.Z_NODE_SN, z.NODE_NM AS z_nm, c.ROUTE_LEN_M, c.CBL_LEN_M, c.USE_YN FROM kr_gis.tb_cbl_line c JOIN kr_gis.tb_node a ON a.NODE_SN=c.A_NODE_SN JOIN kr_gis.tb_node z ON z.NODE_SN=c.Z_NODE_SN WHERE c.CBL_SN=3
```
</details>

<details><summary>SQL 3 — 0.17초 · 오류</summary>

오류: recursive query "p" column 4 has type numeric(10,1) in non-recursive term but type numeric overall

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
</details>

<details><summary>SQL 4 — 3.35초 · 10행</summary>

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
</details>

<details><summary>SQL 5 — 2.08초 · 9행</summary>

```sql
SELECT c.CBL_SN, c.CBL_NM, c.A_NODE_SN, a.NODE_NM AS a_nm, c.Z_NODE_SN, z.NODE_NM AS z_nm, ROUND(c.ROUTE_LEN_M/1000.0,1) AS route_km, c.CORE_CNT, c.USE_CORE_CNT, c.RIVER_CROSS_YN FROM kr_gis.tb_cbl_line c JOIN kr_gis.tb_node a ON a.NODE_SN=c.A_NODE_SN JOIN kr_gis.tb_node z ON z.NODE_SN=c.Z_NODE_SN WHERE c.CBL_SN IN (1,2,7,6,4,43,44,45,46) ORDER BY c.CBL_SN
```
</details>

<details><summary>SQL 6 — 3.36초 · 1행</summary>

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
</details>

#### MindsDB — 총 53.8초 (카탈로그 15.1, 계획 10.3), SQL 2건

<details><summary>실행 계획(LLM)</summary>

```text
Data sources: kr_gis.tb_cbl_line, which holds the cable edges (CBL_SN, LYR_CD, A_NODE_SN, Z_NODE_SN, ROUTE_LEN_M, CBL_LEN_M, CBL_NM, RING_NM, USE_YN). kr_gis.tb_node supplies the node names (NODE_SN, NODE_NM, SGG_NM, SIDO_NM).

Step 1: Get the full backbone graph. From kr_gis.tb_cbl_line, select CBL_SN, CBL_NM, A_NODE_SN, Z_NODE_SN, ROUTE_LEN_M and RING_NM. Keep only rows where LYR_CD = 'BB' and USE_YN = 'Y', and leave out CBL_SN = 3, the cut cable. Don't select the large GEOM column. The backbone layer should be small, around tens of edges. If it isn't, first check the distinct LYR_CD values. Also note any other cables that directly connect nodes 2 and 3; if one exists, it is the trivial detour.

Step 2: Get the names of the nodes in the graph from kr_gis.tb_node (NODE_SN, NODE_NM, SIDO_NM, SGG_NM) so the path is readable. Node names repeat across cities (for example, there are several 중구센터국사), so show the city name too.

Step 3: Find the shortest path. Treat the cables as an undirected graph with ROUTE_LEN_M as the edge weight. Run Dijkstra from node 2 (서대문구센터국사2) to node 3 (중구센터국사, 부산) on the edges from Step 1. Because the graph is small, this can be done by hand or with an analysis step instead of recursive SQL. As a cross-check, try 2- and 3-hop paths with self-joins: 2→X→3 and 2→X→Y→3, summing ROUTE_LEN_M and ranking ascending. Also record the hop count, in case "shortest" means fewest hops.

Step 4: Report the result. Give the detour's node sequence with names, the cab
```
</details>

<details><summary>SQL 1 (탐색) — 0.7초 · 성공</summary>

```sql
SELECT l.CBL_SN, l.CBL_NM, l.A_NODE_SN, l.Z_NODE_SN, l.ROUTE_LEN_M, l.RING_NM, a.NODE_NM AS A_NODE_NM, a.SIDO_NM AS A_SIDO, z.NODE_NM AS Z_NODE_NM, z.SIDO_NM AS Z_SIDO FROM kr_gis.tb_cbl_line l LEFT JOIN kr_gis.tb_node a ON a.NODE_SN = l.A_NODE_SN LEFT JOIN kr_gis.tb_node z ON z.NODE_SN = l.Z_NODE_SN WHERE l.LYR_CD = 'BB' AND l.USE_YN = 'Y' AND l.CBL_SN <> 3 ORDER BY l.CBL_SN
```
</details>

<details><summary>SQL 2 (최종) — 0.7초 · 성공</summary>

```sql
SELECT CASE l.CBL_SN WHEN 1 THEN 1 WHEN 2 THEN 2 WHEN 7 THEN 3 WHEN 6 THEN 4 WHEN 4 THEN 5 END AS hop_seq, l.CBL_SN, l.CBL_NM, l.A_NODE_SN, a.NODE_NM AS A_NODE_NM, a.SIDO_NM AS A_SIDO, l.Z_NODE_SN, z.NODE_NM AS Z_NODE_NM, z.SIDO_NM AS Z_SIDO, l.ROUTE_LEN_M, l.RING_NM FROM kr_gis.tb_cbl_line l LEFT JOIN kr_gis.tb_node a ON a.NODE_SN = l.A_NODE_SN LEFT JOIN kr_gis.tb_node z ON z.NODE_SN = l.Z_NODE_SN WHERE l.LYR_CD = 'BB' AND l.USE_YN = 'Y' AND l.CBL_SN IN (1, 2, 7, 6, 4) ORDER BY hop_seq
```
</details>

## 5. 재현·정리

- 스크립트(세션 임시 폴더): `mdb_nl_run.py`(에이전트 생성·질문·SSE 저장·에이전트 삭제), `mdb_nl_parse.py`, `gen_cmp_doc.py`. Studio 쪽은 `nl_run.py`·`nl_parse.py`.
- MindsDB 에이전트는 측정 직후 삭제했다(API 키가 에이전트 설정에 저장되므로).
- MindsDB 의 시험용 데이터소스 `kr_fm`·`kr_gis`·`kr_nms`·`kr_oss`·`kr_ran`·`kr_tts` 와 컨테이너 수정 2건은 남아 있다.
