"""Run B — the NVIDIA quickstart's Wide World Importers, set up in Ontological Studio after a person reviewed the
relationship suggestions: 31 live tables → 31 classes on virtual nodes (the data stays in the source), the 69 business
foreign keys → 69 virtual relationships (archive tables, website views and the lasteditedby audit column left out),
synonyms, golden questions, published.

  python3 -I build_b.py <backend_url> <bridge_url> <portal_url> <columns.json> [--behaviors]

Order matters (Studio Lite): publish first (declares each class as an _Entity subtype + its key constraint), then put a
virtual node of the same name on it, then publish again (the declaration is skipped quietly, the constraint already
exists). A class whose virtual node exists before the first publish cannot be published.
"""
import json, sys, time, urllib.request, collections
sys.path.insert(0, __file__.rsplit('/', 1)[0])
from mcp import MCP

backend, bridge, portal, columns_path = sys.argv[1:5]
with_behaviors = '--behaviors' in sys.argv
SCHEMA = 'Wide World Importers'

CLASSES = [  # name, source table, description, synonyms
    ('City', 'application.cities', '도시. 고객·공급사의 배송/우편 주소가 가리킨다', ['city', '도시']),
    ('Country', 'application.countries', '국가', ['country', '나라']),
    ('DeliveryMethod', 'application.deliverymethods', '배송 방법', ['delivery method', '배송 방식']),
    ('PaymentMethod', 'application.paymentmethods', '결제 수단', ['payment method']),
    ('Person', 'application.people', '사람 — 직원(영업 사원, 포장·피킹 담당)과 고객·공급사 연락 담당자', ['person', 'people', 'employee', 'salesperson', '직원', '영업 사원', '담당자']),
    ('StateProvince', 'application.stateprovinces', '주(州)·도. 미국 주 이름은 stateprovincename (예: Pennsylvania)', ['state', 'province', '주', '도']),
    ('SystemParameter', 'application.systemparameters', '회사 자체 설정(본사 주소)', ['system parameter', '회사 정보']),
    ('TransactionType', 'application.transactiontypes', '거래 유형', ['transaction type', '거래 종류']),
    ('PurchaseOrderLine', 'purchasing.purchaseorderlines', '발주 품목 줄', ['purchase order line', '발주 라인']),
    ('PurchaseOrder', 'purchasing.purchaseorders', '발주 — 공급사에 낸 구매 주문', ['purchase order', 'PO', '발주서', '구매 주문']),
    ('SupplierCategory', 'purchasing.suppliercategories', '공급사 분류', ['supplier category']),
    ('Supplier', 'purchasing.suppliers', '공급사', ['supplier', 'vendor', '공급업체', '협력사']),
    ('SupplierTransaction', 'purchasing.suppliertransactions', '공급사 거래(청구·지급)', ['supplier transaction']),
    ('BuyingGroup', 'sales.buyinggroups', '구매 그룹(체인 본사)', ['buying group', '체인']),
    ('CustomerCategory', 'sales.customercategories', '고객 분류', ['customer category', '고객 유형']),
    ('Customer', 'sales.customers', '고객(매장). 배송 도시 deliverycityid 가 고객의 지역이다', ['customer', 'buyer', 'client', '고객사', '거래처']),
    ('CustomerTransaction', 'sales.customertransactions', '고객 거래(청구·입금)', ['customer transaction', '고객 입금']),
    ('InvoiceLine', 'sales.invoicelines', '송장 품목 줄 — 매출의 기본 단위. extendedprice = 세금 포함 줄 금액(매출), lineprofit = 이익', ['invoice line', 'sales line', '판매 내역', '매출 내역']),
    ('Invoice', 'sales.invoices', '송장(청구서). invoicedate 가 매출 일자', ['invoice', 'sale', '청구서', '인보이스', '판매']),
    ('OrderLine', 'sales.orderlines', '고객 주문 품목 줄', ['order line', '주문 라인']),
    ('SalesOrder', 'sales.orders', '고객 주문', ['order', 'sales order', '주문', '수주']),
    ('SpecialDeal', 'sales.specialdeals', '특별 할인(프로모션)', ['special deal', 'promotion', 'discount', '프로모션', '할인']),
    ('ColdRoomTemperature', 'warehouse.coldroomtemperatures', '냉장실 온도 기록', ['cold room temperature']),
    ('Color', 'warehouse.colors', '색상', ['color', '색']),
    ('PackageType', 'warehouse.packagetypes', '포장 단위', ['package type', '포장']),
    ('StockGroup', 'warehouse.stockgroups', '품목 그룹(카테고리)', ['stock group', 'product category', '카테고리', '품목군']),
    ('StockItemHolding', 'warehouse.stockitemholdings', '품목별 재고 보유량', ['stock holding', 'inventory', '재고']),
    ('StockItem', 'warehouse.stockitems', '품목(상품). 이름은 stockitemname (예: USB food flash drive - sushi roll)', ['product', 'item', 'stock item', '상품', '제품', 'SKU']),
    ('StockItemStockGroup', 'warehouse.stockitemstockgroups', '품목과 품목 그룹의 연결(다대다)', ['stock item group membership']),
    ('StockItemTransaction', 'warehouse.stockitemtransactions', '재고 이동(입고·출고)', ['stock transaction', '재고 이동']),
    ('VehicleTemperature', 'warehouse.vehicletemperatures', '배송 차량 온도 기록', ['vehicle temperature']),
]
TABLE_CLASS = {t: c for c, t, _, _ in CLASSES}

RELS = [  # name, child table.column, parent table.column, description
    ('IN_STATE_PROVINCE', 'application.cities.stateprovinceid', 'application.stateprovinces.stateprovinceid', '도시가 속한 주'),
    ('IN_COUNTRY', 'application.stateprovinces.countryid', 'application.countries.countryid', '주가 속한 국가'),
    ('COMPANY_DELIVERY_CITY', 'application.systemparameters.deliverycityid', 'application.cities.cityid', '회사 배송 주소 도시'),
    ('COMPANY_POSTAL_CITY', 'application.systemparameters.postalcityid', 'application.cities.cityid', '회사 우편 주소 도시'),
    ('PO_LINE_PACKAGE_TYPE', 'purchasing.purchaseorderlines.packagetypeid', 'warehouse.packagetypes.packagetypeid', '발주 줄의 포장 단위'),
    ('PO_LINE_OF', 'purchasing.purchaseorderlines.purchaseorderid', 'purchasing.purchaseorders.purchaseorderid', '발주 줄이 속한 발주'),
    ('PO_LINE_STOCK_ITEM', 'purchasing.purchaseorderlines.stockitemid', 'warehouse.stockitems.stockitemid', '발주 줄의 품목'),
    ('PO_CONTACT_PERSON', 'purchasing.purchaseorders.contactpersonid', 'application.people.personid', '발주 담당자'),
    ('PO_DELIVERY_METHOD', 'purchasing.purchaseorders.deliverymethodid', 'application.deliverymethods.deliverymethodid', '발주 배송 방법'),
    ('ORDERED_FROM_SUPPLIER', 'purchasing.purchaseorders.supplierid', 'purchasing.suppliers.supplierid', '발주한 공급사'),
    ('SUPPLIER_ALTERNATE_CONTACT', 'purchasing.suppliers.alternatecontactpersonid', 'application.people.personid', '공급사 보조 연락 담당자'),
    ('SUPPLIER_DELIVERY_CITY', 'purchasing.suppliers.deliverycityid', 'application.cities.cityid', '공급사 배송 주소 도시'),
    ('SUPPLIER_DELIVERY_METHOD', 'purchasing.suppliers.deliverymethodid', 'application.deliverymethods.deliverymethodid', '공급사 배송 방법'),
    ('SUPPLIER_POSTAL_CITY', 'purchasing.suppliers.postalcityid', 'application.cities.cityid', '공급사 우편 주소 도시'),
    ('SUPPLIER_PRIMARY_CONTACT', 'purchasing.suppliers.primarycontactpersonid', 'application.people.personid', '공급사 주 연락 담당자'),
    ('IN_SUPPLIER_CATEGORY', 'purchasing.suppliers.suppliercategoryid', 'purchasing.suppliercategories.suppliercategoryid', '공급사 분류'),
    ('SUPPLIER_TX_PAYMENT_METHOD', 'purchasing.suppliertransactions.paymentmethodid', 'application.paymentmethods.paymentmethodid', '공급사 거래 결제 수단'),
    ('SUPPLIER_TX_PURCHASE_ORDER', 'purchasing.suppliertransactions.purchaseorderid', 'purchasing.purchaseorders.purchaseorderid', '공급사 거래의 발주'),
    ('SUPPLIER_TX_SUPPLIER', 'purchasing.suppliertransactions.supplierid', 'purchasing.suppliers.supplierid', '공급사 거래의 공급사'),
    ('SUPPLIER_TX_TYPE', 'purchasing.suppliertransactions.transactiontypeid', 'application.transactiontypes.transactiontypeid', '공급사 거래 유형'),
    ('CUSTOMER_ALTERNATE_CONTACT', 'sales.customers.alternatecontactpersonid', 'application.people.personid', '고객 보조 연락 담당자'),
    ('BILLED_TO_CUSTOMER', 'sales.customers.billtocustomerid', 'sales.customers.customerid', '청구를 받는 고객(본사)'),
    ('IN_BUYING_GROUP', 'sales.customers.buyinggroupid', 'sales.buyinggroups.buyinggroupid', '고객의 구매 그룹'),
    ('IN_CUSTOMER_CATEGORY', 'sales.customers.customercategoryid', 'sales.customercategories.customercategoryid', '고객 분류'),
    ('CUSTOMER_DELIVERY_CITY', 'sales.customers.deliverycityid', 'application.cities.cityid', '고객 배송 주소 도시 — 고객의 지역'),
    ('CUSTOMER_DELIVERY_METHOD', 'sales.customers.deliverymethodid', 'application.deliverymethods.deliverymethodid', '고객 배송 방법'),
    ('CUSTOMER_POSTAL_CITY', 'sales.customers.postalcityid', 'application.cities.cityid', '고객 우편 주소 도시'),
    ('CUSTOMER_PRIMARY_CONTACT', 'sales.customers.primarycontactpersonid', 'application.people.personid', '고객 주 연락 담당자'),
    ('CUSTOMER_TX_CUSTOMER', 'sales.customertransactions.customerid', 'sales.customers.customerid', '고객 거래의 고객'),
    ('CUSTOMER_TX_INVOICE', 'sales.customertransactions.invoiceid', 'sales.invoices.invoiceid', '고객 거래의 송장'),
    ('CUSTOMER_TX_PAYMENT_METHOD', 'sales.customertransactions.paymentmethodid', 'application.paymentmethods.paymentmethodid', '고객 거래 결제 수단'),
    ('CUSTOMER_TX_TYPE', 'sales.customertransactions.transactiontypeid', 'application.transactiontypes.transactiontypeid', '고객 거래 유형'),
    ('LINE_OF_INVOICE', 'sales.invoicelines.invoiceid', 'sales.invoices.invoiceid', '송장 줄이 속한 송장'),
    ('INVOICE_LINE_PACKAGE_TYPE', 'sales.invoicelines.packagetypeid', 'warehouse.packagetypes.packagetypeid', '송장 줄의 포장 단위'),
    ('INVOICE_LINE_STOCK_ITEM', 'sales.invoicelines.stockitemid', 'warehouse.stockitems.stockitemid', '송장 줄의 품목'),
    ('INVOICE_ACCOUNTS_PERSON', 'sales.invoices.accountspersonid', 'application.people.personid', '송장 회계 담당자'),
    ('INVOICE_BILL_TO_CUSTOMER', 'sales.invoices.billtocustomerid', 'sales.customers.customerid', '송장 청구 고객'),
    ('INVOICE_CONTACT_PERSON', 'sales.invoices.contactpersonid', 'application.people.personid', '송장 연락 담당자'),
    ('INVOICED_CUSTOMER', 'sales.invoices.customerid', 'sales.customers.customerid', '송장의 고객(구매한 매장)'),
    ('INVOICE_DELIVERY_METHOD', 'sales.invoices.deliverymethodid', 'application.deliverymethods.deliverymethodid', '송장 배송 방법'),
    ('INVOICE_FOR_ORDER', 'sales.invoices.orderid', 'sales.orders.orderid', '송장의 원 주문'),
    ('PACKED_BY', 'sales.invoices.packedbypersonid', 'application.people.personid', '포장 담당 직원'),
    ('INVOICE_SALESPERSON', 'sales.invoices.salespersonpersonid', 'application.people.personid', '송장 영업 사원'),
    ('LINE_OF_ORDER', 'sales.orderlines.orderid', 'sales.orders.orderid', '주문 줄이 속한 주문'),
    ('ORDER_LINE_PACKAGE_TYPE', 'sales.orderlines.packagetypeid', 'warehouse.packagetypes.packagetypeid', '주문 줄의 포장 단위'),
    ('ORDER_LINE_STOCK_ITEM', 'sales.orderlines.stockitemid', 'warehouse.stockitems.stockitemid', '주문 줄의 품목'),
    ('BACKORDER_OF', 'sales.orders.backorderorderid', 'sales.orders.orderid', '이월 주문의 원 주문'),
    ('ORDER_CONTACT_PERSON', 'sales.orders.contactpersonid', 'application.people.personid', '주문 연락 담당자'),
    ('ORDERED_BY_CUSTOMER', 'sales.orders.customerid', 'sales.customers.customerid', '주문한 고객'),
    ('PICKED_BY', 'sales.orders.pickedbypersonid', 'application.people.personid', '피킹 담당 직원'),
    ('ORDER_SALESPERSON', 'sales.orders.salespersonpersonid', 'application.people.personid', '주문 영업 사원'),
    ('DEAL_FOR_BUYING_GROUP', 'sales.specialdeals.buyinggroupid', 'sales.buyinggroups.buyinggroupid', '할인 대상 구매 그룹'),
    ('DEAL_FOR_CUSTOMER_CATEGORY', 'sales.specialdeals.customercategoryid', 'sales.customercategories.customercategoryid', '할인 대상 고객 분류'),
    ('DEAL_FOR_CUSTOMER', 'sales.specialdeals.customerid', 'sales.customers.customerid', '할인 대상 고객'),
    ('DEAL_FOR_STOCK_GROUP', 'sales.specialdeals.stockgroupid', 'warehouse.stockgroups.stockgroupid', '할인 대상 품목 그룹'),
    ('DEAL_FOR_STOCK_ITEM', 'sales.specialdeals.stockitemid', 'warehouse.stockitems.stockitemid', '할인 대상 품목'),
    ('HOLDING_OF', 'warehouse.stockitemholdings.stockitemid', 'warehouse.stockitems.stockitemid', '재고 보유량의 품목'),
    ('HAS_COLOR', 'warehouse.stockitems.colorid', 'warehouse.colors.colorid', '품목 색상'),
    ('OUTER_PACKAGE', 'warehouse.stockitems.outerpackageid', 'warehouse.packagetypes.packagetypeid', '품목 외포장'),
    ('SUPPLIED_BY', 'warehouse.stockitems.supplierid', 'purchasing.suppliers.supplierid', '품목 공급사'),
    ('UNIT_PACKAGE', 'warehouse.stockitems.unitpackageid', 'warehouse.packagetypes.packagetypeid', '품목 단위 포장'),
    ('MEMBERSHIP_GROUP', 'warehouse.stockitemstockgroups.stockgroupid', 'warehouse.stockgroups.stockgroupid', '연결의 품목 그룹'),
    ('MEMBERSHIP_ITEM', 'warehouse.stockitemstockgroups.stockitemid', 'warehouse.stockitems.stockitemid', '연결의 품목'),
    ('STOCK_TX_CUSTOMER', 'warehouse.stockitemtransactions.customerid', 'sales.customers.customerid', '재고 이동의 고객'),
    ('STOCK_TX_INVOICE', 'warehouse.stockitemtransactions.invoiceid', 'sales.invoices.invoiceid', '재고 이동의 송장'),
    ('STOCK_TX_PURCHASE_ORDER', 'warehouse.stockitemtransactions.purchaseorderid', 'purchasing.purchaseorders.purchaseorderid', '재고 이동의 발주'),
    ('STOCK_TX_STOCK_ITEM', 'warehouse.stockitemtransactions.stockitemid', 'warehouse.stockitems.stockitemid', '재고 이동의 품목'),
    ('STOCK_TX_SUPPLIER', 'warehouse.stockitemtransactions.supplierid', 'purchasing.suppliers.supplierid', '재고 이동의 공급사'),
    ('STOCK_TX_TYPE', 'warehouse.stockitemtransactions.transactiontypeid', 'application.transactiontypes.transactiontypeid', '재고 이동 유형'),
]
PROPERTY_SYNONYMS = {
    ('InvoiceLine', 'extendedprice'): ['revenue', 'sales amount', 'sales', '매출', '매출액'],
    ('InvoiceLine', 'lineprofit'): ['profit', 'margin', '이익'],
    ('Invoice', 'invoicedate'): ['sale date', 'invoice date', '매출일', '판매일'],
    ('StockItem', 'stockitemname'): ['product name', 'item name', '품목명', '상품명'],
    ('StateProvince', 'stateprovincename'): ['state name', '주 이름'],
}
GOLDEN_QUESTIONS = [
    'What was revenue for the USB food flash drive - sushi roll in Pennsylvania in June 2015?',
    'Which products drive the most revenue and highest customer count?',
]
# A certified metric (only with --behaviors): revenue over invoice lines, optionally narrowed by item, state and dates.
REVENUE = {
    'class_name': 'InvoiceLine', 'behavior_name': 'revenue',
    'description': '매출 = 송장 줄 extendedprice 합계. 품목·주(고객 배송 도시의 주)·기간(invoicedate, from 이상 to 미만)으로 좁힌다',
    'cypher_template': (
        "MATCH (il:InvoiceLine)-[:LINE_OF_INVOICE]->(i:Invoice)-[:INVOICED_CUSTOMER]->(c:Customer)"
        "-[:CUSTOMER_DELIVERY_CITY]->(ct:City)-[:IN_STATE_PROVINCE]->(sp:StateProvince), "
        "(il)-[:INVOICE_LINE_STOCK_ITEM]->(si:StockItem) "
        "WHERE ($item = '' OR si.stockitemname = $item) AND ($state = '' OR sp.stateprovincename = $state) "
        "AND i.invoicedate >= date($date_from) AND i.invoicedate < date($date_to) "
        "RETURN sum(il.extendedprice) AS revenue, count(il) AS invoice_lines"),
    'parameters': [
        {'name': 'item', 'type': 'string', 'default': '', 'description': '품목 이름(stockitemname), 비우면 전체'},
        {'name': 'state', 'type': 'string', 'default': '', 'description': '주 이름(stateprovincename), 비우면 전체'},
        {'name': 'date_from', 'type': 'date', 'default': '2015-06-01', 'description': '시작일(포함)'},
        {'name': 'date_to', 'type': 'date', 'default': '2015-07-01', 'description': '끝일(제외)'},
    ],
    'synonyms': ['revenue', 'sales', '매출'],
}


def http(method, url, body=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'content-type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {'http_error': e.code, 'body': e.read().decode()[:500]}


def main():
    t0 = time.time()
    log = collections.OrderedDict()
    cols = collections.defaultdict(list)
    for r in json.load(open(columns_path)):
        cols[r['table']].append(r)
    m = MCP(f'{backend}/mcp/agent-bridge/build/')

    if not with_behaviors:
        log['schema'] = m.call('schema_group_create', {'name': SCHEMA, 'description':
            'Wide World Importers (Microsoft 예제 도매 판매 DB, NVIDIA Auto Ontology 튜토리얼과 같은 원천). 데이터는 원천에 두고 가상 노드로 읽는다.'})
        for name, table, desc, syn in CLASSES:
            # No `key: True`: publish would put a uniqueness constraint on the key, which declares that property as
            # text before the virtual node maps it — every integer key join then fails ('integer = text'). With no key
            # it falls back to the FIRST property, so that one is the table's first text column (its name, usually),
            # or an audit timestamp where the table has no text column — never a column relationships join on.
            texts = [c for c in cols[table] if c['type'] in ('text', 'character varying', 'character')]
            first = texts[0] if texts else next(c for c in cols[table] if c['column'] in ('lasteditedwhen', 'validto'))
            cols[table] = [first] + [c for c in cols[table] if c is not first]
            props = [{'name': c['column'], 'type': c['type'], 'description': '식별자(원천 기본 키)' if c['pk'] else '',
                      **({'synonyms': PROPERTY_SYNONYMS[(name, c['column'])]} if (name, c['column']) in PROPERTY_SYNONYMS else {})}
                     for c in cols[table]]
            r = m.call('schema_create_class', {'name': name, 'description': desc, 'properties': json.dumps(props, ensure_ascii=False),
                                               'schema_name': SCHEMA, 'synonyms': json.dumps(syn, ensure_ascii=False)})
            log.setdefault('classes', []).append((name, str(r)[:80]))
        for name, child, parent, desc in RELS:
            ct, cc = child.rsplit('.', 1); pt, pc = parent.rsplit('.', 1)
            r = m.call('schema_create_relationship_type', {'name': name, 'from_class': TABLE_CLASS[ct], 'to_class': TABLE_CLASS[pt],
                                                            'description': desc, 'schema_name': SCHEMA})
            log.setdefault('relationships', []).append((name, str(r)[:80]))
        # golden questions + intent: the brief the build tab would hold
        schemas = http('GET', f'{backend}/api/schemas')
        sid = next(s['id'] for s in (schemas.get('schemas') or schemas) if s['name'] == SCHEMA)
        log['schema_id'] = sid
        log['brief'] = http('PUT', f'{backend}/api/schemas/{sid}/brief', {
            'intent': 'Wide World Importers 판매 분석 — 품목·고객·지역(주)·기간별 매출. NVIDIA Auto Ontology 튜토리얼과 같은 질문에 답한다.',
            'golden_questions': GOLDEN_QUESTIONS})
        # Studio's publish declares each class an `_Entity` subtype with a marker property whose name starts with `__`,
        # which Ontological reserves — so the declaration fails quietly, the class becomes a root type, and the tools
        # that look for `_Entity` (entity lookup, graph stats) never see its rows. Declare it here with a plain marker.
        for name, _, _, _ in CLASSES:
            m.call('neo4j_cypher', {'query': f'CREATE (n:_Entity:`{name}` {{wwi_declare: true}})'})
            m.call('neo4j_cypher', {'query': f'MATCH (n:_Entity:`{name}` {{wwi_declare: true}}) DELETE n'})
        log['publish_1'] = str(m.call('schema_publish', {'schema_name': SCHEMA}))[:300]
        # the data stays in the source: one virtual node per class, one virtual relationship per foreign key
        t1 = time.time()
        for name, table, _, _ in CLASSES:
            key = next(c['column'] for c in cols[table] if c['pk'])
            r = http('POST', f'{bridge}/fabric/virtual-nodes', {'label': name, 'source': table, 'key': key, 'graph': 'ontology'})
            log.setdefault('virtual_nodes', []).append((name, r.get('result') or r))
        for name, child, parent, _ in RELS:
            ct, cc = child.rsplit('.', 1); pt, pc = parent.rsplit('.', 1)
            r = http('POST', f'{bridge}/fabric/virtual-relationships', {'name': name, 'graph': 'ontology',
                     'from': {'node': TABLE_CLASS[ct], 'property': cc}, 'to': {'node': TABLE_CLASS[pt], 'property': pc}})
            log.setdefault('virtual_relationships', []).append((name, r.get('result') or r))
        log['fabric_seconds'] = round(time.time() - t1, 2)
    else:
        b = REVENUE
        log['behavior'] = m.call('behavior_create', {
            'class_name': b['class_name'], 'behavior_name': b['behavior_name'], 'description': b['description'],
            'cypher_template': b['cypher_template'], 'parameters': json.dumps(b['parameters'], ensure_ascii=False),
            'golden_question': GOLDEN_QUESTIONS[0], 'schema_name': SCHEMA, 'synonyms': json.dumps(b['synonyms'], ensure_ascii=False)})
        log['certify'] = m.call('glossary_certify', {'kind': 'behavior', 'class_name': 'InvoiceLine', 'name': 'revenue',
                                                     'certified': True, 'certified_by': 'wwi reviewer', 'schema_name': SCHEMA})
    log['publish_2'] = str(m.call('schema_publish', {'schema_name': SCHEMA}))[:300]
    log['seconds'] = round(time.time() - t0, 2)
    print(json.dumps(log, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
