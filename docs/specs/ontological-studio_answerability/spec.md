# 답변 가능 판정 (answerability)

## Purpose

질의 에이전트가 답을 지어내기 전에, 발행된 온톨로지로 그 질문에 답할 수 있는지를 먼저 판정한다. 판정은 모델 추측이 아니라
규칙(어휘·관계 경로·인스턴스 확인)으로 하고 서버는 LLM 을 부르지 않는다. NVIDIA Auto Ontology 의 `check_answerable` 은 덮인
개체의 비율(0~1)만 돌려주는데, 이 도구는 상태와 이유를 돌려준다.

판정은 상태를 바꾸지 않는 **단서**도 함께 준다 — 덮지 못한 말이어도 조회해 확인해 볼 곳(`query_candidates`), 흔한 업무 말을 비슷한 말로
읽은 것(`assumptions`), 참/거짓 상태 속성(`state_properties`)·기간의 날짜 쌍(`durations`)·단계가 다른 같은 측정값(`measure_choices`).
질의 에이전트는 이 판정을 지도 도구 `ontology_graph_schema(question, mentions)` 한 번으로 지도와 함께 받는다(답변 경로는
`ontological-studio_answer-path`). 어느 경우든 데이터에 없는 값을 지어내지 않는다는 규칙은 그대로다.

### Requirement: 다섯 가지 상태로 답한다

MCP 도구 `ontology_check_answerable` 은 질문과 질문 속 개념어를 받아 `answerable` · `partially_answerable` ·
`not_yet_answerable` · `needs_clarification` · `not_published` 중 하나와, 덮이지 않은 말·가장 가까운 후보·관계 경로를
돌려줘야 한다(SHALL). 발행된 모델만을 기준으로 해야 한다(SHALL).

#### Scenario: 데이터가 없는 질문
- **WHEN** 「공급망 운영 (예제)」에 "지난 분기 광고비는?" 을 묻는다
- **THEN** 상태는 `not_yet_answerable` 이고 덮이지 않은 말에 「광고비」가 있다
- **AND** 「광고비」의 낱말을 이름·원천 열·동의어에 가진 클래스·속성이 없어 `query_candidates` 는 비어 있고 `next_step` 도 없다

#### Scenario: 골든 퀘스천
- **WHEN** "3일 넘게 늦어진 입고 선적은 어느 협력사 건이야?" 를 묻는다
- **THEN** 상태는 `answerable` 이고, 구축 때 검증한 골든 퀘스천과 맞았다는 근거와 선적에서 협력사까지의 경로가 함께 온다

#### Scenario: 질문 속 상수
- **WHEN** "S-KR-01 협력사의 미결 발주는?" 을 묻는다
- **THEN** S-KR-01 은 실제 인스턴스(협력사 「한빛정밀」)로 확인되고 상태는 `answerable` 이다

#### Scenario: 발행되지 않은 스키마
- **WHEN** 발행되지 않은 스키마를 지정해 묻는다
- **THEN** 상태는 `not_published` 이고 "구축 대화에서 '발행해 줘'로 발행한 뒤 다시 물어보세요" 라고 안내한다

### Requirement: 질의 스킬은 답하기 전에 판정을 먼저 받는다

질의 스킬은 질문마다 한 번 판정을 받아야 한다(SHALL) — MCP 경로(`ontologic-agentic-rag`)는 지도 도구 `ontology_graph_schema(question, mentions)`
가 지도와 함께 주는 판정으로(그 도구가 없는 MCP 클라이언트는 `ontology_check_answerable` 을 한 번), 내장 도구 경로(`ontology-answer`)는
`ontology_check_answerable` 로. 그리고 상태에 따라 답하거나(경로·골든 행위 우선), 덮인 부분만 답하고 빈 곳을 말하거나, 되묻거나, 발행을
안내해야 한다(SHALL). `not_yet_answerable` 이면 조회 후보가 **없을 때만** 멈추고, 후보가 있으면 그 후보를 한 번 조회해 확인해야 한다(SHALL).
어느 쪽이든 조회로 확인되지 않은 값을 지어내지 않아야 한다(SHALL). 같은 뜻의 용어가 지도에 분명히 있으면 그 말로 바꿔 판정을 한 번만 다시
받고, 바꾼 사실을 답에 밝힌다. 판정만 오류를 돌려주면 멈추지 않고 판정 없이 진행하되 그 사실을 답에 적는다.

#### Scenario: 후보가 없으면 멈춘다
- **WHEN** 판정이 `not_yet_answerable` 이고 `query_candidates` 가 비어 있다(예제의 「광고비」)
- **THEN** 에이전트는 Cypher·SQL 을 지어 실행하지 않고, 덮이지 않은 말과 가장 가까운 용어(`nearest`)를 들어 지금 온톨로지로는 답할 수 없다고 말한다
- **AND** 값을 지어내지 않는다

#### Scenario: 후보가 있으면 조회해 확인한다
- **WHEN** 판정이 `not_yet_answerable`(또는 `partially_answerable`)이지만 `query_candidates` 가 있거나 `next_step` 이 `query_candidates` 다
- **THEN** 에이전트는 멈추지 않고 가장 맞는 후보를 한 번 조회한다
- **AND** 확인되면 그 말을 어느 클래스·속성으로 읽었는지 밝혀 답하고, 확인되지 않으면(0건·뜻이 다름) 그 말은 온톨로지에 없다고 답한다 — 후보로 값을 지어내지 않는다

### Requirement: 덮지 못한 말에도 조회해 볼 후보를 싣는다

덮지 못한 개념어(이름 상수·코드 꼴 상수는 빼고)마다, 그 말의 낱말이 이름·원천 열 이름·동의어에 들어 있는 클래스·속성을 조회 후보로 실어야
한다(SHALL) — `uncovered[].candidates`(말마다 다섯까지)와 맨 위 `query_candidates`(모두 여덟까지, 항목마다 `mention`). 붙여 쓴 이름
(`homecityid`)은 같은 온톨로지의 낱말과 앱에 실은 일반 낱말 목록으로 잘라 낱말 경계에서 맞춰야 한다(SHALL). 흔한 업무 명사(매출·제품·지역 …)는
비슷한 말(이름의 **머리 낱말**과 맞을 때만), 관련 말, 설명까지 넓혀 볼 수 있다. 후보마다 `type`·`class`·`name`·`via`(name·synonym·near_synonym·
related·description)·`matched`(채운 낱말 수)와, 있으면 `read_as`·`property_type` 이 붙어야 한다(SHALL). 속성이 채우지 못한 낱말을 그 클래스 이름이
채우면 하나 더 센다. `certified_only` 면 인증된 용어만 후보가 된다(SHALL).
후보는 **상태를 바꾸지 않아야** 하고(SHALL), 후보가 있으면 `reason` 에 "조회해 확인해도 되고, 확인되지 않으면 없다고 답하고 값을 지어내지
말라"는 말과 후보 이름을 붙여야 한다(SHALL). 상태가 `not_yet_answerable`·`partially_answerable` 이고 덮지 못한 개념어가 **모두** 후보를 가지면 `next_step: "query_candidates"` 를
실어야 한다(SHALL).
이름 어디에도 없는 말은 예전처럼 후보 없이 멈춘다.

#### Scenario: 붙여 쓴 열 이름의 낱말
- **GIVEN** 속성 `homecityid` 를 가진 클래스가 있는 온톨로지
- **WHEN** 개념어 "city" 로 묻는다
- **THEN** 상태는 그대로 `not_yet_answerable` 이고, `query_candidates` 에 그 속성이 `via: "name"` 으로 있으며 `reason` 이 조회해 확인해도 된다고 말한다

#### Scenario: 이름을 바꿔 올린 열
- **WHEN** 원천 열 `assignedtechnicianid` 를 속성 `handler` 로 올린 클래스에 "assigned" 로 묻는다
- **THEN** 후보에 `handler` 가 있다(원천 열 이름으로 찾음)

#### Scenario: 관련 없는 말
- **WHEN** 이름·열·동의어 어디에도 낱말이 없는 말("weather forecast")로 묻는다
- **THEN** `query_candidates` 는 비어 있고 `reason` 에 조회해도 된다는 말이 없다

#### Scenario: 흔한 업무 말은 관련 말로 후보를 찾고 다음 단계를 준다
- **GIVEN** 지역을 뜻하는 클래스는 없고 도시 이름 속성(`cityname`)을 가진 사업장 클래스가 있는 자동 초안
- **WHEN** "Total asset purchase cost by region" 을 개념어 "asset purchase cost", "region" 으로 묻는다
- **THEN** 상태는 `partially_answerable`, `next_step` 은 `query_candidates` 이고, "region" 의 후보에 그 도시 이름 속성이 `via: "related"` 로 있다

### Requirement: 흔한 업무 말은 비슷한 말로 읽되 그렇게 읽었다고 밝힌다

앱에 실은 흔한 업무 말의 비슷한 말 묶음(영어·한국어)으로 질문의 말을 바꾼 꼴이 용어 **전체**와 같으면 그 용어를 덮을 수 있어야 하고(SHALL),
점수는 깎아야 한다(기본 0.8, `ANSWERABILITY_NEAR_SYNONYM`, 0 이면 끔). 용어의 일부에만 닿으면 덮지 않고 조회 후보로만 보낸다. 이렇게 맞은 일치는
`signal: "near_synonym"` 과 `read_as`(바꾼 말)를 달고, 판정의 `assumptions` 에 `{mention, read_as, type, class, name}` 으로 실려야 하며(SHALL),
`reason` 은 답에 그렇게 읽었다고 밝히라고 해야 한다(SHALL). 영어끼리 글자 조각이 비슷하다는 것만으로는 용어를 덮지 않아야 한다(SHALL).

#### Scenario: supplier 를 vendor 로 읽는다
- **GIVEN** 클래스 이름이 `Vendor` 인 자동 초안(동의어 없음)
- **WHEN** "Which supplier has the most parts?" 를 개념어 "supplier", "parts" 로 묻는다
- **THEN** 상태는 `answerable` 이고 "supplier" 는 `Vendor` 에 `near_synonym`·`read_as: "vendor"` 로 맞으며 `assumptions` 에 실린다
- **AND** 같은 초안에 "공급업체별 부품 수" 를 물어도 「공급업체」가 덮인다

### Requirement: 답을 고르는 단서 — 상태 속성, 기간의 날짜 쌍, 단계가 다른 측정값

판정은 질문이 가리키는 클래스(없으면 전체) 안에서 다음 단서를 찾아, 있을 때만 실어야 한다(SHALL). 단서는 상태를 바꾸지 않고, 찾으면 `reason`
에 한 문장씩 덧붙인다.
- `state_properties` — 질문의 상태 말("returned", "inactive", "취소된")이 이름·설명·동의어에 든 참/거짓 속성(또는 값 목록을 가진 상태 속성)과
  그 `filter`(`isreturned = true`, `status = 'CANCELLED'`). 부정 접두("inactive", "unpaid")는 같은 속성을 `false` 로 거른다. 같은 말을 이름에
  가진 참조 열은 `not` 에 싣는다 — 그 열이 채워졌는지(NOT NULL)로 상태를 짐작하지 말라는 뜻이다. 넷까지.
- `durations` — 기간을 묻는 질문(걸린·소요·리드타임·지연·how long·days between …)이면 그 클래스들의 날짜 속성(설명과 함께, 질문의 사건 말과 맞은
  것 표시)과, 사건 말이 서로 다른 두 날짜가 맞으면 `suggested_pair`, 그리고 고른 쌍을 답에 밝히라는 `rule`. 기간이 이미 수치 열로 있으면
  (`delay_days` 처럼) 싣지 않는다.
- `measure_choices` — 같은 측정값(키·참조 열이 아닌 수치 속성)이 업무 단계가 다른 여러 클래스에 비슷한 점수로 맞으면, 후보마다 클래스 설명과
  질문의 단계 말(`stage_words`), 단계 말이 한 후보에만 있으면 `preferred`. 단계 말을 어떤 말로 찾는지는 아래 「단계 말은 동의어·굴절형·이웃 클래스로
  덮여도 단계를 고른다」를 따른다.

#### Scenario: 반품된 출고 건
- **GIVEN** 부품 출고 클래스에 참/거짓 `isreturned` 와 참조 열 `returnissueid` 가 있다
- **WHEN** "Which part issues were returned?" 를 묻는다(한국어 "반품된 부품 출고 건은?" 도 같은 속성을 가리킨다)
- **THEN** `state_properties` 에 `isreturned` 가 `filter: "isreturned = true"`, `not: ["returnissueid"]` 로 있다

#### Scenario: 요청에서 승인까지 걸린 날
- **WHEN** "How many days from request to approval on average for work requests?" 를 묻는다
- **THEN** `durations.suggested_pair` 는 `[작업 요청.requestedon, 작업 요청.approvedon]` 이고 `reason` 이 그 쌍을 밝힌다

#### Scenario: 출고 수량과 요청 수량
- **WHEN** "Total issued quantity by vendor" 를 개념어 "quantity", "vendor" 로 묻는다
- **THEN** `measure_choices` 에 출고(`issuedquantity`)와 요청(`requestedquantity`) 두 후보가 오고 `preferred` 는 출고 클래스다

#### Scenario: 단서가 없는 질문
- **WHEN** 상태 말도 기간도 없는 질문("How many part issues are there?")을 묻는다
- **THEN** 판정에 `state_properties`·`durations` 가 없다

### Requirement: 단계 말은 동의어·굴절형·이웃 클래스로 덮여도 단계를 고른다 (0019·0020)

같은 측정값이 서로 다른 업무 단계의 클래스에 있을 때(주문 항목의 `quantity` · 송장 항목의 `quantity`), 판정의 `measure_choices` 는 질문이 단계를 어떤 말로
가리키든 그 단계를 골라야 하고(SHALL, `preferred`), 질문에 단계가 명시되지 않았으면 단계마다 답하게 해야 한다(SHALL, `answer_each: true` · `stages`).
예전에는 측정값 말의 첫 일치가 클래스이거나, 한 단계만 동의어로 점수가 높거나, 말 전체가 어디에도 닿지 않으면(「units invoiced」) 단계 선택을 건너뛰었다.

- **측정값 찾기**: 측정값 말의 첫 일치가 클래스여도 그 말이 가리키는 측정값과의 일치를 확인한다. 말 전체가 측정값에 닿지 않으면 말에 포함된 측정값 낱말로 다시
  맞추되 역할이 맞는 속성만 쓴다(「units」 → 수량, 단가가 아님). 역할을 모르는 열(이름을 낱말로 나누지 못한 `orderqty` 같은 열)은 빼지 않는다(0020). 이렇게 찾았으면 `measure_word` 에 그 낱말을 싣는다. 같은 이름의 측정값을 가진 다른
  단계 클래스는 한 단계만 동의어로 점수가 높아 점수 창 밖으로 밀렸더라도 후보에 포함한다.
- **단계 말 찾기** — 후보마다 `stage_words`:
  ① 질문 낱말 그대로, 그 굴절형(invoiced → invoice, billed → bill), 흔히 쓰는 비슷한 말(bill ↔ invoice)이 클래스 이름·클래스 동의어·속성 이름에 닿는다.
  ② 다른 말이 덮은 클래스가 그 단계 클래스 자체이거나 **그 단계만의** 위쪽 클래스(송장 항목의 송장처럼 관계 두 번 안에 있는 클래스)다 — 덮은 방식(이름·동의어·비슷한
  말)은 따지지 않는다. 다른 단계에서도 관계 네 번 안에 닿는 클래스(거래 상대·품목처럼 흐름 전체가 함께 닿는 것)는 단계를 고르지 않는다(0020 — 7회차 판은
  관계 한 번으로 닿는 단계가 하나뿐이면 그 단계를 골라, 두 단계가 함께 닿는 거래 상대가 한 단계를 조용히 골랐다).
  ③ 측정값 말 자체가 한 단계 속성의 동의어로 덮였다(「units shipped」가 한 단계 속성의 동의어) — 말 전체가 그 단계의 말이다.
  ②·③ 으로 찾았으면 `stage_via` 에 그 일치의 신호(`name`·`synonym`·`near_synonym` …)를 싣는다.
  행·항목을 뜻하는 낱말(line · item · part · detail · row · entry · record …)은 단계 말이 아니다(0020 — 「product」와 비슷한 말로 흔히 쓰이는 item 이 「…Item」 클래스
  하나를 단계로 골랐다).
- 단계 말이 한 후보에만 있으면 그 후보가 `preferred` 이고, 없거나 두 후보 모두에 있으면 `answer_each: true` 와 `stages`(각 단계의 `클래스.속성`)를 싣는다.
  두 단계 모두에 닿는 클래스(제품)를 가리키는 말로는 단계를 고르지 않는다.

#### Scenario: billed 는 송장 단계
- **GIVEN** 주문 항목(`OrderPart.quantity`)과 송장 항목(`InvoicePart.quantity`)이 있는 합성 주문·송장 초안 — 「billed」라는 이름·동의어는 어디에도 없다
- **WHEN** "How many units of each product were billed?" 를 개념어 "units", "product", "billed" 로 묻는다
- **THEN** `measure_choices` 의 `preferred` 는 `InvoicePart` 이고 그 후보의 `stage_words` 에 `billed` 가 있다
- **AND** 답에는 송장 단계의 수량만 담는다

#### Scenario: 말 전체가 어디에도 닿지 않는다
- **WHEN** "How many units were invoiced per product?" 를 개념어 "units invoiced", "product" 로 묻는다
- **THEN** `measure_word` 는 `units` 이고, 송장 단계가 `preferred` 다

#### Scenario: 단계를 말하지 않은 질문
- **WHEN** 같은 초안에 "How many units of each product were sold?" 를 묻는다
- **THEN** `preferred` 는 없고 `answer_each: true`, `stages` 는 `InvoicePart.quantity` · `OrderPart.quantity` 이며 `answer_shape.required` 에 `each_stage` 가 있다

#### Scenario: 두 단계가 함께 닿는 거래 상대 (0020)
- **GIVEN** 요청 → 이행 흐름(`RequestItem`·`FulfilmentLine` 이 모두 `quantity`, 거래 상대 `Account` 는 두 단계에 함께 닿음)의 지어낸 온톨로지
- **WHEN** "How many units per account?" 나 "What is the total quantity per product?" 를 묻는다
- **THEN** `preferred` 는 없고 `answer_each: true` 이며 `answer_shape.required` 에 `each_stage` 가 있다
- **AND** "How many units were fulfilled per product?" 는 `preferred: FulfilmentLine` 이다

### Requirement: 단계는 한 흐름 안에서만 — 거래의 반대편은 단계가 아니다 (0020)

`measure_choices` 의 단계 후보는 한 업무 흐름의 클래스여야 한다(SHALL). 두 클래스가 관계 세 번 안에서 서로 닿되, 두 클래스에 모두 바로 붙은 클래스(품목
같은 차원)를 지나지 않는 길이 있을 때만 한 흐름에 속한다(주문 항목 → 주문 ← 송장 ← 송장 항목). 사는 쪽 주문 항목과 파는 쪽 주문 항목처럼 같은 이름의
측정값이 있어도 품목으로만 이어지는 클래스는 거래의 반대편이지 단계가 아니다. 0019 의 「같은 이름 측정값의 다른 단계 클래스도 후보로」가 두 쪽을 한
단계 선택에 묶어서, 질문이 한쪽을 말했는데도 답 첫 줄에 두 쪽이 나란히 나왔다.

- 후보를 흐름마다 묶는다. 질문의 낱말이나 다른 말이 한 흐름에만 속한 클래스 — 그 흐름의 클래스와 그 위쪽 클래스(거래 상대·머리 문서) 가운데 다른
  흐름과 겹치지 않는 것 — 를 가리키면 그 흐름을 고르고, 가리킨 말을 `side_words` 에 싣는다(SHALL, 「bought from vendors」 → 사는 쪽). 둘 이상의 흐름을 가리키거나
  아무것도 가리키지 않으면 측정값 첫 일치의 흐름을 고른다.
- 다른 흐름의 클래스는 단계 후보에 들어가지 않는다. 고른 흐름에 후보가 하나뿐이면 단계 선택을 내지 않는다.
- 고른 흐름 안에서는 「단계 말은 동의어·굴절형·이웃 클래스로 덮여도 단계를 고른다」를 따른다 — 흐름을 가리키는 말과 단계 말이 함께 있으면 그 흐름의
  그 단계다.

#### Scenario: 거래 상대가 한쪽을 가리킨다
- **GIVEN** 사는 쪽(`Vendor` → `Procurement` → `ProcurementPart`, `Intake` → `IntakePart`)과 파는 쪽(`Patron` → `Booking` → `BookingPart`, `Dispatch` → `DispatchPart`)이 품목 `Article` 로만 이어지고, 네 항목 클래스가 모두 `quantity` 를 가진 지어낸 온톨로지
- **WHEN** "How many units of each article were bought from vendors?" 를 묻는다
- **THEN** 단계 선택의 후보는 사는 쪽 항목(`ProcurementPart`·`IntakePart`)뿐이고 `side_words` 가 있으며, 파는 쪽 항목은 후보에도 `stages` 에도 없다

#### Scenario: 꾸밈말이 없어도 두 쪽은 한 선택에 묶이지 않는다
- **WHEN** 같은 온톨로지에 "Total quantity per article" 를 묻는다
- **THEN** 어느 단계 선택이든 후보는 한쪽 안에만 있다

#### Scenario: 흐름과 단계를 함께 말한다
- **WHEN** "How many units of each article came in on intakes from vendors?" 를 묻는다
- **THEN** 후보는 사는 쪽 두 항목이고 `preferred` 는 `IntakePart` 다

### Requirement: 글 속성 값의 빈도, 기록에 바로 있는 측정값, 장소 단계 (0020·0021)

다음 세 단서는 찾았을 때만 판정에 실어야 하고(SHALL), 찾으면 `reason` 에 한 문장씩 덧붙인다. 지도 도구의 판정에도 함께 실리고(`frequency`·
`direct_measures`·`geo_level`), `direct_measures` 의 클래스는 `focus` 에 들어간다. 질의 스킬(`ontologic-agentic-rag` 1.7.0, `ontology-answer` 1.1.3)이
그 단서대로 답한다(0021 부터 1.8.0 · 1.1.4).

- `frequency` — 말 목록이 아니라 질문의 **꼴**로 정한다(0021): 순위·최상급·「top N」·「which … appear/occur/are used most」·「the most <복수>」·「가장
  많이 쓰인」·「상위 N」 같은 순위의 꼴이 글 속성(키·참조 열이 아닌 문자열 속성)의 값 위에 있고, 그 글 속성의 말을 뺀 나머지에 금액·수량이 없으면 빈도로 정한다.
  값 목록 클래스(키와 이름 글 열 하나뿐인 클래스 — 색·결제 방식·분류)는 이름이 분류를 뜻하는 낱말이거나 그 이름이 빈도 말과 함께 불렸을 때 그 이름 열로 센다.
  판정은 그 속성(셋까지)과 `rule` 을 싣는다: 값 **전체**를 센다(그 열로 `GROUP BY`, 행 수) — 값을 낱말로 쪼개지 않는다(질문이 낱말을 물을 때만 쪼갠다).
  금액·수량의 두 기준을 적용하지 않는다. 근거 줄에 「값 그대로 셈」을 밝힌다. 인용한 값으로 거른 속성(「… for 'Card'」 — 값 확인의 대상)은 거르는 조건이지 빈도의
  주어가 아니고, 「건수」만으로는 빈도가 아니며, 「top seller」(팔린 것의 순위)와 「the most <개체 클래스>」(개체 수 순위 — `ontological-studio_answer-path`
  「순위의 기준」의 `count_distinct`)에는 내지 않는다.
- `direct_measures` — 질문이나 말이 금액·수량을 묻고, 질문이 가리킨 기록의 클래스에 해당 역할의 수치 열이 **바로** 있으면 그 열을 싣는다(넷까지, `class`·`property`·
  `role`·`mention`). 기록의 클래스는 덮인 말의 첫 일치(클래스, 또는 속성이면 그 클래스), 덮지 못한 말의 이름·동의어·설명 후보 클래스, 그리고 그 클래스에서
  관계를 한 번 건넌 클래스 — 이름이 말에 닿거나 그 역할의 열을 가진 이웃이 하나뿐일 때, `via: "관계 한 번(<클래스>)"` — 에서 찾는다(0021). 그 클래스의 항목
  클래스(이름이 그 클래스 이름과 줄 낱말인 것)는 넣지 않는다 — 항목의 합이 바로 「다시 만들기」다. 스킬은 그 열을 그대로 쓰고, 다른 클래스의 항목을 더해
  다시 만들지 않는다 — 그런 열이 없을 때만 항목에서 구하고, 그렇게 구했다고 밝힌다.
- `geo_level` — 질문이 장소 단계(나라·지역·주/도·도시·대륙)를 그 낱말이나 낱말 꼴(nation · provincial · districts · 국가별 · 나라 …)로 말하면 — `asked`(질문의
  단계), `columns`(그 단계의 열 — 질문의 클래스에서 가까운 것부터), `other_levels`(다른 단계의 열), `path`(세는 개체의 클래스에서 그 장소 열의 클래스까지
  건너는 클래스), `rule`: 질문이 말한 단계의 열로 묶고 더 좁거나 넓은 단계로 바꾸지 않는다. 장소 단계 열이 하나뿐이어도 낸다(0021 — 하나도 없으면 내지 않는다). 그 단계의 열이 없으면
  `columns` 가 비고, `rule` 은 다른 단계로 바꿔 답하지 말고 그 단계가 없다고 밝히라고(가장 가까운 단계를 쓰면 그렇게 썼다고 밝히라고) 말한다. 단계는 열 이름에 있는
  낱말(`countryname` → 나라)로, 그런 낱말이 없으면 장소 클래스의 이름 열(`Town.townname` → 도시)로 알아낸다. 인구·면적 같은 수치 열은 단계가 아니다.
  `path` 의 클래스와 개체 수 순위의 개체(`ranking.entity`)는 `focus` 에 들어간다.

#### Scenario: 가장 흔한 결제 방식
- **GIVEN** 예약 클래스에 글 속성 `paymentmethod` 가 있는 지어낸 온톨로지
- **WHEN** "What is the most common payment method?" 를 묻는다
- **THEN** `frequency.properties` 의 첫 번째는 `Booking.paymentmethod` 이고 `rule` 은 값 전체를 세며 쪼개지 않는다고 말하고, `ranking` 은 없다

#### Scenario: 예약에 바로 있는 금액
- **WHEN** 같은 온톨로지에 "What is the total amount of bookings per patron?" 를 묻는다
- **THEN** `direct_measures` 는 `Booking.totalamount` 하나이고 `reason` 이 그 열의 이름을 댄다
- **AND** 금액 열이 없는 구매 클래스에 같은 꼴로 물으면 `direct_measures` 가 없다

#### Scenario: 나라별
- **GIVEN** 도시 클래스 `Town` 에 `townname`·`regionname`·`countryname`·`population` 이 있다
- **WHEN** "How many bookings per country?" 를 묻는다
- **THEN** `geo_level` 은 `asked: ["country"]`, `columns: {country: ["Town.countryname"]}` 이고 `other_levels` 에 도시·지역의 열이 있으며 `Town.population` 은 없다
- **AND** 장소 말이 없는 질문("How many bookings per patron?")에는 `geo_level` 이 없다

#### Scenario: 인용한 값으로 거르는 질문은 빈도가 아니다 (0021)
- **WHEN** 같은 온톨로지에 "Top 3 patrons for payment method 'Card'" 나 "'Card' payment method 의 booking 건수는?" 를 묻는다(`Card` 는 `paymentmethod` 의 값)
- **THEN** `frequency` 가 없다

#### Scenario: 값 목록 클래스의 값 순위 (0021)
- **GIVEN** 품목이 값 목록 클래스 `Colour`(`colourid`·`colourname`)를 가리키는 지어낸 온톨로지
- **WHEN** "Which colours appear the most?", "Which are the top 5 colours?", "가장 많이 쓰인 colour 는?" 를 묻는다
- **THEN** `frequency.properties` 는 `["Colour.colourname"]` 이고 `ranking` 도 `both_bases` 요구도 없다

#### Scenario: 관계 한 번 건넌 기록의 금액 (0021)
- **WHEN** "What is the average amount per patron?" 를 묻는다(`Patron` 에는 금액 열이 없고 예약 `Booking` 에 `totalamount` 가 있다)
- **THEN** `direct_measures` 에 `Booking.totalamount` 가 `via` 「관계 한 번(Patron)」으로 있다
- **AND** `Booking` 에서 `totalamount` 를 뺀 온톨로지에 "What is the average amount per booking?" 를 물으면 항목 클래스 `BookingPart` 는 `direct_measures` 에 없다

#### Scenario: 장소 단계 열이 하나뿐이거나 없다 (0021)
- **GIVEN** 회원 `Member` 에 `countryname` 하나만 장소 열로 있는 지어낸 온톨로지
- **WHEN** "Which country has the most members?" 와 "Which region has the most members?" 를 묻는다
- **THEN** 앞의 질문은 `geo_level.columns` 가 `{country: ["Member.countryname"]}` 이고, 뒤의 질문은 `columns` 가 비고 `other_levels` 에 `Member.countryname` 이 있으며 `rule` 이 그 단계가 없다고 밝히라고 말한다

### Requirement: 말이 주어만 부르면 질문 글의 측정값 말로 단계를 고른다 (0021)

말(mentions)에서 단계 선택이 하나도 나오지 않으면, 판정은 말에 없는 질문 글의 측정값 말(quantity · units · amount · 수량 · 금액 …)을 말처럼 한 번 더
맞춰 단계 선택을 찾아야 한다(SHALL). 후보는 주어 클래스(덮인 말의 첫 일치)에서 관계를 세 번 이내로 건너 닿는 클래스로만 좁히고, 흐름 묶기(「단계는 한 흐름
안에서만」)는 그대로 적용하므로 거래의 반대편은 여전히 빠진다. 그렇게 찾은 선택에는 `from_question: true` 와 `classes`(주어에서 단계까지 건너는 클래스)를 싣고, 그
클래스들은 `focus` 와 줄인 지도에 들어가야 한다(SHALL). 말이 측정값을 직접 부르면(「units」) 예전처럼 그 말이 먼저다. 예전에는 말이 두 단계가 함께 다루는
주어(품목)만 부르면 단계 클래스가 판정의 길에 들어오지 않아, 단계를 말하지 않은 질문에도 한 단계로 조용히 답했다.

#### Scenario: 말이 품목 하나뿐이다
- **GIVEN** 요청 → 이행 흐름(`RequestItem`·`FulfilmentLine` 이 모두 `quantity`)의 지어낸 온톨로지
- **WHEN** "What is the total quantity for each product?" 를 말 `["product"]` 하나로 묻는다(「product 별 수량 합계는?」도 같다)
- **THEN** `from_question: true` 인 단계 선택의 후보가 `RequestItem`·`FulfilmentLine` 이고 `answer_each: true`, `answer_shape.required` 에 `each_stage` 가 있으며, 두 클래스가 `focus` 에 있다

#### Scenario: 질문 글에서도 거래의 반대편은 빠진다
- **WHEN** 사는 쪽·파는 쪽 온톨로지에 "Total quantity per article for patrons?" 를 말 `["article", "patrons"]` 로 묻는다
- **THEN** 단계 선택의 후보는 파는 쪽 항목뿐이다

#### Scenario: 실제 앱의 합성 거래 초안
- **WHEN** 합성 주문·송장 초안에 "What is the total quantity for each product?" 를 말 `["product"]` 로 묻는다
- **THEN** `from_question` 단계 선택이 `InvoicePart`·`OrderPart` 를 `answer_each` 로 준다

### Requirement: 판정은 지도 도구 안에서도 한 번에 온다

질의 에이전트의 지도 도구 `ontology_graph_schema` 에 `question`(질문 그대로)과 `mentions`(목록·JSON 문자열·쉼표로 이은 문자열)를 주면, 응답 맨 앞
`answerability` 에 `ontology_check_answerable` 과 **같은** 판정을 실어야 한다(SHALL). 진단 값(점수 내역·시간)은 빼고 `status`·`route`·`behavior`·
`reason`·`path`·`path_relationships`·`next_step`·`assumptions`·`state_properties`·`durations`·`measure_choices`·`ranking`·`frequency`·`direct_measures`·`geo_level`·`answer_shape`·`query_candidates`·`literals`·
`unchecked`·`draft_only`·`uncertified`·`golden_match`·`behavior_candidates` 와 줄인 `mentions`(일치 둘까지)·`uncovered`(가장 가까운 용어 둘과 후보)만
싣는다. 판정이 실패해도 지도는 그대로 주고 `answerability.error` 로 알려야 한다(SHALL). `question` 이 없거나 `classes`·`detail` 로 부르면 지도만
준다. `ontology_check_answerable` 은 따로 남아, 같은 뜻의 말로 바꿔 다시 볼 때 쓴다.

#### Scenario: 한 번의 호출
- **WHEN** 질의 에이전트가 `ontology_graph_schema(question="3일 넘게 늦어진 입고 선적은 어느 협력사 건이야?", mentions=["입고 선적", "협력사"])` 를 부른다
- **THEN** 응답은 `answerability`(상태 `answerable`, 선적에서 협력사까지의 경로) → `focus` → 요약 지도 순이고, 에이전트는 `ontology_check_answerable` 을 따로 부르지 않는다

### Requirement: 용어집 — 동의어와 인증

클래스·속성·관계·behavior 마다 동의어(한국어·영어)를 둘 수 있고, 동의어로 닿은 일치는 `signal: synonym` 으로 표시해야 한다(SHALL).
용어마다 인증 여부가 실려야 하고, `certified_only` 로 물으면 인증된 용어에만 닿은 말을 덮인 것으로 쳐야 한다(SHALL).
동의어와 인증은 발행한 뒤에만 판정에 쓰여야 한다(SHALL).

#### Scenario: 동의어로 묻는다
- **WHEN** "공급사별 발주 금액" 을 묻는다(「공급사」는 협력사 Supplier 의 동의어)
- **THEN** 「공급사」는 Supplier 에 `synonym` 으로 닿고 상태는 `answerable` 이다

#### Scenario: 인증된 용어만으로 답하라고 한다
- **WHEN** "안전재고가 가장 많은 품목은?" 을 `certified_only` 로 묻는다(안전재고 속성은 인증 전)
- **THEN** 상태는 `answerable` 이 아니고 인증 안 된 말에 「안전재고」가 있다. 같은 질문을 그냥 물으면 `answerable` 이다

### Requirement: 질문 속 값을 데이터로 확인한다

질문 속 필터 값(대문자 코드·따옴표 값)은 그 속성의 실제 값인지 확인해야 한다(SHALL). 같은 값이면 통과, 대소문자만 다르면 저장된
철자를 알려 주고, 가까운 값이면 되묻고(`needs_clarification`), 없는 값이면 부분 답(`partially_answerable`)이어야 한다(SHALL).
모델이 설명에 적어 둔 값("NORMAL/HIGH/URGENT")은 지금 그 값인 행이 없어도 맞는 값(`documented`)이어야 한다(SHALL).
데이터에 없는 이름은 발행된 골든 퀘스천 속 이름과 가까우면 그 이름을 들어 되물어야 한다(SHALL).

#### Scenario: 저장된 값
- **WHEN** "우선순위가 NORMAL 인 선적" 을 묻는다
- **THEN** NORMAL 은 Shipment.priority 의 값(`exact`)이고 상태는 `answerable` 이다

#### Scenario: 적어 둔 값
- **WHEN** "우선순위가 URGENT 인 선적" 을 묻는다(예제의 선적은 모두 NORMAL)
- **THEN** URGENT 는 `documented` 이고 상태는 `answerable` 이다

#### Scenario: 오타 값
- **WHEN** "우선순위가 URGNET 인 선적" 을 묻는다
- **THEN** 상태는 `needs_clarification` 이고 제안에 URGENT 가 있다

#### Scenario: 오타 이름
- **WHEN** "Shenzen Goldline PCB 의 발주" 를 묻는다
- **THEN** 상태는 `needs_clarification` 이고 "Shenzhen Goldline PCB" 인지 되묻는다

### Requirement: 검증된 Cypher behavior

behavior 는 SQL 말고 Cypher 템플릿(매개변수 `$name`)으로도 정의할 수 있고, 골든 퀘스천이나 동의어가 behavior 를 가리키면
판정은 `route: behavior` 와 그 이름을 돌려줘야 한다(SHALL). MCP 도구 `ontology_run_behavior` 는 발행된 behavior 를 매개변수로
실행해 행을 돌려줘야 한다(SHALL).

#### Scenario: 늦어진 입고 선적
- **WHEN** 골든 퀘스천 "3일 넘게 늦어진 입고 선적은 어떤 것이고, 어느 협력사의 어느 발주 건인가?" 를 묻고, 판정이 가리킨 `Shipment.late_inbound_shipments` 를 `min_days: 3` 으로 실행한다
- **THEN** 판정은 인증된 behavior 를 가리키고, 실행 결과는 SHP-03(9일)·SHP-02(7일)과 그 발주(PO-002·PO-001), 협력사 Shenzhen Goldline PCB 이다
