# 관계 제안 (relationship-suggest)

## Purpose

키(외래 키)가 선언되지 않은 원천에서, 값이 실제로 이어지는 열을 찾아 가상 관계로 제안한다. 엔진은 측정만 하고
(`SHOW COLUMN STATS`, `SHOW VALUE OVERLAP`), 어느 쌍이 관계인지는 Studio 가 근거와 함께 판단한다. 데이터소스가 달라도
제안한다. NVIDIA Auto Ontology 는 연결 하나 안에서만 조인을 찾고 임베딩 키가 없으면 추론을 건너뛰며 근거를 남기지 않는다.
레거시 모더나이저의 옛 추론은 이름이 거의 같아야만 후보로 삼고 부모의 유일성을 보지 않았다.

### Requirement: 엔진은 원천을 복사하지 않고 잰다

`SHOW COLUMN STATS FROM <데이터소스>.<테이블> [SAMPLE n]` 은 앞 n행(기본 1000)으로 열마다 NULL 수·고유 값 수·유일 여부·
가장 많은 값 다섯·짧은 표본을 돌려줘야 한다(SHALL). `SHOW VALUE OVERLAP FROM a.t(c) IN b.u(d) [SAMPLE n]` 은 자식 열의
고유 값 최대 n개(기본 200) 중 부모 열에 있는 수와 비율, 부모 값이 자기 표본에서 유일한지를 돌려줘야 한다(SHALL).
둘 다 원천에 쓰지 않아야 한다(SHALL).

#### Scenario: 상태 값은 키처럼 보이지 않는다
- **WHEN** 발주의 `status` 를 협력사의 `status` 에 대어 잰다
- **THEN** 값은 모두 겹치지만 `parent_unique` 는 거짓이다

#### Scenario: 실제 참조
- **WHEN** 발주의 `supplier_id`(bigint)를 협력사의 `supplier_id`(int)에 대어 잰다
- **THEN** 자식 고유 값 12개가 모두 부모에 있고(`ratio` 1), 부모는 유일하며, 비교는 부모의 타입으로 한다

### Requirement: 부모가 유일하고 자식 값의 80% 이상이 있어야 제안한다

제안은 부모 열이 유일하고 자식 값 표본의 80% 이상이 부모에 있을 때만 해야 한다(SHALL). 상태·플래그·수량·날짜 열은 자식이
되지 않아야 한다(SHALL). 제안마다 근거(표본 일치 수, 부모 유일, 맞은 이름 규칙)와 신뢰도를 보여야 한다(SHALL). 거른 후보는
이유와 함께 보여야 한다(SHALL).

#### Scenario: 예제 업무 DB 세 곳에서 관계를 제안받는다
- **GIVEN** 예제 데이터소스 erp · wms · crm 과 관계가 없는 새 그래프 `scm`
- **WHEN** 데이터소스 탭의 「관계 제안」에서 세 데이터소스를 골라 제안을 받는다
- **THEN** 같은 이름의 참조 다섯(발주→협력사, 발주 줄→발주·품목, 판매 주문→고객, 클레임→판매 주문)이 제안되고
- **AND** 다른 DB·다른 이름의 참조 `wms.shipment.ref_po_no → erp.purchase_order.po_id`, `wms.shipment.vendor_code → erp.supplier.supplier_id` 도 제안된다
- **AND** status · severity · qty · 날짜 열은 제안되지 않는다
- **AND** 모든 제안의 부모는 유일하고 일치 비율은 0.8 이상이다

### Requirement: 고른 제안은 가상 관계가 된다

사용자가 고른 제안은 고른 그래프에 가상 관계로 만들어져야 한다(SHALL). 양 끝 테이블을 읽는 가상 노드가 그 그래프에 없으면
먼저 만들고(부모는 부모 열을 키로), 실행될 문장을 미리 보여야 한다(SHALL).

#### Scenario: 제안대로 만든 관계로 두 DB 를 잇는 질의
- **WHEN** 제안된 관계를 모두 `scm` 그래프에 만든다
- **THEN** `MATCH (sh:Shipment)-[:REF_PO]->(po:PurchaseOrder)-[:SUPPLIER]->(s:Supplier) WHERE sh.delay_days > 3` 이 WMS 선적과 ERP 발주·협력사를 이어 답한다

### Requirement: 레거시 모더나이저도 같은 판단으로 FK 를 찾는다

카탈로그 서비스의 메타데이터 보강은 같은 판단 모듈로 FK 를 추론하고, 근거·신뢰도와 함께 저장해야 한다(SHALL). DDL 로
선언된 FK 는 덮어쓰지 않아야 한다(SHALL).

#### Scenario: 실제 PostgreSQL 의 예제 업무 DB
- **WHEN** 기본 키만 선언된 카탈로그로 FK 추론을 돌린다
- **THEN** 데스크톱과 같은 일곱 관계가 근거와 함께 저장된다
