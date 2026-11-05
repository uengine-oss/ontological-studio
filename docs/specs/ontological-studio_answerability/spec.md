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
