# 예제 업무 DB (ERP · WMS · CRM)

시연 2~5단계에서 쓰는 DB입니다. **Studio를 설치하면 앱이 이 DB를 자동으로 만들고 연결하므로 따로 실행할 것은 없습니다.** 이 폴더의 파일은 시연 전에 데이터를 확인하거나, 질문을 받았을 때 근거를 보여 주기 위한 참고본입니다.

- `sample.sql`: 앱이 처음 실행될 때 만드는 DB(데이터베이스 `sample`, 스키마 `erp` · `wms` · `crm`)
- `services.sql`: 조치 시연용 컬럼·테이블(선적 우선순위 등). 예제 ERP · WMS · CRM 서비스가 씁니다
- `fabric.cypher`: 그 DB를 복사하지 않고 그래프 `sample`에 가상 노드 · 관계로 잇는 문장

원본은 저장소의 `resources/sample/`입니다. 앱 버전이 바뀌면 이 폴더 대신 원본을 기준으로 다시 확인하십시오.

## 시스템별 테이블

| 시스템 | 테이블 | 행 수 | 그래프 노드 | 시연에서 쓰는 곳 |
|---|---|---|---|---|
| ERP | `supplier` 협력사 | 5 | Supplier | 4단계 답의 협력사 이름 |
| ERP | `item` 품목 | 4 | Item | 3단계 안전재고 |
| ERP | `purchase_order` 발주 | 8 | PurchaseOrder | 3 · 5단계 |
| ERP | `po_line` 발주 품목 | 9 | **노출 안 됨** → 2단계에서 PoLine으로 노출 | 2 · 3단계 |
| WMS | `shipment` 선적 | 8 | Shipment | 2 · 4 · 5단계 |
| WMS | `stock_daily` 일별 재고 | 10 | 노출 안 됨 | — |
| CRM | `customer` 고객 | 3 | Customer | 예비 질문 B-3 |
| CRM | `sales_order` 판매 주문 | 5 | SalesOrder | 예비 질문 B-3 |
| CRM | `claim` 클레임 | 3 | Claim | 예비 질문 B-3 |

시스템마다 같은 것을 다르게 부르는 점이 연결 시연의 요점입니다: 협력사는 ERP `supplier_id` = WMS `vendor_code`, 발주는 ERP `po_id` = WMS `ref_po_no`, 품목은 ERP `item_id` = WMS · CRM `sku_code`.

## 시연이 기대는 데이터

### 선적 (wms.shipment)

| 선적 | 발주 | 협력사 | 상태 | 지연(일) | 시연에서 |
|---|---|---|---|---|---|
| SHP-01 | PO-001 | S-CN-01 Goldline | DELIVERED | 0 | |
| **SHP-02** | PO-001 | S-CN-01 Goldline | IN_TRANSIT | **7** | 3일 넘게 지연 → 긴급 처리 대상 |
| **SHP-03** | PO-002 | S-CN-01 Goldline | CUSTOMS_HOLD | **9** | 3일 넘게 지연 → 긴급 처리 대상 |
| SHP-04 | PO-003 | S-KR-01 한빛정밀 | DELIVERED | 0 | |
| SHP-05 | PO-004 | S-KR-02 대성케이블 | DELIVERED | 1 | |
| SHP-06 | PO-005 | S-CN-02 Ningbo | IN_TRANSIT | **3** | 정확히 3일 → 「3일 넘게」에서 제외되는 경계 |
| SHP-07 | PO-006 | S-VN-01 Hanoi | BOOKED | 0 | |
| SHP-08 | PO-999 | S-XX-99 | BOOKED | 0 | ERP에 없는 발주를 가리키는 선적(조인 시 빠짐) |

선적 우선순위(`priority`) 컬럼은 `services.sql`이 추가하고(기본값 NORMAL), 예제 WMS 서비스 API로 바꿉니다. 시연 전에는 SHP-02, SHP-03 모두 **NORMAL**이어야 합니다.

### 발주 품목 (erp.po_line, 2단계에서 노출하는 9행)

| po_line_id | 발주 | 품목 | 수량 |
|---|---|---|---|
| 1 | PO-001 | I-PCB PCB 기판 | 2,000 |
| 2 | PO-002 | I-PCB PCB 기판 | 1,000 |
| 3 | PO-003 | I-MAG 마그넷 코어 | 300 |
| 4 | PO-004 | I-CAB 전원 케이블 | 1,500 |
| 5 | PO-005 | I-MAG 마그넷 코어 | 800 |
| 6 | PO-006 | I-CAB 전원 케이블 | 2,000 |
| 7 | PO-006 | I-PCB PCB 기판 | 500 |
| 8 | PO-007 | I-MAG 마그넷 코어 | 200 |
| 9 | PO-008 | I-MAG 마그넷 코어 | 600 |

### 품목 안전재고 (erp.item)

PCB 기판 500, 전원 케이블 1,000, 마그넷 코어 300, 완제품 컨트롤러 50.

## 시연 전 확인 (포털, 그래프 `sample`)

```
MATCH (sh:Shipment) RETURN sh.shipment_no, sh.delay_days, sh.ship_status ORDER BY sh.shipment_no
```
→ 8행, 위 표와 같아야 합니다.

```
MATCH (po:PurchaseOrder)-[:ORDERED_FROM]->(s:Supplier) WHERE po.status = 'OPEN' RETURN s.name, po.po_id, po.amount_usd
```
→ OPEN 발주 6건(PO-001, 002, 005, 006, 007, 008).

리허설로 만든 PoLine과 관계를 지우는 문장, 전체 초기화 방법은 `../demo-scenario.ko.md` 2.3절에 있습니다.
