-- Test data for og_sqlserver_fdw (scripts/test-connectors.sh).
CREATE DATABASE plant;
GO
USE plant;
GO
CREATE TABLE dbo.equipment (
  id INT PRIMARY KEY,
  name NVARCHAR(50) NOT NULL,
  site NVARCHAR(20),
  capacity DECIMAL(10, 2),
  ratio FLOAT,
  installed DATE,
  updated_at DATETIMEOFFSET(3),
  checked_at DATETIME2(7),
  legacy_at DATETIME,
  small_at SMALLDATETIME,
  shift TIME(3),
  active BIT,
  photo VARBINARY(MAX),
  memo NVARCHAR(MAX),
  guid UNIQUEIDENTIFIER,
  price MONEY
);
INSERT INTO dbo.equipment VALUES
 (1, N'변압기 A', N'서울', 1500.50, 0.5, '2024-01-15', '2024-06-01 18:30:00.123 +09:00', '2024-06-01 18:30:00.1234567', '2024-06-01 18:30:00.997', '2024-06-01 18:30', '08:30:00.250', 1, 0x89504E47, N'정상 운전', 'B0E3B1D2-1C9E-4F36-9C0B-7D0C5E0A1111', 12.3456),
 (2, N'변압기 B', N'부산', 900.00, 0.25, '2023-11-02', '2024-06-02 10:00:00 +00:00', NULL, NULL, NULL, NULL, 0, NULL, N'부품 교체 필요', NULL, NULL),
 (3, N'Switch-03', N'서울', 120.25, NULL, '2022-05-20', NULL, NULL, NULL, NULL, NULL, 1, NULL, NULL, NULL, NULL),
 (4, N'ups_04', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 0, NULL, NULL, NULL, NULL),
 (5, N'SWITCH-03', N'서울 ', 99.99, 1.5, '2021-01-01', NULL, NULL, NULL, NULL, NULL, 1, NULL, NULL, NULL, NULL);
CREATE TABLE dbo.reading (equipment_id INT, ts DATETIME2(0), value FLOAT, note NVARCHAR(20));
WITH n AS (SELECT TOP (100000) ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) - 1 AS i FROM sys.all_objects a CROSS JOIN sys.all_objects b)
INSERT INTO dbo.reading SELECT 1 + i % 5, DATEADD(minute, i, '2024-06-01'), i * 0.5, CASE WHEN i % 7 = 0 THEN N'점검' ELSE N'ok' END FROM n;
GO
