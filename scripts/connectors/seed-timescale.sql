-- Test data for the timescaledb engine (scripts/test-connectors.sh): a hypertable and a continuous aggregate.
CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE SCHEMA metrics;
CREATE TABLE metrics.power (time timestamptz NOT NULL, device text NOT NULL, site text, kw double precision, status text);
SELECT create_hypertable('metrics.power', 'time');
INSERT INTO metrics.power
SELECT '2024-06-01'::timestamptz + i * interval '1 minute', (ARRAY['tr-a','tr-b','sw-03'])[1 + i % 3], (ARRAY['서울','부산'])[1 + i % 2],
       i * 0.5, CASE WHEN i % 5 = 0 THEN '점검' ELSE '정상' END
  FROM generate_series(0, 99999) i;
CREATE MATERIALIZED VIEW metrics.power_hourly WITH (timescaledb.continuous) AS
SELECT time_bucket('1 hour', time) AS bucket, device, avg(kw) AS avg_kw, count(*) AS n FROM metrics.power GROUP BY 1, 2;
