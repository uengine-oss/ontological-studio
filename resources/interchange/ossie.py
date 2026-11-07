"""의미 모델 주고받기 — NVIDIA Auto Ontology 의 교환 형식(Apache Ossie YAML)과 Studio 온톨로지 사이.

형식 설명과 대응표는 docs/interchange/ossie-format.md 에 있다. 요약:

  내보내기  Studio 스키마 → Apache Ossie 0.2.0.dev0 문서 하나 (NVIDIA Auto Ontology 의
            POST /api/model/import 가 그대로 받는 모양). 쓰기 전에 공식 JSON 스키마
            (ossie-schema.json) 규칙과 NVIDIA 변환기의 입력 규칙으로 검사하고, 어긋나면 쓰지 않는다.
  가져오기  Apache Ossie 문서, 또는 NVIDIA 고유 문서(data_layer / semantic_layer) → Studio 스키마.
            dataset/term → 클래스, 단순 필드/열 속성 → 속성(+ 패브릭에 그 표가 있으면 바인딩),
            계산 필드/SQL 속성·지표 → 참고용 SQL 행위(데스크톱에서는 실행하지 않는다),
            관계/조인 → 관계(+ 둘 다 패브릭 표면 CREATE VIRTUAL RELATIONSHIP 제안).

Ossie 스키마는 ai_context 말고는 모르는 키를 허용하지 않는다(additionalProperties: false). 그래서
Studio 만의 값(인증 표시, Cypher 행위, 골든 커맨드, 클래스 이름 …)은 Ossie 가 허용하는 자리인
custom_extensions 의 vendor_name "x-ontological" 항목(data 는 JSON 문자열)에만 싣는다.

앱(src/main/interchange.js)이 Studio 와 같은 인터프리터·환경으로 부른다(services.runStudioScript).
입력 stdin JSON, 출력 stdout JSON 한 줄:
  {"op": "list"}                                                → {"ok", "schemas": [{name, classes, relationships}]}
  {"op": "inspect", "yaml": "..."}                              → {"ok", "format", "model_name", "datasets", "suggested_new", "schemas", "errors"}
  {"op": "export", "schema": "이름"}                             → {"ok", "yaml", "report"}
  {"op": "import", "schema": "이름", "mode": "merge"|"new", "yaml": "...", "file": "a.yaml"} → {"ok", "report"}

Studio 를 직접 만지지 않고 Studio 의 함수(session_store · tools.class_bind_datasource · provenance)와
Bolt 위의 패브릭 문장(SHOW …)만 쓴다. 이 파일의 변환·검사 함수는 Studio 없이도 돈다
(test_ossie.py 가 가짜 어댑터로 시험한다).
"""

from __future__ import annotations

import inspect
import json
import os
import re
import sys
import traceback
from typing import Any

import yaml  # Studio 런타임 의존성(runtime/studio/requirements.txt: pyyaml)

OSSIE_VERSION = "0.2.0.dev0"
OSSIE_SERIES = (0, 2)
VENDOR = "x-ontological"
NVIDIA_VENDORS = frozenset({"NVIDIA_AUTO_ONTOLOGY", "NVIDIA_GSF", "GSF"})

# ossie-schema.json (apache/ossie 01a5488) 의 열거값
DIALECTS = frozenset({
    "ANSI_SQL", "SNOWFLAKE", "MDX", "TABLEAU", "DATABRICKS", "MAQL", "BIGQUERY", "SIGMA",
    "THOUGHTSPOT", "DAX", "HOLISTICS_AQL", "OSSIE_SQL_2026",
})
DATATYPES = frozenset({
    "String", "Integer", "Decimal", "Float", "Boolean", "Date", "Time", "DateTime", "DateTimeTz", "Opaque",
})
_ROOT_KEYS = frozenset({"version", "name", "description", "ai_context", "datasets", "relationships", "metrics",
                        "custom_extensions"})
_DATASET_KEYS = frozenset({"name", "source", "primary_key", "unique_keys", "description", "ai_context", "fields",
                           "metrics", "custom_extensions"})
_FIELD_KEYS = frozenset({"name", "expression", "dimension", "label", "description", "datatype", "ai_context",
                         "custom_extensions"})
_METRIC_KEYS = frozenset({"name", "expression", "description", "datatype", "ai_context", "custom_extensions"})
_REL_KEYS = frozenset({"name", "from", "to", "from_columns", "to_columns", "ai_context", "custom_extensions"})

# NVIDIA 고유 문서(auto_ontology/server/model_interchange/schemas.py)
NATIVE_ROOT_KEYS = frozenset({"data_layer", "semantic_layer", "zones"})
SQL_GROUPS = ("manual", "table", "sql", "bridge_table")

STUDIO_TYPES = frozenset({"string", "integer", "float", "boolean", "date", "list"})
_OSSIE_TO_STUDIO = {"String": "string", "Integer": "integer", "Decimal": "float", "Float": "float",
                    "Boolean": "boolean", "Date": "date", "Time": "string", "DateTime": "date",
                    "DateTimeTz": "date", "Opaque": "string"}
_STUDIO_TO_OSSIE = {"string": "String", "integer": "Integer", "float": "Float", "boolean": "Boolean", "date": "Date"}

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_BEHAVIOR_NAME = re.compile(r"^[a-z][a-z0-9_]{2,63}$")  # tools.behavior_create 와 같은 규칙
_SIMPLE_COLUMN = re.compile(
    r'^(?:(?P<q>[A-Za-z_][A-Za-z0-9_]*|"[^"]+")\.)?(?P<c>[A-Za-z_][A-Za-z0-9_]*|"[^"]+")$')
_SIMPLE_SELECT = re.compile(
    r'^\s*SELECT\s+(?P<expr>.+?)\s+AS\s+(?P<alias>"[^"]+"|[A-Za-z_][A-Za-z0-9_]*)\s+'
    r'FROM\s+(?P<src>[^\s;()]+)(?:\s+(?:AS\s+)?(?:"[^"]+"|[A-Za-z_][A-Za-z0-9_]*))?\s*;?\s*$',
    re.IGNORECASE | re.DOTALL)
_FILTER_SELECT = re.compile(
    r'^\s*SELECT\s+\*\s+FROM\s+(?P<src>[^\s;()]+)(?:\s+(?:AS\s+)?(?:"[^"]+"|[A-Za-z_][A-Za-z0-9_]*))?\s+'
    r'WHERE\s+(?P<cond>.+?)\s*;?\s*$', re.IGNORECASE | re.DOTALL)
_META_LINE = "-- ossie: "


class InterchangeError(Exception):
    """A document that cannot be read or written safely; `errors` lists why."""

    def __init__(self, message: str, errors: list[str] | None = None):
        super().__init__(message)
        self.errors = list(errors or [])


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _en() -> bool:
    return os.environ.get("STUDIO_LANG", "").lower() == "en"


def _t(ko: str, en: str) -> str:
    return en if _en() else ko


def snake(name: str) -> str:
    """lower_snake identifier (NVIDIA writes Ossie names this way): PurchaseOrder → purchase_order."""
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", str(name or "").strip())
    s = re.sub(r"[\W_]+", "_", s).strip("_").lower()
    return s or "x"


def pascal(name: str) -> str:
    """Studio class-name style: orders → Orders, order_line_item / Order Line Item → OrderLineItem."""
    text = str(name or "").strip()
    if re.fullmatch(r"[A-Z][A-Za-z0-9]*", text):
        return text
    parts = [p for p in re.split(r"[\W_]+", text) if p]
    return "".join(p[:1].upper() + p[1:] for p in parts) or text


def spells(original: str, ident: str) -> bool:
    """Does `ident` spell `original` out (only case and word separators differ)? Else keep it as a synonym.

    Separators are spaces, '_' and '-'; a name that lost other punctuation ("Full Name (legal)") is not
    spelled out by its identifier, so the original stays as a synonym — NVIDIA's rule too.
    """
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(original or "").strip())
    return re.sub(r"[\s_\-]+", "_", words).strip("_").lower() == snake(ident)


def behavior_ident(name: str) -> str:
    s = re.sub(r"[^a-z0-9_]", "", snake(name))
    s = re.sub(r"_+", "_", s).strip("_")
    if not s or not s[0].isalpha() or len(s) < 3:
        s = f"attr_{s}".strip("_")
    return s[:64]


def _unique(name: str, taken: set[str]) -> str:
    out, n = name, 2
    while out in taken:
        out, n = f"{name}_{n}", n + 1
    taken.add(out)
    return out


def _q(column: str) -> str:
    """A column as an ANSI SQL expression: bare when it can be, double-quoted otherwise."""
    return column if _IDENT.match(column) else '"' + column.replace('"', '""') + '"'


def _unq(token: str) -> str:
    token = token.strip()
    if len(token) >= 2 and token[0] == token[-1] and token[0] in "\"`":
        return token[1:-1].replace(token[0] * 2, token[0])
    return token


def _split_dotted(value: str) -> list[str]:
    parts, cur, quote = [], [], None
    for ch in value:
        if ch in "\"`":
            quote = None if quote == ch else (ch if quote is None else quote)
            cur.append(ch)
        elif ch == "." and quote is None:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return [_unq(p) for p in parts]


def parse_source(value: Any) -> dict[str, Any]:
    """Ossie `source`: database.schema.table | schema.table | table | a query."""
    text = str(value or "").strip()
    if re.match(r"(?is)^(select|with)\s", text):
        return {"raw": text, "query": True, "database": None, "schema": None, "table": None}
    parts = _split_dotted(text)
    if len(parts) == 3:
        db, sch, tbl = parts
    elif len(parts) == 2:
        db, (sch, tbl) = None, parts
    else:
        db, sch, tbl = None, None, parts[-1]
    return {"raw": text, "query": False, "database": db or None, "schema": sch or None, "table": tbl or None}


def _ai(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        return {"instructions": value, "synonyms": [], "examples": []}
    if not isinstance(value, dict):
        return {"instructions": "", "synonyms": [], "examples": []}
    strs = lambda xs: [str(x) for x in (xs or []) if isinstance(x, (str, int, float)) and str(x)]  # noqa: E731
    return {"instructions": str(value.get("instructions") or ""), "synonyms": strs(value.get("synonyms")),
            "examples": strs(value.get("examples"))}


def _ai_out(instructions: str = "", synonyms: list | None = None, examples: list | None = None) -> dict | None:
    out: dict[str, Any] = {}
    if instructions:
        out["instructions"] = instructions
    if synonyms:
        out["synonyms"] = list(dict.fromkeys(str(s) for s in synonyms if s))
    if examples:
        out["examples"] = list(dict.fromkeys(str(s) for s in examples if s))
    return out or None


def ext_data(item: Any, vendors: frozenset[str] | set[str] = frozenset({VENDOR})) -> dict[str, Any]:
    for e in (item.get("custom_extensions") if isinstance(item, dict) else None) or []:
        if isinstance(e, dict) and e.get("vendor_name") in vendors:
            try:
                data = json.loads(str(e.get("data") or "{}"))
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                return data
    return {}


def make_ext(data: dict[str, Any]) -> dict[str, str]:
    return {"vendor_name": VENDOR, "data": json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))}


def _norm_exprs(value: Any) -> list[dict[str, str]]:
    dialects = value.get("dialects") if isinstance(value, dict) else None
    return [{"dialect": str(d["dialect"]), "expression": str(d["expression"])}
            for d in dialects or [] if isinstance(d, dict) and d.get("dialect") and d.get("expression") is not None]


def _pick(exprs: list[dict[str, str]]) -> str:
    for e in exprs:
        if e["dialect"].upper() == "ANSI_SQL":
            return e["expression"]
    return exprs[0]["expression"] if exprs else ""


def simple_column(expression: str, dataset: str, table: str | None) -> str | None:
    m = _SIMPLE_COLUMN.fullmatch((expression or "").strip())
    if not m:
        return None
    q = _unq(m.group("q")) if m.group("q") else None
    if q and q not in (dataset, table):
        return None
    return _unq(m.group("c"))


def sql_type_to_datatype(sql_type: str) -> str | None:
    """A physical SQL type (NVIDIA catalog column) onto Ossie's logical vocabulary."""
    t = " ".join(str(sql_type or "").upper().split())
    if not t:
        return None
    base = re.sub(r"\(.*?\)", "", t).strip()
    scale = re.search(r"\(\s*\d+\s*,\s*(\d+)\s*\)", t)
    if re.search(r"WITH (LOCAL )?TIME ZONE|TIMESTAMPTZ|_TZ$|_LTZ$|DATETIMEOFFSET", base):
        return "DateTimeTz"
    if re.search(r"TIMESTAMP|DATETIME", base):
        return "DateTime"
    if base == "DATE":
        return "Date"
    if base.startswith("TIME"):
        return "Time"
    if re.search(r"CHAR|TEXT|STRING|CLOB|UUID", base):
        return "String"
    if re.search(r"BOOL", base):
        return "Boolean"
    if re.search(r"INT", base):
        return "Integer"
    if re.search(r"DEC|NUMERIC|NUMBER|MONEY", base):
        return "Integer" if scale and scale.group(1) == "0" else "Decimal"
    if re.search(r"FLOAT|REAL|DOUBLE", base):
        return "Float"
    return "Opaque"


def studio_type(datatype: str | None, is_time: bool = False) -> str:
    if datatype in _OSSIE_TO_STUDIO:
        return _OSSIE_TO_STUDIO[datatype]
    return "date" if is_time else "string"


# ---------------------------------------------------------------------------
# reference SQL kept on a behavior (SQL attributes, computed fields, metrics)
# ---------------------------------------------------------------------------

def reference_sql(meta: dict[str, Any], body: str, what: str) -> str:
    """The behavior's sql_template: a not-executed marker, the Ossie meta line, then the SQL text itself."""
    head = _t(f"-- 참고용 SQL — 데스크톱에서는 실행하지 않습니다 ({what})",
              f"-- Reference SQL — not executed on the desktop ({what})")
    return "\n".join([head, _META_LINE + json.dumps(meta, ensure_ascii=False, separators=(",", ":")), body or ""]).rstrip()


def parse_reference_sql(sql: str) -> dict[str, Any] | None:
    for line in str(sql or "").splitlines():
        if line.startswith(_META_LINE):
            try:
                meta = json.loads(line[len(_META_LINE):])
            except json.JSONDecodeError:
                return None
            return meta if isinstance(meta, dict) else None
    return None


def _strip_comments(sql: str) -> str:
    return "\n".join(line for line in str(sql or "").splitlines() if not line.lstrip().startswith("--")).strip()


def sql_expression(sql: str) -> tuple[str, str | None] | None:
    """`SELECT <expr> AS <alias> FROM <one table>` → (expr, alias); `SELECT * FROM t WHERE c` → (c, None).

    Anything else (joins, grouping, parameters) is not a row-level expression an Ossie field can hold.
    """
    body = _strip_comments(sql)
    if not body or "{{" in body:
        return None
    m = _SIMPLE_SELECT.match(body)
    if m and not re.search(r"(?i)\b(join|where|group\s+by|having|union|order\s+by|limit)\b", m.group("src")):
        return m.group("expr").strip(), _unq(m.group("alias"))
    m = _FILTER_SELECT.match(body)
    if m and not re.search(r"(?i)\b(group\s+by|having|union|order\s+by|limit)\b", m.group("cond")):
        return m.group("cond").strip(), None
    return None


# ---------------------------------------------------------------------------
# validation — Apache Ossie (ossie-schema.json + validation/validate.py rules + NVIDIA reader rules)
# ---------------------------------------------------------------------------

class _Check:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def err(self, path: str, msg: str) -> None:
        self.errors.append(f"{path}: {msg}")

    def obj(self, v: Any, path: str, allowed: frozenset[str], required: tuple[str, ...]) -> bool:
        if not isinstance(v, dict):
            self.err(path, "must be a mapping")
            return False
        for k in required:
            if k not in v:
                self.err(path, f"missing required property '{k}'")
        for k in v:
            if k not in allowed:
                self.err(path, f"property '{k}' is not allowed (additionalProperties: false)")
        return True

    def string(self, v: Any, path: str, min1: bool = False) -> None:
        if not isinstance(v, str):
            self.err(path, "must be a string")
        elif min1 and not v:
            self.err(path, "must not be empty")

    def strings(self, v: Any, path: str, min_items: int = 0) -> bool:
        if not isinstance(v, list):
            self.err(path, "must be a list")
            return False
        if len(v) < min_items:
            self.err(path, f"needs at least {min_items} item(s)")
        for i, x in enumerate(v):
            if not isinstance(x, str):
                self.err(f"{path}[{i}]", "must be a string")
        return True

    def ai_context(self, v: Any, path: str) -> None:
        if isinstance(v, str):
            return
        if not isinstance(v, dict):
            self.err(path, "must be a string or a mapping")
            return
        if "instructions" in v:
            self.string(v["instructions"], f"{path}.instructions")
        for k in ("synonyms", "examples"):
            if k in v:
                self.strings(v[k], f"{path}.{k}")

    def extensions(self, v: Any, path: str) -> None:
        if not isinstance(v, list):
            self.err(path, "must be a list")
            return
        for i, e in enumerate(v):
            p = f"{path}[{i}]"
            if self.obj(e, p, frozenset({"vendor_name", "data"}), ("vendor_name", "data")):
                for k in ("vendor_name", "data"):
                    if k in e:
                        self.string(e[k], f"{p}.{k}")

    def expression(self, v: Any, path: str) -> None:
        if not self.obj(v, path, frozenset({"dialects"}), ("dialects",)):
            return
        dialects = v.get("dialects")
        if not isinstance(dialects, list) or not dialects:
            self.err(f"{path}.dialects", "needs at least 1 item")
            return
        for i, d in enumerate(dialects):
            p = f"{path}.dialects[{i}]"
            if self.obj(d, p, frozenset({"dialect", "expression"}), ("dialect", "expression")):
                if "dialect" in d and d["dialect"] not in DIALECTS:
                    self.err(f"{p}.dialect", f"{d['dialect']!r} is not one of the Ossie dialects")
                if "expression" in d:
                    self.string(d["expression"], f"{p}.expression")

    def datatype(self, v: Any, path: str) -> None:
        if v not in DATATYPES:
            self.err(path, f"{v!r} is not an Ossie datatype")

    def common(self, item: dict, path: str) -> None:
        if "name" in item:
            self.string(item["name"], f"{path}.name", min1=True)
        if "description" in item:
            self.string(item["description"], f"{path}.description")
        if "ai_context" in item:
            self.ai_context(item["ai_context"], f"{path}.ai_context")
        if "custom_extensions" in item:
            self.extensions(item["custom_extensions"], f"{path}.custom_extensions")
        if "datatype" in item:
            self.datatype(item["datatype"], f"{path}.datatype")

    def metric(self, m: Any, path: str) -> None:
        if self.obj(m, path, _METRIC_KEYS, ("name", "expression")):
            self.common(m, path)
            if "expression" in m:
                self.expression(m["expression"], f"{path}.expression")


def _dups(names: list[Any]) -> list[str]:
    seen, out = set(), []
    for n in names:
        if n in seen and n not in out:
            out.append(n)
        seen.add(n)
    return out


def validate_ossie(doc: Any, exact_version: bool = True) -> tuple[list[str], list[str]]:
    """Check a document against the Ossie 0.2.0.dev0 rules. Returns (errors, warnings).

    Written from ossie-schema.json and validation/validate.py of apache/ossie@01a5488, plus what NVIDIA's
    converter (ossie-converters/nvidia@cb4b46b) additionally requires to read a file: a 0.2.x version,
    a physical database.schema.table source per dataset, and equal non-empty relationship column lists.
    """
    c = _Check()
    if not c.obj(doc, "$", _ROOT_KEYS, ("version", "name", "datasets")):
        return c.errors, c.warnings
    version = doc.get("version")
    if exact_version and version != OSSIE_VERSION:
        c.err("$.version", f"must be {OSSIE_VERSION!r}")
    series = re.match(r"^\s*(\d+)\.(\d+)", str(version or ""))
    if not series or (int(series.group(1)), int(series.group(2))) != OSSIE_SERIES:
        c.err("$.version", f"{version!r} is not an Ossie 0.2.x version")
    elif version != OSSIE_VERSION:
        c.warnings.append(f"$.version: {version!r} (this tool writes {OSSIE_VERSION})")
    c.common(doc, "$")
    datasets = doc.get("datasets")
    if not isinstance(datasets, list) or not datasets:
        c.err("$.datasets", "needs at least 1 dataset")
        datasets = datasets if isinstance(datasets, list) else []
    by_name: dict[str, dict] = {}
    for i, ds in enumerate(datasets):
        p = f"$.datasets[{i}]"
        if not c.obj(ds, p, _DATASET_KEYS, ("name", "source")):
            continue
        c.common(ds, p)
        if isinstance(ds.get("name"), str):
            by_name.setdefault(ds["name"], ds)
        if "source" in ds:
            c.string(ds["source"], f"{p}.source", min1=True)
            src = parse_source(ds.get("source"))
            if src["query"]:
                c.err(f"{p}.source", "NVIDIA Auto Ontology reads only physical tables, not a query")
            elif not (src["database"] and src["schema"] and src["table"]):
                c.err(f"{p}.source", "NVIDIA Auto Ontology needs database.schema.table")
        if "primary_key" in ds:
            c.strings(ds["primary_key"], f"{p}.primary_key", 1)
        if "unique_keys" in ds:
            uk = ds["unique_keys"]
            if not isinstance(uk, list) or not uk:
                c.err(f"{p}.unique_keys", "needs at least 1 key")
            else:
                for j, key in enumerate(uk):
                    c.strings(key, f"{p}.unique_keys[{j}]", 1)
        fields = ds.get("fields", [])
        if "fields" in ds and not isinstance(fields, list):
            c.err(f"{p}.fields", "must be a list")
            fields = []
        for j, f in enumerate(fields):
            fp = f"{p}.fields[{j}]"
            if c.obj(f, fp, _FIELD_KEYS, ("name", "expression")):
                c.common(f, fp)
                if "expression" in f:
                    c.expression(f["expression"], f"{fp}.expression")
                if "label" in f:
                    c.string(f["label"], f"{fp}.label")
                if "dimension" in f and c.obj(f["dimension"], f"{fp}.dimension", frozenset({"is_time"}), ()):
                    if "is_time" in f["dimension"] and not isinstance(f["dimension"]["is_time"], bool):
                        c.err(f"{fp}.dimension.is_time", "must be a boolean")
        metrics = ds.get("metrics", [])
        if "metrics" in ds and not isinstance(metrics, list):
            c.err(f"{p}.metrics", "must be a list")
            metrics = []
        for j, m in enumerate(metrics):
            c.metric(m, f"{p}.metrics[{j}]")
        # validate.py: unique names; fields and dataset metrics share one namespace
        fnames = [f.get("name") for f in fields if isinstance(f, dict) and f.get("name")]
        mnames = [m.get("name") for m in metrics if isinstance(m, dict) and m.get("name")]
        for d in _dups(fnames):
            c.err(p, f"duplicate field name {d!r}")
        for d in _dups(mnames):
            c.err(p, f"duplicate dataset metric name {d!r}")
        for d in sorted(set(fnames) & set(mnames)):
            c.err(p, f"{d!r} is both a field and a dataset metric")
    for d in _dups([ds.get("name") for ds in datasets if isinstance(ds, dict) and ds.get("name")]):
        c.err("$.datasets", f"duplicate dataset name {d!r}")

    rels = doc.get("relationships", [])
    if "relationships" in doc and not isinstance(rels, list):
        c.err("$.relationships", "must be a list")
        rels = []
    for i, r in enumerate(rels):
        p = f"$.relationships[{i}]"
        if not c.obj(r, p, _REL_KEYS, ("name", "from", "to", "from_columns", "to_columns")):
            continue
        c.common(r, p)
        for k in ("from", "to"):
            if k in r:
                c.string(r[k], f"{p}.{k}", min1=True)
                if isinstance(r[k], str) and r[k] and r[k] not in by_name:
                    c.err(f"{p}.{k}", f"unknown dataset {r[k]!r}")
        ok = all(c.strings(r[k], f"{p}.{k}", 1) for k in ("from_columns", "to_columns") if k in r)
        if ok and isinstance(r.get("from_columns"), list) and isinstance(r.get("to_columns"), list):
            if len(r["from_columns"]) != len(r["to_columns"]):
                c.err(p, "from_columns and to_columns must have the same number of columns")
            target = by_name.get(r.get("to"))
            if target:
                keys = [k for k in [target.get("primary_key")] + list(target.get("unique_keys") or [])
                        if isinstance(k, list) and k]
                if keys and not any(set(k) <= set(r["to_columns"]) for k in keys):
                    c.warnings.append(f"{p}: to_columns {r['to_columns']} do not cover a declared key of {r.get('to')!r}")
    for d in _dups([r.get("name") for r in rels if isinstance(r, dict) and r.get("name")]):
        c.err("$.relationships", f"duplicate relationship name {d!r}")

    metrics = doc.get("metrics", [])
    if "metrics" in doc and not isinstance(metrics, list):
        c.err("$.metrics", "must be a list")
        metrics = []
    for i, m in enumerate(metrics):
        c.metric(m, f"$.metrics[{i}]")
    for d in _dups([m.get("name") for m in metrics if isinstance(m, dict) and m.get("name")]):
        c.err("$.metrics", f"duplicate metric name {d!r}")
    return c.errors, c.warnings


def validate_native(doc: Any) -> list[str]:
    """Required fields and shapes of NVIDIA's native AutoOntologyModelDocument (schemas.py @ 2a24f5d)."""
    c = _Check()
    if not isinstance(doc, dict):
        return ["$: must be a mapping"]

    def items(v: Any, path: str) -> list:
        if v is None:
            return []
        if not isinstance(v, list):
            c.err(path, "must be a list")
            return []
        return v

    def need(item: Any, path: str, keys: tuple[str, ...]) -> bool:
        if not isinstance(item, dict):
            c.err(path, "must be a mapping")
            return False
        for k in keys:
            if not isinstance(item.get(k), str):
                c.err(path, f"missing required string '{k}'")
        return True

    data = doc.get("data_layer") or {}
    sem = doc.get("semantic_layer") or {}
    if not isinstance(data, dict):
        c.err("$.data_layer", "must be a mapping")
        data = {}
    if not isinstance(sem, dict):
        c.err("$.semantic_layer", "must be a mapping")
        sem = {}
    for i, db in enumerate(items(data.get("databases"), "$.data_layer.databases")):
        p = f"$.data_layer.databases[{i}]"
        if need(db, p, ("id",)):
            for j, sch in enumerate(items(db.get("schemas"), f"{p}.schemas")):
                sp = f"{p}.schemas[{j}]"
                if need(sch, sp, ("id",)):
                    for k, tbl in enumerate(items(sch.get("tables"), f"{sp}.tables")):
                        tp = f"{sp}.tables[{k}]"
                        if need(tbl, tp, ("id",)):
                            items(tbl.get("pk"), f"{tp}.pk")
                            for n, col in enumerate(items(tbl.get("columns"), f"{tp}.columns")):
                                need(col, f"{tp}.columns[{n}]", ("id",))
    for i, fk in enumerate(items(data.get("foreign_keys"), "$.data_layer.foreign_keys")):
        need(fk, f"$.data_layer.foreign_keys[{i}]", ("source_column_id", "target_column_id"))
    for i, j in enumerate(items(data.get("joins"), "$.data_layer.joins")):
        p = f"$.data_layer.joins[{i}]"
        if need(j, p, ("source_table_id", "target_table_id")):
            for n, pair in enumerate(items(j.get("join_columns"), f"{p}.join_columns")):
                if not isinstance(pair, dict) or not all(isinstance(v, str) for v in pair.values()):
                    c.err(f"{p}.join_columns[{n}]", "must map strings to strings")
    for i, t in enumerate(items(sem.get("terms"), "$.semantic_layer.terms")):
        p = f"$.semantic_layer.terms[{i}]"
        if need(t, p, ("id",)):
            items(t.get("represents"), f"{p}.represents")
            for n, a in enumerate(items(t.get("columns_attributes"), f"{p}.columns_attributes")):
                need(a, f"{p}.columns_attributes[{n}]", ("id",))
    for i, s in enumerate(items(sem.get("semantic_fks"), "$.semantic_layer.semantic_fks")):
        need(s, f"$.semantic_layer.semantic_fks[{i}]", ("column_attribute_id", "column_id"))
    groups = sem.get("sql_attributes") or {}
    if not isinstance(groups, dict):
        c.err("$.semantic_layer.sql_attributes", "must be a mapping of manual/table/sql/bridge_table")
        groups = {}
    for g in SQL_GROUPS:
        for i, a in enumerate(items(groups.get(g), f"$.semantic_layer.sql_attributes.{g}")):
            need(a, f"$.semantic_layer.sql_attributes.{g}[{i}]", ("id",))
    for i, a in enumerate(items(sem.get("custom_analyses"), "$.semantic_layer.custom_analyses")):
        need(a, f"$.semantic_layer.custom_analyses[{i}]", ("id",))
    for i, z in enumerate(items(doc.get("zones"), "$.zones")):
        if not isinstance(z, dict):
            c.err(f"$.zones[{i}]", "must be a mapping")
    return c.errors


# ---------------------------------------------------------------------------
# reading — both NVIDIA dialects into one neutral model
# ---------------------------------------------------------------------------

def load_yaml(text: str) -> dict[str, Any]:
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise InterchangeError(_t("YAML 을 읽지 못했습니다.", "The YAML could not be read."), [str(exc)]) from exc
    if not isinstance(doc, dict):
        raise InterchangeError(_t("YAML 의 맨 위가 매핑이 아닙니다.", "The YAML root is not a mapping."))
    return doc


def detect_format(doc: dict[str, Any]) -> str:
    """'auto_ontology' (NVIDIA native) when the root holds its keys, otherwise 'ossie' — as NVIDIA decides."""
    return "auto_ontology" if NATIVE_ROOT_KEYS & set(doc) else "ossie"


def _unwrap_legacy(doc: dict[str, Any], notes: list[str]) -> dict[str, Any]:
    wrapped = doc.get("semantic_model")
    if isinstance(wrapped, list) and len(wrapped) == 1 and isinstance(wrapped[0], dict):
        notes.append(_t("예전 모양(semantic_model 감싸기)을 풀어서 읽었습니다.",
                        "Read the legacy shape (semantic_model wrapper) by unwrapping it."))
        return {"version": doc.get("version"), **wrapped[0]}
    return doc


def read_document(text: str) -> tuple[str, dict[str, Any], list[str]]:
    """Parse, detect, validate and read. Returns (format, model, warnings); raises InterchangeError."""
    doc = load_yaml(text)
    fmt = detect_format(doc)
    notes: list[str] = []
    if fmt == "ossie":
        doc = _unwrap_legacy(doc, notes)
        errors, warnings = validate_ossie(doc, exact_version=False)
        # A dataset source that is not database.schema.table is fine for Studio (it is NVIDIA's rule).
        errors = [e for e in errors if "NVIDIA Auto Ontology" not in e]
        if errors:
            raise InterchangeError(_t("Apache Ossie 문서 규칙에 맞지 않습니다.", "The file breaks the Apache Ossie rules."),
                                   errors)
        model = read_ossie(doc)
    else:
        errors = validate_native(doc)
        if errors:
            raise InterchangeError(_t("NVIDIA Auto Ontology 문서 규칙에 맞지 않습니다.",
                                      "The file breaks the NVIDIA Auto Ontology document rules."), errors)
        warnings = []
        model = read_native(doc)
    model["notes"] = notes + model.get("notes", [])
    return fmt, model, warnings


def read_ossie(doc: dict[str, Any]) -> dict[str, Any]:
    ai = _ai(doc.get("ai_context"))
    root_ext = ext_data(doc)
    model: dict[str, Any] = {
        "format": "ossie", "name": str(doc.get("name") or ""), "description": str(doc.get("description") or ""),
        "instructions": ai["instructions"], "examples": ai["examples"], "ext": root_ext,
        "nvidia_snapshot": bool(ext_data(doc, NVIDIA_VENDORS).get("native_document")),
        "datasets": [], "relationships": [], "metrics": [], "notes": [],
    }
    field_cols: dict[str, dict[str, str]] = {}
    for ds in doc.get("datasets") or []:
        name = str(ds["name"])
        ext = ext_data(ds)
        dai = _ai(ds.get("ai_context"))
        src = parse_source(ds.get("source"))
        cols: dict[str, str] = {}
        fields = []
        for f in ds.get("fields") or []:
            exprs = _norm_exprs(f.get("expression"))
            fext, fnv = ext_data(f), ext_data(f, NVIDIA_VENDORS)
            fai = _ai(f.get("ai_context"))
            col = simple_column(_pick(exprs), name, src["table"])
            dim = f.get("dimension") if isinstance(f.get("dimension"), dict) else {}
            field = {
                "name": str(f["name"]), "column": col, "expressions": exprs,
                "datatype": f.get("datatype") if f.get("datatype") in DATATYPES else None,
                "description": str(f.get("description") or ""), "synonyms": fai["synonyms"],
                "examples": fai["examples"], "instructions": fai["instructions"], "label": str(f.get("label") or ""),
                "is_time": dim.get("is_time") is True, "certified": fext.get("certified"),
                "sql": fext.get("sql") or (fnv.get("sql") if fnv.get("entity") == "sql_attribute" else None),
                "sql_source": fext.get("sql_source") or fnv.get("sql_source"), "ext": fext,
            }
            if col:
                cols.setdefault(field["name"], col)
            fields.append(field)
        metrics = [_read_metric(m, "dataset") for m in ds.get("metrics") or []]
        model["datasets"].append({
            "name": name, "class_name": str(ext.get("class_name") or pascal(name)), "source": src,
            "description": str(ds.get("description") or ""), "synonyms": dai["synonyms"],
            "instructions": dai["instructions"], "certified": ext.get("certified"),
            "primary_key": [cols.get(str(k), str(k)) for k in ds.get("primary_key") or []],
            "unique_keys": [[cols.get(str(k), str(k)) for k in key] for key in ds.get("unique_keys") or []
                            if isinstance(key, list)],
            "fields": fields, "metrics": metrics, "ext": ext,
        })
        field_cols[name] = cols
    for r in doc.get("relationships") or []:
        rai = _ai(r.get("ai_context"))
        fc, tc = field_cols.get(r["from"], {}), field_cols.get(r["to"], {})
        model["relationships"].append({
            "name": str(r["name"]), "from": r["from"], "to": r["to"],
            "from_columns": [fc.get(str(x), str(x)) for x in r["from_columns"]],
            "to_columns": [tc.get(str(x), str(x)) for x in r["to_columns"]],
            "description": str(ext_data(r).get("description") or rai["instructions"]),
            "studio_name": ext_data(r).get("name"),
        })
    names = [d["name"] for d in model["datasets"]]
    for m in doc.get("metrics") or []:
        metric = _read_metric(m, "model")
        expr = _pick(metric["expressions"])
        metric["refs"] = [n for n in names if re.search(rf'(?<![\w."]){re.escape(n)}\s*\.', expr)]
        model["metrics"].append(metric)
    return model


def _read_metric(m: dict[str, Any], scope: str) -> dict[str, Any]:
    ext, nv, ai = ext_data(m), ext_data(m, NVIDIA_VENDORS), _ai(m.get("ai_context"))
    return {
        "name": str(m["name"]), "scope": scope, "expressions": _norm_exprs(m.get("expression")),
        "description": str(m.get("description") or ""),
        "datatype": m.get("datatype") if m.get("datatype") in DATATYPES else None,
        "synonyms": ai["synonyms"], "examples": ai["examples"], "certified": ext.get("certified"),
        "sql": ext.get("sql") or nv.get("sql"), "anchor": ext.get("class_name"), "refs": [], "ext": ext,
    }


def read_native(doc: dict[str, Any]) -> dict[str, Any]:
    """NVIDIA's own document: catalog (data_layer) + terms/attributes/SQL attributes (semantic_layer)."""
    data, sem = doc.get("data_layer") or {}, doc.get("semantic_layer") or {}
    model: dict[str, Any] = {"format": "auto_ontology", "name": "", "description": "", "instructions": "",
                             "examples": [], "ext": {}, "nvidia_snapshot": False,
                             "datasets": [], "relationships": [], "metrics": [], "notes": []}
    tables: dict[str, dict] = {}
    columns: dict[str, dict] = {}
    db_names = set()
    for db in data.get("databases") or []:
        for sch in db.get("schemas") or []:
            dbname = str(sch.get("database_name") or db.get("id"))
            db_names.add(dbname)
            for t in sch.get("tables") or []:
                tables[t["id"]] = {"name": str(t.get("name") or t["id"]), "schema": str(sch.get("name") or ""),
                                   "database": dbname, "pk": [str(x) for x in t.get("pk") or []],
                                   "description": str(t.get("description") or "")}
                for col in t.get("columns") or []:
                    columns[col["id"]] = {"name": str(col.get("name") or col["id"]), "type": str(col.get("type") or ""),
                                          "table": t["id"], "description": str(col.get("description") or ""),
                                          "unique": bool(col.get("is_unique"))}
    model["name"] = next(iter(db_names)) if len(db_names) == 1 else "auto_ontology_model"

    term_dataset: dict[str, dict] = {}
    table_term: dict[str, str] = {}
    attr_owner: dict[str, tuple[str, str]] = {}
    taken: set[str] = set()
    for term in sem.get("terms") or []:
        represents = [x for x in term.get("represents") or [] if x in tables]
        attrs = term.get("columns_attributes") or []
        if not represents:
            model["notes"].append(_t(f"용어 {term.get('name')!r} 는 카탈로그 표가 없어 건너뛰었습니다.",
                                     f"Skipped term {term.get('name')!r}: it represents no catalog table."))
            continue
        per_table = {t: sum(1 for a in attrs if columns.get(a.get("column_id"), {}).get("table") == t) for t in represents}
        table_id = max(represents, key=lambda t: per_table[t])
        if len(represents) > 1:
            model["notes"].append(_t(
                f"용어 {term.get('name')!r} 는 표 {len(represents)}개를 나타내 {tables[table_id]['name']} 하나만 가져왔습니다.",
                f"Term {term.get('name')!r} represents {len(represents)} tables; imported {tables[table_id]['name']} only."))
        tbl = tables[table_id]
        display = str(term.get("name") or tbl["name"])
        cls = pascal(display)
        fields = []
        fnames: set[str] = set()
        for a in attrs:
            col = columns.get(a.get("column_id"))
            if not col or col["table"] != table_id:
                continue
            fname = _unique(snake(str(a.get("name") or col["name"])), fnames)
            attr_owner[a["id"]] = (term["id"], col["name"])
            fields.append({
                "name": fname, "column": col["name"], "expressions": [{"dialect": "ANSI_SQL", "expression": _q(col["name"])}],
                "datatype": sql_type_to_datatype(col["type"]), "description": str(a.get("description") or col["description"]),
                "synonyms": [] if spells(str(a.get("name") or ""), fname) or not a.get("name") else [str(a["name"])],
                "examples": [], "instructions": "", "label": "", "is_time": False, "certified": None,
                "sql": None, "sql_source": None, "ext": {},
            })
        ds = {
            "name": _unique(snake(display), taken), "class_name": cls,
            "source": {"raw": f"{tbl['database']}.{tbl['schema']}.{tbl['name']}", "query": False,
                       "database": tbl["database"], "schema": tbl["schema"], "table": tbl["name"]},
            "description": str(term.get("description") or tbl["description"]),
            "synonyms": [] if spells(display, cls) else [display], "instructions": "", "certified": None,
            "primary_key": list(tbl["pk"]), "unique_keys": [], "fields": fields, "metrics": [], "ext": {},
        }
        model["datasets"].append(ds)
        term_dataset[term["id"]] = ds
        table_term.setdefault(table_id, term["id"])

    groups = sem.get("sql_attributes") or {}
    for g in SQL_GROUPS:
        for a in groups.get(g) or []:
            ds = term_dataset.get(a.get("term_id"))
            if not ds:
                model["notes"].append(_t(f"SQL 속성 {a.get('name')!r} 의 용어가 없어 건너뛰었습니다.",
                                         f"Skipped SQL attribute {a.get('name')!r}: its term is missing."))
                continue
            sql = str(a.get("sql") or "")
            got = sql_expression(sql)
            ds["fields"].append({
                "name": _unique(snake(str(a.get("name") or a["id"])), {f["name"] for f in ds["fields"]}),
                "column": None, "expressions": [{"dialect": "ANSI_SQL", "expression": got[0]}] if got else [],
                "datatype": "Boolean" if got and got[1] is None else None,
                "description": str(a.get("description") or ""), "synonyms": [], "examples": [], "instructions": "",
                "label": "", "is_time": False, "certified": None, "sql": sql, "sql_source": g, "ext": {},
            })
    for a in sem.get("custom_analyses") or []:
        refs = []
        for cid in a.get("sql_column_is") or []:
            tid = columns.get(cid, {}).get("table")
            ds = term_dataset.get(table_term.get(tid, ""))
            if ds and ds["name"] not in refs:
                refs.append(ds["name"])
        sql = str(a.get("sql") or "")
        got = sql_expression(sql)
        model["metrics"].append({
            "name": snake(str(a.get("name") or a["id"])), "scope": "model",
            "expressions": [{"dialect": "ANSI_SQL", "expression": got[0]}] if got else [],
            "description": str(a.get("description") or ""), "datatype": None, "synonyms": [], "examples": [],
            "certified": None, "sql": sql, "anchor": None, "refs": refs, "ext": {},
        })

    seen: set[tuple] = set()
    rel_names: set[str] = set()

    def add_rel(src_table: str, dst_table: str, pairs: list[tuple[str, str]]) -> None:
        a, b = term_dataset.get(table_term.get(src_table, "")), term_dataset.get(table_term.get(dst_table, ""))
        if not a or not b or not pairs:
            return
        key = (a["name"], b["name"], tuple(sorted(pairs)))
        if key in seen:
            return
        seen.add(key)
        name = _unique(f"{a['name']}_{'_'.join(p[0] for p in pairs)}_to_{b['name']}", rel_names)
        model["relationships"].append({"name": name, "from": a["name"], "to": b["name"],
                                       "from_columns": [p[0] for p in pairs], "to_columns": [p[1] for p in pairs],
                                       "description": "", "studio_name": None})

    for j in data.get("joins") or []:
        pairs = [(str(p.get("source")), str(p.get("target"))) for p in j.get("join_columns") or []
                 if p.get("source") and p.get("target")]
        add_rel(j["source_table_id"], j["target_table_id"], pairs)
    grouped: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for fk in data.get("foreign_keys") or []:
        s, t = columns.get(fk["source_column_id"]), columns.get(fk["target_column_id"])
        if s and t:
            grouped.setdefault((s["table"], t["table"]), []).append((s["name"], t["name"]))
    for (st, tt), pairs in grouped.items():
        covered = any(k[0] == term_dataset.get(table_term.get(st, ""), {}).get("name")
                      and k[1] == term_dataset.get(table_term.get(tt, ""), {}).get("name")
                      and set(k[2]) >= set(pairs) for k in seen)
        if not covered:
            add_rel(st, tt, pairs)
    for sf in sem.get("semantic_fks") or []:
        owner, s = attr_owner.get(sf["column_attribute_id"]), columns.get(sf["column_id"])
        if not owner or not s:
            continue
        target = term_dataset.get(owner[0])
        dst_table = next((tid for tid, term_id in table_term.items() if term_id == owner[0]), None)
        if target and dst_table and not any(k[0] == term_dataset.get(table_term.get(s["table"], ""), {}).get("name")
                                             and k[1] == target["name"] and (s["name"], owner[1]) in k[2] for k in seen):
            add_rel(s["table"], dst_table, [(s["name"], owner[1])])
    if doc.get("zones"):
        model["notes"].append(_t("zones(접근 구역)는 Studio 에 해당하는 개념이 없어 가져오지 않았습니다.",
                                 "zones were not imported: Studio has no matching concept."))
    return model


# ---------------------------------------------------------------------------
# import — neutral model → Studio (through an adapter)
# ---------------------------------------------------------------------------

def _resolve_table(adapter: Any, src: dict[str, Any]) -> tuple[str, str, str] | None:
    """Find the dataset's table in our data fabric: datasource named like its database or schema, else a unique table."""
    if src.get("query") or not src.get("table"):
        return None
    datasources = adapter.fabric_datasources()
    if not datasources:
        return None
    lower = {d.lower(): d for d in datasources}
    want = str(src["table"]).lower()
    for cand in (src.get("database"), src.get("schema")):
        ds = lower.get(str(cand or "").lower())
        if ds:
            hit = next((t for t in adapter.fabric_tables(ds) if t.lower() == want), None)
            if hit:
                return ds, hit, "name"
    hits = [(d, t) for d in datasources for t in adapter.fabric_tables(d) if t.lower() == want]
    if len(hits) == 1:
        return hits[0][0], hits[0][1], "table"
    return None


def _merge_props(existing: list[dict], incoming: list[dict]) -> list[dict]:
    by_name = {str(p.get("name")): dict(p) for p in existing if isinstance(p, dict) and p.get("name")}
    order = [str(p.get("name")) for p in existing if isinstance(p, dict) and p.get("name")]
    for p in incoming:
        n = str(p["name"])
        if n in by_name:
            by_name[n].update(p)
        else:
            by_name[n] = dict(p)
            order.append(n)
    return [by_name[n] for n in order]


def _fk_ref(from_table: str, from_cols: list[str], to_table: str, to_cols: list[str]) -> str:
    # provenance.foreign_key_ref's shape; several columns of one key are joined with a comma
    return f"{from_table}.{','.join(from_cols)}->{to_table}.{','.join(to_cols)}"


def parse_fk_ref(ref: str) -> tuple[list[str], list[str]] | None:
    m = re.fullmatch(r"(?s)(?P<a>.+)->(?P<b>.+)", str(ref or "").strip())
    if not m or "." not in m.group("a") or "." not in m.group("b"):
        return None
    a = m.group("a").rsplit(".", 1)[1].split(",")
    b = m.group("b").rsplit(".", 1)[1].split(",")
    a, b = [x.strip() for x in a if x.strip()], [x.strip() for x in b if x.strip()]
    return (a, b) if a and len(a) == len(b) else None


def import_yaml(text: str, schema_name: str = "", mode: str = "merge", adapter: Any = None,
                file_name: str = "") -> dict[str, Any]:
    """Apply an Ossie (or NVIDIA native) document to a Studio schema. Returns the report (never raises)."""
    adapter = adapter or StudioAdapter()
    report: dict[str, Any] = {"ok": False, "op": "import", "schema": schema_name, "mode": mode, "file": file_name,
                              "format": None, "counts": {}, "bound": [], "unbound": [], "behaviors": [],
                              "relationships": [], "suggestions": [], "notes": [], "dropped": [], "errors": [],
                              "warnings": []}
    try:
        if mode not in ("merge", "new"):
            raise InterchangeError(f"mode must be 'merge' or 'new', not {mode!r}")
        fmt, model, warnings = read_document(text)
        report["format"], report["warnings"] = fmt, warnings
        _apply(model, adapter, schema_name or model["name"], mode, file_name, report)
        report["ok"] = True
    except InterchangeError as exc:
        report["errors"] = [str(exc)] + exc.errors
    report["text"] = import_text(report)
    return report


def _apply(model: dict, adapter: Any, target: str, mode: str, file_name: str, report: dict) -> None:
    caps = adapter.caps()
    report["schema"] = target
    existing = adapter.get_schema(target)
    if mode == "new" and existing:
        raise InterchangeError(_t(f"스키마 {target!r} 가 이미 있습니다. 합치기로 가져오거나 다른 이름을 고르세요.",
                                  f"Schema {target!r} already exists. Import by merging, or choose another name."))
    created = existing is None
    if created:
        existing = adapter.create_schema(target, model["description"], model["instructions"], model["examples"])
    sid = existing["id"]
    gq = list(dict.fromkeys(list(existing.get("golden_questions") or []) + model["examples"]))
    gc = list(dict.fromkeys(list(existing.get("golden_commands") or []) + list(model["ext"].get("golden_commands") or [])))
    adapter.update_brief(sid, existing.get("intent") or model["instructions"], gq, gc)
    report["created"] = created
    origin = f"ossie:{file_name or model['name']}"
    counts = {"classes_new": 0, "classes_updated": 0, "properties": 0, "behaviors": 0, "relationships": 0}
    have = {c["class_name"]: c for c in existing.get("classes") or []}
    placed: dict[str, dict] = {}  # dataset name → {class, table, bound, columns}

    for ds in model["datasets"]:
        cls = ds["class_name"]
        old = have.get(cls)
        counts["classes_updated" if old else "classes_new"] += 1
        src = ds["source"]
        props = []
        for f in ds["fields"]:
            if not f["column"]:
                continue
            p: dict[str, Any] = {"name": f["name"], "type": studio_type(f["datatype"], f["is_time"]),
                                 "description": f["description"]}
            if f["column"] != f["name"]:
                p["source_column"] = f["column"]
            if f["datatype"]:
                p["datatype"] = f["datatype"]
            if f["column"] in ds["primary_key"]:
                p["key"] = True
            if [f["column"]] in ds["unique_keys"]:
                p["unique"] = True
            if f["synonyms"]:
                p["synonyms"] = f["synonyms"]
            if f["certified"] is not None:
                p["certified"] = bool(f["certified"])
            if f["is_time"]:
                p["is_time"] = True
            if f["label"]:
                p["label"] = f["label"]
            props.append(p)
        counts["properties"] += len(props)
        merged = _merge_props(old.get("properties") or [] if old else [], props)
        synonyms = list(dict.fromkeys(list((old or {}).get("synonyms") or []) + ds["synonyms"]))
        description = ds["description"] or ds["instructions"]
        stored = adapter.upsert_class(sid, cls, description, merged, synonyms or None, ds["certified"])
        if synonyms and "synonyms" not in stored:
            report["dropped"].append(_t(f"{cls}: 클래스 동의어 {synonyms} — 이 Studio 에는 저장할 칸이 없습니다",
                                        f"{cls}: class synonyms {synonyms} — this Studio has no field for them"))
        if ds["certified"] is not None and "certified" not in stored:
            report["dropped"].append(_t(f"{cls}: 클래스 인증 표시 — 이 Studio 에는 저장할 칸이 없습니다",
                                        f"{cls}: class certification — this Studio has no field for it"))
        adapter.record_origin(sid, "class", cls, "document", f"{origin}#{src['raw']}")

        where = None if old and old.get("binding_kind", "materialized") != "virtual" else _resolve_table(adapter, src)
        info = {"class": cls, "table": src["table"], "bound": None, "columns": {f["column"] for f in ds["fields"] if f["column"]}}
        if where:
            dsrc, table, how = where
            known = {c["name"] for c in adapter.fabric_columns(dsrc, table)}
            mapped = [p for p in merged if (p.get("source_column") or p["name"]) in known] if known else \
                [p for p in merged if any(f["name"] == p["name"] and f["column"] for f in ds["fields"])]
            column_map = [{"property": p["name"], "column": p.get("source_column") or p["name"],
                           "type": p.get("type", "string"), "description": p.get("description", "")} for p in mapped]
            keys = [k for k in ds["primary_key"] if not known or k in known]
            result = adapter.bind_class(target, cls, dsrc, table, "", column_map, keys) if column_map else \
                {"error": _t("패브릭 표와 맞는 열이 없습니다", "no column matches the fabric table")}
            if result.get("error"):
                report["unbound"].append(f"{cls} ← {src['raw']}: {result['error']}")
            else:
                for p in merged:
                    if p in mapped:  # as Studio's own binding writes them (tools._properties_from_column_map)
                        p["source_column"] = p.get("source_column") or p["name"]
                        p["virtual"] = True
                adapter.upsert_class(sid, cls, description, merged, synonyms or None, ds["certified"])
                info["bound"] = (dsrc, table)
                missing = sorted({p["name"] for p in merged if p not in mapped and
                                  any(f["name"] == p["name"] for f in ds["fields"])})
                report["bound"].append(f"{cls} → {dsrc}.{table}" + (
                    _t(f" (패브릭 표에 없는 열 → 속성만: {', '.join(missing)})",
                       f" (columns not in the fabric table → property only: {', '.join(missing)})") if missing else ""))
        elif old and old.get("binding_kind", "materialized") != "virtual":
            report["unbound"].append(_t(f"{cls} ← {src['raw']}: 기존 그래프 클래스라 바인딩하지 않았습니다 (인스턴스 보존)",
                                        f"{cls} ← {src['raw']}: existing graph class, not bound (instances kept)"))
        else:
            why = adapter.fabric_error or _t("데이터 패브릭에 이 표가 없습니다", "this table is not in the data fabric")
            report["unbound"].append(_t(f"{cls} ← {src['raw']}: {why} — 속성으로만 만들었습니다",
                                        f"{cls} ← {src['raw']}: {why} — created as properties only"))
        placed[ds["name"]] = info

        for f in ds["fields"]:
            if not f["column"]:
                _put_behavior(adapter, sid, cls, ds, f, "field", None, bool(info["bound"]), report, caps)
        for m in ds["metrics"]:
            _put_behavior(adapter, sid, cls, ds, m, "metric", "dataset", bool(info["bound"]), report, caps)

    by_ds = {d["name"]: d for d in model["datasets"]}
    for m in model["metrics"]:
        anchor_name = m.get("anchor")
        ds = next((d for d in model["datasets"] if d["class_name"] == anchor_name), None) or \
            (by_ds.get(m["refs"][0]) if m["refs"] else None) or (model["datasets"][0] if model["datasets"] else None)
        if not ds:
            report["dropped"].append(_t(f"지표 {m['name']}: 붙일 클래스가 없습니다", f"metric {m['name']}: no class to attach it to"))
            continue
        _put_behavior(adapter, sid, ds["class_name"], ds, m, "metric", "model", False, report, caps)
    counts["behaviors"] = len(report["behaviors"])

    graphs = None
    for r in model["relationships"]:
        a, b = by_ds.get(r["from"]), by_ds.get(r["to"])
        if not a or not b:
            continue
        name = r.get("studio_name") or r["name"]
        adapter.add_relationship(sid, name, a["class_name"], b["class_name"], r["description"])
        adapter.record_origin(sid, "relationship", f"{name}:{a['class_name']}:{b['class_name']}", "foreign_key",
                              _fk_ref(a["source"]["table"] or a["name"], r["from_columns"],
                                      b["source"]["table"] or b["name"], r["to_columns"]))
        counts["relationships"] += 1
        report["relationships"].append(f"{name}: {a['class_name']}({', '.join(r['from_columns'])}) → "
                                       f"{b['class_name']}({', '.join(r['to_columns'])})")
        pa, pb = placed.get(a["name"], {}).get("bound"), placed.get(b["name"], {}).get("bound")
        if pa and pb:
            if len(r["from_columns"]) != 1:
                report["notes"].append(_t(f"{name}: 여러 열 키라 가상 관계로 옮길 수 없습니다 (가상 관계는 열 하나로 잇습니다)",
                                          f"{name}: a composite key cannot become a virtual relationship (they join on one column)"))
                continue
            if graphs is None:
                graphs = _fabric_layout(adapter)
            report["suggestions"].extend(_virtual_rel_statements(graphs, name, a, pa, r["from_columns"][0],
                                                                 b, pb, r["to_columns"][0]))
    report["counts"] = counts
    report["suggestions"] = list(dict.fromkeys(report["suggestions"]))
    if model.get("nvidia_snapshot"):
        report["notes"].append(_t("NVIDIA 원본 사본(NVIDIA_AUTO_ONTOLOGY 확장)은 읽지 않았습니다 — Ossie 본문이 기준입니다.",
                                  "The NVIDIA native snapshot (NVIDIA_AUTO_ONTOLOGY extension) was not read — the Ossie body is authoritative."))
    if model["ext"].get("published_at"):
        report["notes"].append(_t("원본은 발행된 상태였지만 가져온 결과는 발행하지 않았습니다.",
                                  "The source was published; the imported result is not."))
    report["notes"].extend(model.get("notes") or [])


def _put_behavior(adapter: Any, sid: str, cls: str, ds: dict, item: dict, kind: str, scope: str | None,
                  bound: bool, report: dict, caps: set[str]) -> None:
    """A computed field / SQL attribute / metric → a reference-only SQL behavior on the class.

    Re-importing the same file updates the behavior that came from the same Ossie item (its meta line
    names it) instead of adding a second one.
    """
    mine = [b for b in adapter.list_behaviors(sid) if b.get("class_name") == cls]
    same = next((b["behavior_name"] for b in mine
                 if (parse_reference_sql(b.get("sql_template")) or {}).get("name") == item["name"]
                 and (parse_reference_sql(b.get("sql_template")) or {}).get("kind") == kind), None)
    name = same or _unique(behavior_ident(item["name"]), {b.get("behavior_name") for b in mine})
    exprs = item.get("expressions") or []
    meta: dict[str, Any] = {"kind": kind, "name": item["name"]}
    if scope:
        meta["scope"] = scope
    if exprs:
        meta["expressions"] = exprs
    if item.get("sql_source"):
        meta["sql_source"] = item["sql_source"]
    # what this Studio cannot store on a behavior rides on the meta line, so an export still has it
    if item.get("certified") is not None and "behavior.certified" not in caps:
        meta["certified"] = bool(item["certified"])
    if item.get("synonyms") and "behavior.synonyms" not in caps:
        meta["synonyms"] = item["synonyms"]
    expr = _pick(exprs)
    src = ds["source"]["raw"]
    body = item.get("sql") or (f"SELECT {expr} AS {_q(item['name'])} FROM {src}" if expr and kind == "field"
                               else f"SELECT {expr}" if expr else "")
    what = f"{'Ossie ' + ('field' if kind == 'field' else 'metric')} {ds['name']}.{item['name']}"
    behavior: dict[str, Any] = {
        "behavior_name": name, "description": item.get("description") or "",
        "sql_template": reference_sql(meta, body, what),
        "output_columns": [{"name": item["name"], "type": studio_type(item.get("datatype")),
                            **({"datatype": item["datatype"]} if item.get("datatype") else {})}],
        "golden_question": (item.get("examples") or [""])[0],
    }
    if item.get("synonyms"):
        behavior["synonyms"] = item["synonyms"]
    if item.get("certified") is not None:
        behavior["certified"] = bool(item["certified"])
    adapter.upsert_behavior(sid, cls, behavior)
    if not body:
        report["notes"].append(_t(f"{cls}.{name}: 식이 없어 설명만 남겼습니다", f"{cls}.{name}: no expression, kept the description only"))
    # arithmetic over the row's own columns could be a Cypher behavior over the bound virtual node — reported only
    simple = bound and kind == "field" and bool(expr) and \
        re.fullmatch(r"[A-Za-z0-9_\s.+\-*/()\"]+", expr) is not None
    tag = _t(" · 가상 노드 위 Cypher 로 옮길 수 있어 보임(옮기지 않음)", " · looks translatable to Cypher over the virtual node (not translated)") \
        if simple else ""
    report["behaviors"].append(f"{cls}.{name} ({'SQL ' + kind}){tag}")


def _fabric_layout(adapter: Any) -> dict[str, Any]:
    nodes = adapter.fabric_virtual_nodes()
    return {"by_source": {str(n.get("source")): n for n in nodes}, "graphs": adapter.fabric_graphs(),
            "studio_graph": adapter.graph}


def _virtual_rel_statements(layout: dict, name: str, a: dict, pa: tuple, col_a: str, b: dict, pb: tuple,
                            col_b: str) -> list[str]:
    na, nb = layout["by_source"].get(f"{pa[0]}.{pa[1]}"), layout["by_source"].get(f"{pb[0]}.{pb[1]}")
    graph = (na or nb or {}).get("graph") or next(
        (g for g in layout["graphs"] if g != layout["studio_graph"]), None) or "fabric"
    out = []
    if graph not in layout["graphs"]:
        out.append(f"CREATE GRAPH {graph}")
    labels = []
    for node, ds, (dsrc, table) in ((na, a, pa), (nb, b, pb)):
        if node:
            labels.append(node.get("node"))
            continue
        label = ds["class_name"] if _IDENT.match(ds["class_name"]) else pascal(snake(table))
        key = (ds["primary_key"] or [col_a if ds is a else col_b])[0]
        out.append(f"CREATE VIRTUAL NODE {label} IN {graph} FROM {dsrc}.{table} KEY {key}")
        labels.append(label)
    rel = name if _IDENT.match(name) else snake(name).upper()
    out.append(f"CREATE VIRTUAL RELATIONSHIP {rel} IN {graph} FROM {labels[0]}({col_a}) TO {labels[1]}({col_b})")
    return out


# ---------------------------------------------------------------------------
# export — Studio → Apache Ossie
# ---------------------------------------------------------------------------

def export_schema(schema_name: str, adapter: Any = None) -> str:
    """The schema as Apache Ossie YAML. Raises InterchangeError when it cannot be written validly."""
    doc, report = export_document(schema_name, adapter or StudioAdapter())
    if report["errors"]:
        raise InterchangeError(_t("내보낸 문서가 Ossie 규칙에 맞지 않아 쓰지 않았습니다.",
                                  "The exported document breaks the Ossie rules, so it was not written."),
                               report["errors"])
    return dump_yaml(doc)


def dump_yaml(doc: dict[str, Any]) -> str:
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, default_flow_style=False, width=100)


def export_document(schema_name: str, adapter: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    report: dict[str, Any] = {"ok": False, "op": "export", "schema": schema_name, "counts": {}, "sources": {},
                              "inferred": [], "ext_only": [], "notes": [], "errors": [], "warnings": []}
    schema = adapter.get_schema(schema_name)
    if not schema:
        raise InterchangeError(_t(f"스키마 {schema_name!r} 를 찾지 못했습니다.", f"Schema {schema_name!r} was not found."))
    sid = schema["id"]
    bindings = {b["class_name"]: b for b in adapter.list_bindings(sid)}
    behaviors: dict[str, list[dict]] = {}
    for b in adapter.list_behaviors(sid):
        behaviors.setdefault(b["class_name"], []).append(b)
    origins = {(o["element_kind"], o["element_key"]): o for o in adapter.origins(sid)}
    nodes = None

    datasets, metrics = [], []
    ds_taken: set[str] = set()
    ds_of: dict[str, dict] = {}       # class → dataset
    col_field: dict[str, dict[str, str]] = {}  # class → column → field name
    counts = {"datasets": 0, "fields": 0, "computed_fields": 0, "metrics": 0, "relationships": 0}
    sources = {"binding": 0, "virtual_node": 0, "import": 0, "graph": 0}

    for cls in schema.get("classes") or []:
        name = cls["class_name"]
        props = [p for p in cls.get("properties") or [] if isinstance(p, dict) and p.get("name")]
        binding = bindings.get(name)
        ext: dict[str, Any] = {}
        if pascal(snake(name)) != name:
            ext["class_name"] = name
        prop_col = {}
        origin = origins.get(("class", name))
        imported = str(origin.get("evidence_ref") or "") if origin else ""
        src = parse_source(imported.rsplit("#", 1)[1]) if "#" in imported else None
        if src and not (src["database"] and src["schema"] and src["table"]):
            src = None
        if binding:
            prop_col = {str(m.get("property") or m.get("column")): str(m.get("column")) for m in binding.get("column_map") or []}
            dsrc = binding["datasource"]
            # the name the other side knows, when the import recorded one for this very table
            same = src and str(src["table"]).lower() == str(binding["table_name"]).lower() and \
                dsrc.lower() in (str(src["database"]).lower(), str(src["schema"]).lower())
            source = src["raw"] if same else f"{dsrc}.{binding.get('source_schema') or dsrc}.{binding['table_name']}"
            sources["binding"] += 1
            extra = {k: binding.get(k) for k in ("base_conditions", "extra_tables") if binding.get(k)}
            if binding.get("label_property"):
                extra["label_property"] = binding["label_property"]
            if extra:
                ext["binding"] = extra
        else:
            if src:
                source = src["raw"]
                sources["import"] += 1
            else:
                if nodes is None:
                    nodes = adapter.fabric_virtual_nodes()
                node = next((n for n in nodes if n.get("node") == name), None)
                if node and "." in str(node.get("source")):
                    dsrc, table = str(node["source"]).split(".", 1)
                    source = f"{dsrc}.{dsrc}.{table}"
                    sources["virtual_node"] += 1
                    ext["virtual_node"] = {"node": node.get("node"), "graph": node.get("graph")}
                else:
                    source = f"ontological.{adapter.graph}.{snake(name)}"
                    sources["graph"] += 1
                    ext["graph_class"] = True
                    report["notes"].append(_t(f"{name}: 원천 표가 없는 그래프 클래스 — source 를 {source} 로 적었습니다",
                                              f"{name}: graph class without a source table — wrote source {source}"))
        dname = _unique(snake(name), ds_taken)
        ds: dict[str, Any] = {"name": dname, "source": source}
        if cls.get("description"):
            ds["description"] = cls["description"]
        ai = _ai_out(synonyms=cls.get("synonyms"))
        if ai:
            ds["ai_context"] = ai
        if cls.get("certified") is not None:
            ext["certified"] = bool(cls["certified"])

        fields, ftaken, cmap = [], set(), {}
        quoted = [str(p["name"]) for p in props
                  if not _IDENT.match(prop_col.get(p["name"]) or str(p.get("source_column") or p["name"]))]
        if quoted:
            report["notes"].append(_t(
                f"{name}: 영문 식별자가 아닌 열 {', '.join(quoted)} 은 따옴표로 감쌌습니다 — NVIDIA 는 이를 계산 필드로 읽습니다",
                f"{name}: non-identifier columns {', '.join(quoted)} are double-quoted — NVIDIA reads them as computed fields"))
        for p in props:
            col = prop_col.get(p["name"]) or str(p.get("source_column") or p["name"])
            fname = _unique(str(p["name"]), ftaken)
            cmap.setdefault(col, fname)
            f: dict[str, Any] = {"name": fname, "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": _q(col)}]}}
            dt = p.get("datatype") if p.get("datatype") in DATATYPES else _STUDIO_TO_OSSIE.get(str(p.get("type") or ""))
            fext: dict[str, Any] = {}
            if not dt and p.get("type") == "list":
                dt, fext["type"] = "Opaque", "list"
            if dt:
                f["datatype"] = dt
            if p.get("is_time"):
                f["dimension"] = {"is_time": True}
            if p.get("label"):
                f["label"] = str(p["label"])
            if p.get("description"):
                f["description"] = str(p["description"])
            fai = _ai_out(synonyms=p.get("synonyms") or p.get("aliases"))
            if fai:
                f["ai_context"] = fai
            if p.get("certified") is not None:
                fext["certified"] = bool(p["certified"])
            if p.get("pii"):
                fext["pii"] = True
            if fext:
                f["custom_extensions"] = [make_ext(fext)]
            fields.append(f)
        pk = [cmap.get(prop_col.get(p["name"]) or str(p.get("source_column") or p["name"]), p["name"])
              for p in props if p.get("key")]
        if not pk and binding:
            pk = [cmap.get(str(k), str(k)) for k in binding.get("key_columns") or []]
        if pk:
            ds["primary_key"] = pk
        uk = [[p["name"]] for p in props if p.get("unique") and not p.get("key")]
        if uk:
            ds["unique_keys"] = uk

        ds_metrics, ext_behaviors = [], []
        for b in behaviors.get(name, []):
            out = _behavior_out(b)
            if out is None:
                ext_behaviors.append(_behavior_ext(b))
                report["ext_only"].append(f"{name}.{b['behavior_name']}")
                continue
            kind, scope, item = out
            if kind == "field":
                item["name"] = _unique(item["name"], ftaken)
                fields.append(item)
                counts["computed_fields"] += 1
            elif scope == "dataset":
                item["name"] = _unique(item["name"], ftaken)
                ds_metrics.append(item)
                counts["metrics"] += 1
            else:
                metrics.append(item)
                counts["metrics"] += 1
        if fields:
            ds["fields"] = fields
        if ds_metrics:
            ds["metrics"] = ds_metrics
        if ext_behaviors:
            ext["behaviors"] = ext_behaviors
        if ext:
            ds["custom_extensions"] = [make_ext(ext)]
        counts["fields"] += len(props)
        datasets.append(ds)
        ds_of[name] = ds
        col_field[name] = cmap
    counts["datasets"] = len(datasets)

    m_taken: set[str] = set()
    for m in metrics:
        orig = m["name"]
        m["name"] = _unique(orig, m_taken)
        if m["name"] != orig:
            report["notes"].append(f"metric {orig!r} → {m['name']!r}")

    relationships, ext_rels = [], []
    r_taken: set[str] = set()
    vrels = None
    for r in schema.get("relationships") or []:
        a, b = ds_of.get(r["from_class"]), ds_of.get(r["to_class"])
        if not a or not b:
            continue
        cols, how = None, ""
        origin = origins.get(("relationship", f"{r['name']}:{r['from_class']}:{r['to_class']}"))
        if origin:
            cols, how = parse_fk_ref(origin.get("evidence_ref") or ""), "provenance"
        if not cols:
            if vrels is None:
                vrels = adapter.fabric_virtual_relationships()
            v = next((v for v in vrels if v.get("relationship") == r["name"]
                      and str(v.get("from", "")).split(".")[0] == r["from_class"]
                      and str(v.get("to", "")).split(".")[0] == r["to_class"]), None)
            if v and "." in str(v.get("from")) and "." in str(v.get("to")):
                cols, how = ([str(v["from"]).split(".", 1)[1]], [str(v["to"]).split(".", 1)[1]]), "virtual_relationship"
        if not cols:
            to_keys = [p["name"] for p in _class_props(schema, r["to_class"]) if p.get("key")]
            from_names = {p["name"] for p in _class_props(schema, r["from_class"])}
            if len(to_keys) == 1 and to_keys[0] in from_names:
                cols, how = ([to_keys[0]], [to_keys[0]]), "same_name"
                report["inferred"].append(f"{r['name']}: {r['from_class']}.{to_keys[0]} → {r['to_class']}.{to_keys[0]}")
        if not cols:
            ext_rels.append({"name": r["name"], "from": r["from_class"], "to": r["to_class"],
                             **({"description": r["description"]} if r.get("description") else {})})
            report["ext_only"].append(f"{r['name']} ({r['from_class']} → {r['to_class']})")
            continue
        fcols = [_field_for(a, col_field[r["from_class"]], c) for c in cols[0]]
        tcols = [_field_for(b, col_field[r["to_class"]], c) for c in cols[1]]
        rel: dict[str, Any] = {"name": _unique(r["name"], r_taken), "from": a["name"], "to": b["name"],
                               "from_columns": fcols, "to_columns": tcols}
        ai = _ai_out(instructions=str(r.get("description") or ""))
        if ai:
            rel["ai_context"] = ai
        if rel["name"] != r["name"]:
            rel["custom_extensions"] = [make_ext({"name": r["name"]})]
        relationships.append(rel)
        counts["relationships"] += 1
        report.setdefault("relationship_columns", {})[r["name"]] = how

    doc: dict[str, Any] = {"version": OSSIE_VERSION, "name": schema["name"]}
    if schema.get("description"):
        doc["description"] = schema["description"]
    ai = _ai_out(instructions=schema.get("intent") or "", examples=schema.get("golden_questions"))
    if ai:
        doc["ai_context"] = ai
    doc["datasets"] = datasets
    if relationships:
        doc["relationships"] = relationships
    if metrics:
        doc["metrics"] = metrics
    root_ext: dict[str, Any] = {}
    if schema.get("golden_commands"):
        root_ext["golden_commands"] = list(schema["golden_commands"])
    published = adapter.published_at(sid)
    if published:
        root_ext["published_at"] = published
    if ext_rels:
        root_ext["relationships"] = ext_rels
    if root_ext:
        doc["custom_extensions"] = [make_ext(root_ext)]
    if not datasets:
        report["errors"].append(_t("클래스가 없는 스키마는 내보낼 수 없습니다 (Ossie 는 dataset 이 하나 이상 필요).",
                                   "A schema without classes cannot be exported (Ossie needs at least one dataset)."))
    else:
        errors, warnings = validate_ossie(doc)
        report["errors"].extend(errors)
        report["warnings"].extend(warnings)
    report["counts"], report["sources"] = counts, sources
    report["ok"] = not report["errors"]
    report["text"] = export_text(report)
    return doc, report


def _class_props(schema: dict, class_name: str) -> list[dict]:
    cls = next((c for c in schema.get("classes") or [] if c["class_name"] == class_name), {})
    return [p for p in cls.get("properties") or [] if isinstance(p, dict) and p.get("name")]


def _field_for(ds: dict, cmap: dict[str, str], column: str) -> str:
    """The field reading `column`; one is added (marked key_column) when no field exposes it."""
    if column in cmap:
        return cmap[column]
    if any(f["name"] == column for f in ds.get("fields") or []):
        return column
    ds.setdefault("fields", []).append({
        "name": column, "expression": {"dialects": [{"dialect": "ANSI_SQL", "expression": _q(column)}]},
        "custom_extensions": [make_ext({"entity": "key_column"})]})
    cmap[column] = column
    return column


def _behavior_out(b: dict) -> tuple[str, str | None, dict] | None:
    """A Studio behavior as an Ossie field / metric, or None when Ossie cannot hold it (→ x-ontological)."""
    if b.get("cypher_template") or str(b.get("behavior_type") or "sql") != "sql":
        return None
    sql = str(b.get("sql_template") or "")
    meta = parse_reference_sql(sql)
    outs = b.get("output_columns") if isinstance(b.get("output_columns"), list) else []
    out0 = outs[0] if len(outs) == 1 and isinstance(outs[0], dict) else {}
    if meta and meta.get("expressions"):
        kind, scope = ("field", None) if meta.get("kind") == "field" else ("metric", meta.get("scope") or "model")
        exprs = [e for e in meta["expressions"] if e.get("dialect") in DIALECTS]
        name = str(meta.get("name") or out0.get("name") or b["behavior_name"])
    else:
        if b.get("parameters"):
            return None
        got = sql_expression(sql)
        if not got:
            return None
        kind, scope = ("metric", (meta or {}).get("scope") or "model") if (meta or {}).get("kind") == "metric" else ("field", None)
        exprs = [{"dialect": "ANSI_SQL", "expression": got[0]}]
        name = str((meta or {}).get("name") or out0.get("name") or got[1] or b["behavior_name"])
    if not exprs:
        return None
    item: dict[str, Any] = {"name": name, "expression": {"dialects": exprs}}
    dt = out0.get("datatype") if out0.get("datatype") in DATATYPES else None
    if dt:
        item["datatype"] = dt
    if b.get("description"):
        item["description"] = str(b["description"])
    ai = _ai_out(synonyms=b.get("synonyms") or (meta or {}).get("synonyms"),
                 examples=[b["golden_question"]] if b.get("golden_question") else None)
    if ai:
        item["ai_context"] = ai
    ext: dict[str, Any] = {}
    if behavior_ident(name) != b["behavior_name"]:
        ext["behavior_name"] = b["behavior_name"]
    certified = b.get("certified") if b.get("certified") is not None else (meta or {}).get("certified")
    if certified is not None:
        ext["certified"] = bool(certified)
    body = _strip_comments(sql)
    if (meta or {}).get("sql_source") or (body and not (meta or {}).get("expressions")):
        ext["sql"] = body
    if (meta or {}).get("sql_source"):
        ext["sql_source"] = meta["sql_source"]
    if kind == "metric" and scope == "model":
        ext["class_name"] = b["class_name"]
    if ext:
        item["custom_extensions"] = [make_ext(ext)]
    return kind, scope, item


def _behavior_ext(b: dict) -> dict[str, Any]:
    keep = ("behavior_name", "behavior_type", "description", "parameters", "sql_template", "cypher_template",
            "output_columns", "result_kind", "max_rows", "golden_question", "synonyms", "certified")
    return {k: b[k] for k in keep if b.get(k) not in (None, "", [], {})}


# ---------------------------------------------------------------------------
# report text (the app shows it in a message box)
# ---------------------------------------------------------------------------

def _section(lines: list[str], title: str, items: list[str], limit: int = 12) -> None:
    if not items:
        return
    lines.append("")
    lines.append(title)
    lines.extend(f"  • {x}" for x in items[:limit])
    if len(items) > limit:
        lines.append(_t(f"  … 외 {len(items) - limit}개", f"  … and {len(items) - limit} more"))


def import_text(r: dict[str, Any]) -> str:
    if not r.get("ok"):
        lines = [_t("가져오지 못했습니다.", "Import failed.")]
        _section(lines, _t("오류", "Errors"), r.get("errors") or [], 20)
        return "\n".join(lines)
    c = r["counts"]
    fmt = "Apache Ossie" if r["format"] == "ossie" else "NVIDIA Auto Ontology (native)"
    lines = [
        _t(f"{fmt} 의미 모델을 스키마 {r['schema']!r} 에 {'새로 만들어' if r.get('created') else '합쳐'} 넣었습니다.",
           f"Imported the {fmt} semantic model into {'new' if r.get('created') else 'existing'} schema {r['schema']!r}."),
        _t(f"클래스 {c['classes_new'] + c['classes_updated']} (새로 {c['classes_new']} · 갱신 {c['classes_updated']}) · "
           f"속성 {c['properties']} · 관계 {c['relationships']} · 참고용 SQL 행위 {c['behaviors']}",
           f"Classes {c['classes_new'] + c['classes_updated']} (new {c['classes_new']} · updated {c['classes_updated']}) · "
           f"properties {c['properties']} · relationships {c['relationships']} · reference SQL behaviors {c['behaviors']}"),
    ]
    _section(lines, _t("데이터 패브릭에 바인딩", "Bound to the data fabric"), r["bound"])
    _section(lines, _t("바인딩하지 않음", "Not bound"), r["unbound"])
    _section(lines, _t("행위 (SQL 은 데스크톱에서 실행하지 않고 문서로 보관)",
                       "Behaviors (SQL is kept as documentation; not executed on the desktop)"), r["behaviors"])
    _section(lines, _t("제안 — 포털에서 실행하면 패브릭에도 관계가 생깁니다",
                       "Suggested — run in the portal to add the relationship to the fabric"), r["suggestions"], 20)
    _section(lines, _t("담지 못한 것", "Not stored"), r["dropped"])
    _section(lines, _t("참고", "Notes"), r["notes"] + r.get("warnings", []))
    lines.append("")
    lines.append(_t("발행하지 않았습니다. Studio 에서 확인한 뒤 발행하세요 (열린 Studio 탭은 새로 고치면 보입니다).",
                    "Not published. Review it in Studio, then publish (reload open Studio tabs to see it)."))
    return "\n".join(lines)


def export_text(r: dict[str, Any]) -> str:
    if r["errors"]:
        lines = [_t(f"스키마 {r['schema']!r} 를 내보내지 못했습니다.", f"Could not export schema {r['schema']!r}.")]
        _section(lines, _t("Ossie 규칙 위반", "Ossie rule violations"), r["errors"], 20)
        return "\n".join(lines)
    c, s = r["counts"], r["sources"]
    lines = [
        _t(f"스키마 {r['schema']!r} 를 Apache Ossie {OSSIE_VERSION} YAML 로 내보냈습니다.",
           f"Exported schema {r['schema']!r} as Apache Ossie {OSSIE_VERSION} YAML."),
        _t(f"dataset {c['datasets']} · 필드 {c['fields']} · 계산 필드 {c['computed_fields']} · 지표 {c['metrics']} · 관계 {c['relationships']}",
           f"Datasets {c['datasets']} · fields {c['fields']} · computed fields {c['computed_fields']} · metrics {c['metrics']} · relationships {c['relationships']}"),
        _t(f"source: 바인딩 {s['binding']} · 가상 노드 {s['virtual_node']} · 가져올 때 원천 {s['import']} · 그래프 클래스 {s['graph']}",
           f"source: binding {s['binding']} · virtual node {s['virtual_node']} · imported source {s['import']} · graph class {s['graph']}"),
        _t("검사: Ossie 스키마(ossie-schema.json)와 NVIDIA 변환기 입력 규칙 통과",
           "Checked: passes the Ossie schema (ossie-schema.json) and NVIDIA converter input rules"),
    ]
    _section(lines, _t("관계 열을 이름이 같은 키로 추정", "Relationship columns inferred from same-named keys"), r["inferred"])
    _section(lines, _t("Ossie 본문에 담을 수 없어 x-ontological 확장에만 담음 (Cypher·파라미터 행위, 열 모르는 관계)",
                       "Only in the x-ontological extension (Cypher/parameterized behaviors, relationships without known columns)"),
             r["ext_only"])
    _section(lines, _t("참고", "Notes"), r["notes"] + r["warnings"])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# the real Studio — session_store · tools · provenance, and the fabric over Bolt
# ---------------------------------------------------------------------------

class StudioAdapter:
    """Studio's own functions (same interpreter and SESSION_DB_PATH as the backend) and fabric statements over Bolt."""

    def __init__(self) -> None:
        from backend.src.modules.agent_session import session_store as ss  # noqa: PLC0415
        self.ss = ss
        self.graph = os.environ.get("NEO4J_DATABASE") or "ontology"
        self.fabric_error = ""
        self._driver = None
        self._tables: dict[str, list[str]] = {}
        self._cols: dict[tuple[str, str], list[dict]] = {}
        self._caps: set[str] | None = None

    # -- capabilities: what this Studio build can store (patch 0006 adds synonyms/certified/Cypher behaviors)
    def caps(self) -> set[str]:
        if self._caps is None:
            cls = set(inspect.signature(self.ss.add_class_to_schema).parameters)
            beh = set(inspect.signature(self.ss.upsert_class_behavior).parameters)
            self._caps = {f"class.{k}" for k in ("synonyms", "certified") if k in cls} | \
                {f"behavior.{k}" for k in ("synonyms", "certified", "cypher_template") if k in beh}
            # Studio patch 0006 keeps certification in its glossary table, set apart from the definitions
            if hasattr(self.ss, "set_glossary_certification"):
                self._caps |= {"class.certified", "property.certified", "behavior.certified"}
        return self._caps

    def list_schemas(self) -> list[dict]:
        return self.ss.list_schemas()

    def get_schema(self, name: str) -> dict | None:
        return self.ss.get_schema_by_name(name, exact=True)

    def create_schema(self, name: str, description: str, intent: str, golden_questions: list) -> dict:
        return self.ss.create_schema(name, description, intent=intent,
                                     golden_questions=json.dumps(golden_questions, ensure_ascii=False))

    def update_brief(self, schema_id: str, intent: str, golden_questions: list, golden_commands: list) -> None:
        self.ss.update_schema_brief(schema_id, intent, json.dumps(golden_questions, ensure_ascii=False),
                                    json.dumps(golden_commands, ensure_ascii=False))

    def upsert_class(self, schema_id: str, class_name: str, description: str, properties: list,
                     synonyms: list | None, certified: bool | None) -> set[str]:
        extra, stored = {}, set()
        if synonyms is not None and "class.synonyms" in self.caps():
            extra["synonyms"], stored = synonyms, stored | {"synonyms"}
        glossary = hasattr(self.ss, "set_glossary_certification")
        if certified is not None and "class.certified" in self.caps() and not glossary:
            extra["certified"], stored = bool(certified), stored | {"certified"}
        self.ss.add_class_to_schema(schema_id, class_name, description,
                                    json.dumps(properties, ensure_ascii=False), **extra)
        if glossary:
            if certified is not None:
                self._certify(schema_id, "class", self.ss.glossary_key("class", class_name), certified)
                stored |= {"certified"}
            for prop in properties:
                if isinstance(prop, dict) and prop.get("certified") is not None and prop.get("name"):
                    self._certify(schema_id, "property", self.ss.glossary_key("property", class_name, prop["name"]),
                                  prop["certified"])
        return stored

    def _certify(self, schema_id: str, kind: str, key: str, certified: Any) -> None:
        self.ss.set_glossary_certification(schema_id, kind, key, bool(certified), "ossie import")

    def bind_class(self, schema_name: str, class_name: str, datasource: str, table: str, source_schema: str,
                   column_map: list, key_columns: list) -> dict:
        from backend.src.modules.ontology import tools  # noqa: PLC0415
        out = tools.class_bind_datasource(class_name, datasource, table, schema_name=schema_name,
                                          source_schema=source_schema,
                                          column_map=json.dumps(column_map, ensure_ascii=False),
                                          key_columns=json.dumps(key_columns, ensure_ascii=False))
        try:
            return json.loads(out)
        except (TypeError, ValueError):
            return {"error": str(out)[:300]}

    def list_bindings(self, schema_id: str) -> list[dict]:
        return self.ss.list_bindings_for_schema(schema_id)

    def list_behaviors(self, schema_id: str) -> list[dict]:
        return self.ss.list_behaviors_for_schema(schema_id)

    def upsert_behavior(self, schema_id: str, class_name: str, behavior: dict) -> set[str]:
        params = set(inspect.signature(self.ss.upsert_class_behavior).parameters)
        extra = {k: behavior[k] for k in ("synonyms", "certified") if k in behavior and k in params}
        if behavior.get("cypher_template") and "cypher_template" in params:
            extra["cypher_template"], extra["behavior_type"] = behavior["cypher_template"], "cypher"
        glossary = hasattr(self.ss, "set_glossary_certification")
        certified = extra.pop("certified", None) if glossary else None
        self.ss.upsert_class_behavior(
            schema_id, class_name, behavior["behavior_name"], sql_template=behavior["sql_template"],
            description=behavior.get("description", ""), parameters=[], output_columns=behavior.get("output_columns") or [],
            result_kind="rows", max_rows=200, golden_question=behavior.get("golden_question", ""), **extra)
        if glossary and behavior.get("certified") is not None:
            self._certify(schema_id, "behavior", self.ss.glossary_key("behavior", class_name, behavior["behavior_name"]),
                          behavior["certified"])
            extra["certified"] = behavior["certified"]
        return {k for k in extra if k != "behavior_type"}

    def add_relationship(self, schema_id: str, name: str, from_class: str, to_class: str, description: str) -> None:
        self.ss.add_relationship_to_schema(schema_id, name, from_class, to_class, description)

    def record_origin(self, schema_id: str, kind: str, key: str, evidence_kind: str, ref: str) -> None:
        from backend.src.modules.ontology import provenance  # noqa: PLC0415
        try:
            provenance.record(schema_id, kind, key, "catalog_schema", evidence_kind, ref)
        except Exception as exc:  # noqa: BLE001 — provenance is a record, not a reason to fail the import
            print(f"provenance {kind} {key}: {exc}", file=sys.stderr)

    def origins(self, schema_id: str) -> list[dict]:
        return self.ss.list_provenance(schema_id)

    def published_at(self, schema_id: str) -> str | None:
        rows = self._bolt("MATCH (m:_OntologyModel {schema_id: $id}) RETURN m.published_at AS t", id=schema_id)
        t = rows[0].get("t") if rows else None
        if not t:
            return None
        import datetime  # noqa: PLC0415
        return datetime.datetime.fromtimestamp(float(t), datetime.timezone.utc).isoformat(timespec="seconds")

    # -- data fabric: fabric statements over Bolt (no SQL to Ontological's internals)
    def _bolt(self, query: str, **params: Any) -> list[dict]:
        try:
            if self._driver is None:
                from neo4j import GraphDatabase  # noqa: PLC0415
                self._driver = GraphDatabase.driver(os.environ["NEO4J_URI"],
                                                    auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]))
            with self._driver.session(database=self.graph) as s:
                return [r.data() for r in s.run(query, **params)]
        except Exception as exc:  # noqa: BLE001
            if not self.fabric_error:
                self.fabric_error = _t(f"데이터 패브릭에 연결하지 못했습니다 ({type(exc).__name__})",
                                       f"could not reach the data fabric ({type(exc).__name__})")
            print(f"fabric: {query.split(' IN ')[0][:60]}: {exc}", file=sys.stderr)
            return []

    def fabric_datasources(self) -> list[str]:
        if "" not in self._tables:
            self._tables[""] = [str(d["name"]) for d in self._bolt("SHOW DATASOURCES") if d.get("name")]
        return self._tables[""]

    def fabric_tables(self, datasource: str) -> list[str]:
        if not _IDENT.match(datasource):
            return []
        if datasource not in self._tables:
            rows = self._bolt(f"SHOW TABLES FROM {datasource}")
            self._tables[datasource] = [str(t["table"]).split(".", 1)[-1] for t in rows if t.get("table")]
        return self._tables[datasource]

    def fabric_columns(self, datasource: str, table: str) -> list[dict]:
        if not (_IDENT.match(datasource) and _IDENT.match(table)):
            return []
        key = (datasource, table)
        if key not in self._cols:
            err = self.fabric_error
            rows = self._bolt(f"SHOW COLUMNS FROM {datasource}.{table}")
            self.fabric_error = err  # SHOW COLUMNS is this package's addition; without it the binding just goes unverified
            self._cols[key] = [{"name": str(c.get("column")), "type": str(c.get("type") or ""), "key": bool(c.get("key"))}
                               for c in rows if c.get("column")]
        return self._cols[key]

    def fabric_graphs(self) -> list[str]:
        return [str(g["graph"]) for g in self._bolt("SHOW GRAPHS") if g.get("graph")]

    def fabric_virtual_nodes(self) -> list[dict]:
        out = []
        for g in self.fabric_graphs():
            if _IDENT.match(g):
                out += [{**n, "graph": g} for n in self._bolt(f"SHOW VIRTUAL NODES IN {g}")]
        return out

    def fabric_virtual_relationships(self) -> list[dict]:
        out = []
        for g in self.fabric_graphs():
            if _IDENT.match(g):
                out += [{**r, "graph": g} for r in self._bolt(f"SHOW VIRTUAL RELATIONSHIPS IN {g}")]
        return out

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()


# ---------------------------------------------------------------------------
# the app's entry point: stdin JSON → stdout JSON (one line)
# ---------------------------------------------------------------------------

def inspect_yaml(text: str, adapter: Any) -> dict[str, Any]:
    names = [s["name"] for s in adapter.list_schemas()]
    try:
        fmt, model, warnings = read_document(text)
    except InterchangeError as exc:
        return {"ok": False, "errors": [str(exc)] + exc.errors, "schemas": names}
    base = model["name"] or "ossie"
    new, n = base, 2
    while new in names:
        new, n = f"{base} ({n})", n + 1
    return {"ok": True, "format": fmt, "model_name": model["name"], "datasets": len(model["datasets"]),
            "relationships": len(model["relationships"]), "metrics": len(model["metrics"]),
            "suggested_new": new, "schemas": names, "warnings": warnings}


def handle(req: dict[str, Any], adapter: Any) -> dict[str, Any]:
    op = req.get("op")
    if op == "list":
        return {"ok": True, "schemas": [{"name": s["name"], "classes": len(s.get("classes") or []),
                                         "relationships": len(s.get("relationships") or [])}
                                        for s in adapter.list_schemas()]}
    if op == "inspect":
        return inspect_yaml(str(req.get("yaml") or ""), adapter)
    if op == "export":
        try:
            doc, report = export_document(str(req.get("schema") or ""), adapter)
        except InterchangeError as exc:
            return {"ok": False, "report": {"errors": [str(exc)], "text": str(exc)}}
        return {"ok": report["ok"], "yaml": dump_yaml(doc) if report["ok"] else "", "report": report}
    if op == "import":
        report = import_yaml(str(req.get("yaml") or ""), str(req.get("schema") or ""), str(req.get("mode") or "merge"),
                             adapter, str(req.get("file") or ""))
        return {"ok": report["ok"], "report": report}
    return {"ok": False, "report": {"errors": [f"unknown op {op!r}"], "text": f"unknown op {op!r}"}}


def main() -> int:
    try:
        req = json.load(sys.stdin)
        adapter = StudioAdapter()
        try:
            out = handle(req, adapter)
        finally:
            adapter.close()
    except Exception as exc:  # noqa: BLE001 — the app shows the message; the trace goes to its log
        traceback.print_exc()
        out = {"ok": False, "report": {"errors": [f"{type(exc).__name__}: {exc}"], "text": f"{type(exc).__name__}: {exc}"}}
    sys.stdout.write(json.dumps(out, ensure_ascii=False, default=str) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
