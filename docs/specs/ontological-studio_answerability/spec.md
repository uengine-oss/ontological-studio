# 답변 가능 판정 (answerability)

## Purpose

질의 에이전트가 답을 지어내기 전에, 발행된 온톨로지로 그 질문에 답할 수 있는지를 먼저 판정한다. 판정은 모델 추측이 아니라
규칙(어휘·관계 경로·인스턴스 확인)으로 하고 서버는 LLM 을 부르지 않는다. NVIDIA Auto Ontology 의 `check_answerable` 은 덮인
개체의 비율(0~1)만 돌려주는데, 이 도구는 상태와 이유를 돌려준다.

### Requirement: 다섯 가지 상태로 답한다

MCP 도구 `ontology_check_answerable` 은 질문과 질문 속 개념어를 받아 `answerable` · `partially_answerable` ·
`not_yet_answerable` · `needs_clarification` · `not_published` 중 하나와, 덮이지 않은 말·가장 가까운 후보·관계 경로를
돌려줘야 한다(SHALL). 발행된 모델만을 기준으로 해야 한다(SHALL).

#### Scenario: 데이터가 없는 질문
- **WHEN** 「공급망 운영 (예제)」에 "지난 분기 광고비는?" 을 묻는다
- **THEN** 상태는 `not_yet_answerable` 이고 덮이지 않은 말에 「광고비」가 있다

#### Scenario: 골든 퀘스천
- **WHEN** "3일 넘게 늦어진 입고 선적은 어느 협력사 건이야?" 를 묻는다
- **THEN** 상태는 `answerable` 이고, 구축 때 검증한 골든 퀘스천과 맞았다는 근거와 선적에서 협력사까지의 경로가 함께 온다

#### Scenario: 질문 속 상수
- **WHEN** "S-KR-01 협력사의 미결 발주는?" 을 묻는다
- **THEN** S-KR-01 은 실제 인스턴스(협력사 「한빛정밀」)로 확인되고 상태는 `answerable` 이다

#### Scenario: 발행되지 않은 스키마
- **WHEN** 발행되지 않은 스키마를 지정해 묻는다
- **THEN** 상태는 `not_published` 이고 "구축 대화에서 '발행해 줘'로 발행한 뒤 다시 물어보세요" 라고 안내한다

### Requirement: 질의 스킬은 답하기 전에 판정을 먼저 부른다

질의 스킬(MCP 경로·내장 도구 경로 둘 다)은 스키마를 읽은 뒤 질문마다 한 번 판정을 부르고, 상태에 따라 답하거나(경로·골든
행위 우선), 덮인 부분만 답하고 빈 곳을 말하거나, 지어내지 않고 멈추거나, 되묻거나, 발행을 안내해야 한다(SHALL).

#### Scenario: 판정이 불가이면 멈춘다
- **WHEN** 판정이 `not_yet_answerable` 이다
- **THEN** 에이전트는 Cypher 를 지어 실행하지 않고, 덮이지 않은 말과 가장 가까운 후보를 알려 준다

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
