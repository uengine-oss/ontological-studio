// 첫 실행에 Bolt 로 보내는 패브릭 문장. 예제 업무 DB(같은 PostgreSQL 의 sample DB)를
// Ontological 데이터 패브릭에 물린다. 데이터는 복사하지 않는다 — 가상 노드는 원천을 그대로 읽는다.
// $cred, $port 는 앱이 파라미터로 넣는다. $cred 는 설치별로 생성된 읽기 전용 계정 비밀번호의 참조
// (keychain:ds/erp …) — 비밀번호 자체는 OS 키체인에 있고, DB 에는 참조만 남는다. 키체인을 쓸 수 없는
// PC 에서는 앱이 `credentials: $cred` 를 `password: $pw` 로 바꿔 보낸다.
//
// 예제의 가상 노드·관계는 그들만의 그래프 `sample` 에 둔다. Studio 가 온톨로지를 만드는
// 그래프(`ontology`)에 두면, 문서로 만든 Supplier 같은 클래스가 읽기 전용 가상 타입과 이름이
// 부딪혀 적재와 발행이 실패한다. 데이터소스는 그래프와 무관하다(전역).
CREATE DATASOURCE erp WITH ENGINE = 'postgres', PARAMETERS = {host: '127.0.0.1', port: $port, database: 'sample', schema: 'erp', user: 'fabric_ro', credentials: $cred};
CREATE DATASOURCE wms WITH ENGINE = 'postgres', PARAMETERS = {host: '127.0.0.1', port: $port, database: 'sample', schema: 'wms', user: 'fabric_ro', credentials: $cred};
CREATE DATASOURCE crm WITH ENGINE = 'postgres', PARAMETERS = {host: '127.0.0.1', port: $port, database: 'sample', schema: 'crm', user: 'fabric_ro', credentials: $cred};
CREATE GRAPH sample;
CREATE VIRTUAL NODE Supplier IN sample FROM erp.supplier KEY supplier_id;
CREATE VIRTUAL NODE Item IN sample FROM erp.item KEY item_id;
CREATE VIRTUAL NODE PurchaseOrder IN sample FROM erp.purchase_order KEY po_id;
CREATE VIRTUAL NODE Shipment IN sample FROM wms.shipment KEY shipment_no;
CREATE VIRTUAL NODE Customer IN sample FROM crm.customer KEY cust_no;
CREATE VIRTUAL NODE SalesOrder IN sample FROM crm.sales_order KEY so_no;
CREATE VIRTUAL NODE Claim IN sample FROM crm.claim KEY ticket_no;
CREATE VIRTUAL RELATIONSHIP ORDERED_FROM IN sample FROM PurchaseOrder(supplier_id) TO Supplier(supplier_id);
CREATE VIRTUAL RELATIONSHIP SHIPS IN sample FROM Shipment(ref_po_no) TO PurchaseOrder(po_id);
CREATE VIRTUAL RELATIONSHIP PLACED_BY IN sample FROM SalesOrder(cust_no) TO Customer(cust_no);
CREATE VIRTUAL RELATIONSHIP FOR_ITEM IN sample FROM SalesOrder(sku_code) TO Item(item_id);
CREATE VIRTUAL RELATIONSHIP ABOUT IN sample FROM Claim(so_no) TO SalesOrder(so_no);
