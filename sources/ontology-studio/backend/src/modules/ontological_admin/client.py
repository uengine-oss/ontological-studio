"""Ontological 관리 API 클라이언트.

Studio 는 Ontological 의 내부(SQL 함수·카탈로그)를 직접 부르지 않는다. 인스턴스는 Bolt 로,
스키마 변경·배포·기간 조회는 Ontological 이 자기 DB 앞에 두는 관리 API(HTTP)로만 간다.
개발 DB 와 운영 DB 는 각자의 관리 API 를 가진다:

    ONTOLOGICAL_ADMIN_DEV_URL   (기본 http://127.0.0.1:7481)
    ONTOLOGICAL_ADMIN_PROD_URL  (기본 http://127.0.0.1:7482)
"""

from __future__ import annotations

import os
from typing import Any

import httpx

TARGETS = {
    "dev": ("ONTOLOGICAL_ADMIN_DEV_URL", "http://127.0.0.1:7481"),
    "prod": ("ONTOLOGICAL_ADMIN_PROD_URL", "http://127.0.0.1:7482"),
}


class AdminError(RuntimeError):
    def __init__(self, status: int, body: Any):
        self.status = status
        self.body = body
        msg = body.get("error") if isinstance(body, dict) else str(body)
        super().__init__(f"Ontological admin API {status}: {msg}")


def base_url(target: str) -> str:
    env, default = TARGETS[target]
    return os.environ.get(env, default).rstrip("/")


def call(target: str, method: str, path: str, *, body: Any = None, params: dict | None = None,
         timeout: float = 300.0) -> Any:
    with httpx.Client(timeout=timeout) as c:
        r = c.request(method, base_url(target) + path, json=body, params=params)
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else r.text
    if r.status_code >= 400:
        raise AdminError(r.status_code, data)
    return data


def change(target: str, graph: str, spec: dict, action: str = "apply") -> Any:
    """스키마 변경 한 건 — plan·expand·migrate·validate·contract 를 관리 API 가 돌린다."""
    return call(target, "POST", "/api/schema-change", body={"graph": graph, "action": action, "change": spec})
