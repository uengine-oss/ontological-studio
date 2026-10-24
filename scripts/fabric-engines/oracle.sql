-- 외부 품질 QMS (Oracle 23ai): 수입검사. supplier_id 는 예제 ERP 의 협력사 코드와 같다.
WHENEVER SQLERROR CONTINUE
CREATE TABLE inspection (insp_id VARCHAR2(20) PRIMARY KEY, item_id VARCHAR2(20) NOT NULL, supplier_id VARCHAR2(20) NOT NULL, result VARCHAR2(10) NOT NULL, defect_rate NUMBER(5,2), inspected_at DATE, note NVARCHAR2(100));
DELETE FROM inspection;
INSERT INTO inspection VALUES ('IQ-0903','I-PCB','S-CN-01','FAIL',4.2,DATE '2026-09-03',N'납땜 불량');
INSERT INTO inspection VALUES ('IQ-0905','I-MAG','S-CN-02','PASS',0.3,DATE '2026-09-05',N'정상');
INSERT INTO inspection VALUES ('IQ-0830','I-CAB','S-KR-02','PASS',0.8,DATE '2026-08-30',N'포장 파손 경미');
COMMIT;
EXIT
