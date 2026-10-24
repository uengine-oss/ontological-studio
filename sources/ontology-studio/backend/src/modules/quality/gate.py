"""온톨로지 게이트 G_onto — 결정적 검사만 한다.

스키마의 원천은 Studio SQLite(`session_store.get_schema`)다. 여기서는 그 dict 를 받아
후보 하나가 스키마를 지키는지 본다. 그래프·모델은 부르지 않는다(카디널리티의 기존 개수만
호출자가 함수로 넘긴다).

hard 위반 → G_onto = 0 → DLQ. soft 플래그 → 자동 적재 금지, 검수로.
"""

from __future__ import annotations

import datetime as _dt
import difflib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import codes
from .policy import QualityPolicy

# 라벨·관계 이름. 한글 식별자를 유지한다(constitution — 한글 이름).
_NAME = re.compile(r"^[A-Za-z_가-힣][A-Za-z0-9_가-힣]*$")


# 문서 안에서만 뜻이 정해지는 지시어. 이름으로 쓰면 문서마다 다른 대상이 한 노드로 합쳐진다
# (증권 투자설명서 실험: 두 설명서의 "본 증권" 이 한 노드가 되어 기초자산이 섞였다).
_GENERIC = re.compile(
    r"^\s*(?:(?:본|동|당|해당|이|그|위)\s*(?:증권|사채|상품|회사|계약|파생결합\S*|투자설명서|펀드|기초자산|발행인)"
    r"|당사|발행인|발행회사|투자자|증권사|회사|상품|기초자산|금융투자상품)\s*$")


def generic_name(name: str) -> bool:
    return bool(name) and bool(_GENERIC.match(name))


def valid_name(name: str) -> bool:
    return bool(name) and bool(_NAME.match(name))


def _canon(text: str) -> str:
    return re.sub(r"[\s_\-]+", "", (text or "")).lower()


@dataclass
class GateResult:
    hard: list[str] = field(default_factory=list)
    soft: list[str] = field(default_factory=list)
    m_vocab: float = 1.0
    predicate: str = ""          # 정규화된 술어(유사어 매핑 반영)
    notes: list[str] = field(default_factory=list)

    @property
    def g_onto(self) -> int:
        return 0 if self.hard else 1


class SchemaView:
    """게이트가 쓰는 스키마의 읽기 전용 색인."""

    def __init__(self, schema: dict[str, Any] | None):
        schema = schema or {}
        self.classes: dict[str, dict] = {
            c["class_name"]: c for c in schema.get("classes", []) if c.get("class_name")
        }
        self.relationships: list[dict] = list(schema.get("relationships", []))
        self.vocab: dict[str, list[dict]] = {}
        for rel in self.relationships:
            self.vocab.setdefault(rel["name"], []).append(rel)

    def class_known(self, name: str) -> bool:
        return name in self.classes

    def property_decl(self, class_name: str, prop: str) -> dict | None:
        cls = self.classes.get(class_name) or {}
        for item in cls.get("properties") or []:
            if isinstance(item, dict) and item.get("name") == prop:
                return item
            if isinstance(item, str) and item == prop:
                return {"name": item}
        return None

    def declared_properties(self, class_name: str) -> list:
        return list((self.classes.get(class_name) or {}).get("properties") or [])

    def match_predicate(self, predicate: str, min_ratio: float) -> tuple[str, float]:
        """정확 → 표기 정규화 → 유사어(설명 포함) 순으로 어휘에 맞춘다."""

        if predicate in self.vocab:
            return predicate, 1.0
        target = _canon(predicate)
        for name in self.vocab:
            if _canon(name) == target:
                return name, 1.0
        best, best_ratio = "", 0.0
        for name, rels in self.vocab.items():
            candidates = [name] + [r.get("description", "") for r in rels if r.get("description")]
            for text in candidates:
                ratio = difflib.SequenceMatcher(None, target, _canon(text)).ratio()
                if text != name and target and target in _canon(text):
                    ratio = max(ratio, 0.9)
                if ratio > best_ratio:
                    best, best_ratio = name, ratio
        if best and best_ratio >= min_ratio:
            return best, best_ratio
        return "", 0.0


# ── 데이터 타입 ─────────────────────────────────────────────────────────────

_INT = {"int", "integer", "long", "bigint", "smallint"}
_FLOAT = {"float", "double", "decimal", "number", "numeric", "real"}
_BOOL = {"bool", "boolean"}
_DATE = {"date"}
_DATETIME = {"datetime", "timestamp", "timestamptz"}


def datatype_ok(value: Any, declared: str) -> bool:
    kind = (declared or "").strip().lower()
    if not kind or kind in ("string", "str", "text", "varchar", "char", "any", "unknown"):
        return True
    text = str(value).strip() if value is not None else ""
    if text == "":
        return True  # 결측은 타입 위반이 아니다 — minCount 가 다룬다
    if kind in _INT or kind.startswith("int"):
        return bool(re.fullmatch(r"[+-]?\d[\d,]*", text))
    if kind in _FLOAT or kind.startswith(("decimal", "numeric", "float", "double")):
        return bool(re.fullmatch(r"[+-]?(\d[\d,]*)?(\.\d+)?([eE][+-]?\d+)?", text)) and any(
            ch.isdigit() for ch in text)
    if kind in _BOOL:
        return text.lower() in ("true", "false", "0", "1", "y", "n", "yes", "no", "예", "아니오")
    if kind in _DATE or kind in _DATETIME:
        candidate = text.replace("/", "-").replace(".", "-").replace(" ", "T", 1)
        try:
            _dt.datetime.fromisoformat(candidate)
            return True
        except ValueError:
            return bool(re.fullmatch(r"\d{4}\s*년\s*\d{1,2}\s*월(\s*\d{1,2}\s*일)?", text))
    return True


def coerce(value: Any, declared: str) -> Any:
    """선언 타입대로 바꿔 쓴다 — CSV·문서 값은 모두 문자열로 들어온다. 못 바꾸면 그대로 둔다
    (그 경우 게이트가 이미 PROP_DATATYPE 로 검수에 보냈다)."""

    kind = (declared or "").strip().lower()
    text = str(value).strip() if value is not None else ""
    if not text or not datatype_ok(text, kind):
        return value
    try:
        if kind in _INT or kind.startswith("int"):
            return int(text.replace(",", ""))
        if kind in _FLOAT or kind.startswith(("decimal", "numeric", "float", "double")):
            return float(text.replace(",", ""))
        if kind in _BOOL:
            return text.lower() in ("true", "1", "y", "yes", "예")
    except ValueError:
        return value
    return value


# ── 게이트 ──────────────────────────────────────────────────────────────────

def check(candidate: dict[str, Any], view: SchemaView, policy: QualityPolicy, *,
          existing_count: Callable[[dict, str], int] | None = None,
          max_counts: dict[tuple[str, str], int] | None = None) -> GateResult:
    kind = candidate.get("kind")
    result = GateResult(predicate=candidate.get("predicate") or "")
    subject = candidate.get("subject") or {}
    closed = bool(view.classes)

    def _entity_ok(entity: dict) -> None:
        name = (entity.get("name") or "").strip()
        if not (entity.get("id") or "").strip() and generic_name(name):
            result.soft.append(codes.ENTITY_GENERIC)
            result.notes.append(f"'{name}' 은(는) 문서 안의 지시어 — 정식 이름으로 바꿔야 한다")
        key = (entity.get("id") or "").strip()
        cls = (entity.get("class") or "").strip()
        if not name and not key:
            result.hard.append(codes.ID_MISSING)
        if not cls:
            result.hard.append(codes.ONTO_CLASS_UNKNOWN)
        elif not valid_name(cls):
            result.hard.append(codes.ONTO_INVALID_NAME)
        elif closed and not view.class_known(cls):
            result.hard.append(codes.ONTO_CLASS_UNKNOWN)

    if kind == "tbox":
        result.soft.append(codes.TBOX_PROPOSAL)
        name = (candidate.get("tbox") or {}).get("name", "")
        if not valid_name(name):
            result.hard.append(codes.ONTO_INVALID_NAME)
        return _dedup(result)

    _entity_ok(subject)

    if kind == "identity":
        # 다중 소스 동일 개체 후보 — 같은 클래스의 두 노드여야 한다.
        obj = candidate.get("object") or {}
        _entity_ok(obj)
        if (subject.get("class") or "") != (obj.get("class") or ""):
            result.hard.append(codes.ONTO_RANGE)
            result.notes.append("SAME_AS 는 같은 클래스끼리만 잇는다")
        result.soft.append(codes.SAME_AS_PROPOSAL)
        result.predicate = "SAME_AS"
        return _dedup(result)

    if kind == "entity":
        return _dedup(result)

    if kind == "property":
        prop = (candidate.get("predicate") or "").strip()
        if not valid_name(prop):
            result.hard.append(codes.ONTO_INVALID_NAME)
            return _dedup(result)
        cls = subject.get("class") or ""
        declared = view.declared_properties(cls)
        decl = view.property_decl(cls, prop)
        if declared and decl is None:
            result.hard.append(codes.ONTO_PROPERTY_UNKNOWN)
        elif decl and not datatype_ok(candidate.get("value"), str(decl.get("type") or "")):
            result.soft.append(codes.PROP_DATATYPE)
            result.notes.append(f"{prop}: '{candidate.get('value')}' ≠ {decl.get('type')}")
        return _dedup(result)

    if kind != "relation":
        result.hard.append(codes.PARSE_JSON)
        return _dedup(result)

    obj = candidate.get("object") or {}
    _entity_ok(obj)
    predicate = (candidate.get("predicate") or "").strip()
    if not predicate:
        result.hard.append(codes.ONTO_PREDICATE_UNKNOWN)
        return _dedup(result)

    if not view.vocab:
        if policy.open_vocabulary_when_empty and valid_name(predicate):
            result.predicate = predicate
        elif not valid_name(predicate):
            result.hard.append(codes.ONTO_INVALID_NAME)
        else:
            result.hard.append(codes.ONTO_PREDICATE_UNKNOWN)
        return _dedup(result)

    canonical, ratio = view.match_predicate(predicate, policy.synonym_min_ratio)
    if not canonical:
        result.hard.append(codes.ONTO_PREDICATE_UNKNOWN)
        return _dedup(result)
    result.predicate = canonical
    if ratio < 1.0:
        result.m_vocab = ratio
        result.soft.append(codes.PREDICATE_SYNONYM)
        result.notes.append(f"'{predicate}' → '{canonical}' ({ratio:.2f})")

    defs = view.vocab[canonical]
    s_cls, o_cls = subject.get("class") or "", obj.get("class") or ""
    domain_ok = any(d["from_class"] == s_cls for d in defs)
    # 같은 술어가 여러 (from, to) 쌍으로 선언될 수 있다. 정의역이 맞으면 그 쌍의 공역으로 본다.
    range_ok = any(d["from_class"] == s_cls and d["to_class"] == o_cls for d in defs) \
        if domain_ok else any(d["to_class"] == o_cls for d in defs)
    if not domain_ok:
        result.hard.append(codes.ONTO_DOMAIN)
        result.notes.append(
            f"{canonical} 정의역: {sorted({d['from_class'] for d in defs})}, 받은 값: {s_cls}")
    if not range_ok:
        result.hard.append(codes.ONTO_RANGE)
        result.notes.append(
            f"{canonical} 공역: {sorted({d['to_class'] for d in defs})}, 받은 값: {o_cls}")

    limit = (max_counts or {}).get((s_cls, canonical))
    if limit is not None and existing_count is not None:
        try:
            current = existing_count(subject, canonical)
        except Exception:  # noqa: BLE001 — 개수를 못 세면 카디널리티는 판단하지 않는다
            current = 0
        if current >= limit:
            result.hard.append(codes.ONTO_CARDINALITY)
            result.notes.append(f"{s_cls}.{canonical} 최대 {limit}, 현재 {current}")
    return _dedup(result)


def _dedup(result: GateResult) -> GateResult:
    result.hard = list(dict.fromkeys(result.hard))
    result.soft = list(dict.fromkeys(result.soft))
    return result
