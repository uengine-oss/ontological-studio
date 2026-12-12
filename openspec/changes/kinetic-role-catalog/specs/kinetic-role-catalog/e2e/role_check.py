"""실행 역할 시험 — Studio 백엔드와 같은 환경(services.runStudioScript)에서 돈다.

1) 구축 에이전트가 받는 [실행 역할] 절(_compose_build_prompt — 골든 커맨드가 있는 브리프)
2) 예제 온톨로지 「공급망 운영 (예제)」 의 Shipment 에 시험 액션 `expediteShipmentRoleTest` 를 넣는다 —
   단계는 예제 expediteShipment 와 같고, 정책 역할만 표준 입력으로 받은 이름(기본 quota_manager)
3) 발행 뒤 채팅 에이전트 신원(KINETIC_AGENT_TOKEN)으로 dry-run — 허용 대상 수

stdout 에 JSON 한 줄.
"""
import json
import sys

from backend.src.modules.agent_session import session_store as ss
from backend.src.modules.agent_session.service import _compose_build_prompt
from backend.src.modules.kinetic.client import role_catalog
from backend.src.modules.ontology import publish, tools

ROLE = (sys.stdin.read().strip() if not sys.stdin.isatty() else "") or "quota_manager"  # runStudioScript 의 입력
SCHEMA = "공급망 운영 (예제)"
ACTION = "expediteShipmentRoleTest"

prompt = _compose_build_prompt("정원 관리 온톨로지를 구축해 줘", {
    "intent": "정원 담당자가 부대계획 초안을 올리고 책임자가 승인한다",
    "golden_questions": [], "review_feedback": [],
    "golden_commands": ["새솔사단의 정원 증감 계획 초안을 등록해 줘"],
})
section = next((s for s in prompt.split("\n\n") if s.startswith("[실행 역할]")), "")

sch = ss.get_schema_by_name(SCHEMA)
base = ss.get_class_action(sch["id"], "Shipment", "expediteShipment")
policy = [{"roles": [ROLE], "when": "target.ship_status != 'DELIVERED'", "description": f"{ROLE} 만 — 역할 시험"}]
ss.upsert_class_action(
    sch["id"], "Shipment", ACTION, description="역할 시험용 — expediteShipment 와 같은 단계, 정책 역할만 다름",
    parameters=base["parameters"], key_property=base["key_property"], steps=base["steps"], effect="write",
    confirm_threshold=0, max_targets=20, policy=policy, writeback_property=base.get("writeback_property") or "",
    golden_command="", system=base["steps"][0]["system"], operation_id=base["steps"][0]["operation_id"],
    arg_mapping=base["steps"][0]["arg_mapping"],
)
pub = publish.publish(sch["id"])
dry = json.loads(tools.action_dry_run("Shipment", ACTION, json.dumps([{"prop": "delay_days", "op": ">", "value": 3}]),
                                      json.dumps({"reason": "역할 시험"}, ensure_ascii=False), SCHEMA))
print(json.dumps({
    "role_catalog": role_catalog(),
    "prompt_section": section,
    "action": f"Shipment.{ACTION}", "policy_roles": [ROLE],
    "publish": pub.get("status"),
    "agent_dry_run": {"error": dry.get("error"), "summary": dry.get("summary"), "verified": dry.get("verified")},
}, ensure_ascii=False, default=str))
