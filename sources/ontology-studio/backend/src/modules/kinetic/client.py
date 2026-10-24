"""kinetic-action REST 클라이언트 (계약 §3). 스튜디오 화면이 쓰는 경로다.

**인증 — 아직 사용자 로그인이 없다.** 스튜디오에는 사용자 인증이 없으므로, 설정된
`KINETIC_STUDIO_TOKEN`(JWT) 이 화면에서 일어나는 모든 호출의 **행위자**다. plan 승인
(`kinetic_approver` 역할)도 이 토큰의 주체로 기록된다.
TODO(SSO): 사용자 로그인이 생기면 요청자의 토큰을 그대로 전달하고 이 공용 토큰을 없앤다.

URL 은 한 곳에서 조립한다 (constitution VI). `KINETIC_URL` 은 origin 형(`http://h:9000`)과
접두사 포함형(`http://h:9000/api/kinetic`)을 모두 받는다 — 목 트랜스포트는 잘못 조립한 URL
도 그대로 받아주므로, 조립된 문자열을 단언하는 단위 테스트가 이것을 지킨다.
"""

from __future__ import annotations

import base64
import json
import logging
import os
from typing import Any
from urllib.parse import quote

import httpx

logger = logging.getLogger(__name__)

#: api-gateway 경유가 기본이다 — 게이트웨이가 JWT 를 검증하고 `/api/kinetic/**` 를 넘긴다
#: (계약 §6). `localhost` 대신 `127.0.0.1` 을 쓴다 (constitution VI — `::1` 먼저 해석 문제).
DEFAULT_KINETIC_URL = "http://127.0.0.1:9000"
API_PREFIX = "/api/kinetic"
DEFAULT_TIMEOUT = 15.0
#: 발행 직후 카탈로그 갱신. 발행을 붙잡아 두지 않도록 짧게 잡는다.
REFRESH_TIMEOUT = 3.0

#: 테스트가 `httpx.MockTransport` 를 끼우는 자리.
_transport: httpx.BaseTransport | None = None


class KineticError(RuntimeError):
    """kinetic-action 이 거절했거나 닿지 못했다. 계약 §3 의 오류 형태를 그대로 담는다."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message

    def as_payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}


def role_catalog() -> list[dict]:
    """실행 역할 목록 — 액션 정책의 `roles` 에 쓸 수 있는 이름과 뜻, 함께 오는 클레임.

    역할은 IdP 의 것이라 실행기도 Studio 도 모른다. 이 목록이 없으면 구축 에이전트가 역할 이름을
    지어내고(실측: `operator`, `plant_manager`), 정책이 아무에게도 맞지 않아 dry-run 이 거부된다.
    env `KINETIC_ROLE_CATALOG` — JSON `[{"role", "description", "claims": [..]}]`.
    """
    raw = os.environ.get("KINETIC_ROLE_CATALOG", "").strip()
    if not raw:
        return []
    try:
        items = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return [i for i in items if isinstance(i, dict) and i.get("role")]


def origin() -> str:
    """`KINETIC_URL` 을 접두사 없는 origin 으로 정규화한다."""

    raw = (os.environ.get("KINETIC_URL") or "").strip() or DEFAULT_KINETIC_URL
    url = raw.rstrip("/")
    if url.endswith(API_PREFIX):
        url = url[: -len(API_PREFIX)]
    return url.rstrip("/")


def api_url(path: str) -> str:
    """`/api/kinetic/<path>` 의 전체 URL. 조립은 여기서만 한다."""

    return f"{origin()}{API_PREFIX}/{path.lstrip('/')}"


def _seg(value: str) -> str:
    """경로 조각 하나. `/` 나 `..` 이 들어와 다른 경로로 새지 않게 인코딩한다."""

    return quote(str(value or ""), safe="")


def studio_token() -> str:
    return (os.environ.get("KINETIC_STUDIO_TOKEN") or "").strip()


def agent_token() -> str:
    """채팅 에이전트의 신원(`KINETIC_AGENT_TOKEN`). 비면 스튜디오 토큰으로 대신한다.

    빌드 모드의 골든 커맨드 dry-run 이 쓴다 — 그 액션을 실제로 부를 주체(에이전트)의 정책으로
    대상을 판정해야 검증이 의미가 있다.
    """

    return (os.environ.get("KINETIC_AGENT_TOKEN") or "").strip() or studio_token()


def _headers(token: str | None = None) -> dict[str, str]:
    headers = {"Accept": "application/json"}
    token = studio_token() if token is None else token
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def token_identity(token: str | None = None) -> dict:
    """토큰 클레임 중 화면에 필요한 것(`sub`·`roles`)만. **서명을 검증하지 않는다.**

    검증은 kinetic-action 의 일이다. 여기서는 "이 plan 을 스튜디오 화면이 실행할 수 있는가
    (작성자인가)" 를 버튼 표시에 쓰려고 읽을 뿐이다 — 틀려도 서버가 거부한다.
    """

    token = studio_token() if token is None else token
    parts = token.split(".") if token else []
    if len(parts) != 3:
        return {"configured": bool(token), "sub": "", "roles": []}
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, UnicodeDecodeError):
        return {"configured": True, "sub": "", "roles": []}
    roles = claims.get("roles") if isinstance(claims, dict) else None
    return {
        "configured": True,
        "sub": str(claims.get("sub") or "") if isinstance(claims, dict) else "",
        "roles": [str(r) for r in roles] if isinstance(roles, list) else [],
    }


def _error_from_response(response: httpx.Response) -> KineticError:
    code = "http_error"
    message = f"kinetic-action 이 HTTP {response.status_code} 로 응답했습니다."
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            code = str(err.get("code") or code)
            message = str(err.get("message") or message)
        elif isinstance(err, str):
            message = err
        elif isinstance(body.get("detail"), str):
            message = body["detail"]
    if response.status_code == 401 and code == "http_error":
        code = "unauthenticated"
        message = "kinetic-action 인증 실패 — KINETIC_STUDIO_TOKEN 을 확인하세요."
    if response.status_code == 403 and code in ("http_error", "forbidden"):
        code = "forbidden"
        if "kinetic_" not in message:
            message = (
                f"{message} — 스튜디오 신원에 필요한 역할이 없습니다 "
                "(레지스트리 쓰기는 kinetic_admin, 승인은 kinetic_approver)."
            )
    return KineticError(response.status_code, code, message)


def _request(
    method: str,
    path: str,
    *,
    json_body: Any = None,
    params: dict | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    token: str | None = None,
) -> Any:
    url = api_url(path)
    try:
        with httpx.Client(transport=_transport, timeout=timeout) as client:
            response = client.request(
                method, url, json=json_body, params=params, headers=_headers(token)
            )
    except httpx.HTTPError as exc:
        raise KineticError(
            503,
            "unavailable",
            f"kinetic-action 에 닿지 못했습니다 ({url}): {exc.__class__.__name__}. "
            "KINETIC_URL 과 서비스 기동 여부를 확인하세요.",
        ) from exc
    if response.status_code >= 400:
        raise _error_from_response(response)
    if not response.content:
        return {}
    try:
        return response.json()
    except ValueError as exc:
        raise KineticError(502, "bad_response", "kinetic-action 응답이 JSON 이 아닙니다.") from exc


# ---------------------------------------------------------------------------
# 계약 §3 — 스튜디오 화면이 쓰는 것만
# ---------------------------------------------------------------------------

def health() -> dict:
    return _request("GET", "health", timeout=REFRESH_TIMEOUT)


def list_systems() -> list:
    return _request("GET", "systems")


def list_operations(system: str) -> list:
    return _request("GET", f"systems/{_seg(system)}/operations")


# -- 서비스 레지스트리 (계약 §3). 쓰기는 kinetic_admin 역할이 필요하다. ------------------

def register_system(body: dict) -> dict:
    return _request("POST", "systems", json_body=body)


def test_system(body: dict) -> dict:
    """저장하지 않는 연결 테스트 (계약 §8)."""

    return _request("POST", "systems/test", json_body=body, timeout=DEFAULT_TIMEOUT * 2)


def get_system(name: str) -> dict:
    return _request("GET", f"systems/{_seg(name)}")


def update_system(name: str, body: dict) -> dict:
    return _request("PATCH", f"systems/{_seg(name)}", json_body=body)


def delete_system(name: str) -> dict:
    return _request("DELETE", f"systems/{_seg(name)}")


def refresh_system(name: str) -> dict:
    return _request("POST", f"systems/{_seg(name)}/refresh")


def system_health(name: str) -> dict:
    return _request("GET", f"systems/{_seg(name)}/health", timeout=REFRESH_TIMEOUT * 2)


def query_system(
    name: str,
    operation_id: str,
    path_params: dict | None = None,
    query: dict | None = None,
    token: str | None = None,
) -> dict:
    """등록 시스템의 **GET operation** 을 바로 부른다 (계약 §9.2). 계획·승인 없음, 읽기 전용.

    응답 `{ok, http_status, data, truncated, latency_ms}`. GET 이 아니면 422 `not_readonly`.
    """

    body: dict[str, Any] = {"operation_id": operation_id}
    if path_params:
        body["path_params"] = path_params
    if query:
        body["query"] = query
    return _request(
        "POST", f"systems/{_seg(name)}/query", json_body=body, timeout=DEFAULT_TIMEOUT * 2, token=token
    )


def add_operation(name: str, body: dict) -> dict:
    return _request("POST", f"systems/{_seg(name)}/operations", json_body=body)


def delete_operation(name: str, operation_id: str) -> dict:
    return _request("DELETE", f"systems/{_seg(name)}/operations/{_seg(operation_id)}")


def list_actions(class_name: str = "") -> list:
    return _request("GET", "actions", params={"class": class_name} if class_name else None)


def create_plan(
    class_name: str, action: str, where: list, params: dict, token: str | None = None
) -> dict:
    return _request(
        "POST",
        "plans",
        json_body={"class": class_name, "action": action, "where": where or [], "params": params or {}},
        token=token,
    )


def create_plan_by_ids(class_name: str, action: str, ids: list, params: dict) -> dict:
    return _request(
        "POST",
        "plans/by-ids",
        json_body={"class": class_name, "action": action, "ids": ids or [], "params": params or {}},
    )


def get_plan(plan_id: str) -> dict:
    return _request("GET", f"plans/{_seg(plan_id)}")


def approve_plan(plan_id: str, note: str = "") -> dict:
    """사람의 승인. 에이전트 도구에는 이것이 없다 (계약 §3 규칙)."""

    return _request("POST", f"plans/{_seg(plan_id)}/approve", json_body={"note": note} if note else {})


def execute_plan(plan_id: str) -> dict:
    return _request("POST", f"plans/{_seg(plan_id)}/execute")


def get_run(run_id: str) -> dict:
    return _request("GET", f"runs/{_seg(run_id)}")


def compensate_run(run_id: str, reason: str = "") -> dict:
    """취소 — 성공한 대상을 역순으로 보상한다 (계약 §1.3). plan 작성자 또는 approver."""

    return _request(
        "POST", f"runs/{_seg(run_id)}/compensate", json_body={"reason": reason} if reason else {}
    )


def refresh_catalog() -> dict:
    return _request("POST", "catalog/refresh", timeout=REFRESH_TIMEOUT)


def refresh_catalog_quietly() -> dict:
    """발행 직후 호출한다. **실패해도 발행은 성공이다** — kinetic-action 은 주기적으로도
    카탈로그를 다시 읽으므로, 여기서 못 알려도 늦게 반영될 뿐이다."""

    try:
        result = refresh_catalog()
    except KineticError as exc:
        logger.info("kinetic catalog refresh skipped: %s", exc.message)
        return {"ok": False, "code": exc.code, "message": exc.message}
    except Exception as exc:  # noqa: BLE001 - 발행을 절대 실패시키지 않는다
        logger.info("kinetic catalog refresh skipped: %s", exc)
        return {"ok": False, "code": "error", "message": str(exc)}
    actions = result.get("actions") if isinstance(result, dict) else None
    return {"ok": True, "actions": actions}
