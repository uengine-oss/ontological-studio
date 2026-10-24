# 검색 전략 (컨텍스트 절약 — 최소 도구 호출)

## 0단계: 데이터소스 능력 확인

**수치·집계·최신 데이터를 요구하는 질문일 때만, 1회.**

`behavior_list()` 로 가상 클래스와 사용 가능한 behavior 목록을 확인합니다.

가상 클래스는 Neo4j 에 노드가 없어 **벡터 검색으로는 절대 발견되지 않습니다.** 그래서 이 카탈로그
조회가 유일한 발견 경로입니다.

어떤 가상 클래스와도 무관한 질문이면 곧바로 1단계로 갑니다.

## 1단계: 벡터 검색 (문서 기반 질문, 1회만)

`vector_search('질문 핵심 키워드', 3)` 으로 유사한 노드를 검색합니다. 문서에서 온 내용은 이것만으로
대부분 답할 수 있습니다.

## 2단계: 데이터 확장 (가상 클래스가 관련될 때) — 반드시 이 순서로

1. `behavior_invoke(class_name, behavior_name, arguments)`
   저장된 behavior 가 그 질문을 커버하면 **항상 이것을 먼저** 쓰세요. 빌드 시점에 실제 데이터로
   검증된 정의입니다.
2. `entity_fetch(class_name, filters, limit)`
   단순 속성 필터 조회로 충분할 때.
3. `datasource_sql_query(sql, datasource, limit)`
   집계·순위·GROUP BY 처럼 위 둘로 표현할 수 없을 때. SQL 은 **당신이 직접 씁니다.**

### SQL 을 직접 쓸 때

대상 이름은 `schema_get()` 이 이미 알려준 것으로 충분합니다. 가상 클래스는 자기가 바인딩된
`datasource` · `schema` · `table` 을 보고합니다. 그걸 그대로 FROM 에 씁니다.

**컬럼은 `behavior_list()` 의 `column` 값을 씁니다.** 온톨로지 속성명(`클레임금액`)과 실제
컬럼명(`claim_amount`)은 다르고, 속성명을 SQL 에 그대로 넣으면 `Illegal character` 로
거부됩니다. 각 property 옆의 `column` 이 SQL 에 쓸 이름입니다.

- 바인딩 대상이 **MindsDB 뷰**(`datasource: "mindsdb"`)면 조인은 빌드 시점에 이미 끝나 있습니다.
  뷰 하나에 평범한 SELECT 를 쓰고, `datasource` 인자는 **비워** 둡니다. 뷰 뒤의 물리 테이블을
  찾아 나서지 마세요 — 그러라고 뷰로 굳혀 둔 것입니다.
- 바인딩 대상이 **물리 테이블**이면 `datasource` 에 그 데이터소스 이름을 넘기고 FROM 에는
  `schema.table` 을 씁니다.

```sql
-- 뷰에 바인딩된 클래스: datasource="" 로 호출
SELECT step_name, AVG(oee) AS oee
FROM mindsdb.v_oee_by_step
GROUP BY step_name ORDER BY oee ASC
```

제약: SELECT 또는 WITH 로 시작하는 **단일 문장**, 주석 불가. `LIMIT` 은 직접 쓰지 말고 `limit`
인자로 넘기세요 — 상한은 시스템이 적용합니다.

답이 필요한 컬럼이 스키마에 없으면 SQL 을 지어내지 말고, **온톨로지가 그 개념을 담고 있지
않다**고 답하세요. 물리 계층을 뒤져 메우는 것은 빌드 단계의 일입니다.

## 3단계: 보완 (벡터 결과가 부족할 때만)

`neo4j_cypher_readonly` 로 CONTAINS 검색:

```cypher
MATCH (n:_Entity) WHERE n.title CONTAINS '키워드' OR n.content CONTAINS '키워드'
RETURN labels(n), n.number, n.title, substring(toString(n.content), 0, 300) LIMIT 3
```

## 4단계: 결합 (그래프와 데이터를 모두 쓰는 질문)

그래프 탐색 결과의 키 값(예: 고객번호, 설비 ID)을 `behavior_invoke` 의 인자로 넘겨 두 결과를
연결합니다.

가상 클래스는 그래프에 인스턴스가 없으므로 관계를 따라갈 수 없고, **키 값으로만** 이어집니다.

## 호출 예산

- **도구 호출은 최소화** — 2~3회 이내로 답변 완료
- 가상 클래스가 걸린 질문은 4~5회까지 허용
- `schema_get` / `graph_stats` 는 꼭 필요할 때만 호출 (컨텍스트 소모가 큽니다)
