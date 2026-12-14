## ADDED Requirements

### Requirement: behavior 를 실행하는 두 도구는 같은 실행기를 쓴다

MCP 도구 `ontology_invoke_behavior`(0.1.4)와 `ontology_run_behavior` 는 어느 쪽으로 불러도 그 behavior 를 실행해야 한다(SHALL) — 데이터소스에
바인딩된 클래스의 SQL behavior, 데이터 패브릭 가상 노드 위 클래스의 Cypher behavior(0.1.4 꼴), 그래프 전체의 Cypher behavior(`cypher_template`).
질의 스킬은 질문에 맞는 behavior 가 있으면 SQL 을 새로 쓰지 않고 `ontology_invoke_behavior` 로 실행해야 한다(SHALL).

#### Scenario: 0.1.4 에서 만든 가상 노드 behavior

- **GIVEN** 0.1.4 에서 가상 노드 위 클래스에 만든 Cypher behavior(템플릿이 `sql_template` 에 있음)
- **WHEN** 에이전트가 `ontology_run_behavior` 로 부른다
- **THEN** `ontology_invoke_behavior` 와 같은 결과(열 · 행 수)를 돌려준다

#### Scenario: 그래프 Cypher behavior

- **GIVEN** 바인딩 없는 클래스에 `cypher_template` 로 만든 behavior
- **WHEN** 에이전트가 `ontology_invoke_behavior` 로 부른다
- **THEN** 그래프(Bolt, 읽기 전용)에서 실행한 결과를 돌려준다
