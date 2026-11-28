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
- **AND** 품목 코드 열 `crm.sales_order.sku_code`·`wms.stock_daily.sku_code → erp.item.item_id` 가 `code_values` 근거로 제안되어, 잰 제안은 모두 아홉이다
- **AND** status · severity · qty · 날짜 열은 제안되지 않는다
- **AND** 모든 제안의 부모는 유일하고 일치 비율은 0.8 이상이다

### Requirement: 고른 제안은 가상 관계가 된다

사용자가 고른 제안은 고른 그래프에 가상 관계로 만들어져야 한다(SHALL). 양 끝 테이블을 읽는 가상 노드가 그 그래프에 없으면
먼저 만들고(부모는 부모 열을 키로), 실행될 문장을 미리 보여야 한다(SHALL).

#### Scenario: 제안대로 만든 관계로 두 DB 를 잇는 질의
- **WHEN** 제안된 관계를 모두 `scm` 그래프에 만든다
- **THEN** `MATCH (sh:Shipment)-[:REF_PO]->(po:PurchaseOrder)-[:SUPPLIER]->(s:Supplier) WHERE sh.delay_days > 3` 이 WMS 선적과 ERP 발주·협력사를 이어 답한다

### Requirement: 이력·사본·뷰 표와 감사 열은 관계의 끝이 되지 않는다

이름이 이력·사본(`_archive`·`_history`·`_bak`·`_log`·`_audit` 등)이고 본 표가 있거나 열이 본 표와 거의 같은 표는 `archive_of`,
카탈로그가 뷰라고 하거나 다른 표를 1:1 로 비추는 표(다른 데이터소스여도)는 `view_of`(`mirror`)로 기록만 하고 재지 않아야 한다(SHALL).
만든·고친 사람 열은 `audit_column` 으로 자식 후보에서 빠져야 한다(SHALL, `include_audit` 옵션으로만 켠다). 다른 표의 1:1 확장 표는
부모로 고르지 않아야 한다(SHALL, `extension_of`). 붙여 쓴 소문자 이름은 같은 카탈로그의 낱말로 잘라 읽어야 하고(SHALL) 그 낱말을
표마다 `name_parts` 로 돌려줘야 한다(SHALL). 같은 입력에는 같은 결과여야 한다(SHALL).

#### Scenario: 화면이 뷰·이력 표를 원본과 함께 보인다
- **WHEN** 제안 결과에 `kind: "view"` 인 표가 있다
- **THEN** 「뷰·이력 표」 아래 「뷰 x — y 를 비춥니다」(원본을 모르면 「원본을 모릅니다」)로 보이고 초안에서도 클래스로 만들지 않는다

### Requirement: 값으로 확인하지 못한 후보는 따로, 사람이 고른 것만

자식 열이 비어 있어(또는 표에 행이 없어) 값을 재지 못했지만 이름이 부모 키를 강하게 가리키면, 신뢰도 0.3 안팎의 `unverified` 로
`relationships` 와 따로 돌려줘야 한다(SHALL). 데이터소스 탭은 이것을 접힌 「확인 못 한 후보」로 보이고, 사람이 고른 것만 관계 만들기와
온톨로지 초안에 넣어야 한다(SHALL). 표의 `key_candidates` 는 비어 있을 수 있고, 그 표에 가상 노드가 필요하면 표 이름을 대어 알려야 한다(SHALL).
결과는 걸린 시간을 단계별로(`timing`: catalog · stats · graphs · checks · llm · judging ms) 실어야 한다(SHALL).

#### Scenario: 예제의 빈 열 후보
- **GIVEN** 예제 시스템이 쓰는 빈 표(독촉 요청·보류·안내 등)가 있는 erp · wms · crm
- **WHEN** 관계 제안을 받는다
- **THEN** 그 빈 열의 참조는 「확인 못 한 후보」에 28~30% 로 따로 나오고 기본으로 고르지 않는다
- **AND** 하나를 고르면 「선택한 관계 N개」가 하나 늘고 초안 계획에 그 관계가 실린다(끝 클래스를 만들 수 없으면 「뺀 관계」에 그 이유와 함께)
- **AND** 고르지 않은 것은 초안에 실리지 않는다

### Requirement: 다른 데이터소스의 사본은 값으로 찾아 원본 하나만 남긴다

카탈로그가 뷰라고 알려 주지 않아도, 두 표의 유일 키 값이 양쪽으로 서로 들어 있고(0.98 이상, 잰 값) 열 대부분이 같은 열이며
행이 같다는 것이 보이면(이름·코드 같은 내용 열의 값이 같음, 같은 행 식별자, 같은 순서의 같은 표본 값, 또는 같은 표 이름에서 한쪽 열이
모두 다른 쪽 열) 사본으로 알아봐야 한다(SHALL). 스키마·데이터소스가 달라도 같다. 행 메타데이터(행 식별자·감사 열·날짜, 대부분의 표에
있는 이름 열)는 근거로 세지 않아야 한다(SHALL). 묶음마다 하나만 원본으로 남기고(카탈로그가 표라고 하는 것 → 선언된 키가 있는 것 →
키가 NOT NULL 인 것 → 이름으로 더 많이 가리켜지는 것 → 다른 쪽 열을 다 가진 것 → 표가 많은 데이터소스의 것 → 열이 많은 것), 나머지는
`kind: "view"`·`view_of: <원본>`·`mirror: true` 로 기록해야 한다(SHALL). 사본은 부모도 자식도 아니고, 원본을 1:1 확장 표(`extension_of`)로
만들지 않아야 한다(SHALL). 사본을 찾는 측정이 측정 예산의 절반을 넘으면 건너뛰고 `notes` 에 그렇게 적어야 한다(SHALL). 카탈로그가 뷰라고
알려 준 표는 `view_of` 이되 `mirror` 는 거짓이다.

#### Scenario: 다른 데이터소스에 원본을 비추는 표
- **GIVEN** 한 데이터소스의 표 두 개를, 다른 데이터소스가 같은 키 값·같은 열(일부만 골라도)로 다시 보여 준다
- **WHEN** 두 데이터소스로 관계 제안을 받는다
- **THEN** 다시 보여 주는 쪽의 표는 `kind: "view"`, `view_of` 가 원본 표, `mirror: true` 이고 `rejected` 에 표 단위 `view_of` 로 남는다
- **AND** 그 표를 끝으로 하는 제안은 없고, 원본을 가리키는 참조는 그대로 원본으로 제안되며, 원본의 `extension_of` 는 비어 있다
- **AND** `notes` 에 값으로 찾은 사본이 있다고 적히고, 데이터소스 탭 「뷰·이력 표」에 「사본 x — y 와 같은 행을 담습니다」로 보인다

#### Scenario: 키만 같은 1:1 표는 사본이 아니다
- **WHEN** 예약 하나에 결제 하나처럼 키 값 집합이 같지만 각자 다른 열을 가진 두 표를 잰다
- **THEN** 둘 다 `kind: "table"` 이고 결제 → 예약은 `cardinality: "1:1"` 관계로 제안된다

### Requirement: 측정값 열은 1, 2, 3… 으로 매긴 키에 우연히 들어가도 잇지 않는다

식별자 이름이 아닌(키 접미사·그 표의 키·`_ref`/`_fk` 가 아닌) 정수 열이 측정값으로 읽히면 — 이름에 측정 낱말이 있고(`population`·`total`·
`*seconds` 등) 값이 퍼져 있거나, 거의 모든 행이 크고(1,000 이상) 퍼진(최소와 최대가 10배 이상) 값이면 — 이름 근거 없이 값만으로 재지
않아야 한다(SHALL). 1, 2, 3… 으로 촘촘히 매긴 키는 범위 안의 어떤 수든 "담기" 때문이다. 이런 열은 거절 사유 `value_only_serial` 로 그
키와 함께 기록하고 측정하지 않아야 한다(SHALL). 데이터소스 탭은 「측정값 열 — 1, 2, 3… 으로 매긴 키에 우연히 들어감」으로 보여야 한다(SHALL).
식별자 이름이 없어도 값이 되풀이되는 참조 열(문서의 `owner` → 직원 키)은 예전처럼 값만으로 잴 수 있어야 한다(SHALL).

#### Scenario: 인구 열과 일련번호 키
- **GIVEN** 1부터 매긴 키가 십만 개인 표와, 인구처럼 1,200~4,900 사이로 퍼진 정수 열을 가진 표
- **WHEN** 관계 제안을 받는다(값만 재면 겹침 비율은 1이다)
- **THEN** 인구 열은 `relationships`·`unverified` 어디에도 없고, `rejected` 에 `value_only_serial` 로 그 키와 함께 있으며, 그 쌍은 한 번도 재지 않았다

### Requirement: 키 후보는 측정값·플래그·날짜·상태가 아니고, 선언된 키가 맨 앞이다

표마다 `key_candidates`(새 가상 노드가 키로 쓸 열, 좋은 순)는 선언된 키(타입이 무엇이든 늘 맨 앞) → 표의 키 이름을 닮은 열 → 다른 식별자 →
그 밖의 유일한 열 순이어야 한다(SHALL). 수량·가격 같은 측정값, 플래그, 날짜, 상태 열은 표본에서 유일해도 후보가 되지 않아야 한다(SHALL).
동률은 카탈로그의 열 순서를 따른다. 행이 하나뿐인 표는 표의 키 이름을 닮은 열을, 없으면 키 접미사가 붙은 열들을 후보로 내야 한다(SHALL).
후보가 없으면 빈 목록이다.

#### Scenario: 예제의 일별 재고 표
- **WHEN** erp · wms · crm 으로 관계 제안을 받는다
- **THEN** `wms.stock_daily` 의 `on_hand_qty` 는 표본 10행에서 값이 모두 다르지만 키 후보가 아니고, 이 표의 `key_candidates` 는 비어 있다
- **AND** 그 표를 자식으로 하는 제안을 만들려 하면 키로 쓸 열이 없다고 표 이름을 대어 알린다

#### Scenario: 선언된 키가 날짜 열이다
- **WHEN** 카탈로그가 시각 열을 키로 선언한 표를 잰다
- **THEN** 그 표의 `key_candidates` 는 그 시각 열 하나로 시작한다

### Requirement: `<x>_code` 열은 같은 모양의 코드로 키를 가진 표를 가리킬 수 있다

키 접미사가 붙은 텍스트 열이 코드 모양의 값(`I-PCB`·`USD` 처럼)을 가지면, 값 종류가 값만으로 재는 문턱보다 적어도 같은 모양의 코드로
키를 가진 부모와 재야 한다(SHALL, 이름 규칙 `code_values`). 표본의 값이 **모두** 부모에 있을 때만 받아들이고(SHALL), 이름 근거가 약하므로
신뢰도는 0.6 을 넘지 않아야 한다(SHALL). 키 접미사가 없는 상태 열은 이 규칙의 자식이 아니다.

#### Scenario: 판매 주문의 품목 코드
- **WHEN** erp · wms · crm 으로 관계 제안을 받는다
- **THEN** `crm.sales_order.sku_code → erp.item.item_id` 가 `code_values` 근거로, 신뢰도 0.6 이하로 제안된다
- **AND** `crm.sales_order.status` 는 자식이 되지 않는다

#### Scenario: 코드 하나가 부모에 없다
- **WHEN** 코드 열의 값 하나가 부모 키에 없다
- **THEN** 그 쌍은 제안되지 않는다

### Requirement: 역할 접두가 붙은 참조와 자기 참조를 읽는다

키 접미사로 끝나고 더 강한 근거가 없는 열의 이름이 두 글자 이상의 역할 뒤에 부모의 실체 이름(붙여 쓴 표 이름·키 이름 전체, 또는 다른 표가
함께 쓰지 않는 여러 낱말 이름의 첫·끝 낱말)으로 끝나면 `role_part` 근거로 재야 한다(SHALL). 부모 키는 같은 타입 계열이고 표본 값이 **모두**
그 안에 있어야 하며, 그때는 작은 참조 표의 낮은 값 종류 제한을 적용하지 않는다(SHALL). 여러 표가 함께 쓰는 낱말이면 근거가 되지 않고,
똑같이 좋은 `role_part` 부모가 둘이면 `ambiguous` 로 거절해야 한다(SHALL).
같은 표 안에서는 다른 열이 그 표 자신의 이름 앞에 역할을 붙인 이름이면(`mentorstaffmemberid` in `staffmembers`, `previous_order_id` in `orders`)
`self_role` 근거의 자기 참조로 읽고 `evidence.role` 에 역할을 실어야 한다(SHALL). 역할 뒤가 다른 표의 이름이면 자기 참조가 아니다.

#### Scenario: 작은 참조 표를 가리키는 역할 열
- **GIVEN** 행 다섯의 구역 표(`zones.zoneid`)와, `tozoneid`·`pickupzoneid` 열을 가진 소포 표
- **WHEN** 관계 제안을 받는다
- **THEN** `tozoneid → zones.zoneid` 는 `role_part`, `pickupzoneid` 는 사전 자르기(pickup + zone + id)로 `table_token` 이며, `tozoneid` 의 신뢰도는 0.7 이상이다
- **AND** `tozoneid` 의 값 하나라도 구역 표에 없으면 제안되지 않고 `low_overlap` 으로 거절된다

#### Scenario: 이전 주문
- **WHEN** 주문 표의 `previous_order_id` 를 잰다
- **THEN** `orders.order_id` 로 가는 자기 참조가 `self_role` 로 제안된다

### Requirement: 드문 열은 채워진 값으로 잰다

자식 열의 값은 늘 비어 있지 않은 값으로 재야 한다(SHALL) — 통계 표본(앞 행들)에 값이 하나도 없던 열도 그 뒤의 값으로 잰다. 표본 행의
10% 미만에만 값이 있는 열은 `evidence.sparse: true`, `non_null_share`, `detail` 을 싣고 신뢰도를 0.9 배 해야 한다(SHALL). 재 보니 값이 하나도
없거나 표에 행이 없으면 `unverified` 로 보내야 한다(SHALL, 위 「값으로 확인하지 못한 후보」). 빈 열인지 드문 열인지는 측정 한 번으로 가린다.

#### Scenario: 나중에야 채워지기 시작한 열
- **GIVEN** 앞 1,000행에는 비어 있고 마지막 몇십 행에만 값이 있는 참조 열
- **WHEN** 관계 제안을 받는다
- **THEN** 그 열은 값이 모두 부모에 있는 관계로 제안되고 `evidence.sparse` 는 참, `non_null_share` 는 0, `unverified` 는 거짓이다

### Requirement: 값은 쟀지만 근거가 약한 후보는 검토용으로 따로 둔다

재 보니 값은 모두 들어 있지만 그것만으로는 근거가 약한 쌍은 `relationships` 가 아니라 `unverified` 에 `evidence.unverified: false` 와
`evidence.review`(사유)를 달아 내야 한다(SHALL):
- `low_cardinality` — 식별자처럼 이름 붙은(`*_id`·`*code`) 값 종류가 적은 열이 이름 근거 없이 작은 참조 표(행 250개 이하, 같은 타입 계열)의 키에
  모두 들어간다. 값이 참조 표를 가려낼 때만이다 — 그 값을 담을 수 있는 작은 참조 표가 하나뿐이거나, 그 표의 키가 1, 2, 3… 이 아닌 경우(코드,
  빈 번호). 1, 2, 3… 으로 매긴 참조 표가 여럿이면 아무것도 말하지 않고 재지도 않는다(`rejected` 의 `low_cardinality`). 그 값을 모두 담는
  다른 참조 표는 `evidence.alternatives`(`표.열`)에 싣는다.
- `tiny_table` — 행이 셋 이하인 표의 열이 약한 이름 근거(`role_part`·`code_values`)로 값 하나를 맞혔다.

검토용 후보는 다른 측정이 다 끝난 뒤 남은 예산으로만 재야 하고(SHALL), 신뢰도는 0.25(다른 후보가 있으면 0.2)여야 한다(SHALL). 데이터소스 탭은
「확인 못 한 후보」 안에서 근거 칸에 「검토: 값 종류가 적은 코드 열」·「검토: 행이 3개 이하인 표」를, 다른 후보가 있으면 「다른 후보 a, b, c 외 N개」
(마우스를 올리면 전부)를 보이고, 검토 후보가 무엇인지 설명 한 줄을 더해야 한다(SHALL). 검토 후보도 기본으로 고르지 않는다.

#### Scenario: 빈 번호로 매긴 운송 방식 표
- **GIVEN** 키가 10·20·30·40 인 운송 방식 표와 1~60 으로 매긴 지역 표, 그리고 값이 10·20·30 뿐인 `legtypeid` 열
- **WHEN** 관계 제안을 받는다
- **THEN** `legtypeid → 운송 방식.modeid` 가 `unverified` 에 `review: "low_cardinality"`, `alternatives: ["…regions.regionid"]` 로, 신뢰도 0.7 미만으로 나오고 `relationships` 에는 없다
- **AND** 값이 1·2·3 뿐인 열은 두 참조 표 어느 쪽인지 말할 수 없어 재지 않고 `low_cardinality` 로 거절된다

#### Scenario: 화면에서 검토 후보를 본다
- **WHEN** 결과에 `evidence.review` 가 있는 후보가 있다
- **THEN** 「확인 못 한 후보」를 펼치면 그 행의 근거에 「검토: …」와 「다른 후보 …」(앞 세 개 + 나머지 수)가 보이고, 체크는 꺼져 있다

### Requirement: 행이 아주 적은 표

행이 하나도 없는 표는 이름만으로 키를 정하고(선언된 키, 표의 키 이름을 닮은 열, 또는 키 접미사가 붙은 유일한 열) 확인 못 한 후보의 부모로만
쓰여야 한다(SHALL). 행이 하나뿐인 표(모든 열이 값 하나로 "유일")는 이름으로 키를 정하고, 이름이 그 표를 가리키는 자식의 부모로만 쓰여야
한다(SHALL) — 이름 없이 값만 맞는 열은 그 표를 가리키지 않는다. 그 표에서 나가는 참조는 이름이 강하면 보통처럼 재되(값 하나라 신뢰도가 낮다)
약한 이름이면 `tiny_table` 검토 후보다. 행 하나짜리 표를 그대로 비춘 다른 표는 두 번째 부모가 아니라 사본(`mirror`)이다(SHALL).

#### Scenario: 행 하나짜리 설정 표
- **GIVEN** 행이 하나인 설정 표(표의 키 이름을 닮은 열, 도시 표를 가리키는 역할 접두 열 `…cityid`, 구역 표를 가리키는 `tozoneid`)와, 그 설정 표의 키를 같은 이름으로 가리키는 열을 가진 작업 표
- **WHEN** 관계 제안을 받는다
- **THEN** 설정 표의 첫 키 후보는 키 이름을 닮은 열이고, 작업 표의 그 열은 `table_key` 로 제안된다
- **AND** 도시 참조는 표본 1/1 로 제안되지만 신뢰도는 0.9 미만이고, `tozoneid` 는 `tiny_table` 검토 후보로만 나온다

### Requirement: 측정은 회차마다 묶어 나란히 보낸다

값 겹침 측정은 회차(round)로 나눠야 하고, 실행기가 나란히 잴 수 있으면(일꾼 2개 이상) 그 회차의 쌍을 한 목록으로 보내야 한다(SHALL). 회차는 각 자식 열의 다음 후보 층(같은 이름 강도의 후보들, 값만의
후보는 하나씩)을, 모든 열의 첫 층을 둘째 층보다 먼저, 강한 이름 근거부터. 강한 이름의 자식은 받아들여지는 층에서 멈추고 더 약한 후보는 재지
않는다(`weaker_than`, 확장 표의 키면 `extension_of`). 실행기(`suggest.py` → `fabric.py`)는 한 회차를 `OG_SUGGEST_WORKERS`(기본 4)개의 Bolt 세션으로 나눠
재고, 세션은 일꾼마다 하나를 끝까지 써야 한다(SHALL). 결과의 순서·내용은 일꾼 수와 무관해야 하고(SHALL), 한 쌍의 측정 실패는 그 쌍만
`overlap_error` 로 거절해야 한다(SHALL). 같은 쌍을 두 번 재지 않는다. 결과에는 `checks`·`rounds`, 원천에 보낸 문장 수 `queries`
(catalog·stats·overlap), `workers`, 단계별 `timing`, 전체 `elapsed_ms` 가 실려야 한다(SHALL).

#### Scenario: 묶어 재도 하나씩 잰 것과 같다
- **WHEN** 같은 카탈로그를 회차 묶음으로 한 번, 하나씩 한 번 판단한다
- **THEN** `relationships` 와 `rejected` 가 같고, `checks` 는 회차 목록 길이의 합이며, 회차 수는 측정 수보다 적다

#### Scenario: 예제 세 데이터소스의 측정 시간
- **WHEN** 브리지 `POST /fabric/relationships/suggest` 로 erp · wms · crm 을 잰다
- **THEN** 응답에 `timing`·`queries`·`workers` 가 있고 1초 안에 끝난다

### Requirement: 레거시 모더나이저도 같은 판단으로 FK 를 찾는다

관계 찾기는 Robo Architect 에도 따로 공급된다. 카탈로그 서비스(robo-data-catalog)는 같은 판단을 `POST /robo/schema/infer-relationships`
로 내놓아야 한다(SHALL) — Ontological 패브릭이 설정되어 있으면 그 측정(Bolt 위 `SHOW COLUMN STATS`·`SHOW VALUE OVERLAP`)으로, 없으면
robo-data-fabric 의 SQL 로 같은 측정을 해서. 응답은 데스크톱 브리지와 같은 모양(`relationships`·`unverified`·`rejected`·`tables`·`options`·
`timing` …)이고, 모르는 옵션 키는 400 이어야 한다(SHALL). 메타데이터 보강도 같은 판단으로 FK 를 추론하고, 근거·신뢰도와 함께 저장해야
한다(SHALL). DDL 로 선언된 FK 와 사용자가 만든 FK 는 덮어쓰지 않아야 한다(SHALL).

#### Scenario: 같은 행이면 같은 판단
- **WHEN** 카탈로그 엔드포인트로 같은 표들을 패브릭 경로로 한 번, SQL 경로로 한 번 판단한다
- **THEN** 두 결과의 `relationships`·`rejected` 는 relinfer 를 바로 돌린 것과 같고, 이미 선언된 FK 는 다시 제안되지 않고 `already` 에 있다

#### Scenario: 실제 PostgreSQL 의 예제 업무 DB
- **WHEN** 기본 키만 선언된 카탈로그로 FK 추론을 돌린다
- **THEN** 데스크톱과 같은 아홉 관계(같은 이름 다섯 · 다른 DB·다른 이름 둘 · 품목 코드 `code_values` 둘)가 근거와 함께 저장된다

### Requirement: 판단 모듈은 한 곳에만 있고 데스크톱은 고정한 복사본을 쓴다

relinfer(코어 `relinfer.py`, 패브릭 어댑터 `fabric.py`, 그 명령 입구 `suggest.py`, 시험)의 집은 robo-data-catalog `relinfer/` 여야 한다(SHALL).
데스크톱의 `resources/relinfer` 는 고정한 카탈로그 커밋의 복사본이고 그 커밋과 파일별 해시를 `UPSTREAM.json` 에 적어야 한다(SHALL).
복사본이 그 커밋과 다르거나(여기서 고친 파일, 목록에 없는 `.py`) 기록이 커밋과 맞지 않으면 시험과 빌드가 실패해야 한다(SHALL).
바꾸는 길은 카탈로그에서 고쳐 커밋하고 `scripts/sync-relinfer.sh <커밋>` 으로 가져오는 것 하나다.

#### Scenario: 데스크톱에서 직접 고친다
- **WHEN** `resources/relinfer/fabric.py` 를 데스크톱에서 고치고 `node --test test/relinfer-vendored.test.js`(또는 `npm run dist`)를 돌린다
- **THEN** 「fabric.py: differs from robo-data-catalog <커밋>」으로 실패한다

#### Scenario: 카탈로그의 새 커밋을 가져온다
- **WHEN** 카탈로그에서 relinfer 를 고쳐 커밋하고 `bash scripts/sync-relinfer.sh <커밋>` 을 돌린다
- **THEN** `UPSTREAM.json` 의 커밋이 바뀌고, 단위 시험·점수(`test/relinfer-score.py`)·브리지 시험이 카탈로그 쪽과 같은 수로 통과한다
