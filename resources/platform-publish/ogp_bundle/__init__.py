"""ogp-bundle/1 공용 규칙 — specs/001-ontologic-platform/contracts/bundle-format.md."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

FORMAT = "ogp-bundle/1"
REGISTRY_FORMAT_MAX = 1
SCHEMA_TABLES = ["ontology_schemas", "schema_classes", "schema_relationships",
                 "class_datasource_bindings", "class_behaviors", "class_actions"]
CODEAPP_FILES = {"index.html", "app.js", "style.css", ".app.json"}  # 앱 폴더 바로 아래의 기본 파일
CODEAPP_FILE_MAX = 1 << 20
CODEAPP_FILES_MAX = 200
# 앱이 import·fetch 하는 나머지 파일(components/*.js, geo/*.json …) — Platform 이 내보내는 확장자만(server/proxy/codeapps.js APP_FILE)
CODEAPP_PATH = re.compile(r"^(?:[A-Za-z0-9_-][A-Za-z0-9_.-]*/){0,4}[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(?:html|js|css|json|svg|png)$")


def codeapp_file_ok(rel: str) -> bool:
    """앱 폴더 기준 상대 경로가 발행·가져오기에 허용되는가 (.app.json 말고는 점으로 시작하는 이름·.. 없음)"""
    return rel in CODEAPP_FILES or (bool(CODEAPP_PATH.match(rel)) and ".." not in rel)
UNZIP_MAX = 2 << 30

SECRET_KEY = re.compile(r"(password|secret|token|api_key|apikey|private_key|authorization)", re.I)
SECRET_NAME_KEYS = {"secret_env", "secret_params", "client_secret_env", "token_url"}  # 이름·주소만 담는 키 — 값이 있어도 된다
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")
DS_IDENT = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
# 인스턴스·관계 속성 중 엔진·Studio 가 붙이는 것 — 번들에 넣지 않고 가져올 때 다시 생긴다
INTERNAL_PROPS = {"_id", "_type", "_src", "_dst", "_source_id", "_parent_source_id", "embedding", "created_at", "updated_at"}


# 코드 앱 Agent 정의 (specs/010) — Studio 프로젝트의 agents/<id>.json, 패키지의 agents/agents.json(배열)
AGENT_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
AGENT_MODES = ("answer", "act")
AGENT_LIMITS = {"name": 80, "description": 500, "instructions": 6000, "input_hint": 200}
AGENT_KEYS = {"format", "id", "name", "description", "mode", "instructions", "input_hint", "created_at", "updated_at"}


def agent_problems(agents: Any) -> list[str]:
    """Agent 정의 목록의 문제 (빈 목록이면 통과)."""
    if not isinstance(agents, list):
        return ["agents 는 배열이어야 합니다"]
    out: list[str] = []
    seen: set[str] = set()
    for i, a in enumerate(agents):
        where = f"[{i}]"
        if not isinstance(a, dict):
            out.append(f"{where}: 객체가 아닙니다")
            continue
        aid = a.get("id")
        where = f"{aid or where}"
        if not isinstance(aid, str) or not AGENT_ID.match(aid):
            out.append(f"{where}: id 는 영문 소문자·숫자·- 로 63자 이하입니다")
        elif aid in seen:
            out.append(f"{where}: id 가 겹칩니다")
        else:
            seen.add(aid)
        if a.get("format", 1) != 1:
            out.append(f"{where}: format 은 1 입니다")
        if a.get("mode") not in AGENT_MODES:
            out.append(f"{where}: mode 는 answer 또는 act 입니다")
        if not str(a.get("name") or "").strip():
            out.append(f"{where}: name 이 비어 있습니다")
        if not str(a.get("instructions") or "").strip():
            out.append(f"{where}: instructions 가 비어 있습니다")
        for k, n in AGENT_LIMITS.items():
            if a.get(k) is not None and (not isinstance(a[k], str) or len(a[k]) > n):
                out.append(f"{where}: {k} 는 {n}자 이하 문자열입니다")
        extra = sorted(set(a) - AGENT_KEYS)
        if extra:
            out.append(f"{where}: 모르는 키 {', '.join(extra)}")
    return out


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def dumps(v: Any) -> bytes:
    return json.dumps(v, ensure_ascii=False, indent=1, sort_keys=False, default=str).encode("utf-8")


def find_secrets(v: Any, path: str = "") -> list[str]:
    """비밀처럼 보이는 키에 값이 있는 곳의 경로 (V3)."""
    out: list[str] = []
    if isinstance(v, dict):
        for k, x in v.items():
            p = f"{path}.{k}" if path else str(k)
            if k in SECRET_NAME_KEYS:
                continue
            if SECRET_KEY.search(str(k)) and x not in (None, "", [], {}) and not isinstance(x, bool):
                out.append(p)
            else:
                out += find_secrets(x, p)
    elif isinstance(v, list):
        for i, x in enumerate(v):
            out += find_secrets(x, f"{path}[{i}]")
    return out


def plain(v: Any) -> Any:
    """neo4j 값 → JSON (날짜는 ISO 문자열)."""
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    iso = getattr(v, "iso_format", None)
    return iso() if callable(iso) else str(v)


def progress(stage: str, **kw: Any) -> None:
    """서버가 한 줄씩 읽는 진행 JSON (stdout)."""
    print(json.dumps({"stage": stage, **kw}, ensure_ascii=False, default=str), flush=True)


def canonical_hash(files: dict) -> str:
    """프로젝트 패키지(ogp-project/1) 해시 — 파일 해시 목록의 정규 JSON"""
    import hashlib
    return "sha256:" + hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
