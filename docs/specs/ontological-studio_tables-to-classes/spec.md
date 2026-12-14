# 원천 표에서 클래스로 — 한 번에 올리기와 온톨로지 초안 (tables-to-classes)

## Purpose

데이터 패브릭이 있으면 원천 표는 이미 그래프의 가상 노드로 읽힌다. 그 표를 온톨로지 클래스로 올리려면 예전에는 손으로 다섯 단계 —
클래스 정의, 발행, 가상 노드, 가상 관계, 다시 발행 — 를 순서대로 맞춰야 했고, 순서가 틀리면 발행이 가상 노드 위에 제약을 걸다 실패하거나
발행이 먼저 만든 문자열 키 열 때문에 정수 키 조인이 `integer = text` 로 전부 실패했다. 이 스펙은 그 순서를 한 번의 호출(REST·구축 MCP 도구)
안에서 맞추고, 데이터소스 탭 「관계 제안」의 결과에서 **검토 대기** 상태의 온톨로지 초안을 사람이 확인한 뒤 만드는 것을 정한다.
NVIDIA Auto Ontology 의 "연결만 하면 지도가 생긴다"에 해당하되, 만들기 전에 목록을 보여 주고 결과는 미인증으로 둔다.
이름·동의어·설명은 표·열 이름의 낱말에서 결정적으로 짓는다(LLM 없음). 계층 규칙대로 패브릭에는 Bolt 문장으로만 닿고 원천에 SQL 을 보내지 않는다.

### Requirement: 원천 표를 한 번의 호출로 클래스로 올린다

`POST /api/schemas/{id}/classes/from-tables` 와 구축 모드 MCP 도구 `classes_from_tables(schema_name, tables, relationships, publish, dry_run)` 는 같은 일을
해야 한다(SHALL). 입력은 표 목록 `[{datasource_table: "ds.table", class_name?, key?, properties?, description?, synonyms?, name_parts?}]` 과 관계 목록
`[{from_table, from_column, to_table, to_column, name?, description?}]` 이다. 순서를 안에서 맞춰야 한다(SHALL):
1. 읽기와 검사 — 표마다 `SHOW COLUMNS`(여러 표를 나란히), 그래프의 가상 노드·가상 관계·라벨. 여기서 막힌 표는 아무것도 만들지 않는다.
2. 새 라벨을 `_Entity` 의 하위 타입으로 선언 — 가상 노드보다 먼저(뷰가 된 뒤에는 선언할 수 없다).
3. 가상 노드 `CREATE VIRTUAL NODE <클래스> FROM ds.table KEY k PROPERTIES (…)` — 같은 표를 읽는 같은 이름의 노드가 있으면 다시 쓴다.
4. 클래스 정의 — 열 → 속성(원천 타입 그대로, 키 표시), 가상 바인딩(`virtual_node`)으로 기록.
5. 가상 관계 `CREATE VIRTUAL RELATIONSHIP` 와 스키마의 관계 유형(`join` 속성 `A.x = B.y`).
6. 무엇인가 만들었으면 스키마를 **한 번** 발행(`publish: false` 면 건너뜀).

기본값: 클래스 이름은 표 이름의 단수·파스칼(아래 「이름」), 키는 요청 → 그 표를 읽는 기존 가상 노드의 키 → 원천이 알려 준 키 열 → 관계가 가리키는
열 → 이름(`id`, `<표>_id`)으로 고른 열(이때 경고 `key_guessed`), 속성은 모든 열(키 열과 관계에 쓰이는 열은 늘 들어간다). 관계 이름은 자식 열에서 키
접미사를 뗀 대문자(`supplier_id` → `SUPPLIER`)다. 관계의 양 끝 표는 이 요청에 있거나 이 스키마에서 이미 그 표를 읽는 클래스여야 한다.
결과는 `status`(ok · partial · error), `classes[]`(class_name · key · synonyms · status · error), `relationships[]`(name · from_class · to_class · status ·
renamed_from), `steps[]`(단계 · 대상 · done/planned/reused/failed · 실행한 문장), `warnings[]`, `rolled_back[]`, `published{}` 여야 한다(SHALL).
`dry_run` 은 읽고 검사만 하고 실행할 문장을 `planned` 로 싣는다. 스키마가 없으면 REST 는 404, 그 밖의 요청 오류는 400 이다.

#### Scenario: 예제 ERP·WMS 표 다섯과 관계 넷
- **GIVEN** 실행 중인 앱의 예제 데이터소스 erp · wms 와 빈 스키마 그룹
- **WHEN** 구축 MCP 의 `classes_from_tables` 를 한 번 불러 `erp.supplier`·`purchase_order`·`po_line`·`item`, `wms.shipment` 다섯 표를 `Ft…` 클래스로, 관계 넷(DB 도 이름도 다른 `wms.shipment.ref_po_no → erp.purchase_order.po_id` 포함)과 함께 올린다
- **THEN** `status: ok`, 클래스 다섯이 `created`, 관계 넷이 `created`, 발행까지 되고 하위 타입 선언·제약 경고가 없다
- **AND** 키를 주지 않은 `erp.item` 의 키는 관계가 가리키는 열 `item_id` 이다
- **AND** `steps` 의 앞 셋은 `declare_subtype` → `virtual_node` → `define_class` 순이다

### Requirement: 같은 요청은 같은 상태로 끝나고, 실패는 그 요소에만 머문다

같은 요청을 다시 보내면 아무것도 새로 만들지 않아야 한다(SHALL, 멱등) — 가상 노드·가상 관계는 다시 쓰고(`reused`), 클래스 정의는 같은 내용으로 다시 쓴다(`updated`). 표 하나·관계 하나의 실패는 그 요소(와 그 표를 끝으로 하는 관계)만
멈추고 결과에 정확히 실어야 한다(SHALL). 가상 노드를 만든 뒤 클래스 정의가 실패하면 그 노드를 지워 되돌리고 `rolled_back` 에 적어야
한다(SHALL). 같은 이름의 **저장** 노드 타입에 인스턴스가 있으면 그 타입을 가상 노드로 바꾸지 않아야 한다(SHALL, 인스턴스가 사라지므로).
같은 이름의 가상 노드가 다른 표를 읽거나 키가 다르면 거절하고, 이미 있는 가상 노드에 없는 속성은 빼고 경고(`missing_on_virtual_node`)해야
한다(SHALL). 같은 정의의 가상 관계는 다시 쓰고, 이름만 같고 정의가 다르면 이름을 바꿔 만들고 `renamed_from` 에 원래 이름을 실어야 한다(SHALL) —
엔진은 같은 이름의 가상 관계를 조용히 덮어쓰기 때문이다. Studio 의 클래스 이름은 스키마를 넘어 하나이므로, 다른 스키마에도 있는 이름이면
경고(`class_in_other_schema`)해야 한다(SHALL).

#### Scenario: 같은 요청을 REST 로 다시 보낸다
- **WHEN** 위 요청을 `POST /api/schemas/{id}/classes/from-tables` 로 다시 보낸다
- **THEN** `status: ok` 이고 하위 타입 선언·가상 노드·가상 관계 단계가 모두 `reused` 다(새로 만든 것이 없다)
- **AND** Studio 그래프의 가상 노드는 다섯, 가상 관계는 넷 그대로다

#### Scenario: 표 하나가 잘못됐다
- **WHEN** 요청의 표 하나가 없는 표다
- **THEN** 그 표와 그 표를 끝으로 하는 관계만 `error` 이고 나머지는 만들어지며 결과 `status` 는 `partial` 이다

### Requirement: 정수 키는 정수로 남고, 가상 클래스에는 저장 구조를 만들지 않는다

속성 타입은 원천 열 타입을 따라야 한다(SHALL) — 가상 노드는 엔진이 원천 열에서 정한 타입으로 읽고, 클래스 정의에도 그 타입이 실린다. 정수 키를
가진 가상 노드 사이의 조인은 정수끼리 비교돼야 한다(SHALL). 같은 이름의 라벨에 예전 발행이 문자열로 선언한 속성이 원천의 수치 열과 어긋나면
경고(`declared_type_mismatch`)해야 한다(SHALL). 발행은 가상 바인딩 클래스에 엔진 제약·인덱스를 만들지 않고 하위 타입 선언만 해야 하며(SHALL —
원천이 키를 보장하고, 가상 노드 위에는 인덱스를 만들 수 없다), 같은 이름의 가상 노드가 있어도 발행이 실패하지 않아야 한다(SHALL). 가상 클래스의
제약 키는 첫 속성으로 떨어지지 않는다. 저장(materialized) 클래스의 키 열은 그 속성의 선언 타입으로 만들어야 한다(SHALL, 정수 키는 정수).

#### Scenario: 정수 키 비교
- **WHEN** 위에서 올린 클래스에 `MATCH (l:FtPoLine) WHERE l.po_line_id = 3 …` 와 정수 키 범위 조건이 걸린 조인을 Cypher 로 묻는다
- **THEN** `integer = text` 오류 없이 답이 오고(품목 `I-MAG`, 조인 5행), 세 홉(발주 줄 → 발주 → 협력사)은 9행이다
- **AND** 선적 → 발주 조인은 7행이다 — 원천에 없는 발주(PO-999)를 가리키는 선적은 빠진다

### Requirement: 하위 타입 선언은 예약 표식 없이, 실패는 경고로

클래스를 `_Entity` 하위 타입으로 선언하는 임시 노드에는 표식 속성을 두지 않고, 만든 노드를 그 `elementId` 로 정확히 지워야 한다(SHALL). (예전 표식
`__ontology_publish_declare` 는 엔진의 예약어라 선언이 늘 조용히 실패했다.) 선언 실패는 삼키지 않고 결과의 경고(`declare_subtype_failed`, 원문
포함)로 실어야 한다(SHALL) — 그 클래스는 `_Entity` 로 찾는 조회(이름 찾기·그래프 통계)에 잡히지 않기 때문이다. 새 라벨 여럿은 한 문장(40개씩)으로
만들고 한 문장으로 지워야 하고(SHALL), 묶음 문장이 실패하면 라벨 하나씩 다시 해서 실패한 라벨을 정확히 가려야 한다(SHALL).

#### Scenario: 올린 클래스는 `_Entity` 아래에 있다
- **WHEN** 위에서 올린 `FtSupplier` 를 `MATCH (n:_Entity:FtSupplier)` 로 센다
- **THEN** 협력사 다섯 행이 나온다

### Requirement: 낡은 제약은 자기 스키마 것만 지운다

발행은 이전 발행이 남기고 이번에 쓰지 않는 제약 가운데 **이 스키마가 발행했거나 지금 가진 클래스의 것만** 지워야 한다(SHALL). 다른 스키마도 같은
클래스를 쓰고 있으면 그 제약은 남겨야 하고(SHALL), 다른 스키마의 클래스를 읽지 못했으면 아무것도 지우지 않아야 한다(SHALL). (예전에는 접두
`ont_pub_` 만 보고 지워서, 한 스키마를 발행하면 다른 스키마의 제약이 모두 사라졌다.)

#### Scenario: 두 스키마
- **GIVEN** 스키마 A 와 B 가 각자 클래스를 발행해 제약이 있다
- **WHEN** A 를 다시 발행한다
- **THEN** B 의 제약은 그대로이고, A 가 더 이상 쓰지 않는 클래스의 제약도 B 가 같은 클래스를 쓰면 남는다

### Requirement: 가상 노드 위 클래스는 원천에서 읽는다고 기록되고 그렇게 다뤄진다

표에서 올린 클래스는 `binding_kind: virtual` 이고 바인딩에 그 가상 노드의 라벨(`virtual_node`)이 있어야 한다(SHALL). 에이전트가 보는 스키마
(`GET /api/schema`, 발행된 지도)는 그 클래스에 "원천에서 읽는다: … Cypher 로 MATCH 하면 원천 표(ds.table)를 그 자리에서 읽는다 …"를 실어야
한다(SHALL). 발행은 그래프에 같은 이름의 가상 노드가 있는 클래스를 가상 클래스로 기록해야 한다(SHALL, `adopted_virtual`). 그런 클래스를 지우면
원천 행은 그대로이고 가상 노드는 남아야 하며(SHALL), 인스턴스 지우기·임베딩은 그 클래스를 건너뛰어야 한다(SHALL). 답변 가능 판정에서 그 클래스의
조회가 0건이면 "확인 못 함"이 아니라 "없다"이다.

#### Scenario: 스키마 설명
- **WHEN** 위에서 올린 다섯 클래스를 `GET /api/schema` 로 읽는다
- **THEN** 다섯 모두 `binding_kind: virtual` 이고 `reads` 가 「원천에서 읽는다」로 시작한다

### Requirement: 동의어와 설명은 표·속성마다 — 사람이 준 것이 먼저다

표 항목과 속성 항목(`{column, synonyms}`)의 `synonyms`(목록 또는 쉼표로 이은 문자열)는 그 클래스·속성의 동의어를 **바꿔야** 한다(SHALL, 사람이 검토한
목록을 한 번에). 주지 않으면 새 클래스에만 이름 낱말에서 지은 것을 넣어야 한다(SHALL):
- 클래스 동의어 — 띄어 쓴 단수·복수, 원래 표 이름(클래스 이름과 같은 것·중복은 뺌)
- 클래스 설명 — 띄어 쓴 이름이 첫머리, 원천 표·키·이 요청의 관계로 이어진 클래스(「`contract line — 원천 표 fm.contractlines 의 한 행(키 contractlineid). 관련: Asset, Contract`」)
- 속성 설명 — 두 낱말 이상으로 잘리면 띄어 쓴 열 이름(`orderdate` → "order date")
- 속성 동의어 — 띄어 쓴 꼴, 참/거짓 열이면 머리(`is`·`has` …)를 뗀 상태 말(`isreturned` → "is returned", "returned"), 셋까지

이미 있는 클래스는 요청이 주지 않는 한 설명·동의어·속성 설명을 그대로 둬야 하고(SHALL), 이미 이 스키마에서 그 표를 읽는 클래스는 이름 규칙이 바뀌어도
그 이름 그대로여야 한다(SHALL). 동의어는 발행물에 실려 답변 가능 판정과 지도가 읽는다.

#### Scenario: 사람이 고친 동의어를 한 번에
- **GIVEN** 이미 올린 클래스의 설명을 사람이 고쳐 썼다
- **WHEN** 같은 표를 `synonyms: ["equipment", "설비"]` 와 속성 하나의 `synonyms` 를 붙여 다시 올린다
- **THEN** 그 클래스·속성의 동의어는 준 목록이 되고, 사람이 쓴 설명은 그대로다
- **AND** 동의어 없이 다시 보내면 사람이 준 동의어는 남는다

### Requirement: 관계 제안에서 온톨로지 초안을 — 계획을 먼저, 확인 뒤에 만든다

`POST /api/schemas/draft` 는 데이터소스 탭 「관계 제안」의 결과(`suggestions`: relationships · tables · junctions · rejected …)를 받아, `apply: false` 면
무엇이 만들어질지(계획)만, `apply: true` 면 계획대로 만들어야 한다(SHALL, 만드는 일은 위 from-tables 가 한다). 계획은 그래프·저장소를 바꾸지 않는다.
- 받아들일 관계: `accepted`(제안 키 `child.col>parent.col` 목록)를 주면 신뢰도와 무관하게 **그것만**, 주지 않으면 `min_confidence`(기본 0.7) 이상 전부 —
  못 미치는 것은 `skipped_relationships` 에 `below_confidence` 로. `names`({키: 이름})는 화면에서 고친 관계 이름이다.
- 클래스: 이력·뷰가 아닌 표마다 하나(관계 제안의 `kind` 가 있으면 그것이 권위 — `table` 이 아니면 만들지 않음). 접합 표도 클래스로 두고 접합 표라고 표시한다.
- 키: 같은 이름으로 그 표를 읽는 가상 노드의 키 → 받아들인 관계가 가리키는 부모 열 → 그 표를 읽는 다른 가상 노드의 키 → `key_candidates` 의 첫 열.
- 뺀 표와 이유(`skipped_tables`): `archive_of`(이력·사본 표) · `view_of`(뷰) · `not_table` · `no_key`(키로 쓸 열이 없음) · `name_conflict`(같은 이름의 클래스·
  가상 노드·저장 노드가 이미 있음, 어디에 있는지 함께) · `exists`(이미 이 표를 읽는 클래스가 대상 스키마에 있음 — 만들지 않지만 관계의 끝으로는 씀).
- 뺀 관계와 이유: 양 끝 중 하나를 만들지 않으면 `endpoint_skipped`, 기준 미달이면 `below_confidence`, `accepted` 를 주었는데 그 안에 없는(사람이
  고르지 않은) 제안은 `not_accepted`(세부는 그 신뢰도). 계획의 `suggestions.relationships` 에 없는 것(고르지 않은 「확인 못 한 후보」)은 싣지 않는다.
- 대상 스키마: `schema_id` 또는 `schema_name`, 없으면 만들 때 「<데이터소스들> 초안」을 새로 만든다. 계획에는 `counts`(classes · relationships ·
  skipped_tables · …), `target`, `suggested_schema_name`, 고를 수 있는 `schemas` 가 실린다.
- 만들 것이 없으면 `status: nothing`, 만들면 from-tables 의 결과(`result`)와 그 `status`.

데이터소스 탭 「온톨로지 초안 만들기」는 계획(클래스 표·관계 표·뺀 표·뺀 관계, 개수)을 먼저 보이고, 「클래스 N개 · 관계 M개 만들기」를 눌러야 만들어야
한다(SHALL). 「확인 못 한 후보」에서 사람이 고른 것만 관계로 보낸다. 제안을 다른 그래프에 대해 쟀으면 Studio 그래프에 대해 다시 재되 사람이 고른 것과
고친 이름은 지켜야 한다(SHALL). 만든 뒤에는 실행한 문장을 「실행한 문장」에 남기고, 실패한 요소·경고·발행 오류를 목록으로 보여야 한다(SHALL).
만든 뒤의 화면은 계획을 새로 세워 보이지 않고, 확인한 그 계획을 「적용 완료」로 두고 줄마다 결과(만듦·고침·이미 있음·실패)를 보여야 하며 「만들기」
단추는 없어야 한다(SHALL — 곧바로 다시 세운 계획은 모든 줄이 「이미 있음」이라 「클래스 0개 · 관계 0개」로 보였다). 만들 것이 없었으면(`nothing`) 다시
세운 계획을 보인다. 이유 표(거른 후보·뺀 표·뺀 관계)의 첫 칸은 긴 세부 칸에 눌려 글자가 세로로 쌓이지 않을 만큼(최소 16em) 넓어야 한다(SHALL).

#### Scenario: 예제 세 데이터소스로 초안 계획을 받는다
- **GIVEN** 예제 온톨로지 「공급망 운영 (예제)」가 있는 앱에서 erp · wms · crm 관계 제안을 받았다
- **WHEN** 「온톨로지 초안 만들기」를 누른다
- **THEN** 만들기 전에 계획이 보이고, 예제 온톨로지가 이미 쓰는 이름(Supplier · PurchaseOrder 등)의 표는 「뺀 표」에 「같은 이름의 클래스가 이미 있음」으로, 키 후보가 없는 `wms.stock_daily` 는 「키로 쓸 열이 없음」으로 있다
- **AND** `erp.po_line` 은 클래스 `PoLine`(「접합 표 — 클래스로 둠」)으로 계획되고, 끝 클래스를 만들지 않는 관계는 「뺀 관계」에 그 이유와 함께 있다
- **AND** 확인 버튼을 누르기 전에는 아무것도 만들어지지 않는다

#### Scenario: 고른 것만, 신뢰도와 무관하게
- **WHEN** 데이터소스 탭에서 신뢰도 30% 안팎의 「확인 못 한 후보」 하나를 골라 초안 계획을 받는다(화면은 고른 후보를 `relationships` 에 더하고 고른 키 전부를 `accepted` 로 보낸다)
- **THEN** 그 관계가 계획에 실리고(끝 클래스를 만들 수 없으면 「뺀 관계」에 이유와 함께), 고르지 않은 「확인 못 한 후보」는 계획에 없다

#### Scenario: 고르지 않은 제안은 「뺀 관계」에
- **WHEN** 잰 제안 아홉 가운데 `wms.stock_daily.sku_code → erp.item.item_id` 의 체크를 풀고 초안 계획을 받는다
- **THEN** 그 제안은 「뺀 관계」에 「고르지 않은 제안」으로, 신뢰도와 함께 있다

#### Scenario: 만든 뒤에는 만든 것을 본다
- **WHEN** 계획을 확인하고 「클래스 N개 · 관계 M개 만들기」를 누른다
- **THEN** 화면은 같은 계획을 「적용 완료 — 아래 계획대로 만들었습니다」로 두고, 만든 줄에는 「만듦」, 이미 있던 줄에는 「이미 있음」이 있으며 「만들기」 단추는 없다
- **AND** 「클래스 0개 · 관계 0개」인 새 계획으로 바뀌지 않는다

### Requirement: 초안은 검토 대기로 만들고 사람의 인증을 거두지 않는다

초안이 새로 만든 클래스·관계는 미인증이고 `certification_note` 에 「자동 초안(관계 제안) — 사람의 검토를 기다립니다.」(영어 모드면 영어)가 있어야
한다(SHALL). 클래스 설명에는 「자동 초안(…원천 표 … · 키 …)」, 관계 설명에는 「자동 초안(관계 제안 신뢰도 0.xx) — 자식 열 → 부모 열」이 있어야
한다(SHALL). 이미 있던 요소는 다시 보낸 초안이 그 인증을 거두지 않아야 한다(SHALL). 같은 초안을 다시 만들면 아무것도 바뀌지 않는다. 화면은 만든 뒤
「만든 클래스·관계는 검토 대기(미인증)입니다」라고 알린다.

#### Scenario: 초안을 다시 만든다
- **GIVEN** 초안으로 만든 클래스 하나를 사람이 인증했다
- **WHEN** 같은 제안으로 초안을 다시 만든다
- **THEN** 계획의 `counts.classes`·`counts.relationships` 는 0, 만들기는 `status: nothing` 이고, 그 클래스는 인증된 채다

### Requirement: 초안의 이름은 낱말 경계대로, 설명은 이름으로 시작하고 언어 모드를 따른다

클래스 이름은 표 이름을 낱말로 자른 단수 파스칼이어야 한다(SHALL): 관계 제안이 사전으로 자른 낱말(`tables{}.name_parts`)을 먼저 쓰고, 덩어리로
남은 조각은 같은 카탈로그의 낱말(다른 표·열 이름, 제안 근거의 이름 조각)과 앱에 실은 일반 업무 낱말 목록으로 **남김없이** 잘릴 때만 자른다.
초안 계획에서는 사전에 없는 조각 하나까지 허락한다(나머지가 다섯 글자 이상의 사전 낱말이고, 모르는 조각이 네 글자 이상이며 파생 어미가 아닐 때).
같은 입력이면 같은 결과다. 한 초안 안에서 이름이 겹치면 데이터소스 이름을 앞에 붙이고, 대상 스키마에서 이미 그 표를 읽는 클래스는 옛 이름 그대로
알아봐야 한다(SHALL). 계획의 클래스마다 `words`·`display_name`(띄어 쓴 이름)·`synonyms` 가 실리고, 클래스 설명의 첫머리는 띄어 쓴 이름이어야 한다(SHALL)
— 답변 가능 판정이 설명의 첫 용어를 쓰기 때문이다. 초안이 온톨로지에 **써 넣는** 글(스키마 이름·설명·미인증 사유·관계 설명)은 언어 모드를
따라야 한다(SHALL): 영어 모드(`STUDIO_LANG=en`)면 「erp · wms · crm draft」, 「po line — Automatic draft (junction table · source table erp.po_line · key …)」처럼
한글 없이.

#### Scenario: 예제의 발주 줄 표
- **WHEN** 예제 제안으로 초안 계획을 받는다
- **THEN** `erp.po_line` 의 클래스는 `PoLine`, 표시 이름은 `po line`, 동의어는 `po line`·`po lines`·`po_line` 이다
- **AND** 만들면 그 설명은 `po line — 자동 초안(접합 표 · 원천 표 erp.po_line · 키 …)` 로 시작한다

#### Scenario: 붙여 쓴 표 이름
- **WHEN** `contractlines`·`assettypes`·`warehousebins` 처럼 붙여 쓴 표 이름의 카탈로그로 초안 계획을 받는다
- **THEN** 클래스는 `ContractLine`·`AssetType`·`WarehouseBin` 이고, `ContractLine` 의 동의어는 `contract line`·`contract lines`·`contractlines` 다

#### Scenario: 영어 모드
- **WHEN** 영어 모드에서 초안을 만든다
- **THEN** 만든 클래스·관계의 설명과 미인증 사유에 한글이 없다

### Requirement: 측정값 메모는 값으로 확인한 식만 — 금액이 있는 행을 표본으로, 다수에서 맞는 식은 몫과 함께 (0017·0019·0020)

새 클래스의 자동 설명(초안이 제공한 것, 또는 from-tables 가 작성한 것)에는 그 테이블에 금액·수량 열이 여럿이면 열 목록과 열 사이의 식을 담은 측정값 메모를 붙인다
(0013). 식은 이름으로 짐작하지 않고 원천 표본으로 확인해야 한다(SHALL, 0017) — 표본은 `QUERY FABRIC`(구성 2 는 원천 SQL 도구 경로)으로 200행·5초까지,
맞는 식에만 「값으로 확인 n/m행」을 붙이고, 이름으로 짐작한 식이 값과 맞지 않으면 「… 은 값과 맞지 않음(0/m행)」을 붙인다. 사람이 쓴 설명에는 붙이지 않는다. 7회차(0019)·8회차(0020)에
다음을 더했다:

- **쓸 행을 읽는다**: 표본은 금액 열(세금 열 포함) 가운데 하나라도 값이 있는 행만 읽어야 한다(SHALL, `WHERE "netamount" IS NOT NULL OR …`, 열 이름은
  늘 따옴표로 — 예약어·대소문자). 테이블 앞쪽에 금액이 빈 다른 종류의 행이 있어도 쓸 행을 읽는다. 이 조건을 받지 못하는 표본 함수는 예전처럼 호출한다.
- **통화 글을 수로 읽는다**: `money` 형이 주는 「$20.00」, 「₩1,000」 같은 글과 통화 코드, 회계 표기 「(12.00)」(= −12.00)를 수로 읽어야 한다(SHALL).
- **금액 열끼리의 합과 차**(0020): 세금·할인·수량×단가 역할이 없는 금액 열 사이의 관계도 시험해야 한다(SHALL) — 목표 금액 열마다 다른 금액·세금·할인
  열 둘의 합, 셋의 합(다른 열이 다섯 이하일 때), 둘의 차를 시험한다. 합의 꼴을 차보다 먼저 보고, 같은 관계를 옮겨 쓴 식(쓰는 열이 같은 식 — gross = net + tax 와
  net = gross − tax)은 하나만 적는다. 그런 열이 여덟을 넘으면 이 식들은 만들지 않는다.
- **장부 금액 낱말**(0020): fee · charge · surcharge · freight · shipping · handling · balance · debit · credit · deposit · withdrawal · payout 도 금액 열의
  낱말이다(이름에 amount 가 없어도 그렇다).
- **드라이버 값의 꼴**(0020): `Decimal`, 고정 소수 글(「1234.5000」), 바이트, 값 하나를 감싼 꼴(`{"value": "12.50"}`)도 수로 읽는다.
- **확인하지 못함은 그 이유와 함께**: 식을 하나도 확인하지 못하면 「맞는 식 없음」이 아니라 「관계는 값으로 확인하지 못함 — …, 이름으로 식을 짐작하지 말
  것」이어야 하고, 이유는 실제로 확인하지 못한 이유여야 한다(SHALL, 0020): 시험할 식이 없음(「N행을 읽었지만 열 이름에서 시험할 식이 없음」), 읽은 행의 이 열들에 수가
  실제로 없음(「N행을 읽었지만 이 열들에 수가 있는 행이 없음」), 열이 결과에 없음(「N행을 읽었지만 열 a, b 이 결과에 없음」), 식에 필요한 열이 모두 있는
  행이 없음(「N행을 읽었지만(M행에 수) 식에 필요한 열이 모두 있는 행이 없음」). 7회차 판은 시험할 식이 없을 때도 「수가 있는 행이 없음」이라고 했다.
- **다수에서 맞는 식은 몫과 함께**: 거의 모든 행(95 % 이상, 3행 이상)에서 맞는 식은 예전처럼 「값으로 확인 n/m행」이다. 그런 식이 없는 목표 열에는 뚜렷한
  다수(60 % 이상, 3행 이상)에서 맞는 식 하나(가장 많이 맞는 것)를 몫 및 나머지 행의 종류와 함께 적어야 한다(SHALL) — 식의 열이 모두 0 이면 「나머지
  N행은 netamount·taxamount 가 모두 0 — 다른 종류의 행」, 목표 열이 0 이면 「나머지 N행은 grossamount 가 0」, 그 밖은 「나머지 N행은 맞지 않음」.
  60 % 미만이면 식을 적지 않는다. 영어 모드면 영어로 적는다(「checked against values 73/100 rows (73% · the other 27 rows have netamount, taxamount all zero —
  another kind of row)」).
- 지도 줄의 `measures:` 칸은 몫을 함께 싣는다(「grossamount = netamount + taxamount (값 확인 73/100, 73%)」). 질의 스킬(`ontologic-agentic-rag` 1.6.0 부터)은
  몫이 붙은 식을 그 몫에 해당하는 행에서만 맞는 정의로 읽고, 나머지 행을 그 식으로 계산하지 않으며, 쓴 정의와 몫을 근거 줄에 밝힌다.

남은 한계: 표본은 원천이 먼저 돌려주는 200행(보통 테이블의 앞쪽, 금액이 있는 행)이다. 정렬하거나 무작위로 뽑지 않으므로 식이 맞지 않는 행이 테이블 뒤쪽에만
몰려 있으면 몫이 「200/200행」처럼 보일 수 있다 — 앞 200행에서는 참이지만 테이블 전체의 몫은 아니다.

#### Scenario: 앞쪽 행의 금액이 빈 장부 테이블
- **GIVEN** 금액이 모두 빈 행 250개가 앞에 있고, 그 뒤 100행 가운데 73행은 `grossamount = netamount + taxamount`, 27행은 `netamount`·`taxamount` 가 0 이고 `grossamount` 에 수수료만 있는 합성 장부 원천
- **WHEN** 데이터소스 탭 브리지로 연결하고 「온톨로지 초안 만들기」로 클래스를 만든다
- **THEN** `LedgerEntry` 의 설명에 「grossamount = netamount + taxamount (세금 포함 · 세전 = netamount) — 값으로 확인 73/100행(73% · 나머지 27행은 netamount·taxamount 가 모두 0 — 다른 종류의 행)」이 있다

#### Scenario: money 형 열
- **GIVEN** `baseamount`·`taxamount`·`totalamount` 가 `money` 형인 합성 원천 테이블(12행)
- **WHEN** 같은 방법으로 초안을 만든다
- **THEN** `FeeEntry` 의 설명에 「totalamount = baseamount + taxamount (세금 포함 · 세전 = baseamount) — 값으로 확인 12/12행」이 있다

#### Scenario: 수가 없는 표본
- **WHEN** 표본으로 읽은 행의 금액 열이 모두 비었거나 수로 읽히지 않는다
- **THEN** 메모는 「값으로 확인하지 못함 — N행을 읽었지만 …」이고 식을 적지 않는다

#### Scenario: 금액 열끼리의 합 — PostgreSQL 과 SQL Server 장부 (0020)
- **GIVEN** 모든 행에 수가 있고 합의 관계가 대부분의 행에서 맞는 지어낸 장부 원천 두 테이블 — 기록 테이블(`subtotalvalue`·`freightcharge`·`totalvalue`, 300행 가운데 다섯 행마다 하나에 조정 금액이 더 붙음)과 송금 테이블(`basevalue`·`feeamount`·`grossvalue`, 250행 가운데 여섯 행마다 하나) — 을 PostgreSQL(`numeric(19,4)`·`money`)과 SQL Server(`decimal(19,4)`·`money`, tds_fdw)에 같은 값으로 둔다
- **WHEN** 각 원천을 데이터소스 탭 브리지로 연결하고 「온톨로지 초안 만들기」로 클래스를 만든다
- **THEN** 두 원천 모두 `Posting` 의 설명에 「totalvalue = subtotalvalue + freightcharge — 값으로 확인 160/200행(80% · 나머지 40행은 맞지 않음)」, `Remittance` 의 설명에 「grossvalue = basevalue + feeamount — 값으로 확인 167/200행(84% · 나머지 33행은 맞지 않음)」이 있다

#### Scenario: 확인하지 못한 이유 (0020)
- **WHEN** 읽은 행의 열 이름이 목록과 다르거나(대소문자가 다른 열 이름), 금액 열 이름에서 시험할 식이 나오지 않는다(`openingbalance`·`closingbalance`)
- **THEN** 메모는 앞의 것을 「… 이 결과에 없음」, 뒤의 것을 식이 없거나 맞지 않는다고 적고, 어느 쪽도 「수가 있는 행이 없음」이라고 하지 않는다

### Requirement: 올리는 시간은 문장 수가 아니라 표 수에 비례해 짧다

읽기만 하는 문장(표마다 `SHOW COLUMNS`)은 세션을 나눠 나란히 보내고, 선언된 속성(`apoc.meta.schema()`)은 호출 하나에 한 번만 읽고, 하위 타입 선언은
묶어 보내고, 발행 레지스트리는 몇 개의 묶음 문장(클래스·바인딩·관계 각 한 문장)으로 써야 한다(SHALL). 가상 노드·관계를 만드는 문장(DDL)은 나란히
보내지 않는다 — 엔진이 스키마 변경을 어차피 하나씩 한다(`ontological-studio_cypher-virtual` 「병렬 스키마 변경」).

#### Scenario: 실측
- **WHEN** 예제 표 다섯·관계 넷을 한 번에 올리고 발행까지 한다
- **THEN** 호출이 1초 안에 끝난다(2026-11-15 실측 0.2 s)
- **AND** 표 30개(문장 134개)를 올리는 호출은 엔진 문장 지연을 고친 뒤 1.4 s 다(고치기 전 11.9 s)
