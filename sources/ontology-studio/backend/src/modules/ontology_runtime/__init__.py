"""발행된 온톨로지를 **그래프에서만** 읽는 런타임 리더.

이 패키지의 존재 이유는 하나다 — MCP 가 ontology-studio 없이 동작해야 한다. 그래서 여기
있는 코드는 스튜디오의 관리용 SQLite(`agent_session.session_store`)를 **import 하지
않는다.** 규율이 아니라 테스트로 강제한다
(`backend/tests/modules/ontology_runtime/test_no_sqlite_dependency.py`).

읽는 방법은 `docs/graph-schema-contract.md` 에 고정돼 있고, 쓰는 쪽은
`modules/ontology/publish.py` 다.
"""

from .graph_schema import (
    GraphSchemaUnavailable,
    get_binding,
    list_classes,
    list_relationships,
    published_models,
)

__all__ = [
    "GraphSchemaUnavailable",
    "get_binding",
    "list_classes",
    "list_relationships",
    "published_models",
]
