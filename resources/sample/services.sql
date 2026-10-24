-- 예제 마이크로서비스(ERP·WMS·CRM)가 자기 업무 DB 에 쓰는 것. sample.sql 다음에 돌고, 몇 번 돌아도 같다.
-- 각 서비스는 자기 스키마만 고친다. 패브릭(fabric_ro)은 계속 읽기만 하므로, 액션이 바꾼 값이 가상 노드와
-- 데이터소스 탭에 그대로 보인다.

-- WMS: 선적 우선순위 (긴급 출하)
ALTER TABLE wms.shipment ADD COLUMN IF NOT EXISTS priority varchar(10) NOT NULL DEFAULT 'NORMAL';
CREATE TABLE IF NOT EXISTS wms.priority_change (
    id           serial PRIMARY KEY,
    shipment_no  varchar(20) NOT NULL,
    priority     varchar(10) NOT NULL,
    previous     varchar(10) NOT NULL,
    reason       text NOT NULL,
    requested_by text,
    changed_at   timestamptz NOT NULL DEFAULT now()
);

-- ERP: 발주 보류와 협력사 납기 독촉
CREATE TABLE IF NOT EXISTS erp.po_hold (
    id           serial PRIMARY KEY,
    po_id        text NOT NULL,
    reason       text NOT NULL,
    prev_status  text NOT NULL,
    requested_by text,
    held_at      timestamptz NOT NULL DEFAULT now(),
    released_at  timestamptz,
    release_note text
);
CREATE TABLE IF NOT EXISTS erp.expedite_request (
    id           serial PRIMARY KEY,
    po_id        text NOT NULL,
    supplier_id  text NOT NULL,
    reason       text NOT NULL,
    requested_by text,
    status       text NOT NULL DEFAULT 'SENT',
    created_at   timestamptz NOT NULL DEFAULT now(),
    withdrawn_at timestamptz,
    withdraw_note text
);

-- CRM: 고객 안내
CREATE TABLE IF NOT EXISTS crm.notice (
    id           serial PRIMARY KEY,
    cust_no      varchar(20) NOT NULL,
    subject      text NOT NULL,
    body         text NOT NULL,
    requested_by text,
    status       text NOT NULL DEFAULT 'SENT',
    created_at   timestamptz NOT NULL DEFAULT now(),
    withdrawn_at timestamptz,
    withdraw_note text
);

-- 서비스 계정 (비밀번호는 앱이 설치별로 만들어 ALTER ROLE 로 넣는다).
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sample_svc') THEN
    CREATE ROLE sample_svc LOGIN;
  END IF;
END $$;
GRANT CONNECT ON DATABASE sample TO sample_svc;
GRANT USAGE ON SCHEMA erp, wms, crm TO sample_svc;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA erp, wms, crm TO sample_svc;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA erp, wms, crm TO sample_svc;
GRANT SELECT ON ALL TABLES IN SCHEMA erp, wms, crm TO fabric_ro;
