#!/usr/bin/env python3
"""Test data for scripts/test-connectors.sh that is easier to generate than to write out.

    seed.py sqlite <file>   a SQLite database (equipment, reading, a view)
    seed.py influx          InfluxDB line protocol (measurement power, temp) on stdout
    seed.py search          an Elasticsearch/OpenSearch _bulk body on stdout
    seed.py bigquery        bigquery-emulator --data-from-yaml content (JSON is YAML) on stdout
"""
import json, os, sqlite3, sys

EQUIPMENT = [
    (1, '변압기 A', '서울', '2024-01-15', 1500.50, True),
    (2, '변압기 B', '부산', '2023-11-02', 900.00, False),
    (3, 'Switch-03', '서울', '2022-05-20', 120.25, True),
    (4, 'ups_04', None, None, None, False),
]


def sqlite(path):
    if os.path.exists(path):
        os.remove(path)
    c = sqlite3.connect(path)
    c.executescript("""
CREATE TABLE equipment (id INTEGER PRIMARY KEY, name TEXT NOT NULL, site VARCHAR(20), installed DATE, updated_at DATETIME,
  capacity DECIMAL(10,2), active BOOLEAN, spec JSON, photo BLOB, "Weird Col" TEXT);
INSERT INTO equipment VALUES
 (1,'변압기 A','서울','2024-01-15','2024-06-01 09:30:00',1500.50,1,'{"kv":154}',x'0102','x'),
 (2,'변압기 B','부산','2023-11-02','2024-06-02 10:00:00',900.00,0,'{"kv":22.9}',NULL,NULL),
 (3,'Switch-03','서울','2022-05-20',1717200000,120.25,'true',NULL,NULL,'y'),
 (4,'ups_04',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
CREATE TABLE reading (equipment_id INTEGER, ts TEXT, value REAL);
CREATE VIEW active_equipment AS SELECT id, name FROM equipment WHERE active = 1;
""")
    c.executemany("INSERT INTO reading VALUES (?,?,?)",
                  [(1 + i % 3, f"2024-06-01 {i // 60 % 24:02d}:{i % 60:02d}:00", round(i * 0.5, 2)) for i in range(5000)])
    c.commit()


def influx():
    base = 1717200000  # 2024-06-01T00:00:00Z
    for i in range(30000):
        dev = ["tr-a", "tr-b", "sw-03"][i % 3]
        site = ["서울", "부산"][i % 2]
        status = "정상" if i % 5 else "점검"
        print(f'power,device={dev},site={site} kw={i * 0.5},count={i}i,ok={"true" if i % 7 else "false"},status="{status}" {(base + i * 60) * 10**9}')
    print(f'temp,device=tr-a celsius=21.5 {base * 10**9}')


def search():
    docs = [
        {"id": 1, "name": "변압기 A", "site": "서울", "installed": "2024-01-15", "capacity": 1500.5, "active": True, "memo": "정기 점검 완료",
         "host": {"name": "tr-a", "ip": "10.0.0.1"}, "@timestamp": "2024-06-01T09:30:00.123Z"},
        {"id": 2, "name": "변압기 B", "site": "부산", "installed": "2023-11-02", "capacity": 900.0, "active": False, "memo": "부품 교체 필요",
         "host": {"name": "tr-b", "ip": "10.0.0.2"}, "@timestamp": "2024-06-02T10:00:00Z"},
        {"id": 3, "name": "Switch-03", "site": "서울", "installed": "2022-05-20", "capacity": 120.25, "active": True, "memo": "정상",
         "host": {"name": "sw-03", "ip": "10.0.0.3"}, "@timestamp": "2024-06-03T00:00:00Z"},
        {"id": 4, "name": "ups_04", "active": False, "@timestamp": "2024-06-04T00:00:00Z"},
    ]
    for d in docs:
        print(json.dumps({"index": {"_index": "equipment-2024", "_id": d["id"]}}))
        print(json.dumps(d, ensure_ascii=False))
    for i in range(3000):
        print(json.dumps({"index": {"_index": "reading"}}))
        print(json.dumps({"equipment_id": 1 + i % 3, "ts": 1717200000000 + i * 60000, "value": i * 0.5}))


def bigquery():
    reading = [{"equipment_id": 1 + i % 3, "ts": f"2024-06-01T{i // 60 % 24:02d}:{i % 60:02d}:00Z", "value": i * 0.5} for i in range(500)]
    equipment = [
        {"id": 1, "name": "변압기 A", "site": "서울", "installed": "2024-01-15", "updated_at": "2024-06-01T09:30:00", "capacity": "1500.50", "active": True, "tags": ["a", "b"]},
        {"id": 2, "name": "변압기 B", "site": "부산", "installed": "2023-11-02", "updated_at": "2024-06-02T10:00:00", "capacity": "900.00", "active": False, "tags": []},
        {"id": 3, "name": "Switch-03", "site": "서울", "installed": "2022-05-20", "capacity": "120.25", "active": True, "tags": ["x"]},
        {"id": 4, "name": "ups_04", "active": False, "tags": []},
    ]
    cols = [("id", "INT64"), ("name", "STRING"), ("site", "STRING"), ("installed", "DATE"), ("updated_at", "DATETIME"),
            ("capacity", "NUMERIC"), ("active", "BOOL")]
    data = {"projects": [{"id": "testproj", "datasets": [{"id": "plant", "tables": [
        {"id": "equipment", "columns": [{"name": n, "type": t} for n, t in cols] + [{"name": "tags", "type": "STRING", "mode": "REPEATED"}],
         "data": equipment},
        {"id": "reading", "columns": [{"name": "equipment_id", "type": "INT64"}, {"name": "ts", "type": "TIMESTAMP"}, {"name": "value", "type": "FLOAT64"}],
         "data": reading}]}]}]}
    print(json.dumps(data, ensure_ascii=False))


if __name__ == "__main__":
    what = sys.argv[1]
    if what == "sqlite":
        sqlite(sys.argv[2])
    else:
        {"influx": influx, "search": search, "bigquery": bigquery}[what]()
