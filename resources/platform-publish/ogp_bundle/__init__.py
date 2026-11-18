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
