"""키네틱 액션 — 정의·발행·승인 쪽 (spec 014).

실행기는 별도 서비스 `kinetic-action` 이다. 스튜디오가 맡는 것은 셋뿐이다.

1. **정의** — 클래스에 액션을 붙인다 (`class_actions`, SQLite). 원천은 스튜디오 저장소다.
2. **발행** — `(c:_OntologyClass)-[:HAS_ACTION]->(:_OntologyBehavior {behavior_type:'action'})`
   로 그래프에 쓴다 (`ontology/publish.py`). kinetic-action 은 그래프만 읽는다.
3. **사람의 판단** — plan 승인은 REST 로만 한다. 에이전트 도구로 주지 않는다
   (constitution — 검수 결정을 도구로 주지 않는 것과 같은 이유).

계약: `specs/014-kinetic-action-layer/contracts/kinetic-api.md`.
"""
