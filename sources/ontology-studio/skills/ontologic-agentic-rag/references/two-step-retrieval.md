# 2-step 검색 전략 — 스키마를 필요한 만큼만 받는다

`ontology-answer` 스킬의 `references/search-strategy.md` 와 단계 구조가 같다. 다른 점은
도구 이름과, 스키마를 **한 클래스씩** 받는다는 것이다.

## 왜 순서가 중요한가

한 번에 모든 스키마를 받으면 세 가지가 동시에 나빠진다 — 토큰이 터지고, 추론 정확도가
떨어지고, DB 구조가 전부 노출된다. 그래서 이 순서는 편의가 아니라 설계다.

## 0단계: 지도 한 번 — `graph://schema`

**세션당 한 번.** 클래스·관계와 "누가 데이터소스를 갖는가"만 들어 있다. **컬럼은 없다.**

여기서 볼 것:

- `binding_kind: "virtual"` — 이 클래스는 실시간으로 DB 를 읽는다. 그래프에 노드가 **0건**
  이라 벡터 검색으로는 절대 발견되지 않는다.
- `binding_kind: "materialized"` — 그래프에 인스턴스가 있다. Cypher 로 탐색한다.
- `source: {datasource, schema, table}` — 그 클래스가 어디를 가리키는지.

발행된 것이 없으면 `note` 에 발행하라는 안내가 온다. 그 상태에서는 아무 조회도 의미가 없다.

## 0.5단계: 이름을 키로 바꾼다 — `ontology_resolve_entity`

질문이 대상을 **이름으로** 부를 때만. 그래프 탐색은 키 값(`PROD-001`)에서 시작하는데
사용자가 준 것은 이름(`고정밀 베어링 A형`)이다.

```
ontology_resolve_entity("고정밀 베어링 A형", class_name="MfgProduct")
→ {"matches": [{"class_name": "MfgProduct",
                "properties": {"product_id": "PROD-001", ...},
                "matched_by": "lexical"}],
   "key_columns": {"MfgProduct": ["product_id"]}}
```

`matched_by` 를 보라.

- `lexical` — 이름 문자열이 속성에 들어 있어 찾았다. **카탈로그에서 생성된 클래스는 이
  경로로만 찾힌다.** 속성명이 컬럼명(`product_name`)이라 `name` 이 없고, 임베딩 텍스트는
  `name`/`title`/`content` 로만 만들어지므로 벡터 색인에 실릴 내용이 없다.
- `vector` — 의미 유사도로 찾았다. 문서에서 온 엔티티에 해당한다.

결과가 0건이면 색인이 없는 것인지 정말 없는 것인지 `note` 가 알려 준다. **ID 를 추측해
넘어가지 마라** — 없는 키로 Cypher 를 돌리면 조용히 0행이 나오고, 그것을 "데이터가 없다"로
잘못 보고하게 된다.

## 1단계: 그래프로 대상을 좁힌다 — `ontology_graph_cypher`

관계·토폴로지·경로가 걸린 질문에만 쓴다. 인스턴스는 `:_Entity` 와 클래스명을 함께 갖는다.

```cypher
MATCH (p:_Entity:MfgProduct {product_id: $pid})
      -[:REFERENCES_MFG_PRODUCT]-(r:_Entity:MfgProductRouting)
      -[:REFERENCES_MFG_PROCESS_STEP]-(s:_Entity:MfgProcessStep)
RETURN s.step_id AS step_id, s.step_name AS step_name
```

응답에는 **`_datasource_refs`** 가 붙어 온다. **질의가 언급한 클래스**에서 뽑으므로
노드를 통째로 RETURN 하든 속성만 RETURN 하든 항상 실린다:

```json
{"class": "MfgDailyEquipment", "datasource": "manufacturing",
 "schema": "manufacturing", "table": "mfg_daily_equipment",
 "via_relationship": "REFERENCES_MFG_PROCESS_STEP", "join_on": "step_id = step_id"}
```

이것이 **다음에 갈 곳**이다. `join_on` 이 두 세계를 잇는 키다 — 가상 클래스는 그래프에
노드가 없어 관계를 따라갈 수 없고, 오직 **키 값**으로만 이어진다.

카탈로그 라벨(`DataSource`·`Table`·`Column`)은 조회할 수 없다. 접속 정보가 거기 있다.

## 2단계: 그 클래스 하나의 스키마 — `ontology_get_datasource_schema`

`_datasource_refs` 가 준 `class` 를 그대로 넘긴다.

```
ontology_get_datasource_schema("MfgDailyEquipment")
```

받는 것:

- `columns[]` — 각 항목의 **`column`** 이 SQL 에 쓸 이름이다. `property` 는 온톨로지
  용어이고 SQL 에 넣으면 거부된다.
- `key_columns` — 조인·식별에 쓸 키.
- `base_conditions` — 이 클래스의 **모든** 조회에 항상 걸리는 조건. 모집단의 정의다.
- `behaviors[]` — 빌드 시점에 실데이터로 검증된 질의. 질문을 커버하면 그것을 우선한다.

**다른 클래스의 컬럼은 오지 않는다.** 두 클래스가 필요하면 두 번 부른다. 그래도 전체
스키마를 받는 것보다 훨씬 싸다.

## 3단계: DB 가 집계하게 한다 — `ontology_query_datasource_sql`

```sql
SELECT equipment_id, equipment_name, status_date, utilization_rate
FROM manufacturing.mfg_daily_equipment
WHERE step_id IN ('S001', 'S002')
ORDER BY utilization_rate ASC
```

제약:

- 단일 `SELECT` 또는 `WITH` 문장, 주석 불가.
- **바인딩된 테이블만** 참조할 수 있다. 거부당하면 온톨로지가 그 테이블을 담고 있지 않은
  것이다 — 다른 이름으로 우회하지 말고 그렇게 답한다.
- `LIMIT` 을 쓰지 않는다. `limit` 인자로 넘긴다.
- `datasource` 를 고르지 않는다. 바인딩에서 도출된다.

**행을 받아와 직접 계산하지 않는다.** 500행을 컨텍스트로 끌어와 평균 내는 것이 정확히 이
설계가 피하려는 것이다. `AVG`·`MAX`·`GROUP BY` 를 SQL 에 쓴다.

## 4단계: 결합

그래프 결과의 키(설비 ID·공정 ID·고객번호)를 SQL 의 `WHERE ... IN (...)` 에 넣어 두 결과를
잇는다. 답변에는 **양쪽 근거**를 모두 적는다 — 어느 노드에서 왔고, 어느 테이블 몇 행에서
나온 수치인지.

## 호출 예산

- `graph://schema` — 세션당 1회
- 그래프 탐색 — 1~2회
- `ontology_get_datasource_schema` — 관련 클래스마다 1회 (보통 1~2개)
- SQL — 1~2회

합쳐 **5~6회 안에** 답을 마친다. 그보다 늘어나면 대개 2단계를 건너뛰고 컬럼 이름을 추측하다
실패해 되돌아온 경우다.
