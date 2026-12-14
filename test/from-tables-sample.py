#!/usr/bin/env python3
"""원천 표를 클래스로 한 번에 — 예제 ERP·WMS 표로 `classes_from_tables` 를 실제 앱에 부른다.

우회 순서(클래스 정의 → 발행 → 가상 노드 → 가상 관계 → 다시 발행) 없이 **한 번의 호출**로 끝나는지,
그리고 그 결과가 질의되는지 본다. 실행 중인 앱(개발 실행이든 패키지든)에 붙는다 — 앱을 띄우지 않는다.

    ONTOLOGY_LITE_USER_DATA=<데이터 폴더> python3 test/from-tables-sample.py [--keep]
    python3 test/from-tables-sample.py --web http://127.0.0.1:27900 --backend http://127.0.0.1:27800

1. 구축 MCP(agent-bridge build)로 스키마를 만들고, `classes_from_tables` 한 번으로 표 5개(erp.supplier ·
   purchase_order · po_line · item, wms.shipment)와 관계 4개를 올린다 — 발행까지.
2. 같은 요청을 REST(`POST /api/schemas/{id}/classes/from-tables`)로 다시 보낸다 — 아무것도 새로 만들지
   않아야 한다(멱등).
3. 데이터소스 탭의 브리지로 Studio 그래프의 가상 노드·관계를 확인한다.
4. Studio MCP 의 `ontology_graph_cypher` 로 질의한다 — 세 홉 조인, **정수 키**(po_line_id) 비교,
   `_Entity` 하위 타입, 원천에 없는 발주를 가리키는 선적이 빠지는 조인.
5. 스키마 설명(`GET /api/schema`)에 "원천에서 읽는다"가 실린다.
6. 만든 것을 지운다(`--keep` 이면 남긴다).

예제 온톨로지(「공급망 운영 (예제)」)의 Supplier 등과 부딪히지 않게 클래스 이름은 `Ft` 로 시작한다.
결과: 표준 출력 + `docs/benchmark/e2e/from-tables-result.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "benchmark", "e2e", "from-tables-result.json")
GRAPH = "ontology"
SCHEMA = "표에서 바로 (시험)"

TABLES = [
    {"datasource_table": "erp.supplier", "class_name": "FtSupplier", "key": "supplier_id"},
    {"datasource_table": "erp.purchase_order", "class_name": "FtPurchaseOrder", "key": "po_id"},
    {"datasource_table": "erp.po_line", "class_name": "FtPoLine", "key": "po_line_id"},  # 정수 키
    {"datasource_table": "erp.item", "class_name": "FtItem"},  # 키를 주지 않는다 — 관계가 가리키는 열
    {"datasource_table": "wms.shipment", "class_name": "FtShipment", "key": "shipment_no"},
]
RELS = [
    {"from_table": "erp.purchase_order", "from_column": "supplier_id",
     "to_table": "erp.supplier", "to_column": "supplier_id", "name": "FT_SUPPLIER"},
    {"from_table": "erp.po_line", "from_column": "po_id",
     "to_table": "erp.purchase_order", "to_column": "po_id", "name": "FT_PO"},
    {"from_table": "erp.po_line", "from_column": "item_id",
     "to_table": "erp.item", "to_column": "item_id", "name": "FT_ITEM"},
    # DB 도 이름도 다른 조인 (wms.shipment.ref_po_no → erp.purchase_order.po_id)
    {"from_table": "wms.shipment", "from_column": "ref_po_no",
     "to_table": "erp.purchase_order", "to_column": "po_id", "name": "FT_SHIPS"},
]

result: dict = {"checks": [], "calls": {}}


def check(name: str, ok, detail=None) -> None:
    result["checks"].append({"name": name, "ok": bool(ok), "detail": detail})
    text = json.dumps(detail, ensure_ascii=False, default=str)[:400] if detail is not None else ""
    print(f"{'✔' if ok else '✘'} {name}{' — ' + text if text else ''}")
    if not ok:
        raise SystemExit(f"check failed: {name}")


def http(method: str, url: str, body=None, headers=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "content-type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, dict(res.headers), res.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers), exc.read().decode("utf-8")


def api(method: str, url: str, body=None):
    status, _, text = http(method, url, body)
    try:
        payload = json.loads(text) if text else {}
    except ValueError:
        payload = {"raw": text}
    if status >= 400:
        raise RuntimeError(f"{method} {url} → {status}: {text[:300]}")
    return payload


class Mcp:
    """Streamable HTTP MCP 의 최소 — initialize 한 번, 그 뒤 tools/call."""

    def __init__(self, url: str) -> None:
        self.url, self.session, self.n = url, None, 0
        self._post({"jsonrpc": "2.0", "id": self._id(), "method": "initialize", "params": {
            "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "from-tables-sample", "version": "1"}}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _id(self) -> int:
        self.n += 1
        return self.n

    def _post(self, body):
        headers = {"accept": "application/json, text/event-stream"}
        if self.session:
            headers["mcp-session-id"] = self.session
        status, hdrs, text = http("POST", self.url, body, headers)
        self.session = hdrs.get("mcp-session-id") or hdrs.get("Mcp-Session-Id") or self.session
        if "id" not in body:
            return None
        if status >= 400:
            raise RuntimeError(f"MCP {status}: {text[:300]}")
        if "text/event-stream" in (hdrs.get("content-type") or hdrs.get("Content-Type") or ""):
            msgs = [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]
            data = next(m for m in msgs if m.get("id") == body["id"])
        else:
            data = json.loads(text)
        if data.get("error"):
            raise RuntimeError(json.dumps(data["error"], ensure_ascii=False))
        return data["result"]

    def call(self, name: str, args: dict):
        res = self._post({"jsonrpc": "2.0", "id": self._id(), "method": "tools/call",
                          "params": {"name": name, "arguments": args}})
        if res.get("structuredContent") is not None:
            out = res["structuredContent"]
            out = out.get("result", out) if isinstance(out, dict) and set(out) == {"result"} else out
        else:
            out = next((c["text"] for c in res.get("content") or [] if c.get("type") == "text"), "")
        if isinstance(out, str):
            try:
                out = json.loads(out)
            except ValueError:
                pass
        return out


def ports_from(user_data: str) -> dict:
    with open(os.path.join(user_data, "ports.json"), encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--web", help="앱의 웹 주소 (기본: 데이터 폴더의 ports.json, 없으면 :27900)")
    ap.add_argument("--backend", help="Studio 백엔드 주소 (기본: ports.json, 없으면 :27800)")
    ap.add_argument("--keep", action="store_true", help="만든 것을 지우지 않는다")
    args = ap.parse_args()

    ports = {}
    if os.environ.get("ONTOLOGY_LITE_USER_DATA"):
        ports = ports_from(os.environ["ONTOLOGY_LITE_USER_DATA"])
    web = (args.web or f"http://127.0.0.1:{ports.get('web', 27900)}").rstrip("/")
    backend = (args.backend or f"http://127.0.0.1:{ports.get('backend', 27800)}").rstrip("/")
    bridge = web + "/fabric-bridge/fabric"
    names = [t["class_name"] for t in TABLES]
    schema_id = ""
    t0 = time.time()
    try:
        status = api("GET", web + "/app/status")
        check("앱이 떠 있음", status.get("phase") in ("ready", "running", "up") or status.get("ports"), status.get("phase"))

        # 1. 구축 MCP — 스키마 만들기, 그리고 한 번의 호출
        build = Mcp(backend + "/mcp/agent-bridge/build/")
        made = build.call("schema_group_create", {"name": SCHEMA, "description": "test/from-tables-sample.py"})
        schema_id = (made.get("schema") or {}).get("id", "")
        check("스키마 그룹 만들기", schema_id, made)

        t1 = time.time()
        first = build.call("classes_from_tables", {
            "schema_name": SCHEMA, "tables": json.dumps(TABLES), "relationships": json.dumps(RELS)})
        result["calls"]["first"] = first
        check("classes_from_tables 한 번 — status ok", first.get("status") == "ok",
              {"status": first.get("status"), "errors": [c.get("error") for c in first.get("classes", []) if c.get("error")]
               + [r.get("error") for r in first.get("relationships", []) if r.get("error")],
               "seconds": round(time.time() - t1, 1)})
        check("클래스 5개를 새로 만듦", [c["status"] for c in first["classes"]] == ["created"] * 5,
              [(c["class_name"], c["status"], c.get("key")) for c in first["classes"]])
        check("FtItem 의 키는 관계가 가리키는 열(item_id)", first["classes"][3].get("key") == "item_id", first["classes"][3])
        check("관계 4개를 새로 만듦", [r["status"] for r in first["relationships"]] == ["created"] * 4,
              [(r.get("name"), r["status"]) for r in first["relationships"]])
        check("발행까지 됨", (first.get("published") or {}).get("status") == "ok", first.get("published"))
        declare_fail = [w for w in first.get("warnings", []) + (first.get("published") or {}).get("warnings", [])
                        if w.get("code") in ("declare_subtype_failed", "constraint_failed")]
        check("하위 타입 선언·제약 경고 없음", not declare_fail, declare_fail)
        order = [s["step"] for s in first["steps"] if s.get("target") == "FtPoLine"]
        check("하위 타입 선언 → 가상 노드 → 클래스 정의 순서", order[:3] == ["declare_subtype", "virtual_node", "define_class"], order)

        # 2. 같은 요청을 REST 로 — 멱등
        again = api("POST", f"{web}/api/schemas/{schema_id}/classes/from-tables",
                    {"tables": TABLES, "relationships": RELS})
        result["calls"]["again"] = again
        made_again = [s for s in again["steps"] if s["step"] in ("virtual_node", "virtual_relationship", "declare_subtype")
                      and s["status"] != "reused"]
        check("두 번째 요청은 아무것도 새로 만들지 않음", again.get("status") == "ok" and not made_again, made_again)

        # 3. 브리지 — Studio 그래프의 가상 노드·관계
        overview = api("GET", bridge + "/overview")
        nodes = {n["node"]: n for n in overview["virtual_nodes"] if n.get("graph") == GRAPH and n["node"] in names}
        check("가상 노드 5개 (Studio 그래프)", sorted(nodes) == sorted(names),
              {k: v.get("source") for k, v in nodes.items()})
        rels = {r["relationship"]: r for r in overview["virtual_relationships"]
                if r.get("graph") == GRAPH and r["relationship"].startswith("FT_")}
        check("가상 관계 4개", sorted(rels) == sorted(r["name"] for r in RELS), {k: (v["from"], v["to"]) for k, v in rels.items()})

        # 4. 질의 — Studio MCP (읽기 전용)
        studio = Mcp(web + "/mcp")

        def cypher(q: str):
            out = studio.call("ontology_graph_cypher", {"query": q})
            rows = out.get("rows") if isinstance(out, dict) else None
            if rows is None and isinstance(out, dict):
                rows = out.get("records") or out.get("result") or []
            return out, rows or []

        out, rows = cypher("MATCH (l:FtPoLine)-[:FT_PO]->(p:FtPurchaseOrder)-[:FT_SUPPLIER]->(s:FtSupplier) "
                           "RETURN count(*) AS n")
        check("세 홉 조인: 발주 줄 → 발주 → 협력사 9행", rows and rows[0].get("n") == 9, out)
        out, rows = cypher("MATCH (l:FtPoLine) WHERE l.po_line_id = 3 RETURN l.item_id AS item")
        check("정수 키 비교(po_line_id = 3) — integer = text 오류 없음", rows and rows[0].get("item") == "I-MAG", out)
        out, rows = cypher("MATCH (l:FtPoLine)-[:FT_ITEM]->(i:FtItem) WHERE l.po_line_id >= 5 RETURN count(*) AS n")
        check("정수 키 범위 + 조인 5행", rows and rows[0].get("n") == 5, out)
        out, rows = cypher("MATCH (s:FtShipment)-[:FT_SHIPS]->(p:FtPurchaseOrder) RETURN count(*) AS n")
        check("DB 가 다른 조인: 선적 → 발주 7행(원천에 없는 PO-999 는 빠짐)", rows and rows[0].get("n") == 7, out)
        out, rows = cypher("MATCH (n:_Entity:FtSupplier) RETURN count(n) AS n")
        check("FtSupplier 가 _Entity 하위 타입(5행)", rows and rows[0].get("n") == 5, out)

        # 5. 스키마 설명
        schema = api("GET", f"{web}/api/schemas/{schema_id}")
        kinds = {c["class_name"]: c.get("binding_kind") for c in schema.get("classes", [])}
        check("클래스는 모두 binding_kind virtual", set(kinds.values()) == {"virtual"} and len(kinds) == 5, kinds)
        surface = api("GET", web + "/api/schema")
        entry = next((c for c in surface.get("classes", []) if c.get("name") == "FtPoLine"), {})
        check("에이전트가 보는 스키마에 '원천에서 읽는다'", str(entry.get("reads", "")).startswith("원천에서 읽는다"), entry.get("reads"))
        result["seconds"] = round(time.time() - t0, 1)
    finally:
        if schema_id and not args.keep:
            cleanup(web, bridge, schema_id, names)
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1, default=str)
    print(f"통과 {sum(c['ok'] for c in result['checks'])}/{len(result['checks'])} — {OUT}")
    return 0


def cleanup(web: str, bridge: str, schema_id: str, names: list[str]) -> None:
    """만든 것을 거둔다 — 발행물, 클래스, 스키마, 가상 관계, 가상 노드 순."""

    steps = [
        ("DELETE", f"{web}/api/schema/{schema_id}/publish", None),
        *[("DELETE", f"{web}/api/schema/classes/{urllib.parse.quote(n)}", None) for n in names],
        ("DELETE", f"{web}/api/schemas/{schema_id}", None),
        *[("DELETE", f"{bridge}/virtual-relationships/{r['name']}", {"graph": GRAPH}) for r in RELS],
        *[("DELETE", f"{bridge}/virtual-nodes/{n}", {"graph": GRAPH}) for n in names],
    ]
    for method, url, body in steps:
        status, _, text = http(method, url, body)
        if status >= 400:
            print(f"  (정리) {method} {url} → {status} {text[:160]}")
    print("정리함")


if __name__ == "__main__":
    sys.exit(main())
