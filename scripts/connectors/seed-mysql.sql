-- Test data for og_mysql_fdw (scripts/test-connectors.sh): MySQL 8 and MariaDB both read it.
CREATE TABLE equipment (
  id INT UNSIGNED PRIMARY KEY,
  name VARCHAR(50) NOT NULL,
  site VARCHAR(20),
  kind ENUM('transformer', 'switch', 'ups'),
  capacity DECIMAL(10, 2),
  ratio FLOAT,
  installed DATE,
  updated_at TIMESTAMP(3) NULL,
  checked_at DATETIME(6) NULL,
  active TINYINT(1),
  spec JSON,
  photo BLOB,
  made YEAR,
  big BIGINT UNSIGNED,
  tags SET('a', 'b', 'c'),
  thumb TINYBLOB
) DEFAULT CHARSET = utf8mb4;
INSERT INTO equipment VALUES
 (1, '변압기 A', '서울', 'transformer', 1500.50, 0.5, '2024-01-15', '2024-06-01 09:30:00.123', '2024-06-01 18:30:00.123456', 1, '{"kv": 154}', X'89504E47', 2023, 18446744073709551615, 'a,c', X'FF'),
 (2, '변압기 B', '부산', 'transformer', 900.00, 0.25, '2023-11-02', '2024-06-02 10:00:00', NULL, 0, NULL, NULL, 2022, 1, NULL, NULL),
 (3, 'Switch-03', '서울', 'switch', 120.25, NULL, '2022-05-20', NULL, NULL, 1, '[1, 2]', NULL, NULL, NULL, 'b', NULL),
 (4, 'ups_04', NULL, 'ups', NULL, NULL, NULL, NULL, NULL, 0, NULL, NULL, NULL, NULL, NULL, NULL),
 (5, 'SWITCH-03', '서울 ', 'switch', 99.99, 1.5, '2021-01-01', NULL, NULL, 1, NULL, NULL, NULL, NULL, NULL, NULL);
CREATE TABLE reading (equipment_id INT, ts DATETIME, value DOUBLE, note VARCHAR(20), KEY (equipment_id, ts));
SET SESSION cte_max_recursion_depth = 200000;
INSERT INTO reading
WITH RECURSIVE n(i) AS (SELECT 0 UNION ALL SELECT i + 1 FROM n WHERE i < 99999)
SELECT 1 + i % 5, TIMESTAMP '2024-06-01 00:00:00' + INTERVAL i MINUTE, i * 0.5, IF(i % 7 = 0, '점검', 'ok') FROM n;
