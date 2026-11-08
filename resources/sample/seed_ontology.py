"""예제 온톨로지 「공급망 운영 (예제)」 — 클래스·관계·인스턴스·액션·골든 퀘스천/커맨드를 Studio 코드로 만들고 발행한다.

앱이 처음 시작할 때 한 번, Studio 와 같은 인터프리터·환경(NEO4J_*, SESSION_DB_PATH, KINETIC_*)으로 부른다
(src/main/index.js). 직접 그래프나 SQLite 를 만지지 않고 Studio 의 함수(session_store · batch_ingest ·
publish · action_dry_run)를 쓴다 — 사람이 화면에서 만든 것과 같은 모양이 되게.

인스턴스는 데이터 패브릭에서 읽는다: 예제 업무 DB 의 가상 노드(그래프 `sample`)를 Bolt 로 읽어 Studio
그래프에 적재한다. 액션은 예제 마이크로서비스(sample-erp · sample-wms · sample-crm)를 부르고, 서비스는
자기 업무 DB 를 고친다 — 그래서 액션 결과가 패브릭(데이터소스 탭)에도 그대로 보인다.
"""

from __future__ import annotations

import inspect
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

# English mode (the app sets STUDIO_LANG=en; i18n/GLOSSARY.md): the same ontology in English.
EN = {
    "공급망 운영 (예제)": "Supply Chain Operations (Sample)",
    "공급망 운영 담당": "Supply chain operator",
    "협력사 (ERP)": "Supplier (ERP)", "협력사 코드": "Supplier code", "협력사 이름": "Supplier name",
    "국가": "Country", "협력사 차수": "Supplier tier",
    "품목 (ERP)": "Item (ERP)", "품목 코드": "Item code", "품목 이름": "Item name", "안전재고": "Safety stock",
    "구매 발주 (ERP)": "Purchase order (ERP)", "발주 번호": "Purchase order number", "발주일": "Order date",
    "발주 금액(USD)": "Order amount (USD)", "상태 OPEN/CLOSED/ON_HOLD": "Status OPEN/CLOSED/ON_HOLD",
    "입고 선적 (WMS)": "Inbound shipment (WMS)", "선적 번호": "Shipment number", "선적 상태": "Shipment status",
    "지연 일수": "Days late", "도착 예정일": "Estimated arrival", "처리 우선순위 NORMAL/HIGH/URGENT": "Handling priority NORMAL/HIGH/URGENT",
    "고객 (CRM)": "Customer (CRM)", "고객 번호": "Customer number", "고객 이름": "Customer name",
    "판매 주문 (CRM)": "Sales order (CRM)", "주문 번호": "Order number", "수량": "Quantity", "상태": "Status",
    "고객 클레임 (CRM)": "Customer claim (CRM)", "클레임 번호": "Claim number", "심각도": "Severity",
    "접수일": "Opened on", "내용": "Subject",
    "발주한 협력사": "The supplier the order was placed with", "선적이 싣고 오는 발주": "The purchase order the shipment carries",
    "선적을 보낸 협력사": "The supplier that sent the shipment", "주문한 고객": "The customer who placed the order",
    "주문 품목": "The ordered item", "클레임이 걸린 주문": "The order the claim is about",
    "3일 넘게 늦어진 입고 선적은 어떤 것이고, 어느 협력사의 어느 발주 건인가?":
        "Which inbound shipments are more than 3 days late, and which supplier and purchase order are they for?",
    "Shenzhen Goldline PCB 의 미결 발주는 무엇인가?": "What are Shenzhen Goldline PCB's open purchase orders?",
    "PCB 납땜 불량 클레임은 어느 고객의 어떤 주문에서 나왔나?": "Which customer's order did the PCB soldering defect claim come from?",
    "3일 넘게 늦어진 입고 선적을 긴급 처리해 줘 (사유: 생산 차질 우려)":
        "Expedite the inbound shipments that are more than 3 days late (reason: risk of production disruption)",
    "Shenzhen Goldline PCB 의 미결 발주를 모두 보류해 줘 (사유: PCB 납땜 불량 조사)":
        "Put all of Shenzhen Goldline PCB's open purchase orders on hold (reason: investigating the PCB soldering defect)",
    "PCB 납땜 불량 클레임을 낸 고객에게 조치 안내를 보내 줘": "Send a remediation notice to the customer who filed the PCB soldering defect claim",
    "방금 한 처리를 취소해 줘": "Cancel what you just did",
    "늦어진 입고 선적을 긴급 처리한다 — WMS 에서 선적 우선순위를 URGENT 로 올리고, ERP 에서 그 발주의 "
    "협력사에 납기 독촉을 보낸다. 중간에 실패하면 앞 단계를 되돌린다. 사유를 반드시 적는다. "
    "이미 입고된 선적은 대상이 아니다.":
        "Expedite a late inbound shipment — raise its priority to URGENT in the WMS and send an expedite request to the "
        "order's supplier in the ERP. If a step fails, the earlier ones are undone. A reason is required. "
        "Shipments already delivered are not targets.",
    "긴급 처리 사유": "Reason for expediting", "WMS 선적 우선순위 URGENT": "WMS shipment priority URGENT",
    "ERP 협력사 납기 독촉": "ERP expedite request to the supplier", "입고가 끝난 선적은 제외": "Delivered shipments are excluded",
    "생산 차질 우려": "Risk of production disruption",
    "구매 발주를 보류(ON_HOLD)한다 — ERP 가 보류 전 상태를 기록하고, 취소하면 그 상태로 되돌린다. "
    "사유를 반드시 적는다. 미결(OPEN) 발주만 대상이다.":
        "Put a purchase order on hold (ON_HOLD) — the ERP records its status before the hold and restores it on cancel. "
        "A reason is required. Only open (OPEN) orders are targets.",
    "보류 사유": "Reason for the hold", "ERP 발주 보류": "ERP purchase order hold", "미결 발주만": "Open orders only",
    "PCB 납땜 불량 조사": "Investigating the PCB soldering defect",
    "고객에게 안내를 보낸다(CRM) — 지연·품질 조치 등. 취소하면 안내를 철회한다. 제목과 본문을 적는다.":
        "Send a notice to a customer (CRM) — e.g. about a delay or a quality fix. Cancelling withdraws the notice. "
        "A subject and a message are required.",
    "안내 제목": "Notice subject", "안내 본문": "Notice message", "CRM 고객 안내 발송": "CRM customer notice",
    "PCB 납땜 불량 조치 안내": "Remediation notice: PCB soldering defect",
    "납땜 불량 로트를 격리하고 재검사 중입니다.": "We have quarantined the defective lot and are re-inspecting it.",
    "예제 업무 DB(ERP·WMS·CRM)의 협력사·발주·입고 선적·고객 주문·클레임. 예제 마이크로서비스로 액션을 실행한다.":
        "Suppliers, purchase orders, inbound shipments, sales orders and claims from the sample business databases "
        "(ERP, WMS, CRM). Actions run on the sample microservices.",
    "공급망 운영 담당자가 늦어진 입고·품질 문제를 묻고, 긴급 처리·발주 보류·고객 안내를 시스템에 요청한다":
        "A supply chain operator asks about late shipments and quality issues, and asks the systems to expedite "
        "shipments, hold purchase orders and notify customers",
    "지연 일수가 기준을 넘는 입고 선적과 그 발주 · 협력사":
        "Inbound shipments delayed beyond a threshold, with their purchase order and supplier",
    "지연 일수 기준": "Delay threshold in days",
}


def _l(v):
    """`v` with its English text in English mode — strings and the lists, tuples and dicts holding them."""
    if os.environ.get("STUDIO_LANG", "").lower() != "en":
        return v
    if isinstance(v, str):
        return EN.get(v, v)
    if isinstance(v, (list, tuple)):
        return type(v)(_l(x) for x in v)
    if isinstance(v, dict):
        return {k: _l(x) for k, x in v.items()}
    return v


SCHEMA, OPERATOR, CLASSES, RELATIONSHIPS, GOLDEN_QUESTIONS, GOLDEN_COMMANDS, ACTIONS = (
    _l(x) for x in (SCHEMA, OPERATOR, CLASSES, RELATIONSHIPS, GOLDEN_QUESTIONS, GOLDEN_COMMANDS, ACTIONS))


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


# The words people use for each class besides its own name (Studio patch 0006's glossary): the answerability
# check matches them, so "공급사별 발주 금액" finds Supplier.
SYNONYMS = {
    "Supplier": ["공급사", "공급업체", "벤더", "업체", "vendor"],
    "Item": ["부품", "자재", "품번", "SKU", "part"],
    "PurchaseOrder": ["구매 주문", "발주서", "PO", "purchase order"],
    "Shipment": ["입고", "배송", "inbound shipment"],
    "Customer": ["거래처", "고객사", "바이어", "buyer"],
    "SalesOrder": ["수주", "판매 주문", "고객 주문", "sales order"],
    "Claim": ["컴플레인", "불만", "품질 이슈", "complaint"],
}
# A verified metric for the first golden question, as a read-only Cypher behavior (patch 0006).
LATE_SHIPMENTS = {
    "class_name": "Shipment", "behavior_name": "late_inbound_shipments",
    "description": "지연 일수가 기준을 넘는 입고 선적과 그 발주 · 협력사",
    "cypher_template": ("MATCH (sh:Shipment)-[:SHIPS]->(po:PurchaseOrder)-[:ORDERED_FROM]->(s:Supplier) "
                        "WHERE sh.delay_days > $min_days "
                        "RETURN sh.shipment_no AS shipment, sh.delay_days AS delay_days, po.po_id AS po, s.name AS supplier "
                        "ORDER BY sh.delay_days DESC"),
    "parameters": [{"name": "min_days", "type": "integer", "default": 3, "description": "지연 일수 기준"}],
}


def seed_glossary(sid: str) -> dict:
    """Synonyms, the verified Cypher behavior and its certification — only where Studio has them (0006)."""
    out = {}
    if hasattr(ss, "set_glossary_synonyms"):
        for cls, words in SYNONYMS.items():
            ss.set_glossary_synonyms(sid, "class", ss.glossary_key("class", cls), words)
        out["synonyms"] = len(SYNONYMS)
    if "cypher_template" in inspect.signature(tools.behavior_create).parameters:
        b = LATE_SHIPMENTS
        r = json.loads(tools.behavior_create(
            b["class_name"], b["behavior_name"], description=_l(b["description"]), cypher_template=b["cypher_template"],
            parameters=json.dumps(_l(b["parameters"]), ensure_ascii=False), golden_question=GOLDEN_QUESTIONS[0], schema_name=SCHEMA))
        out["behavior"] = r.get("error") or "ok"
        if not r.get("error") and hasattr(ss, "set_glossary_certification"):
            ss.set_glossary_certification(sid, "behavior", ss.glossary_key("behavior", b["class_name"], b["behavior_name"]),
                                          True, "sample seed")
            for cls in CLASSES:
                ss.set_glossary_certification(sid, "class", ss.glossary_key("class", cls), True, "sample seed")
            out["certified"] = len(CLASSES) + 1
    return out


def sid_of(cls: str, key) -> str:
    return f"sample:{cls}:{key}"


def main() -> None:
    sch = ss.create_schema(
        SCHEMA, _l("예제 업무 DB(ERP·WMS·CRM)의 협력사·발주·입고 선적·고객 주문·클레임. 예제 마이크로서비스로 액션을 실행한다."),
        intent=_l("공급망 운영 담당자가 늦어진 입고·품질 문제를 묻고, 긴급 처리·발주 보류·고객 안내를 시스템에 요청한다"),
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
    glossary = seed_glossary(sid)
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
                      "publish": pub.get("status"), "kinetic_refresh": pub.get("kinetic_refresh"), "dry_run": checks,
                      "glossary": glossary},
                     ensure_ascii=False, default=str))
    if not all(c["verified"] for c in checks.values()):
        sys.exit(2)


if __name__ == "__main__":
    main()
