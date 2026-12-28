"""Studio 프로젝트 엔진의 데이터 패브릭 정의 읽기 — 클래스 바인딩이 쓰는 것만.

읽는 곳(모두 읽기 전용 트랜잭션): fabric.datasource(접속 옵션, 비밀번호 없음 — FDW 사용자 매핑에 따로. og_fabric 이전의 엔진은
og_catalog.datasource) ·
og_catalog.mapping/type/graph(가상 노드) · og_catalog.virtual_rel(가상 관계) · pg_views schema mindsdb(뷰).
바인딩의 datasource: 데이터 소스 이름(SQL) · 'mindsdb'(뷰) · 'fabric:<그래프>'(가상 노드를 Cypher 로).
그리고 기본 그래프(ontology)에서 클래스와 같은 이름의 가상 노드 — Studio 가 원천 연결 클래스를 Cypher 로 읽게(액션 실행기가
대상을 찾는 MATCH 포함) 만든 것. 원천이 뷰면 datasource 가 'mindsdb' 다.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from ogp_bundle import SECRET_KEY

FABRIC_PREFIX = "fabric:"
VIEWS_SCHEMA = "mindsdb"
DEFAULT_GRAPH = "ontology"


def runtime_dir() -> Path:
    rt = os.environ.get("OGP_STUDIO_RUNTIME")
    return Path(rt) if rt else Path(sys.executable).resolve().parents[3]  # <rt>/studio/python/bin/python3


def psql_json(port: int, password: str, sql: str):
    """SELECT 하나의 json 결과. 읽기 전용 트랜잭션으로만 돈다."""
    psql = runtime_dir() / "pg" / "bin" / "psql"
    r = subprocess.run(
        [str(psql), "-h", "127.0.0.1", "-p", str(port), "-U", "og", "-d", "ogstudio", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1",
         "-c", "SET default_transaction_read_only = on", "-c", sql],
        env={**os.environ, "PGPASSWORD": password, "PGCONNECT_TIMEOUT": "5"}, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise SystemExit(f"Error: Studio 엔진을 읽지 못했습니다 (Studio 에서 이 프로젝트가 열려 있어야 합니다): {r.stderr.strip()[:300]}")
    out = r.stdout.strip()
    return json.loads(out) if out else None


def _split_table(source_table: str) -> tuple[str, str]:
    parts = [p.strip('"') for p in re.findall(r'"[^"]+"|[^.]+', source_table)]
    return (parts[0], parts[-1]) if len(parts) >= 2 else ("", parts[0] if parts else "")


def read_fabric(port: int, password: str, bindings: list[dict], classes: set[str] = frozenset()) -> dict:
    """{datasources, graphs, views, unsupported} — bindings 가 쓰는 것과 그것들이 읽는 데이터 소스.
    classes: 기본 그래프에서 가져올 가상 노드 이름(원천 연결 클래스) — 다른 이름의 가상 노드는 Studio 작업용이라 뺀다."""
    registry = "fabric" if psql_json(port, password, "SELECT to_json(to_regclass('fabric.datasource') IS NOT NULL)") else "og_catalog"
    all_ds = {d["name"]: d for d in psql_json(port, password,
              "SELECT coalesce(json_agg(json_build_object('name', name, 'engine', engine, 'options', options) ORDER BY name), '[]') "
              f"FROM {registry}.datasource") or []}
    need_ds: set[str] = set()
    need_graphs: set[str] = set()
    need_views: set[str] = set()
    for b in bindings:
        ds = str(b.get("datasource") or "")
        if ds.startswith(FABRIC_PREFIX):
            need_graphs.add(ds[len(FABRIC_PREFIX):].strip())
        elif ds == VIEWS_SCHEMA or b.get("source_schema") == VIEWS_SCHEMA:
            need_views.add(str(b.get("table_name") or ""))
        elif ds:
            need_ds.add(ds)

    if classes:
        need_graphs.add(DEFAULT_GRAPH)
    graphs = []
    for g in sorted(need_graphs):
        nodes = psql_json(port, password,
                          "SELECT coalesce(json_agg(json_build_object('label', t.name, 'source_table', m.source_table, 'key', m.id_column, "
                          "'map', m.property_map) ORDER BY t.name), '[]') FROM og_catalog.mapping m JOIN og_catalog.type t ON t.type_id = m.type_id "
                          f"JOIN og_catalog.graph gr ON gr.graph_id = t.graph_id WHERE gr.name = '{g}'") or []
        rels = psql_json(port, password,
                         "SELECT coalesce(json_agg(json_build_object('name', r.name, 'from_node', s.name, 'from_prop', v.src_prop, "
                         "'to_node', d.name, 'to_prop', v.dst_prop) ORDER BY r.name), '[]') FROM og_catalog.virtual_rel v "
                         "JOIN og_catalog.type r ON r.type_id = v.type_id JOIN og_catalog.type s ON s.type_id = v.src_type "
                         "JOIN og_catalog.type d ON d.type_id = v.dst_type JOIN og_catalog.graph gr ON gr.graph_id = r.graph_id "
                         f"WHERE gr.name = '{g}'") or []
        if g == DEFAULT_GRAPH:
            nodes = [n for n in nodes if n["label"] in classes]
            rels = [r for r in rels if r["from_node"] in classes and r["to_node"] in classes]
            if not nodes:
                continue
        out_nodes = []
        for n in nodes:
            ds, table = _split_table(n["source_table"])
            if ds == VIEWS_SCHEMA:
                need_views.add(table)
            else:
                need_ds.add(ds)
            props = [{"property": p, "column": c} for p, c in sorted((n.get("map") or {}).items())]
            out_nodes.append({"label": n["label"], "datasource": ds, "table": table, "key": n["key"], "properties": props})
        graphs.append({"graph": g, "nodes": out_nodes,
                       "relationships": [{"name": r["name"], "from": {"node": r["from_node"], "property": r["from_prop"]},
                                          "to": {"node": r["to_node"], "property": r["to_prop"]}} for r in rels]})

    views = []
    if need_views:
        rows = psql_json(port, password,
                         "SELECT coalesce(json_agg(json_build_object('name', viewname, 'sql', pg_get_viewdef(format('%I.%I', schemaname, viewname)::regclass, true))), '[]') "
                         f"FROM pg_views WHERE schemaname = '{VIEWS_SCHEMA}'") or []
        for v in rows:
            if v["name"] not in need_views:
                continue
            used = sorted(n for n in all_ds if re.search(rf'(^|[^\w"]){re.escape(n)}\.|"{re.escape(n)}"\.', v["sql"]))
            need_ds.update(used)
            views.append({"name": v["name"], "sql": v["sql"].strip().rstrip(";"), "datasources": used})

    datasources, unsupported = [], []
    for n in sorted(need_ds):
        d = all_ds.get(n)
        if not d:
            unsupported.append(n)  # 엔진에 없는 이름 — MindsDB 등 외부 서비스 (Platform 이 재구성하지 못함)
            continue
        opts = {k: v for k, v in (d.get("options") or {}).items() if not SECRET_KEY.search(k)}
        datasources.append({"name": n, "engine": d["engine"], "options": opts})
    return {"datasources": datasources, "graphs": graphs, "views": views, "unsupported": unsupported}
