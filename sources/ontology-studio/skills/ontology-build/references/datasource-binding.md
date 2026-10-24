# 데이터소스 바인딩과 behavior (패턴 D)

## 1. 카탈로그를 먼저 조회한다

데이터소스가 연결된 경우 추측하지 말고 실제 컬럼을 봅니다.

```
datasource_list()
datasource_describe(ds)
datasource_describe(ds, schema)
datasource_describe(ds, schema, table)   ← 실제 컬럼과 샘플 행
```

## 2. 클래스마다 종류를 판정한다

- 답에 필요한 데이터가 등록된 테이블에 이미 있다 → `virtual` (패턴 D)
- 업로드된 문서에서만 얻을 수 있다 → `materialized` (패턴 A~C)

판단 기준: 수치·집계·최신성이 중요하면 virtual, 문언·구조·해석이 중요하면 materialized.

**테이블 구조를 그대로 쓸 수 있는지 먼저 판단합니다.** 골든 퀘스천이 등록된 테이블·컬럼·외래키로
모두 답해지면 `schema_ontology_generate(dry_run=true)` 로 미리 보고, 계획이 타당하면 그대로
생성하세요. 클래스를 하나씩 설계하는 것보다 빠르고 결정적입니다. 테이블에 없는 개념이 필요할 때만
아래 3번으로 직접 바인딩하세요.

## 3. 클래스는 **객체**여야 한다 — 답변 모양으로 만들지 않는다

여기서 가장 흔한 실패는 골든 퀘스천 하나에 클래스 하나를 대응시키는 것입니다. 질문이
다섯 개면 클래스가 다섯 개 나오고, 각각은 그 질문의 답을 그대로 담은 넓은 표가 됩니다.
그러면 **관계가 하나도 생기지 않습니다.** 관계를 맺을 상대가 없기 때문입니다.

골든 퀘스천은 **무엇을 답할 수 있어야 하는지**를 정하지, **클래스를 무엇으로 쪼갤지**를
정하지 않습니다. 클래스는 도메인의 사물을 따릅니다 — 제품, 고객사, 공정, 설비, 납품,
클레임, 품질이슈. 각각 식별자가 있고, 그 식별자로 서로를 가리킵니다.

### 반복 키 검사

설계한 클래스 목록을 놓고 **같은 키가 여러 클래스에 반복되는지** 보세요.

```
CustomerCommercialExposure : 고객사코드, 제품코드, 납품번호, 납품수량 …
ProcessQualityImpact       : 이슈ID,   제품코드, 공정단계코드, 이슈유형 …
ProductNetProfitability    :           제품코드, 매출총이익, 품질비용 …
                                       ^^^^^^^^ 8개 클래스에 반복
```

`제품코드` 가 여덟 군데에 있다는 것은 **제품이 클래스여야 하는데 컬럼으로 복제됐다**는
뜻입니다. 반복되는 키는 관계가 되어야 할 것이 눌려 들어간 흔적입니다.

### 그러면 집계는 어디로 가나

비정규화된 집계표는 **클래스가 아니라 behavior 또는 뷰**입니다. "제품별 실질 수익성" 은
`ProductNetProfitability` 라는 클래스가 아니라, `Product` 클래스가 가진 behavior 입니다.
클래스는 사물이고, behavior 는 그 사물에 던지는 질문입니다.

기준 하나로 정리하면: **그 이름이 명사(사물)인가, 아니면 보고서 제목인가.**
`ProductQualityBurden` 은 보고서 제목입니다. `Product` 는 사물입니다.

## 4. 물리 계층과 어긋나는 개념은 **뷰로 굳힌다**

### 판정 — 언제 뷰가 필요한가

클래스 하나가 테이블 하나에 그대로 대응하는지 물으세요. 대응하면 뷰는 필요 없습니다.
다음 중 하나라도 해당하면 뷰를 만듭니다.

| 상황 | 예 |
|---|---|
| 개념이 **둘 이상의 데이터소스**에 걸쳐 있다 | 생산 실적(postgres) + 매출(mysql) |
| 개념이 **복합 조인**을 거쳐야 나온다 | 지표 테이블 + 공정 마스터 + 제품 마스터 |
| 개념이 테이블의 **일부 행/열**이다 | 다국가 테이블에서 국내 법인만 |
| 개념이 **집계 단위**로만 존재한다 | 일별 원장 → 월별 요약 |

**판정 기준은 "질의 시점에 물리 구조를 다시 해석해야 하는가" 입니다.** 해석이 필요하면
그 해석은 여기서 끝나야 합니다 — 그 클래스에 던져질 모든 질문이 같은 해석을 반복하게
둘 수는 없습니다. 답변 단계는 이름 하나에 평범한 SELECT 를 쓰는 것으로 끝나야 합니다.

**만들지 말아야 할 때**: 테이블 하나로 끝나는 개념. 뷰는 간접층을 하나 더하는 것이므로
해석을 없애 주지 않는 한 값을 하지 않습니다. 그리고 **골든 퀘스천이 요구하지 않는 조인은
만들지 마세요** — 스키마가 아니라 질문이 경계를 정합니다.

### 절차 — 쓰고, 테스트하고, 굳힌다

**1) 쿼리를 쓴다.** 데이터소스가 몇 개냐에 따라 형태가 갈립니다.

- **단일 데이터소스** → `datasource` 를 넘깁니다. 소스 방언으로 쓰면 MindsDB 패스스루로
  감싸져 소스가 직접 조인합니다 (식별자 대소문자와 소스 고유 문법 보존).
- **복수 데이터소스** → `datasource` 를 **비웁니다.** 각 테이블을 `ds.schema.table` /
  `ds.table` 로 완전히 적으면 MindsDB 가 연합 조인을 수행합니다. 패스스루는 외부 DB
  하나를 겨냥하므로 이 경우엔 쓸 수 없습니다 — 한쪽 소스를 지정하는 순간 다른 쪽
  테이블에 닿지 못합니다.

컬럼은 **온톨로지 속성 이름에 가깝게 alias** 하세요. 뷰가 곧 클래스의 표면입니다.

**2) 테스트한다.** 뷰로 만들기 **전에** 반드시 실행해 봅니다.

```
datasource_query_preview(datasource, sql, limit)   # 단일 소스
datasource_query_preview("", sql, limit)           # 복수 소스(연합) — datasource 를 비움
```

행이 0건이면 조인 키나 조건이 틀린 것입니다. **0건인 채로 뷰를 만들지 마세요.** 뷰는
저장되는 정의라서, 틀린 뷰는 계속 틀린 답을 냅니다.

**3) 굳힌다.**

```
datasource_view_create(view_name, select_sql, datasource, replace)
```

생성 후 시스템이 한 행을 실제로 읽어 뷰가 열리는지 확인합니다. `created_but_unreadable`
이 오면 조인이 잘못된 것이니 `replace=true` 로 고쳐 다시 만듭니다. 버릴 때는
`datasource_view_drop(view_name)`.

```
# 단일 데이터소스 — 패스스루
datasource_view_create(
  view_name="v_oee_by_step",
  datasource="manufacturing",
  select_sql="""
    SELECT s.step_name, m.metric_date, m.oee,
           m.availability, m.performance, m.quality_rate
    FROM manufacturing.mfg_daily_process_metrics m
    JOIN manufacturing.mfg_process_step s ON s.step_id = m.step_id
  """)

# 복수 데이터소스 — 연합 (datasource 를 비운다)
datasource_view_create(
  view_name="v_product_profit",
  select_sql="""
    SELECT p.product_name, c.unit_cost, s.sales_amount
    FROM manufacturing.manufacturing.mfg_product p
    JOIN manufacturing.manufacturing.mfg_daily_material_cost c ON c.product_id = p.product_id
    JOIN sales.order_items s ON s.product_name = p.product_name
  """)
```

성공하면 `bind_as` 가 그대로 바인딩 인자입니다 — datasource `mindsdb`, schema `mindsdb`,
table 은 뷰 이름. 5번에서 이 뷰에 클래스를 바인딩합니다.

## 5. virtual 클래스를 바인딩한다

```
class_bind_datasource(class_name, datasource, table, schema_name, source_schema,
                      column_map, key_columns, base_conditions, label_property)
```

- `column_map`: `[{"property":"주문번호","column":"order_id","type":"string"}]`
  매핑하지 않은 컬럼은 조회할 수 없습니다. 민감 컬럼은 `"pii": true` 로 표시하세요.
- `key_columns`: 인스턴스를 식별하는 컬럼(보통 PK)
- `base_conditions`: 항상 적용할 조회조건. **확정하기 전에 `datasource_query_preview` 로 실제 행이
  나오는지 확인하세요.** 조건이 너무 좁아 0건이 되는 것이 가장 흔한 실패입니다.

virtual 클래스의 속성은 `class_bind_datasource` 가 `column_map` 에서 자동 생성합니다.

## 6. 관계를 선언한다 — **가상 클래스 사이에도**

바인딩이 끝나면 클래스 사이의 관계를 선언합니다. **이 단계를 건너뛰면 그래프에 점만
남습니다.** 실제로 그렇게 끝난 적이 있습니다 — 클래스 아홉 개, 관계 0개.

```
schema_create_relationship_type(name, from_class, to_class, description,
                                properties, schema_name)
```

가상 클래스는 Neo4j 노드가 없으니 인스턴스 관계는 만들지 않습니다. 하지만 **관계 타입은
반드시 선언합니다.** 그것이 답변 단계에서 "이 둘은 어떤 키로 잇는가" 를 알려 주는 유일한
경로이기 때문입니다. `schema_get()` 이 관계의 `description` 과 `properties` 를 그대로
답변 에이전트에게 넘깁니다.

**조인 키를 관계에 명시하세요.** 관계 이름만 있고 키가 없으면 답변 단계가 다시 추측합니다.

```
schema_create_relationship_type(
  name="DELIVERED_TO", from_class="Delivery", to_class="Customer",
  description="납품은 한 고객사를 향한다. 조인 키: Delivery.고객사코드 = Customer.고객사코드",
  properties='[{"name":"join_key","from_column":"customer_id","to_column":"customer_id"}]')
```

### 어디에 관계가 있는지 찾는 법

3번의 **반복 키 검사**가 그대로 관계 목록이 됩니다. 두 클래스가 같은 키를 갖고 있다면
둘 사이에 관계가 있는 것이고, 이름은 도메인의 동사로 붙입니다 —
`PRODUCED_BY`, `DELIVERED_TO`, `RAISED_AGAINST`, `OCCURRED_AT`.

카탈로그의 외래키도 근거입니다. `datasource_describe` 가 보고하는 FK 는 이미 관계이며,
`schema_ontology_generate` 는 이것을 자동으로 관계로 만듭니다. 클래스를 직접 설계했다면
그 일을 당신이 해야 합니다.

### 인과는 별도다

"A 때문에 B" 는 조인 키로 나오지 않습니다. 후보를 찾으려면 `causal_discover` 를 쓰세요.
다만 **결과는 가설이지 관계가 아닙니다.** 통계는 역인과와 인과를 구분하지 못하므로
관계로 승격하는 것은 사람의 판정이고, 그 도구는 당신에게 없습니다. 발견한 후보는
보고하고 넘깁니다.

## 7. behavior 를 만든다

파서를 작성하지 않습니다. `batch_ingest` 를 호출하지 않습니다. 대신 **그 클래스가 답해야 하는 골든
퀘스천마다 behavior 를 하나씩** 만듭니다.

```
behavior_create(class_name, behavior_name, description, sql_template,
                parameters, output_columns, golden_question)
```

### SQL 템플릿 규칙

- 파라미터는 `{{param}}` 형태. 모든 플레이스홀더를 parameters 에 선언해야 합니다.
- **LIMIT 을 쓰지 마세요.** 행 수 상한은 시스템이 자동으로 붙입니다.
- 바인딩에 `base_conditions` 가 있으면 WHERE 절에 **`{{__base_filter__}}` 마커가 필수**입니다.
- 바인딩된 테이블과 `extra_tables` 외의 테이블은 참조할 수 없습니다.
- 집계가 필요하면 SQL 이 집계하게 하세요. 행을 다 가져와 세지 마세요.

### 파라미터 타입 (타입이 곧 검증이다)

- 범주형 값 → `enum` (허용 값 목록 선언)
- 숫자·날짜 → `integer` / `float` / `date` (문자열로 받지 마세요)
- 정렬 컬럼 → `identifier`
- 자유 문자열 → `string` (따옴표·세미콜론 등이 들어오면 거부됩니다)

`behavior_create` 는 저장 전에 기본값으로 **실제 SQL 을 실행해 검증**합니다. 실패하면 저장되지 않고
오류가 반환되므로 SQL 을 고쳐 다시 시도하세요.

## 8. 두 세계를 잇는 법

materialized 클래스와 virtual 클래스 사이의 관계는 **타입만 정의**하고 인스턴스 관계는 만들지
않습니다. 두 세계는 조회 시점에 키 컬럼 값으로 연결됩니다 — 그래프에서 얻은 키를
`behavior_invoke` 의 인자로 전달합니다.

## 데이터소스 도구

- `datasource_list()`: 등록된 데이터소스 목록
- `datasource_describe(datasource, schema, table)`: 스키마/테이블/컬럼+샘플행 (인자 조합에 따라)
- `datasource_query_preview(datasource, sql, limit)`: 조회조건 확인용 임시 SELECT
- `schema_ontology_generate(datasource, schema, schema_name, tables, bind, dry_run)`:
  테이블 구조에서 온톨로지 일괄 생성 (LLM 불필요, 결정적). `dry_run=true` 로 먼저 미리보기
- `datasource_view_create(view_name, select_sql, datasource, replace)`: 조인을 MindsDB 뷰로
  굳힘 (생성 후 실제 조회로 검증). 클래스는 이 뷰에 바인딩
- `datasource_view_drop(view_name)`: 뷰 삭제
- `class_bind_datasource(...)`: 클래스를 테이블 또는 뷰에 바인딩 (virtual 로 전환)
- `class_binding_get(class_name)`: 바인딩과 behavior 의 SQL 템플릿까지 조회
- `class_unbind_datasource(class_name)`: 바인딩 해제
- `behavior_create(...)`: 파라미터화된 조회 행위 정의 (저장 전 실제 실행으로 검증)
- `behavior_list(class_name)`: 가상 클래스와 behavior 목록
- `behavior_invoke(class_name, behavior_name, arguments)`: 행위 실행 → 실제 행
- `entity_fetch(class_name, filters, limit)`: 속성 필터로 인스턴스 조회
  (materialized 클래스면 Neo4j 검색으로 자동 위임)

## 개인정보

**개인정보 컬럼은 `column_map` 에서 제외하거나 `"pii": true` 로 표시하세요.** 가상 클래스는 운영
데이터를 실시간으로 읽습니다.
