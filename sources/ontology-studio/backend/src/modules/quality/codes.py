"""DLQ 와 게이트가 쓰는 원인 코드.

코드는 문자열로 저장되고 화면·재처리가 그 값으로 분기한다. 이름을 바꾸면 이미 쌓인
DLQ 항목이 어떤 그룹에도 속하지 않게 되므로 **추가만 한다.**
"""

from __future__ import annotations

# 원천 정형 계층 (2단계)
SRC_NULL_RATIO = "SRC_NULL_RATIO"
SRC_RANGE = "SRC_RANGE"
SRC_UNIQUE = "SRC_UNIQUE"
SRC_FK = "SRC_FK"

# 추출
PARSE_JSON = "PARSE_JSON"
ID_MISSING = "ID_MISSING"
REL_ENDPOINT_MISSING = "REL_ENDPOINT_MISSING"

# 온톨로지 게이트 — G_onto 를 0 으로 만드는 것
ONTO_CLASS_UNKNOWN = "ONTO_CLASS_UNKNOWN"
ONTO_DOMAIN = "ONTO_DOMAIN"
ONTO_RANGE = "ONTO_RANGE"
ONTO_PREDICATE_UNKNOWN = "ONTO_PREDICATE_UNKNOWN"
ONTO_PROPERTY_UNKNOWN = "ONTO_PROPERTY_UNKNOWN"
ONTO_CARDINALITY = "ONTO_CARDINALITY"
ONTO_INVALID_NAME = "ONTO_INVALID_NAME"

# 점수 미달
LOW_CONFIDENCE = "LOW_CONFIDENCE"

# 검수로 보내는 플래그 — 폐기하지 않고 사람이 보게 한다
PROP_DATATYPE = "PROP_DATATYPE"
ENTITY_AMBIGUOUS = "ENTITY_AMBIGUOUS"
PREDICATE_SYNONYM = "PREDICATE_SYNONYM"
TBOX_PROPOSAL = "TBOX_PROPOSAL"

# 시맨틱 그래프 계층 (2단계)
SHAPE_MIN_COUNT = "SHAPE_MIN_COUNT"
SHAPE_MAX_COUNT = "SHAPE_MAX_COUNT"
SHAPE_DATATYPE = "SHAPE_DATATYPE"
SHAPE_DISJOINT = "SHAPE_DISJOINT"
SHAPE_MIN_REL = "SHAPE_MIN_REL"
ORPHAN_NODE = "ORPHAN_NODE"
ER_CONFLICT = "ER_CONFLICT"

# 적재 실패 (Bolt 오류 등)
WRITE_FAILED = "WRITE_FAILED"

# 2~4단계 — 원천 집합 검사, 보정·예측·식별자 제안 (항상 사람이 본다)
SRC_IN_SET = "SRC_IN_SET"
SRC_TABLE_BLOCKED = "SRC_TABLE_BLOCKED"
IMPUTED = "IMPUTED"
LINK_PREDICTED = "LINK_PREDICTED"
SAME_AS_PROPOSAL = "SAME_AS_PROPOSAL"
ENTITY_GENERIC = "ENTITY_GENERIC"

DESCRIPTIONS: dict[str, str] = {
    SRC_NULL_RATIO: "원천 컬럼 결측 비율 초과",
    SRC_RANGE: "원천 값이 유효 범위 밖",
    SRC_UNIQUE: "원천 고유성 제약 위반",
    SRC_FK: "원천 외래 키 정합성 위반",
    PARSE_JSON: "추출 결과를 JSON 으로 해석하지 못함",
    ID_MISSING: "필수 식별자 결측 — 노드로 승격하지 않음",
    REL_ENDPOINT_MISSING: "관계의 양 끝 노드를 찾지 못함",
    ONTO_CLASS_UNKNOWN: "스키마에 없는 클래스",
    ONTO_DOMAIN: "관계 정의역(domain) 위반",
    ONTO_RANGE: "관계 공역(range) 위반",
    ONTO_PREDICATE_UNKNOWN: "허용 어휘에 없는 관계 술어",
    ONTO_PROPERTY_UNKNOWN: "클래스에 선언되지 않은 속성",
    ONTO_CARDINALITY: "관계 카디널리티 초과",
    ONTO_INVALID_NAME: "라벨·관계 이름으로 쓸 수 없는 문자열",
    LOW_CONFIDENCE: "복합 신뢰도 S_c 가 하한 미만",
    PROP_DATATYPE: "속성값이 선언된 데이터 타입과 맞지 않음",
    ENTITY_AMBIGUOUS: "엔터티 해소 후보 간 차이가 작음(모호)",
    PREDICATE_SYNONYM: "유사어로 매핑된 술어",
    TBOX_PROPOSAL: "스키마(TBox) 변경 제안 — 항상 전문가 승인",
    SHAPE_MIN_COUNT: "필수 속성 누락",
    SHAPE_MAX_COUNT: "관계 연결 허용 개수 초과",
    SHAPE_DATATYPE: "속성 데이터 타입 위반",
    SHAPE_DISJOINT: "상호 배타 클래스 동시 분류",
    SHAPE_MIN_REL: "필수 관계 연결 개수 미달",
    ORPHAN_NODE: "관계가 하나도 없는 고립 노드",
    ER_CONFLICT: "다중 소스 간 동일 개체 충돌",
    WRITE_FAILED: "그래프 쓰기 실패",
    SRC_IN_SET: "원천 값이 허용 목록 밖",
    SRC_TABLE_BLOCKED: "차단 규칙 위반으로 테이블 전체 적재 중단",
    IMPUTED: "결측 보정값 제안 — 원문 근거 없음, 사람이 판단",
    LINK_PREDICTED: "그래프 임베딩(KGE) 링크 예측 — 사람이 판단",
    SAME_AS_PROPOSAL: "다중 소스 동일 개체 후보 — 사람이 판단",
    ENTITY_GENERIC: "‘본 증권’·‘당사’ 같은 지시어를 이름으로 씀 — 문서마다 다른 대상을 가리킨다",
}

# 게이트를 0 으로 만드는(즉시 DLQ) 코드
HARD = {
    ID_MISSING, REL_ENDPOINT_MISSING, ONTO_CLASS_UNKNOWN, ONTO_DOMAIN, ONTO_RANGE,
    ONTO_PREDICATE_UNKNOWN, ONTO_PROPERTY_UNKNOWN, ONTO_CARDINALITY, ONTO_INVALID_NAME,
    PARSE_JSON,
}

# 자동 적재를 막고 검수로 보내는 코드
SOFT = {PROP_DATATYPE, ENTITY_AMBIGUOUS, PREDICATE_SYNONYM, TBOX_PROPOSAL, IMPUTED,
        LINK_PREDICTED, SAME_AS_PROPOSAL, ENTITY_GENERIC}

# 점수와 무관하게 항상 검수로 가는 플래그 — 근거가 원문이 아니라 추론이다.
ALWAYS_REVIEW = {TBOX_PROPOSAL, IMPUTED, LINK_PREDICTED, SAME_AS_PROPOSAL, ENTITY_GENERIC}


def describe(code: str) -> str:
    return DESCRIPTIONS.get(code, code)
