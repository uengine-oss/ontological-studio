"""예제 온톨로지 「공급망 운영 (예제)」 — 클래스·관계·인스턴스·액션·골든 퀘스천/커맨드를 Studio 코드로 만들고 발행한다.

앱이 처음 시작할 때 한 번, Studio 와 같은 인터프리터·환경(NEO4J_*, SESSION_DB_PATH, KINETIC_*)으로 부른다
(src/main/index.js). 직접 그래프나 SQLite 를 만지지 않고 Studio 의 함수(session_store · batch_ingest ·
publish · action_dry_run)를 쓴다 — 사람이 화면에서 만든 것과 같은 모양이 되게.

인스턴스는 데이터 패브릭에서 읽는다: 예제 업무 DB 의 가상 노드(그래프 `sample`)를 Bolt 로 읽어 Studio
그래프에 적재한다. 액션은 예제 마이크로서비스(sample-erp · sample-wms · sample-crm)를 부르고, 서비스는
자기 업무 DB 를 고친다 — 그래서 액션 결과가 패브릭(데이터소스 탭)에도 그대로 보인다.
"""

from __future__ import annotations

import json
import os
import sys

from neo4j import GraphDatabase

from backend.src.modules.agent_session import session_store as ss
from backend.src.modules.ontology import publish, tools

SCHEMA = "공급망 운영 (예제)"
SAMPLE_GRAPH = "sample"
OPERATOR = [{"roles": ["scm_operator"], "description": "공급망 운영 담당"}]

CLASSES = {
    # class: (설명, 원천 가상 노드, 키, [(속성, 타입, 설명)])
    "Supplier": ("협력사 (ERP)", "Supplier", "supplier_id", [
        ("supplier_id", "string", "협력사 코드"), ("name", "string", "협력사 이름"),
        ("country", "string", "국가"), ("tier", "integer", "협력사 차수")]),
    "Item": ("품목 (ERP)", "Item", "item_id", [
        ("item_id", "string", "품목 코드"), ("name", "string", "품목 이름"), ("safety_stock", "integer", "안전재고")]),
    "PurchaseOrder": ("구매 발주 (ERP)", "PurchaseOrder", "po_id", [
        ("po_id", "string", "발주 번호"), ("supplier_id", "string", "협력사 코드"), ("order_date", "date", "발주일"),
        ("amount_usd", "float", "발주 금액(USD)"), ("status", "string", "상태 OPEN/CLOSED/ON_HOLD")]),
    "Shipment": ("입고 선적 (WMS)", "Shipment", "shipment_no", [
        ("shipment_no", "string", "선적 번호"), ("ref_po_no", "string", "발주 번호"), ("vendor_code", "string", "협력사 코드"),
        ("ship_status", "string", "선적 상태"), ("delay_days", "integer", "지연 일수"), ("eta", "date", "도착 예정일"),
        ("priority", "string", "처리 우선순위 NORMAL/HIGH/URGENT")]),
    "Customer": ("고객 (CRM)", "Customer", "cust_no", [
        ("cust_no", "string", "고객 번호"), ("name", "string", "고객 이름"), ("country", "string", "국가")]),
    "SalesOrder": ("판매 주문 (CRM)", "SalesOrder", "so_no", [
        ("so_no", "string", "주문 번호"), ("cust_no", "string", "고객 번호"), ("sku_code", "string", "품목 코드"),
        ("qty", "integer", "수량"), ("status", "string", "상태")]),
    "Claim": ("고객 클레임 (CRM)", "Claim", "ticket_no", [
        ("ticket_no", "string", "클레임 번호"), ("so_no", "string", "주문 번호"), ("severity", "string", "심각도"),
        ("opened_date", "date", "접수일"), ("subject", "string", "내용")]),
}

RELATIONSHIPS = [
    # (관계, 출발, 도착, 출발 속성 → 도착 키, 설명)
    ("ORDERED_FROM", "PurchaseOrder", "Supplier", "supplier_id", "발주한 협력사"),
    ("SHIPS", "Shipment", "PurchaseOrder", "ref_po_no", "선적이 싣고 오는 발주"),
    ("SHIPPED_BY", "Shipment", "Supplier", "vendor_code", "선적을 보낸 협력사"),
    ("PLACED_BY", "SalesOrder", "Customer", "cust_no", "주문한 고객"),
    ("FOR_ITEM", "SalesOrder", "Item", "sku_code", "주문 품목"),
    ("ABOUT", "Claim", "SalesOrder", "so_no", "클레임이 걸린 주문"),
]

GOLDEN_QUESTIONS = [
    "3일 넘게 늦어진 입고 선적은 어떤 것이고, 어느 협력사의 어느 발주 건인가?",
    "Shenzhen Goldline PCB 의 미결 발주는 무엇인가?",
    "PCB 납땜 불량 클레임은 어느 고객의 어떤 주문에서 나왔나?",
]
GOLDEN_COMMANDS = [
    "3일 넘게 늦어진 입고 선적을 긴급 처리해 줘 (사유: 생산 차질 우려)",
    "Shenzhen Goldline PCB 의 미결 발주를 모두 보류해 줘 (사유: PCB 납땜 불량 조사)",
    "PCB 납땜 불량 클레임을 낸 고객에게 조치 안내를 보내 줘",
    "방금 한 처리를 취소해 줘",
]

ACTIONS = [
    dict(
        class_name="Shipment", action_name="expediteShipment", key_property="shipment_no",
        description="늦어진 입고 선적을 긴급 처리한다 — WMS 에서 선적 우선순위를 URGENT 로 올리고, ERP 에서 그 발주의 "
                    "협력사에 납기 독촉을 보낸다. 중간에 실패하면 앞 단계를 되돌린다. 사유를 반드시 적는다. "
                    "이미 입고된 선적은 대상이 아니다.",
        parameters={"type": "object", "properties": {"reason": {"type": "string", "description": "긴급 처리 사유"}},
                    "required": ["reason"]},
        steps=[
            {"name": "wms", "title": "WMS 선적 우선순위 URGENT", "system": "sample-wms", "operation_id": "setShipmentPriority",
             "arg_mapping": {"path.shipment_no": "$this.shipment_no", "body.priority": "URGENT",
                             "body.reason": "$params.reason", "body.requestedBy": "$actor.sub"},
             "compensation": {"system": "sample-wms", "operation_id": "setShipmentPriority",
                              "arg_mapping": {"path.shipment_no": "$this.shipment_no", "body.priority": "$before.priority",
                                              "body.reason": "$cancel.reason", "body.requestedBy": "$actor.sub"}}},
            {"name": "erp", "title": "ERP 협력사 납기 독촉", "system": "sample-erp", "operation_id": "createExpediteRequest",
             "arg_mapping": {"body.poId": "$this.ref_po_no", "body.reason": "$params.reason", "body.requestedBy": "$actor.sub"},
             "compensation": {"system": "sample-erp", "operation_id": "withdrawExpediteRequest",
                              "arg_mapping": {"path.request_id": "$steps.erp.response.id", "body.reason": "$cancel.reason"}}},
        ],
        policy=[{**OPERATOR[0], "when": "target.ship_status != 'DELIVERED'", "description": "입고가 끝난 선적은 제외"}],
        writeback_property="priority",
        golden_command=GOLDEN_COMMANDS[0],
        dry_run=([{"prop": "delay_days", "op": ">", "value": 3}], {"reason": "생산 차질 우려"}),
    ),
    dict(
        class_name="PurchaseOrder", action_name="holdPurchaseOrder", key_property="po_id",
        description="구매 발주를 보류(ON_HOLD)한다 — ERP 가 보류 전 상태를 기록하고, 취소하면 그 상태로 되돌린다. "
                    "사유를 반드시 적는다. 미결(OPEN) 발주만 대상이다.",
        parameters={"type": "object", "properties": {"reason": {"type": "string", "description": "보류 사유"}},
                    "required": ["reason"]},
        steps=[
            {"name": "erp", "title": "ERP 발주 보류", "system": "sample-erp", "operation_id": "holdPurchaseOrder",
             "arg_mapping": {"path.po_id": "$this.po_id", "body.reason": "$params.reason", "body.requestedBy": "$actor.sub"},
             "compensation": {"system": "sample-erp", "operation_id": "releasePurchaseOrder",
                              "arg_mapping": {"path.po_id": "$this.po_id", "body.reason": "$cancel.reason"}}},
        ],
        policy=[{**OPERATOR[0], "when": "target.status == 'OPEN'", "description": "미결 발주만"}],
        writeback_property="status",
        golden_command=GOLDEN_COMMANDS[1],
        dry_run=([{"prop": "supplier_id", "op": "=", "value": "S-CN-01"}, {"prop": "status", "op": "=", "value": "OPEN"}],
                 {"reason": "PCB 납땜 불량 조사"}),
    ),
    dict(
        class_name="Customer", action_name="notifyCustomer", key_property="cust_no",
        description="고객에게 안내를 보낸다(CRM) — 지연·품질 조치 등. 취소하면 안내를 철회한다. 제목과 본문을 적는다.",
        parameters={"type": "object", "properties": {
            "subject": {"type": "string", "description": "안내 제목"},
            "message": {"type": "string", "description": "안내 본문"}}, "required": ["subject", "message"]},
        steps=[
            {"name": "crm", "title": "CRM 고객 안내 발송", "system": "sample-crm", "operation_id": "createNotice",
             "arg_mapping": {"body.custNo": "$this.cust_no", "body.subject": "$params.subject",
                             "body.message": "$params.message", "body.requestedBy": "$actor.sub"},
             "compensation": {"system": "sample-crm", "operation_id": "withdrawNotice",
                              "arg_mapping": {"path.notice_id": "$steps.crm.response.id", "body.reason": "$cancel.reason"}}},
        ],
        policy=OPERATOR,
        writeback_property="",
        golden_command=GOLDEN_COMMANDS[2],
        dry_run=([{"prop": "cust_no", "op": "=", "value": "C-200"}],
                 {"subject": "PCB 납땜 불량 조치 안내", "message": "납땜 불량 로트를 격리하고 재검사 중입니다."}),
    ),
]


def plain(v):
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    iso = getattr(v, "iso_format", None)
    return iso() if callable(iso) else str(v)


def read_fabric() -> dict[str, list[dict]]:
    """가상 노드(그래프 sample)를 Bolt 로 읽는다 — 원천 테이블을 그대로 읽는 패브릭이다."""
    uri, user, pw = os.environ["NEO4J_URI"], os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]
    out = {}
    with GraphDatabase.driver(uri, auth=(user, pw)) as d, d.session(database=SAMPLE_GRAPH) as s:
        for cls, (_, label, _, props) in CLASSES.items():
            names = [p for p, _, _ in props]
            rows = s.run(f"MATCH (n:{label}) RETURN " + ", ".join(f"n.{p} AS {p}" for p in names)).data()
            out[cls] = [{k: plain(v) for k, v in r.items()} for r in rows]
    return out


def sid_of(cls: str, key) -> str:
    return f"sample:{cls}:{key}"


def main() -> None:
    sch = ss.create_schema(
        SCHEMA, "예제 업무 DB(ERP·WMS·CRM)의 협력사·발주·입고 선적·고객 주문·클레임. 예제 마이크로서비스로 액션을 실행한다.",
        intent="공급망 운영 담당자가 늦어진 입고·품질 문제를 묻고, 긴급 처리·발주 보류·고객 안내를 시스템에 요청한다",
        golden_questions=json.dumps(GOLDEN_QUESTIONS, ensure_ascii=False),
    )
    sid = sch["id"]
    ss.update_schema_brief(sid, sch["intent"], json.dumps(GOLDEN_QUESTIONS, ensure_ascii=False),
                           json.dumps(GOLDEN_COMMANDS, ensure_ascii=False))
    for cls, (desc, _, key, props) in CLASSES.items():
        ss.add_class_to_schema(sid, cls, desc, json.dumps(
            [{"name": p, "type": t, "description": d, **({"key": True} if p == key else {})} for p, t, d in props],
            ensure_ascii=False))
    for name, a, b, _, desc in RELATIONSHIPS:
        ss.add_relationship_to_schema(sid, name, a, b, desc)

    data = read_fabric()
    keys = {cls: {str(r[CLASSES[cls][2]]) for r in rows} for cls, rows in data.items()}
    nodes = []
    for cls, rows in data.items():
        key = CLASSES[cls][2]
        for r in rows:
            props = dict(r)
            props.setdefault("name", props.get("subject") or props[key])
            nodes.append({"id": sid_of(cls, r[key]), "class": cls, "properties": props})
    rels = []
    for name, a, b, prop, _ in RELATIONSHIPS:
        for r in data[a]:
            target = str(r.get(prop) or "")
            if target in keys[b]:  # 원천에 짝이 없는 값(예: SHP-08 의 PO-999)은 잇지 않는다
                rels.append({"from_id": sid_of(a, r[CLASSES[a][2]]), "to_id": sid_of(b, target), "type": name})
    ingest = json.loads(tools.batch_ingest(json.dumps({"nodes": nodes, "relationships": rels}, ensure_ascii=False), SCHEMA))

    for a in ACTIONS:
        ss.upsert_class_action(
            sid, a["class_name"], a["action_name"], description=a["description"], parameters=a["parameters"],
            key_property=a["key_property"], steps=a["steps"], effect="write", confirm_threshold=0, max_targets=20,
            policy=a["policy"], writeback_property=a["writeback_property"], golden_command=a["golden_command"],
            system=a["steps"][0]["system"], operation_id=a["steps"][0]["operation_id"], arg_mapping=a["steps"][0]["arg_mapping"],
        )
    pub = publish.publish(sid)

    checks = {}
    for a in ACTIONS:
        where, params = a["dry_run"]
        r = json.loads(tools.action_dry_run(a["class_name"], a["action_name"], json.dumps(where, ensure_ascii=False),
                                            json.dumps(params, ensure_ascii=False), SCHEMA))
        checks[a["action_name"]] = {"verified": r.get("verified"), "allowed": (r.get("summary") or {}).get("allowed"),
                                    "error": r.get("error")}
    print(json.dumps({"schema_id": sid, "nodes": ingest.get("nodes_created"), "relationships": ingest.get("relationships_created"),
                      "ingest_errors": (ingest.get("errors") or [])[:3], "quarantined": ingest.get("quarantined"),
                      "publish": pub.get("status"), "kinetic_refresh": pub.get("kinetic_refresh"), "dry_run": checks},
                     ensure_ascii=False, default=str))
    if not all(c["verified"] for c in checks.values()):
        sys.exit(2)


if __name__ == "__main__":
    main()
