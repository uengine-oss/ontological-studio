-- 외부 재무 (SQL Server): 송장. po_id 는 예제 ERP 의 발주 번호와 같다. $(PW) 는 sqlcmd 변수.
IF DB_ID('finance') IS NULL CREATE DATABASE finance;
GO
USE finance;
IF OBJECT_ID('dbo.invoice') IS NULL CREATE TABLE dbo.invoice (invoice_no VARCHAR(20) PRIMARY KEY, po_id VARCHAR(20) NOT NULL, amount_usd DECIMAL(12,2) NOT NULL, status VARCHAR(10) NOT NULL, due_date DATE, note NVARCHAR(100));
DELETE FROM dbo.invoice;
INSERT INTO dbo.invoice VALUES ('INV-001','PO-001',82000,'UNPAID','2026-09-30',N'선적 지연 확인 후 지급'),('INV-002','PO-003',15000,'PAID','2026-08-31',NULL),('INV-003','PO-005',60000,'UNPAID','2026-10-10',N'통관 서류 대기');
IF SUSER_ID('fabric') IS NULL CREATE LOGIN fabric WITH PASSWORD='$(PW)', CHECK_POLICY=OFF;
IF USER_ID('fabric') IS NULL CREATE USER fabric FOR LOGIN fabric;
ALTER ROLE db_datareader ADD MEMBER fabric;
GO
