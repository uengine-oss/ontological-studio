# 온톨로지 그래프 편집 — 노드 자리 유지와 클래스의 행위

## Purpose

구축 화면의 「그래프」 탭에서 스키마를 고치면(화면에서든 에이전트가 하든) 그래프가 다시 그려진다. 예전에는 다시 그릴 때마다
자동 배치를 새로 돌려서, 사람이 끌어 놓은 노드와 방금 고친 노드의 자리를 잃었다. 그래프는 사람이 만든 배치를 지키고,
바뀐 것만 제자리에서 반영해야 한다. 그리고 클래스를 누르면 속성뿐 아니라 그 클래스의 행위(Cypher·SQL behavior, 키네틱 액션)도
보기와 편집 모두에서 보여야 한다.

### Requirement: 노드는 사람이 놓은 자리에 머문다

그래프는 노드마다 자리를 기억해야 한다(SHALL). 기억은 보기(스키마·엔티티)와 스키마 필터마다 따로 두고, 사람이 노드를 끌어
놓을 때와 배치가 끝날 때 갱신한다. 스키마·개수·그래프 데이터가 바뀌면 그래프를 지우고 다시 그리지 않고, 있던 노드의
데이터만 고치고 사라진 것은 빼고 새것은 더해야 한다(SHALL). 이때 있던 노드의 자리와 화면(확대·이동)은 그대로여야 한다(SHALL).
자동 배치는 기억이 하나도 없을 때(처음 그릴 때)와 사람이 배치 방식을 고르거나 「다시 배치」를 누를 때만 돌아야 한다(SHALL).

#### Scenario: 끌어 놓은 뒤 스키마를 고친다
- **WHEN** 사람이 Supplier 노드를 끌어 옮기고, 에이전트처럼 클래스 Carrier 와 관계 CARRIED_BY(Shipment→Carrier)를 더한 뒤, 화면에서 PurchaseOrder 에 속성 memo 를 더해 저장한다
- **THEN** 있던 노드 7개가 모두 그 자리에 있고 Supplier 는 끌어 놓은 자리에 있다
- **AND** 확대·이동이 바뀌지 않는다
- **AND** PurchaseOrder 가 선택된 채로 자세히 보기에 memo 가 보인다

#### Scenario: 다른 탭에 다녀오거나 앱을 다시 켠다
- **WHEN** 「정보」 탭으로 갔다가 「그래프」로 돌아온다, 또는 앱을 닫았다 다시 켠다
- **THEN** 모든 노드가 떠나기 전 자리에 있다

### Requirement: 새 노드는 이웃 곁의 빈자리에 들어온다

자리가 기억되지 않은 새 노드는, 자리가 있는 이웃 노드 곁에서 다른 노드와 겹치지 않는 자리에 놓여야 한다(SHALL). 이웃이
없으면 그림 아래 줄에 놓는다. 이웃 노드 탐색·검색 결과·에이전트 궤적으로 더해지는 노드도 같다(그래프 전체를 다시 배치하지
않는다). 방금 들어온 노드는 잠시 테두리로 표시해야 한다(SHOULD).

#### Scenario: 에이전트가 클래스를 더한다
- **WHEN** Shipment 와 관계로 이어진 새 클래스 Carrier 가 생긴다
- **THEN** Carrier 는 Shipment 에서 400px 안에 있고 가장 가까운 다른 노드와 85px 이상 떨어져 있다

### Requirement: 이름을 바꾼 클래스는 자리를 물려받는다

그래프에서 클래스 이름을 바꾸면 새 이름의 노드가 옛 노드의 자리에 놓이고, 자세히 보기는 새 이름의 클래스를 계속 보여야
한다(SHALL). 다른 곳에서 바뀌어 노드 하나가 사라지고 하나가 생긴 경우도 같은 자리를 물려준다.

#### Scenario: Carrier 를 Forwarder 로
- **WHEN** Carrier 를 편집해 이름을 Forwarder 로 바꿔 저장한다
- **THEN** Forwarder 는 Carrier 가 있던 자리에 있고 선택된 채이며, 다른 노드는 움직이지 않는다

### Requirement: 클래스의 행위가 보기에 보인다

클래스를 누르면 자세히 보기에 「속성」(이름·타입)과 「행위」가 따로 보여야 한다(SHALL). 행위에는 그 클래스의 behavior(종류
Cypher·SQL, 설명, 매개변수와 기본값, 골든 퀘스천, 인증·검증 표시)와 키네틱 액션(설명, 매개변수, 읽기·쓰기, 단계와 시스템,
골든 커맨드)이 들어간다. 바인딩이 없는 클래스의 Cypher behavior 도 보여야 한다(SHALL).

#### Scenario: Shipment 의 행위
- **WHEN** Shipment 를 누른다
- **THEN** 행위에 `late_inbound_shipments` 가 Cypher·인증 표시, 매개변수 `min_days: integer = 3`, 골든 퀘스천과 함께 보이고 액션 `expediteShipment` 도 보인다

#### Scenario: 액션이 있는 클래스
- **WHEN** 액션이 정의된 클래스를 누른다
- **THEN** 그 클래스의 액션이 모두 행위에 보인다

### Requirement: 클래스 편집에서 행위를 고친다

클래스 편집 폼에는 속성 아래에 행위 목록이 있어야 한다(SHALL). 행위는 클래스 저장과 따로, 항목마다 바로 저장된다.
- Cypher behavior 는 그 자리에서 편집·추가할 수 있어야 한다(SHALL): 이름, 설명, 골든 퀘스천, 매개변수(이름·타입·기본값),
  읽기 전용 Cypher. 저장할 때 시험 실행을 거치고, 쓰기 Cypher·실행 실패는 저장되지 않는다. 설명만 고치면 인증이 유지되고,
  Cypher·매개변수가 바뀌면 인증이 풀렸다고 알려야 한다(SHALL).
- SQL behavior 와 액션의 「편집기에서 열기」는 「정보」 탭의 클래스 편집기를 그 탭(동작·액션)과 그 항목이 열린 채로 띄워야 한다(SHALL).
- 행위·액션은 확인을 받고 지울 수 있다.

#### Scenario: Cypher behavior 를 그 자리에서 고친다
- **WHEN** Shipment 를 편집해 `late_inbound_shipments` 의 「여기서 편집」을 누르고 설명을 바꿔 저장한다
- **THEN** 편집 칸에 저장된 Cypher 가 불러와져 있었고, 저장 뒤 설명이 바뀌고 Cypher 는 그대로이며 인증이 유지된다
- **AND** 그래프의 노드는 움직이지 않는다

#### Scenario: Cypher behavior 를 더하고 지운다
- **WHEN** 「+ Cypher 행위」로 `shipment_total`(`MATCH (n:Shipment) RETURN count(n) AS shipments`)을 저장하고, 다시 ✕ 로 지운다
- **THEN** 저장할 때 시험 실행을 통과했다고 알리고 목록에 보이며, 지운 뒤에는 목록과 저장소에서 없어진다

#### Scenario: 액션은 편집기로
- **WHEN** 액션의 「편집기에서 열기」를 누른다
- **THEN** 「정보」 탭에 그 클래스의 편집기가 「액션」 탭으로 열리고 그 액션이 편집 칸에 올라 있다

### Requirement: behavior 정의를 REST 로 읽고 쓴다

`PUT /api/schema/classes/{class}/behaviors/{name}` 은 `sql_template` 대신 `cypher_template` 을 받을 수 있어야 하고(SHALL),
`synonyms` 를 보내지 않으면 저장된 동의어를 그대로 둬야 한다(SHALL). `GET /api/schema/classes/{class}/behaviors/{name}`
(`schema_name` 선택)은 템플릿을 포함한 정의 하나를 돌려줘야 하고, 없으면 오류 값을 돌려줘야 한다(SHALL). 스키마 읽기·MCP 에는
여전히 템플릿이 나가지 않는다.

#### Scenario: REST 로 Cypher behavior
- **WHEN** 바인딩 없는 Supplier 에 Cypher behavior 를 PUT 하고 같은 이름을 GET 한다
- **THEN** 시험 실행을 거쳐 저장되고, GET 은 `behavior_type: cypher`, 같은 템플릿·매개변수·동의어를 돌려준다
- **AND** 동의어 없이 다시 PUT 해도 동의어가 남고, 쓰기 Cypher 는 저장되지 않는다

### Requirement: 영어 모드

새 화면 글(행위 칸, 종류·인증 표시, Cypher 편집 칸, 저장·삭제 알림, 확인 창)은 영어 모드에서 영어로 보여야 한다(SHALL).
예제 Cypher behavior 의 설명·매개변수 설명도 영어 모드 예제에서는 영어다.

#### Scenario: 영어 모드의 클래스 자세히 보기
- **WHEN** 영어 모드에서 Shipment 를 누르고, 편집에서 Cypher behavior 를 열어 저장하고, 액션이 있는 클래스를 누른다
- **THEN** 자세히 보기·편집 폼·알림에 한글이 없다
