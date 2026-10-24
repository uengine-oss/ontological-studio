-- 외부 MES (MySQL 8): 작업지시. item_id 는 예제 ERP 의 품목 코드와 같다.
CREATE TABLE IF NOT EXISTS work_order (wo_no VARCHAR(20) PRIMARY KEY, item_id VARCHAR(20) NOT NULL, qty INT NOT NULL, status VARCHAR(20) NOT NULL, due_date DATE NOT NULL, line VARCHAR(10), note VARCHAR(100)) DEFAULT CHARSET=utf8mb4;
REPLACE INTO work_order VALUES ('WO-2601','I-FG',50,'RELEASED','2026-09-20','L1','정상 투입'),('WO-2602','I-FG',30,'WAITING_PART','2026-09-18','L2','PCB 기판 입고 대기'),('WO-2603','I-CAB',500,'DONE','2026-09-05','L3',NULL),('WO-2604','I-FG',20,'WAITING_PART','2026-09-25','L1','PCB 납땜 불량 로트 격리');
