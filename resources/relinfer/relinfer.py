"""relinfer: infer foreign-key relationships from catalog metadata and value samples.

Standard library only, one file, deterministic (no randomness, sorted output).

    result = infer(tables, stats, overlap, llm=None, existing=(), options=None)

The caller supplies the catalog (``tables``), per-column statistics computed from
the first N rows of every table (``stats``), and an ``overlap`` callable that
measures how many distinct child values exist in a parent column. This module
decides which (child column -> parent key) pairs are worth checking, in what
order, and which results to believe.

How the decision is made
------------------------
1. Parent keys are columns declared ``key`` or observed unique in the sample
   (with >= 2 distinct values). A declared key that the sample shows is NOT
   unique (part of a composite key, dirty data) is not a parent. Booleans,
   floats/real/double/numeric with a scale, dates/times, json and long free
   text (most samples longer than 40 characters) are never parent keys.
2. Child columns must share a type family with the parent: integers together,
   text together, uuid with uuid or text. Booleans, dates/times, floats and json
   are never children, and neither are names that describe a value rather than
   point at a row (``status``, ``type``, ``*_yn``, ``is_*``, ``*_count``,
   ``qty``, ``amount``, ``price``, ``created_*``, ``*_name`` and so on, see
   ``TRAP_*``). A self reference needs a different column and a hint in the
   name (``parent_*``, ``manager_*``, ``*_parent_id``).
3. Name evidence is deterministic. Names are split on snake/camel case,
   lower-cased and singularised; table names lose their datasource/schema
   prefix and ``tb_``/``tbl_`` style prefixes. Rules, best first:

   ==================  =====  ===============================================
   rule                score  example (child -> parent)
   ==================  =====  ===============================================
   table_key           1.0    supplier_id -> supplier.supplier_id / supplier.id
   table_suffix        1.0    customer_no -> customer.customer_id
   same_key            0.9    part_no -> material.part_no (name not generic)
   self_parent         0.9    employee.manager_id -> employee.employee_id
   table_token         0.75   bill_customer_id -> customer.customer_id
   key_token           0.75   alt_part_no -> material.part_no
   abbrev:<rule>       0.75   vendor_code -> supplier.supplier_code (via map)
   similar_stem        0.6    custmr_id -> customer.id (difflib >= 0.85)
   value_only          0.0    no usable name evidence
   ==================  =====  ===============================================

   ``id`` -> ``id`` never matches on name: a generic name (``id``, ``no``,
   ``code``, ``key``, ``seq``, ``name``, ``num``, ``cd``) gives no evidence.
4. Columns whose name gives strong evidence (>= 0.75) for at least one parent
   are only checked against those parents. Columns without strong evidence are
   "value-only": they must not be generic or their own table's key (a key whose
   name points nowhere is skipped silently, which keeps id <-> id out), must have
   more than ``low_card_max`` and at least ``value_only_min_distinct`` distinct
   values, and only the ``top_parents`` best-ranked parents (type match,
   value shape, sample overlap) are checked.
5. ``overlap`` is called for at most ``max_checks`` pairs, strongest name
   evidence first. A pair is accepted when ``ratio >= min_ratio``,
   ``matched >= min_matched`` (or every sampled value matched when fewer than
   ``min_matched`` were sampled) and the parent is unique.
6. Each child column keeps one parent. Strong children keep the best name
   score, then rule, then ratio. Value-only children ask the optional ``llm``
   to choose among the verified candidates; without a (valid) answer, a clear
   winner by ratio is kept and near ties (within 0.05) are rejected as
   ``ambiguous``. When A.x -> B.y and B.y -> A.x are both accepted, the weaker
   direction is rejected as ``reverse_of``.
7. Junctions: a table with accepted links to >= 2 different parents, at most two
   other non-key, non-audit columns, and not itself referenced as a parent.

Confidence
----------
::

    support    = 0.8 + 0.2 * min(1, sampled / 20)       # few values, less proof
    confidence = (0.5 + 0.5 * name_score) * ratio * support  (+0.1 if the LLM chose)
    confidence is capped at 1.0 when name_score >= 0.75 and at 0.6 otherwise

Rejection reason codes
----------------------
``trap_name``, ``generic_name``, ``low_cardinality``,
``value_only_low_distinct``, ``parent_not_unique``, ``no_values``,
``low_overlap``, ``too_few_matches``, ``overlap_error``, ``budget``,
``weaker_than``, ``ambiguous``, ``llm_declined``, ``reverse_of``.
Column-level rejections (the column was never paired with any parent) carry
``parent_table`` and ``parent_column`` set to ``None``.
"""

from __future__ import annotations

import difflib
import json
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

__version__ = "1.0.0"
__all__ = ["infer", "DEFAULT_OPTIONS", "type_family", "name_tokens", "suggest_name"]

DEFAULT_OPTIONS: Dict[str, Any] = {
    "min_ratio": 0.8,
    "min_matched": 3,
    "max_checks": 200,
    "low_card_max": 5,
    "value_only_min_distinct": 8,
    "top_parents": 3,
}

STRONG_NAME = 0.75
VALUE_ONLY_CAP = 0.6
LLM_BONUS = 0.1
AMBIGUITY_MARGIN = 0.05
SIMILAR_STEM_MIN = 0.85
LONG_TEXT_CHARS = 40
LLM_CHUNK = 20

KEY_SUFFIXES = frozenset({"id", "no", "code", "cd", "key", "seq", "num"})
GENERIC_NAMES = frozenset({"id", "no", "code", "key", "seq", "name", "num", "cd"})
CHILD_FAMILIES = frozenset({"int", "text", "uuid"})

# Names that hold a value about the row, not a pointer to another row.
TRAP_EXACT = frozenset({
    "status", "state", "type", "kind", "flag", "flg", "yn", "qty", "quantity",
    "amount", "amt", "price", "cost", "total", "name", "title", "description",
    "desc", "remark", "memo", "note", "comment",
})
TRAP_FIRST = frozenset({"use", "is", "has", "can", "created", "updated", "modified", "deleted"})
TRAP_LAST = frozenset({
    "yn", "flag", "flg", "cnt", "count", "qty", "quantity", "amount", "amt",
    "price", "name", "nm", "desc", "date", "dt", "time", "ts", "at", "ymd",
})
AUDIT_FIRST = frozenset({"created", "updated", "modified", "deleted"})
SELF_HINT_FIRST = frozenset({"manager", "mgr", "superior", "supervisor", "upper", "report"})

TABLE_PREFIXES = frozenset({"tb", "tbl", "t"})
TABLE_SUFFIXES = frozenset({"tb", "tbl", "mst"})

ABBREVIATIONS: Dict[str, Tuple[str, ...]] = {
    "cust": ("customer",), "prod": ("product",), "prd": ("product",),
    "sup": ("supplier",), "supp": ("supplier",), "suppl": ("supplier",),
    "vendor": ("supplier",), "vend": ("supplier",), "vnd": ("supplier",),
    "emp": ("employee",), "empl": ("employee",), "dept": ("department",),
    "wh": ("warehouse",), "whs": ("warehouse",),
    "po": ("purchase", "order"), "so": ("sales", "order"), "wo": ("work", "order"),
    "ship": ("shipment",), "item": ("item",), "org": ("organization",),
    "cat": ("category",), "inv": ("invoice",), "ord": ("order",),
    "addr": ("address",), "loc": ("location",), "acct": ("account",),
    "mat": ("material",), "matl": ("material",), "usr": ("user",), "mgr": ("manager",),
}

_RULE_RANK = {
    "table_key": 10.0, "table_suffix": 9.0, "same_key": 8.0, "self_parent": 7.0,
    "table_token_tail": 6.0, "table_token": 5.0, "key_token": 4.0,
    "similar_stem": 2.0, "value_only": 0.0,
}

# --------------------------------------------------------------------------
# Types
# --------------------------------------------------------------------------

_INT_TYPES = frozenset({
    "smallint", "integer", "bigint", "tinyint", "mediumint", "int", "int2", "int4",
    "int8", "serial", "serial2", "serial4", "serial8", "smallserial", "bigserial",
})
_DECIMAL_TYPES = frozenset({"numeric", "decimal", "number", "dec"})
_FLOAT_TYPES = frozenset({
    "real", "float", "float4", "float8", "double", "double precision", "money",
    "smallmoney", "binary_float", "binary_double",
})
_TEXT_TYPES = frozenset({
    "char", "character", "varchar", "character varying", "nvarchar", "nchar",
    "varchar2", "nvarchar2", "text", "string", "citext", "bpchar", "name", "tinytext",
    "national character", "national character varying", "nchar varying",
})
_LONG_TEXT_TYPES = frozenset({"clob", "nclob", "ntext", "mediumtext", "longtext", "long", "long varchar"})
_BOOL_TYPES = frozenset({"bool", "boolean", "bit"})
_UUID_TYPES = frozenset({"uuid", "uniqueidentifier"})
_TEMPORAL_PREFIXES = ("timestamp", "datetime", "date", "time", "interval", "year", "smalldatetime")

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}$")
_INT_RE = re.compile(r"^[+-]?\d+$")
_FRACTION_RE = re.compile(r"^[+-]?\d*\.\d*[1-9]\d*$")
_DIGIT_RE = re.compile(r"\d")
_ALPHA_RE = re.compile(r"[A-Za-z]")
_FLOAT_RE = re.compile(r"^[+-]?\d*\.\d+([eE][+-]?\d+)?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?.*)?$")


def type_family(sql_type: Any) -> Optional[str]:
    """Map a SQL type name to a family: int, text, uuid, bool, float, temporal,
    json, longtext, other; ``None`` when the type is missing."""
    t = str(sql_type or "").strip().lower()
    if not t or t in ("unknown", "null", "none", "?"):
        return None
    if t.endswith("[]") or t.startswith(("array", "_")):
        return "other"
    args_m = re.search(r"\(([^)]*)\)", t)
    args = [a.strip() for a in args_m.group(1).split(",")] if args_m else []
    base = re.sub(r"\([^)]*\)", " ", t)
    base = " ".join(w for w in base.split() if w not in ("unsigned", "signed", "zerofill"))
    if base in _BOOL_TYPES:
        if base == "bit" and args and args[0] not in ("", "1"):
            return "other"
        return "bool"
    if base == "tinyint" and args == ["1"]:
        return "bool"
    if "json" in base:
        return "json"
    if base in _UUID_TYPES:
        return "uuid"
    if base in _INT_TYPES:
        return "int"
    if base in _DECIMAL_TYPES:
        if len(args) >= 2 and _as_int(args[1]) > 0:
            return "float"
        return "int"
    if base in _FLOAT_TYPES or base.startswith("double"):
        return "float"
    if base in _LONG_TEXT_TYPES:
        return "longtext"
    if base in _TEXT_TYPES or base.startswith(("character", "national char", "varchar", "nvarchar", "char ")):
        return "text"
    if base.startswith(_TEMPORAL_PREFIXES) or "timestamp" in base:
        return "temporal"
    return "other"


def _family_from_values(values: Sequence[str]) -> Optional[str]:
    vals = [v for v in values if v not in ("", None)]
    if not vals:
        return None
    if all(_INT_RE.match(v) for v in vals):
        return "int"
    if all(_UUID_RE.match(v) for v in vals):
        return "uuid"
    if all(v.lower() in ("true", "false", "t", "f") for v in vals):
        return "bool"
    if all(_DATE_RE.match(v) for v in vals):
        return "temporal"
    if all(_FLOAT_RE.match(v) or _INT_RE.match(v) for v in vals):
        return "float"
    return "text"


def _compatible(child_family: str, parent_family: str) -> bool:
    if child_family == parent_family:
        return True
    return {child_family, parent_family} == {"uuid", "text"}


# --------------------------------------------------------------------------
# Names
# --------------------------------------------------------------------------

_CAMEL1 = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL2 = re.compile(r"([A-Z]+)([A-Z][a-z])")
_SHORT_PLURALS = {"ids": "id", "nos": "no", "cds": "cd"}


def _raw_tokens(name: Any) -> List[str]:
    s = _CAMEL1.sub(r"\1_\2", _CAMEL2.sub(r"\1_\2", str(name or "")))
    out: List[str] = []
    for part in re.split(r"[^A-Za-z0-9]+", s):
        out.extend(re.findall(r"[a-z]+|[0-9]+", part.lower()))
    return out


def _singular(w: str) -> str:
    if len(w) <= 3:
        return _SHORT_PLURALS.get(w, w)
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("sses", "xes", "ches", "shes", "zzes")):
        return w[:-2]
    if w.endswith(("ss", "us", "is")):
        return w
    if w.endswith("s"):
        return w[:-1]
    return w


def _canon(w: str) -> str:
    """Comparison form: singular, then a trailing 'e' or 'y' folded so that
    warehouse/warehouses, status/statuses, category/categories compare equal."""
    s = _singular(w)
    if len(s) > 4 and s.endswith("e"):
        s = s[:-1]
    if len(s) > 2 and s.endswith("y"):
        s = s[:-1] + "i"
    return s


def name_tokens(name: Any) -> List[str]:
    """Snake/camel-case split, lower-cased, simple plurals singularised."""
    return [_singular(t) for t in _raw_tokens(name)]


def _short_table(table: Any) -> str:
    return str(table or "").split(".")[-1]


def _table_tokens(table: Any) -> List[str]:
    toks = name_tokens(_short_table(table))
    if len(toks) > 1 and toks[0] in TABLE_PREFIXES:
        toks = toks[1:]
    if len(toks) > 1 and toks[-1] in TABLE_SUFFIXES:
        toks = toks[:-1]
    return toks


def _expand(tokens: Sequence[str]) -> List[str]:
    out: List[str] = []
    for t in tokens:
        out.extend(ABBREVIATIONS.get(t, (t,)))
    return out


def _ct(tokens: Iterable[str]) -> Tuple[str, ...]:
    return tuple(_canon(t) for t in tokens)


_GENERIC_CANON = frozenset(_canon(w) for w in GENERIC_NAMES)


def _is_generic(canon: Tuple[str, ...]) -> bool:
    return len(canon) <= 1 and (not canon or canon[0] in _GENERIC_CANON)


def suggest_name(child_column: Any, parent_table: Any = "") -> str:
    """``supplier_id`` -> ``SUPPLIER``, ``ship_to_wh_id`` -> ``SHIP_TO_WH``;
    when nothing is left, the parent table's singular name."""
    toks = _raw_tokens(child_column)
    if toks and toks[-1] in KEY_SUFFIXES:
        toks = toks[:-1]
    if not toks:
        toks = _table_tokens(parent_table)
    return "_".join(toks).upper()


def _trap(sing: Sequence[str]) -> Optional[str]:
    if not sing:
        return None
    if "_".join(sing) in TRAP_EXACT:
        return f"'{'_'.join(sing)}' holds a value, not a reference"
    if sing[0] in TRAP_FIRST and len(sing) > 1:
        return f"'{sing[0]}_*' holds a value, not a reference"
    if sing[-1] in TRAP_LAST and len(sing) > 1:
        return f"'*_{sing[-1]}' holds a value, not a reference"
    return None


# --------------------------------------------------------------------------
# Value helpers
# --------------------------------------------------------------------------

def _as_int(v: Any, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return default


def _as_text(v: Any) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).rstrip()


def _shape(v: str) -> str:
    return _ALPHA_RE.sub("A", _DIGIT_RE.sub("9", v))


def _is_long_text(samples: Sequence[str]) -> bool:
    vals = [s for s in samples if s]
    if not vals:
        return False
    return sum(1 for s in vals if len(s) > LONG_TEXT_CHARS) * 2 > len(vals)


# --------------------------------------------------------------------------
# Column model
# --------------------------------------------------------------------------

class _Col:
    __slots__ = (
        "table", "name", "type", "family", "key", "stats", "distinct", "unique",
        "samples", "known", "sing", "canon", "exp", "table_canon", "table_exp",
        "long_text", "parent_ok", "pos", "lname", "ltable", "shapes", "known_shapes", "keylike",
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<col {self.table}.{self.name} {self.family}>"


def _prepare(tables: Sequence[Dict[str, Any]], stats: Dict[str, Any], notes: List[str]):
    cols: List[_Col] = []
    by_table: Dict[str, List[_Col]] = {}
    labels: Dict[str, str] = {}
    inferred: List[str] = []
    for t in tables:
        tid = str((t or {}).get("table") or "")
        if not tid:
            notes.append("a table entry without a 'table' name was ignored")
            continue
        if tid in by_table:
            notes.append(f"duplicate table entry ignored: {tid}")
            continue
        if t.get("label"):
            labels[tid] = str(t["label"])
        tstats = stats.get(tid) or {}
        tstats_ci = {str(k).lower(): v for k, v in tstats.items()} if isinstance(tstats, dict) else {}
        ttoks = _table_tokens(tid)
        tcanon, texp = _ct(ttoks), _ct(_expand(ttoks))
        rows: List[_Col] = []
        seen_cols = set()
        for pos, c in enumerate(t.get("columns") or []):
            name = str((c or {}).get("name") or "")
            if not name or name.lower() in seen_cols:
                continue
            seen_cols.add(name.lower())
            col = _Col()
            col.table, col.name, col.pos = tid, name, pos
            col.ltable, col.lname = tid.lower(), name.lower()
            col.type = str(c.get("type") or "")
            col.key = bool(c.get("key"))
            st = tstats.get(name) if isinstance(tstats, dict) else None
            if st is None:
                st = tstats_ci.get(name.lower())
            col.stats = st if isinstance(st, dict) else None
            samples = [s for s in (_as_text(v) for v in (col.stats or {}).get("samples") or []) if s is not None]
            top = []
            for item in (col.stats or {}).get("top_values") or []:
                if isinstance(item, (list, tuple)) and item:
                    tv = _as_text(item[0])
                    if tv is not None:
                        top.append(tv)
            col.samples = samples
            col.known = frozenset(samples) | frozenset(top)
            col.known_shapes = tuple(_shape(v) for v in sorted(col.known))
            col.shapes = frozenset(col.known_shapes)
            if col.stats is not None and _as_int(col.stats.get("sampled"), 0) > 0:
                col.distinct = _as_int(col.stats.get("distinct"), 0)
                col.unique = bool(col.stats.get("unique"))
            else:
                col.distinct, col.unique = None, None
            fam = type_family(col.type)
            if fam is None:
                fam = _family_from_values(sorted(col.known))
                if fam is not None:
                    inferred.append(f"{tid}.{name}")
            elif fam == "int" and re.match(r"^\s*(numeric|decimal|number|dec)\s*(\(\s*\d+\s*\))?\s*$", col.type.lower()):
                if any(_FRACTION_RE.match(v) for v in col.known):
                    fam = "float"  # unscaled numeric holding fractions
            col.family = fam
            col.long_text = fam in ("text", "longtext") and _is_long_text(samples)
            raw = _raw_tokens(name)
            col.sing = [_singular(x) for x in raw]
            col.canon = _ct(col.sing)
            col.exp = _ct(_expand(col.sing))
            col.table_canon, col.table_exp = tcanon, texp
            col.keylike = _looks_like_own_key(col)
            if fam in CHILD_FAMILIES and not col.long_text:
                if col.key:
                    col.parent_ok = col.unique is not False
                else:
                    col.parent_ok = bool(col.unique) and (col.distinct or 0) >= 2
            else:
                col.parent_ok = False
            rows.append(col)
        by_table[tid] = rows
        cols.extend(rows)
    if inferred:
        notes.append("type missing, family inferred from samples: " + ", ".join(sorted(inferred)))
    return cols, by_table, labels


# --------------------------------------------------------------------------
# Name evidence
# --------------------------------------------------------------------------

def _find(seq: Tuple[str, ...], sub: Tuple[str, ...]) -> List[int]:
    n, m = len(seq), len(sub)
    if not m or m > n:
        return []
    return [i for i in range(n - m + 1) if seq[i:i + m] == sub]


def _looks_like_own_key(col: "_Col") -> bool:
    """Declared key, or named like its own table's key: ``id``, ``code``,
    ``customer_id`` in ``customer``, ``po_no`` in ``purchase_order``."""
    if col.key:
        return True
    if not col.sing or col.sing[-1] not in KEY_SUFFIXES:
        return False
    return len(col.canon) == 1 or col.canon[:-1] == col.table_canon or col.exp[:-1] == col.table_exp


def _rules(ct: Tuple[str, ...], pt: Tuple[str, ...], kt: Tuple[str, ...], key_suffix: bool, keylike: bool):
    """Best (score, rule, rank) firing for these token tuples, or None. The rules that
    name only the table (table_suffix, table_token) need a parent that looks like the
    table's key, so that every unique column of that table is not a candidate."""
    if not ct or not pt:
        return None
    if ct == pt + kt or (ct == kt and len(kt) > len(pt) and kt[:len(pt)] == pt):
        return 1.0, "table_key", _RULE_RANK["table_key"]
    if keylike and key_suffix and len(ct) == len(pt) + 1 and ct[:-1] == pt:
        return 1.0, "table_suffix", _RULE_RANK["table_suffix"]
    if ct == kt and not _is_generic(kt):
        return 0.9, "same_key", _RULE_RANK["same_key"]
    hits = _find(ct, pt) if keylike else []
    if hits:
        suffix_only = len(pt) == 1 and pt[0] in _GENERIC_CANON and hits == [len(ct) - 1]
        if not suffix_only:
            tail = any(i + len(pt) == len(ct) or (key_suffix and i + len(pt) == len(ct) - 1) for i in hits)
            rule = "table_token_tail" if tail else "table_token"
            return STRONG_NAME, "table_token", _RULE_RANK[rule]
    if (not _is_generic(kt) and len(ct) > len(kt) and ct[-len(kt):] == kt
            and (len(kt) >= 2 or len(kt[0]) >= 3)):
        return STRONG_NAME, "key_token", _RULE_RANK["key_token"]
    return None


def _self_hint(sing: Sequence[str]) -> bool:
    return bool(sing) and ("parent" in sing or sing[0] in SELF_HINT_FIRST)


def _key_suffix(col: _Col) -> bool:
    return bool(col.sing) and col.sing[-1] in KEY_SUFFIXES


def _strong_evidence(child: _Col, parent: _Col):
    if child.table == parent.table:
        if child.name != parent.name and parent.keylike and _self_hint(child.sing):
            return 0.9, "self_parent", _RULE_RANK["self_parent"]
        return None
    ks = _key_suffix(child)
    r = _rules(child.canon, parent.table_canon, parent.canon, ks, parent.keylike)
    if r:
        return r
    if (child.exp, parent.table_exp, parent.exp) != (child.canon, parent.table_canon, parent.canon):
        r = _rules(child.exp, parent.table_exp, parent.exp, ks, parent.keylike)
        if r:
            return STRONG_NAME, "abbrev:" + r[1], r[2] - 0.5
    return None


class _StemCache:
    def __init__(self) -> None:
        self._cache: Dict[Tuple[str, str], float] = {}

    def score(self, child: _Col, parent: _Col) -> Tuple[float, str, float]:
        stem = list(child.exp)
        if stem and _key_suffix(child):
            stem = stem[:-1]
        a, b = "".join(stem), "".join(parent.table_exp)
        if len(a) >= 4 and b:
            key = (a, b)
            if key not in self._cache:
                sm = difflib.SequenceMatcher(None, a, b)
                ok = (sm.real_quick_ratio() >= SIMILAR_STEM_MIN and sm.quick_ratio() >= SIMILAR_STEM_MIN)
                self._cache[key] = sm.ratio() if ok else 0.0
            if self._cache[key] >= SIMILAR_STEM_MIN:
                return 0.6, "similar_stem", _RULE_RANK["similar_stem"]
        return 0.0, "value_only", _RULE_RANK["value_only"]


# --------------------------------------------------------------------------
# Candidates
# --------------------------------------------------------------------------

class _Cand:
    __slots__ = ("child", "parent", "score", "rule", "rank", "vrank",
                 "sampled", "matched", "ratio", "parent_unique", "llm")

    def __init__(self, child: _Col, parent: _Col, score: float, rule: str, rank: float):
        self.child, self.parent = child, parent
        self.score, self.rule, self.rank = score, rule, rank
        self.vrank: Tuple = ()
        self.sampled = self.matched = 0
        self.ratio = 0.0
        self.parent_unique = True
        self.llm = False

    @property
    def strong(self) -> bool:
        return self.score >= STRONG_NAME

    def order(self) -> Tuple:
        return (-self.score, -self.rank, self.child.table, self.child.name, self.parent.table, self.parent.name)

    def best_key(self) -> Tuple:
        return (-self.score, -self.rank, -self.ratio, -int(self.parent.key), -self.matched,
                self.parent.table, self.parent.name)

    def strength(self) -> Tuple:
        return (self.score, self.rank, 1 if self.parent.key and not self.child.key else 0, self.ratio,
                self.parent.table, self.parent.name)

    def label(self) -> str:
        return f"{self.parent.table}.{self.parent.name} ({self.rule} {self.score:.2f}, ratio {self.ratio:.2f})"


def _value_rank(child: _Col, parent: _Col, score: float) -> Tuple:
    type_exact = 1 if child.type and child.type.strip().lower() == parent.type.strip().lower() else 0
    shapes_p = parent.shapes
    shape = (sum(1 for sh in child.known_shapes if sh in shapes_p) / len(child.known_shapes)
             if child.known_shapes and shapes_p else 0.0)
    known = (len(child.known & parent.known) / len(child.known)) if child.known else 0.0
    return (-score, -type_exact, -round(shape, 4), -round(known, 4), -(parent.distinct or 0),
            parent.table, parent.name)


def _options(options: Optional[Dict[str, Any]], notes: List[str]) -> Dict[str, Any]:
    opts = dict(DEFAULT_OPTIONS)
    for k, v in (options or {}).items():
        if k not in DEFAULT_OPTIONS:
            notes.append(f"unknown option ignored: {k}")
            continue
        if v is None:
            continue
        opts[k] = float(v) if isinstance(DEFAULT_OPTIONS[k], float) else int(v)
    return opts


def _explain_nonunique(rejected: List[Dict[str, Any]], child: _Col,
                       nonunique_keys: Dict[Tuple[str, ...], List[_Col]],
                       nonunique_by_table: Dict[Tuple[str, ...], List[_Col]]) -> None:
    seen = set()
    hits: List[Tuple[_Col, str]] = []
    if not _is_generic(child.canon):
        for other in nonunique_keys.get(child.canon, ()):
            hits.append((other, "same_key"))
    ks = _key_suffix(child)
    for expanded, seq in ((False, child.canon), (True, child.exp)):
        for i in range(1, len(seq) + 1):
            for other in nonunique_by_table.get(seq[:i], ()):
                if expanded:
                    r = _rules(seq, other.table_exp, other.exp, ks, other.keylike)
                else:
                    r = _rules(seq, other.table_canon, other.canon, ks, other.keylike)
                if r and r[1] in ("table_key", "table_suffix"):
                    hits.append((other, r[1]))
    for other, rule in sorted(hits, key=lambda h: (h[0].table, h[0].name)):
        if other.table == child.table or id(other) in seen or not _compatible(child.family, other.family):
            continue
        seen.add(id(other))
        what = "a declared key that is not unique in the sample" if other.key else "not unique in the sample"
        _reject(rejected, child, other, "parent_not_unique",
                f"name matches ({rule}) but {other.table}.{other.name} is {what}")


def _reject(out: List[Dict[str, Any]], child: _Col, parent: Optional[_Col], reason: str, detail: str) -> None:
    out.append({
        "child_table": child.table,
        "child_column": child.name,
        "parent_table": parent.table if parent is not None else None,
        "parent_column": parent.name if parent is not None else None,
        "reason": reason,
        "detail": detail,
    })


# --------------------------------------------------------------------------
# LLM
# --------------------------------------------------------------------------

def _fmt_values(vals: Iterable[str], n: int = 6) -> str:
    vals = sorted(vals)[:n]
    return ", ".join(v if len(v) <= 24 else v[:21] + "..." for v in vals) or "-"


def _llm_prompt(items: List[Tuple[_Col, List[_Cand]]], labels: Dict[str, str]) -> str:
    lines = [
        "You are reviewing foreign keys in a relational database.",
        "For each child column, choose the parent key it references, or null when none of the",
        "listed candidates is plausible. Only choose from the candidates listed under that child.",
        "'ratio' is the share of sampled child values that exist in the candidate parent.",
        'Reply with JSON only: {"choices": [{"child_table": "...", "child_column": "...", '
        '"parent_table": "..." or null, "parent_column": "..." or null}]}',
        "",
    ]
    for i, (child, cands) in enumerate(items, 1):
        lab = f" [{labels[child.table]}]" if child.table in labels else ""
        lines.append(f"Child {i}: {child.table}{lab} . {child.name} ({child.type or child.family}); "
                     f"values: {_fmt_values(child.known)}")
        for c in cands:
            plab = f" [{labels[c.parent.table]}]" if c.parent.table in labels else ""
            lines.append(f"  - {c.parent.table}{plab} . {c.parent.name} ({c.parent.type or c.parent.family}); "
                         f"values: {_fmt_values(c.parent.known)}; ratio {c.ratio:.2f} ({c.matched}/{c.sampled})")
    return "\n".join(lines)


def _parse_json(reply: Any) -> Any:
    if isinstance(reply, (dict, list)):
        return reply
    text = str(reply or "").strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S)
    if fence:
        text = fence.group(1)
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if 0 <= start < end:
            try:
                return json.loads(text[start:end + 1])
            except ValueError:
                return None
    return None


def _ask_llm(llm: Callable[[str], str], items: List[Tuple[_Col, List[_Cand]]],
             labels: Dict[str, str], notes: List[str]) -> Dict[Tuple[str, str], Optional[_Cand]]:
    """Return {(child_table, child_column): chosen candidate or None (declined)}."""
    decisions: Dict[Tuple[str, str], Optional[_Cand]] = {}
    invalid = 0
    for start in range(0, len(items), LLM_CHUNK):
        chunk = items[start:start + LLM_CHUNK]
        offered = {(c.table, c.name): {(x.parent.table, x.parent.name): x for x in cands} for c, cands in chunk}
        offered_ci = {(t.lower(), n.lower()): (t, n) for t, n in offered}
        try:
            reply = llm(_llm_prompt(chunk, labels))
        except Exception as exc:  # the LLM is optional: never let it break inference
            notes.append(f"llm call failed, deterministic choice used: {type(exc).__name__}: {str(exc)[:120]}")
            continue
        data = _parse_json(reply)
        entries = data.get("choices") if isinstance(data, dict) else data
        if not isinstance(entries, list):
            notes.append("llm reply was not the expected JSON; ignored")
            continue
        for e in entries:
            if not isinstance(e, dict):
                invalid += 1
                continue
            ck = (str(e.get("child_table") or ""), str(e.get("child_column") or ""))
            ck = ck if ck in offered else offered_ci.get((ck[0].lower(), ck[1].lower()), ck)
            if ck not in offered or ck in decisions:
                invalid += 1
                continue
            pt, pc = e.get("parent_table"), e.get("parent_column")
            if not pt and not pc:
                decisions[ck] = None
                continue
            cmap = offered[ck]
            pk = (str(pt or ""), str(pc or ""))
            if pk not in cmap:
                ci = {(a.lower(), b.lower()): (a, b) for a, b in cmap}
                pk = ci.get((pk[0].lower(), pk[1].lower()), pk)
            if pk not in cmap:
                invalid += 1
                continue
            decisions[ck] = cmap[pk]
    if invalid:
        notes.append(f"llm: {invalid} choice(s) not among the offered candidates were ignored")
    return decisions


# --------------------------------------------------------------------------
# Main entry point
# --------------------------------------------------------------------------

def _confidence(score: float, ratio: float, sampled: int, llm_pick: bool) -> float:
    support = 0.8 + 0.2 * min(1.0, sampled / 20.0)
    conf = (0.5 + 0.5 * score) * ratio * support + (LLM_BONUS if llm_pick else 0.0)
    cap = 1.0 if score >= STRONG_NAME else VALUE_ONLY_CAP
    return round(max(0.0, min(cap, conf)), 3)


def infer(tables, stats, overlap, *, llm=None, existing=(), options=None) -> dict:
    """Infer child -> parent relationships. See the module docstring."""
    notes: List[str] = []
    opts = _options(options, notes)
    cols, by_table, labels = _prepare(list(tables or []), dict(stats or {}), notes)
    rejected: List[Dict[str, Any]] = []

    existing_pairs = set()
    existing_children: Dict[Tuple[str, str], List[Tuple[str, str]]] = {}
    for item in existing or ():
        try:
            ct_, cc_, pt_, pc_ = (str(x or "") for x in item)
        except (TypeError, ValueError):
            notes.append(f"malformed existing relationship ignored: {item!r}")
            continue
        existing_pairs.add((ct_.lower(), cc_.lower(), pt_.lower(), pc_.lower()))
        existing_children.setdefault((ct_.lower(), cc_.lower()), []).append((pt_, pc_))

    parents = [c for c in cols if c.parent_ok]
    idx_table: Dict[Tuple[str, ...], List[_Col]] = {}
    idx_key: Dict[Tuple[str, ...], List[_Col]] = {}
    for p in parents:
        for tt in {p.table_canon, p.table_exp}:
            idx_table.setdefault(tt, []).append(p)
        for kk in {p.canon, p.exp}:
            idx_key.setdefault(kk, []).append(p)
    # Columns that look like keys by name but are not unique: used only to explain
    # why a strongly named child found no parent (declared keys that the sample shows
    # are not unique, and columns of the very table the child's name points at).
    nonunique_keys: Dict[Tuple[str, ...], List[_Col]] = {}
    nonunique_by_table: Dict[Tuple[str, ...], List[_Col]] = {}
    for c in cols:
        if not c.parent_ok and c.family in CHILD_FAMILIES and not c.long_text:
            for tt in {c.table_canon, c.table_exp}:
                nonunique_by_table.setdefault(tt, []).append(c)
            if c.key:
                nonunique_keys.setdefault(c.canon, []).append(c)
    parents_by_table: Dict[str, List[_Col]] = {}
    for p in parents:
        parents_by_table.setdefault(p.table, []).append(p)

    stems = _StemCache()
    strong: List[_Cand] = []
    weak: List[_Cand] = []
    skipped_existing = 0

    for child in sorted(cols, key=lambda c: (c.table, c.name)):
        if child.family not in CHILD_FAMILIES or child.long_text:
            continue
        if (child.ltable, child.lname) in existing_children:
            skipped_existing += 1
            continue
        compatible = [p for p in parents if _compatible(child.family, p.family) and p is not child]
        if not compatible:
            continue
        trap = _trap(child.sing)
        if child.distinct == 0:
            continue  # all null in the sample: nothing to point with

        # Strong name evidence through the indexes (no full cross product).
        pool: Dict[int, _Col] = {}
        for seq in {child.canon, child.exp}:
            n = len(seq)
            for i in range(n):
                for j in range(i + 1, n + 1):
                    for p in idx_table.get(seq[i:j], ()):
                        pool[id(p)] = p
                for p in idx_key.get(seq[i:], ()):
                    pool[id(p)] = p
        if _self_hint(child.sing):
            for p in parents_by_table.get(child.table, ()):
                pool[id(p)] = p
        found: List[_Cand] = []
        for p in sorted(pool.values(), key=lambda x: (x.table, x.name)):
            if p is child or not _compatible(child.family, p.family):
                continue
            if (child.ltable, child.lname, p.ltable, p.lname) in existing_pairs:
                continue
            if (p.ltable, p.lname, child.ltable, child.lname) in existing_pairs:
                continue
            ev = _strong_evidence(child, p)
            if ev:
                found.append(_Cand(child, p, *ev))

        # Column-level rejections are reported only for columns whose sampled values
        # would have looked like a reference (they overlap some candidate parent's
        # values); otherwise every name/description column would be listed.
        looks_like_ref = any(p.table != child.table and child.known & p.known for p in compatible)

        if trap:
            if found:
                for cand in found:
                    _reject(rejected, child, cand.parent, "trap_name", trap)
            elif looks_like_ref:
                _reject(rejected, child, None, "trap_name", trap)
            continue

        # A strong name pointing at a column that is not unique: say so.
        _explain_nonunique(rejected, child, nonunique_keys, nonunique_by_table)

        if found:
            strong.extend(found)
            continue

        # Value-only evidence. A table's own key whose name points nowhere is not a
        # child at all (this is what keeps id <-> id and surrogate key <-> surrogate key
        # out); it is skipped without a rejection row so that every table's key does
        # not show up as noise.
        if child.key or (child.keylike and child.unique):
            continue
        reason = detail = None
        if _is_generic(child.canon):
            reason, detail = "generic_name", f"'{child.name}' is a generic name; value overlap alone is not evidence"
        elif child.distinct is not None and child.distinct <= opts["low_card_max"]:
            reason = "low_cardinality"
            detail = (f"{child.distinct} distinct value(s) <= low_card_max {opts['low_card_max']} "
                      "without strong name evidence")
        elif child.distinct is not None and child.distinct < opts["value_only_min_distinct"]:
            reason = "value_only_low_distinct"
            detail = (f"{child.distinct} distinct value(s) < value_only_min_distinct "
                      f"{opts['value_only_min_distinct']} without strong name evidence")
        if reason:
            if looks_like_ref:
                _reject(rejected, child, None, reason, detail)
            continue
        options_for_child: List[_Cand] = []
        for p in compatible:
            if p.table == child.table:
                continue
            if ((child.ltable, child.lname, p.ltable, p.lname) in existing_pairs
                    or (p.ltable, p.lname, child.ltable, child.lname) in existing_pairs):
                continue
            if (child.family != "int" and len(child.known) >= 3 and p.known
                    and not any(sh in p.shapes for sh in child.known_shapes)):
                continue  # text values of a different shape ('S001' vs 'Supplier 1'): not worth a check
            cand = _Cand(child, p, *stems.score(child, p))
            cand.vrank = _value_rank(child, p, cand.score)
            options_for_child.append(cand)
        options_for_child.sort(key=lambda c: c.vrank)
        weak.extend(options_for_child[:max(0, opts["top_parents"])])

    if skipped_existing:
        notes.append(f"{skipped_existing} child column(s) already have a declared relationship and were skipped")

    # ---------------------------------------------------------------- checks
    strong.sort(key=lambda c: c.order())
    weak.sort(key=lambda c: (-c.score, c.child.table, c.child.name) + c.vrank)
    checks = 0
    unchecked_weak = 0
    accepted: List[_Cand] = []
    min_ratio, min_matched = opts["min_ratio"], opts["min_matched"]
    for cand in strong + weak:
        child, parent = cand.child, cand.parent
        if checks >= opts["max_checks"]:
            if cand.strong:
                _reject(rejected, child, parent, "budget",
                        f"max_checks {opts['max_checks']} reached before this pair was checked")
            else:
                unchecked_weak += 1
            continue
        checks += 1
        try:
            res = overlap(child.table, child.name, parent.table, parent.name)
            sampled = _as_int(res.get("sampled"), 0)
            matched = _as_int(res.get("matched"), 0)
            ratio = res.get("ratio")
            ratio = float(ratio) if ratio is not None else (matched / sampled if sampled else 0.0)
            pu = res.get("parent_unique")
        except Exception as exc:
            _reject(rejected, child, parent, "overlap_error", f"{type(exc).__name__}: {str(exc)[:200]}")
            continue
        ratio = max(0.0, min(1.0, ratio))
        cand.sampled, cand.matched, cand.ratio = sampled, matched, ratio
        cand.parent_unique = bool(pu) if pu is not None else bool(parent.unique if parent.unique is not None else parent.key)
        if pu is False:
            _reject(rejected, child, parent, "parent_not_unique", "overlap check found duplicate parent values")
            continue
        if sampled <= 0:
            _reject(rejected, child, parent, "no_values", "no non-null child values to test")
            continue
        if not cand.strong and child.distinct is None:
            if sampled <= opts["low_card_max"]:
                _reject(rejected, child, parent, "low_cardinality",
                        f"{sampled} distinct value(s) tested <= low_card_max {opts['low_card_max']}")
                continue
            if sampled < opts["value_only_min_distinct"]:
                _reject(rejected, child, parent, "value_only_low_distinct",
                        f"{sampled} distinct value(s) tested < value_only_min_distinct "
                        f"{opts['value_only_min_distinct']}")
                continue
        if ratio < min_ratio:
            _reject(rejected, child, parent, "low_overlap",
                    f"matched {matched}/{sampled} = {ratio:.2f} < min_ratio {min_ratio:.2f}")
            continue
        need = min_matched if sampled >= min_matched else sampled
        if matched < need:
            _reject(rejected, child, parent, "too_few_matches", f"matched {matched} < required {need}")
            continue
        accepted.append(cand)
    if unchecked_weak:
        notes.append(f"max_checks reached: {unchecked_weak} value-only pair(s) were not checked")

    # ------------------------------------------------------------- selection
    by_child: Dict[Tuple[str, str], List[_Cand]] = {}
    for cand in accepted:
        by_child.setdefault((cand.child.table, cand.child.name), []).append(cand)

    decisions: Dict[Tuple[str, str], Optional[_Cand]] = {}
    if llm is not None:
        items = [(cands[0].child, sorted(cands, key=lambda c: (-c.ratio, c.parent.table, c.parent.name)))
                 for key, cands in sorted(by_child.items()) if not cands[0].strong]
        if items:
            decisions = _ask_llm(llm, items, labels, notes)

    chosen: List[_Cand] = []
    for key in sorted(by_child):
        cands = by_child[key]
        child = cands[0].child
        if cands[0].strong:
            cands.sort(key=lambda c: c.best_key())
            best = cands[0]
            for other in cands[1:]:
                _reject(rejected, child, other.parent, "weaker_than",
                        f"{best.label()} preferred over {other.label()}")
            chosen.append(best)
            continue
        if key in decisions:
            pick = decisions[key]
            if pick is None:
                for other in cands:
                    _reject(rejected, child, other.parent, "llm_declined", "the LLM chose none of the candidates")
                continue
            pick.llm = True
            for other in cands:
                if other is not pick:
                    _reject(rejected, child, other.parent, "weaker_than", f"the LLM chose {pick.label()}")
            chosen.append(pick)
            continue
        cands.sort(key=lambda c: (-c.ratio, -c.score, -c.matched, c.parent.table, c.parent.name))
        best = cands[0]
        if len(cands) > 1 and best.ratio - cands[1].ratio < AMBIGUITY_MARGIN:
            tied = [c for c in cands if best.ratio - c.ratio < AMBIGUITY_MARGIN]
            names = ", ".join(f"{c.parent.table}.{c.parent.name}" for c in tied)
            for other in cands:
                if other in tied:
                    _reject(rejected, child, other.parent, "ambiguous",
                            f"value-only evidence fits several parents equally: {names}")
                else:
                    _reject(rejected, child, other.parent, "weaker_than", f"{best.label()} fits better")
            continue
        for other in cands[1:]:
            _reject(rejected, child, other.parent, "weaker_than", f"{best.label()} fits better")
        chosen.append(best)

    # A.x -> B.y and B.y -> A.x both accepted: keep the better direction.
    index = {(c.child.table, c.child.name, c.parent.table, c.parent.name): c for c in chosen}
    dropped = set()
    for c in sorted(chosen, key=lambda x: (x.child.table, x.child.name)):
        rev = index.get((c.parent.table, c.parent.name, c.child.table, c.child.name))
        if rev is None or id(c) in dropped or id(rev) in dropped:
            continue
        loser = rev if c.strength() >= rev.strength() else c
        winner = c if loser is rev else rev
        dropped.add(id(loser))
        _reject(rejected, loser.child, loser.parent, "reverse_of",
                f"the opposite direction {winner.child.table}.{winner.child.name} -> "
                f"{winner.parent.table}.{winner.parent.name} has stronger evidence")
    chosen = [c for c in chosen if id(c) not in dropped]

    # ---------------------------------------------------------------- output
    groups: Dict[Tuple[str, str], List[_Cand]] = {}
    for c in chosen:
        groups.setdefault((c.child.table, c.parent.table), []).append(c)
    primary_ids = set()
    for members in groups.values():
        members.sort(key=lambda x: (0 if _names_parent_key(x) else 1, x.child.name))
        primary_ids.add(id(members[0]))

    relationships = []
    for c in sorted(chosen, key=lambda x: (x.child.table, x.child.name)):
        one_to_one = bool(c.child.unique) and (c.child.distinct or 0) >= 2
        if c.child.unique is None and c.child.key:
            one_to_one = True
        relationships.append({
            "child_table": c.child.table,
            "child_column": c.child.name,
            "parent_table": c.parent.table,
            "parent_column": c.parent.name,
            "cardinality": "1:1" if one_to_one else "N:1",
            "confidence": _confidence(c.score, c.ratio, c.sampled, c.llm),
            "suggested_name": suggest_name(c.child.name, c.parent.table),
            "primary": id(c) in primary_ids,
            "evidence": {
                "name_rule": c.rule,
                "name_score": round(c.score, 3),
                "sampled": c.sampled,
                "matched": c.matched,
                "ratio": round(c.ratio, 4),
                "parent_unique": c.parent_unique,
                "llm": c.llm,
            },
        })

    junctions = _junctions(chosen, by_table, existing_children, existing_pairs)
    rejected.sort(key=lambda r: (r["child_table"], r["child_column"], r["parent_table"] or "",
                                 r["parent_column"] or "", r["reason"], r["detail"]))
    return {
        "relationships": relationships,
        "junctions": junctions,
        "rejected": rejected,
        "checks": checks,
        "notes": notes,
    }


def _names_parent_key(c: _Cand) -> bool:
    """The child column is named exactly like the parent key or ``<parent>_<key>``."""
    return c.child.canon == c.parent.canon or c.child.canon == c.parent.table_canon + c.parent.canon


def _is_audit(col: _Col) -> bool:
    return bool(col.sing) and col.sing[0] in AUDIT_FIRST


def _junctions(chosen: List[_Cand], by_table: Dict[str, List[_Col]],
               existing_children: Dict[Tuple[str, str], List[Tuple[str, str]]],
               existing_pairs: Iterable[Tuple[str, str, str, str]]) -> List[Dict[str, Any]]:
    """Tables whose rows mostly connect >= 2 different parents, with at most two other
    non-key columns. Declared relationships of the table count as links too (a table may
    mix declared and inferred FKs), but at least one link must be newly inferred. Audit
    columns (created_*, updated_*, ...) are not counted, and a table that is itself the
    parent of a relationship is an entity, not a junction."""
    out = []
    by_child_table: Dict[str, List[Tuple[str, str, str]]] = {}
    for c in chosen:
        by_child_table.setdefault(c.child.table, []).append((c.child.name, c.parent.table, c.parent.name))
    referenced = {c.parent.ltable for c in chosen} | {p[2] for p in existing_pairs}
    for table in sorted(by_child_table):
        if table.lower() in referenced:
            continue
        links = list(by_child_table[table])
        for col in by_table.get(table, ()):
            for pt, pc in existing_children.get((col.ltable, col.lname), ()):
                links.append((col.name, pt, pc))
        if len({lk[1].lower() for lk in links}) < 2:
            continue
        used = {lk[0].lower() for lk in links}
        payload = [c for c in by_table.get(table, ()) if c.lname not in used and not c.key and not _is_audit(c)]
        if len(payload) > 2:
            continue
        out.append({
            "table": table,
            "links": [list(lk) for lk in sorted(set(links))],
            "suggested_name": "_".join(_table_tokens(table)).upper() or _short_table(table).upper(),
        })
    return out
