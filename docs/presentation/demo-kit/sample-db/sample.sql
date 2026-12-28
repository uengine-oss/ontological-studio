-- 예제 업무 DB (database: sample). ERP·WMS·CRM 세 시스템을 스키마로 나눠 한 PostgreSQL 에 둔다.
-- 원본: Ontological virtual_fabric 튜토리얼 (erp.sql + wms_crm.sql 의 MySQL 부분을 PostgreSQL 로 옮김).
-- ERP (PostgreSQL): 구매·조달. 키 이름은 supplier_id / po_id / item_id.
CREATE SCHEMA erp;

CREATE TABLE erp.supplier (
    supplier_id text PRIMARY KEY,
    name        text NOT NULL,
    country     text NOT NULL,
    tier        int  NOT NULL
);
INSERT INTO erp.supplier VALUES
  ('S-KR-01', '한빛정밀',              'Korea',   1),
  ('S-KR-02', '대성케이블',            'Korea',   2),
  ('S-CN-01', 'Shenzhen Goldline PCB', 'China',   1),
  ('S-CN-02', 'Ningbo Magnetics',      'China',   2),
  ('S-VN-01', 'Hanoi Assembly',        'Vietnam', 2);

CREATE TABLE erp.item (
    item_id      text PRIMARY KEY,
    name         text NOT NULL,
    safety_stock int  NOT NULL
);
INSERT INTO erp.item VALUES
  ('I-PCB', 'PCB 기판',        500),
  ('I-CAB', '전원 케이블',    1000),
  ('I-MAG', '마그넷 코어',     300),
  ('I-FG',  '완제품 컨트롤러',  50);

CREATE TABLE erp.purchase_order (
    po_id       text PRIMARY KEY,
    supplier_id text NOT NULL REFERENCES erp.supplier,
    order_date  date NOT NULL,
    amount_usd  numeric(12,2) NOT NULL,
    status      text NOT NULL
);
INSERT INTO erp.purchase_order VALUES
  ('PO-001', 'S-CN-01', '2026-08-03', 82000, 'OPEN'),
  ('PO-002', 'S-CN-01', '2026-08-17', 41000, 'OPEN'),
  ('PO-003', 'S-KR-01', '2026-08-05', 15000, 'CLOSED'),
  ('PO-004', 'S-KR-02', '2026-08-09',  9000, 'CLOSED'),
  ('PO-005', 'S-CN-02', '2026-08-20', 60000, 'OPEN'),
  ('PO-006', 'S-VN-01', '2026-08-22', 33000, 'OPEN'),
  ('PO-007', 'S-CN-02', '2026-09-01', 12000, 'OPEN'),
  ('PO-008', 'S-KR-01', '2026-09-02', 27000, 'OPEN');

CREATE TABLE erp.po_line (
    po_line_id int  PRIMARY KEY,
    po_id      text NOT NULL REFERENCES erp.purchase_order,
    item_id    text NOT NULL REFERENCES erp.item,
    qty        int  NOT NULL
);
INSERT INTO erp.po_line VALUES
  (1, 'PO-001', 'I-PCB', 2000),
  (2, 'PO-002', 'I-PCB', 1000),
  (3, 'PO-003', 'I-MAG',  300),
  (4, 'PO-004', 'I-CAB', 1500),
  (5, 'PO-005', 'I-MAG',  800),
  (6, 'PO-006', 'I-CAB', 2000),
  (7, 'PO-006', 'I-PCB',  500),
  (8, 'PO-007', 'I-MAG',  200),
  (9, 'PO-008', 'I-MAG',  600);

-- 패브릭이 쓰는 읽기 전용 계정.
-- WMS·CRM (PostgreSQL 스키마). 같은 것을 ERP 와 다르게 부른다:
--   공급사  ERP supplier_id  ↔ WMS vendor_code
--   발주    ERP po_id        ↔ WMS ref_po_no
--   품목    ERP item_id      ↔ WMS·CRM sku_code

CREATE SCHEMA wms;
CREATE TABLE wms.shipment (
    shipment_no varchar(20) PRIMARY KEY,
    ref_po_no   varchar(20) NOT NULL,
    vendor_code varchar(20) NOT NULL,
    ship_status varchar(20) NOT NULL,
    delay_days  int NOT NULL,
    eta         date NOT NULL
);
INSERT INTO wms.shipment VALUES
  ('SHP-01', 'PO-001', 'S-CN-01', 'DELIVERED',    0, '2026-08-20'),
  ('SHP-02', 'PO-001', 'S-CN-01', 'IN_TRANSIT',   7, '2026-09-12'),
  ('SHP-03', 'PO-002', 'S-CN-01', 'CUSTOMS_HOLD', 9, '2026-09-15'),
  ('SHP-04', 'PO-003', 'S-KR-01', 'DELIVERED',    0, '2026-08-12'),
  ('SHP-05', 'PO-004', 'S-KR-02', 'DELIVERED',    1, '2026-08-16'),
  ('SHP-06', 'PO-005', 'S-CN-02', 'IN_TRANSIT',   3, '2026-09-10'),
  ('SHP-07', 'PO-006', 'S-VN-01', 'BOOKED',       0, '2026-09-20'),
  -- ERP 에 없는 발주를 가리키는 선적. 조인에서 어떻게 되는지 보려고 둔다.
  ('SHP-08', 'PO-999', 'S-XX-99', 'BOOKED',       0, '2026-09-25');

-- 단일 키가 없는 테이블: (날짜, 품목, 창고) 가 키다.
CREATE TABLE wms.stock_daily (
    snapshot_date date NOT NULL,
    sku_code      varchar(20) NOT NULL,
    warehouse_cd  varchar(10) NOT NULL,
    on_hand_qty   int NOT NULL,
    PRIMARY KEY (snapshot_date, sku_code, warehouse_cd)
);
INSERT INTO wms.stock_daily VALUES
  ('2026-09-01', 'I-PCB', 'WH-A',  420), ('2026-09-01', 'I-PCB', 'WH-B', 900),
  ('2026-09-01', 'I-CAB', 'WH-A', 1500), ('2026-09-01', 'I-MAG', 'WH-A', 250),
  ('2026-09-01', 'I-FG',  'WH-A',   80),
  ('2026-09-02', 'I-PCB', 'WH-A',  380), ('2026-09-02', 'I-PCB', 'WH-B', 880),
  ('2026-09-02', 'I-CAB', 'WH-A',  950), ('2026-09-02', 'I-MAG', 'WH-A', 310),
  ('2026-09-02', 'I-FG',  'WH-A',   45);

CREATE SCHEMA crm;
CREATE TABLE crm.customer (
    cust_no varchar(20) PRIMARY KEY,
    name    varchar(100) NOT NULL,
    country varchar(40) NOT NULL
);
INSERT INTO crm.customer VALUES
  ('C-100', '서울전자',      'Korea'),
  ('C-200', 'Tokyo Devices', 'Japan'),
  ('C-300', 'Berlin Motion', 'Germany');

CREATE TABLE crm.sales_order (
    so_no    varchar(20) PRIMARY KEY,
    cust_no  varchar(20) NOT NULL,
    sku_code varchar(20) NOT NULL,
    qty      int NOT NULL,
    status   varchar(20) NOT NULL
);
INSERT INTO crm.sales_order VALUES
  ('SO-01', 'C-100', 'I-FG',   20, 'SHIPPED'),
  ('SO-02', 'C-100', 'I-FG',   30, 'OPEN'),
  ('SO-03', 'C-200', 'I-FG',   15, 'OPEN'),
  ('SO-04', 'C-300', 'I-CAB', 200, 'SHIPPED'),
  ('SO-05', 'C-200', 'I-PCB', 100, 'OPEN');

CREATE TABLE crm.claim (
    ticket_no   varchar(20) PRIMARY KEY,
    so_no       varchar(20) NOT NULL,
    severity    varchar(10) NOT NULL,
    opened_date date NOT NULL,
    subject     varchar(200) NOT NULL
);
INSERT INTO crm.claim VALUES
  ('T-1', 'SO-01', 'HIGH', '2026-08-28', '컨트롤러 전원 불량'),
  ('T-2', 'SO-04', 'LOW',  '2026-08-30', '케이블 포장 파손'),
  ('T-3', 'SO-05', 'HIGH', '2026-09-03', 'PCB 납땜 불량');


-- 패브릭이 쓰는 읽기 전용 계정 (비밀번호는 앱이 설치별로 만들어 ALTER ROLE 로 넣는다).
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fabric_ro') THEN
    CREATE ROLE fabric_ro LOGIN;
  END IF;
END $$;
GRANT CONNECT ON DATABASE sample TO fabric_ro;
GRANT USAGE ON SCHEMA erp, wms, crm TO fabric_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA erp, wms, crm TO fabric_ro;
