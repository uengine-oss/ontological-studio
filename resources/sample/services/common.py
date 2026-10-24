"""예제 마이크로서비스 공통 — 업무 DB 연결, 시스템 인증, 멱등 키.

세 서비스(ERP·WMS·CRM)는 실제 회사의 시스템처럼 각자 다른 인증을 요구한다. kinetic-action 은
시스템 등록에 적힌 방식대로 비밀 값을 붙여 부른다(값은 등록에 없고 환경변수 이름만 있다).
"""

from __future__ import annotations

import hmac
import os
import threading
from contextlib import contextmanager

import psycopg
from fastapi import Depends, Header, HTTPException
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBasic, HTTPBasicCredentials, HTTPBearer
from psycopg.rows import dict_row

DSN = os.environ.get("SAMPLE_DSN", "")


@contextmanager
def db():
    """요청 하나 = 트랜잭션 하나. 예외가 나면 되돌린다."""
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        yield conn


def _same(a: str, b: str) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a.encode(), b.encode())


def api_key_auth(env: str, header: str = "X-API-Key"):
    scheme = APIKeyHeader(name=header, auto_error=False)

    def check(key: str | None = Depends(scheme)) -> str:
        if not _same(key or "", os.environ.get(env, "")):
            raise HTTPException(401, f"{header} 가 맞지 않습니다")
        return "api-key"
    return check


def basic_auth(env: str):
    """env 값은 `user:password`."""
    scheme = HTTPBasic(auto_error=False)

    def check(cred: HTTPBasicCredentials | None = Depends(scheme)) -> str:
        user, _, pw = os.environ.get(env, "").partition(":")
        if not cred or not (_same(cred.username, user) and _same(cred.password, pw)):
            raise HTTPException(401, "Basic 인증이 필요합니다", headers={"WWW-Authenticate": "Basic"})
        return cred.username
    return check


def bearer_auth(env: str):
    scheme = HTTPBearer(auto_error=False)

    def check(cred: HTTPAuthorizationCredentials | None = Depends(scheme)) -> str:
        if not cred or not _same(cred.credentials, os.environ.get(env, "")):
            raise HTTPException(401, "Bearer 토큰이 맞지 않습니다")
        return "bearer"
    return check


# kinetic-action 은 단계마다 Idempotency-Key 를 보낸다. 재시도가 같은 키로 오면 처음 결과를 돌려준다.
_seen: dict[str, dict] = {}
_lock = threading.Lock()


def once(key: str | None, fn):
    if not key:
        return fn()
    with _lock:
        if key in _seen:
            return _seen[key]
    out = fn()
    with _lock:
        _seen[key] = out
    return out


IdemKey = Header(default=None, alias="Idempotency-Key", description="같은 키로 다시 오면 처음 결과를 돌려준다")


def health() -> dict:
    with db() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}
