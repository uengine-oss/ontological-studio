"""스튜디오 화면용 키네틱 API.

두 종류가 있다.

- **정의 CRUD** — `/api/schema/classes/{class}/actions…`. 스튜디오 저장소(SQLite)가 원천이다.
  구현은 에이전트 도구(`action_create`·`action_list`·`action_delete`)를 그대로 부른다 —
  behavior 라우트와 같은 방식이고, 검증이 두 벌이 되지 않는다.
- **실행기 프록시** — `/api/act/…`. 화면은 kinetic-action 에 직접 붙지 않는다(오리진 하나,
  CORS 설정 없음, 장애 메시지는 한 곳). 승인(`approve`)은 **여기에만** 있다 — 에이전트 도구에는
  없다 (계약 §3).

경로를 `/api/kinetic` 이 아니라 `/api/act` 로 둔 이유: api-gateway 가 `/api/kinetic/**` 를
kinetic-action 으로 넘긴다(계약 §6). 스튜디오가 게이트웨이 뒤에 놓이는 배포에서 같은 접두사를
쓰면 스튜디오 라우트가 가려진다.

**인증**: 스튜디오에는 아직 사용자 로그인이 없다. 설정된 `KINETIC_STUDIO_TOKEN` 이 이
화면에서 일어나는 모든 호출(승인 포함)의 행위자다. TODO(SSO): 요청자 토큰 전달로 바꾼다.

모든 라우트는 동기 클라이언트를 워커 스레드로 넘긴다 — 이벤트 루프를 막지 않는다.
"""

from __future__ import annotations

import json
from typing import Any

import anyio.to_thread
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import client as kinetic_client
from .definition import AuthConfigError, validate_system_auth

router = APIRouter(tags=["kinetic"])


class ActionBody(BaseModel):
    # 다단계(steps) 정의면 비워도 된다 — 첫 단계 값으로 채워진다 (계약 §1.3 하위 호환).
    system: str = ""
    operation_id: str = ""
    description: str = ""
    parameters: Any = Field(default_factory=lambda: {"type": "object", "properties": {}})
    arg_mapping: Any = Field(default_factory=dict)
    effect: str = "write"
    key_property: str = ""
    confirm_threshold: int = 0
    max_targets: int = 50
    policy: Any = Field(default_factory=list)
    compensate: str = ""
    writeback_property: str = ""
    schema_name: str = ""
    steps: Any = None
    golden_command: str | None = None


class PlanBody(BaseModel):
    class_name: str = Field(alias="class")
    action: str
    where: list = Field(default_factory=list)
    params: dict = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class PlanByIdsBody(BaseModel):
    class_name: str = Field(alias="class")
    action: str
    ids: list = Field(default_factory=list)
    params: dict = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class ApproveBody(BaseModel):
    note: str = ""


class CompensateBody(BaseModel):
    reason: str = ""


class SystemAuth(BaseModel):
    """계약 §8 인증. 비밀 **값**은 받지 않는다 — 값을 담은 환경변수(비밀 저장소) **이름**만."""

    kind: str = "none"  # none | api_key | basic | bearer | oauth2_client_credentials | login_token
    header: str = ""
    query_param: str = ""
    secret_env: str = ""
    token_url: str = ""
    client_id: str = ""
    client_secret_env: str = ""
    scopes: list[str] = Field(default_factory=list)
    # login_token (계약 §9.1) — JSON 로그인으로 토큰을 받는 사내 시스템. 아이디·비밀번호도 env 이름만.
    login_body: Any = None
    username_field: str = ""
    username_env: str = ""
    password_field: str = ""
    password_env: str = ""
    token_path: str = ""
    #: None = 기본(Bearer). 빈 문자열은 "스킴 없이 토큰만" 이라 그대로 넘긴다.
    scheme: str | None = None
    ttl_seconds: int | None = None


class SystemEnvironment(BaseModel):
    name: str
    base_url: str


class SystemBody(BaseModel):
    """계약 §3·§8 `POST /systems` 본문. 모르는 필드도 그대로 넘긴다(계약이 앞서 갈 수 있게)."""

    model_config = {"extra": "allow"}

    name: str
    display_name: str = ""
    description: str = ""
    owner_team: str = ""
    contact: str = ""
    tags: list[str] = Field(default_factory=list)
    icon: str = ""
    protocol: str = ""
    spec_format: str = ""
    base_url: str = ""
    environments: list[SystemEnvironment] = Field(default_factory=list)
    active_environment: str = ""
    openapi_url: str = ""
    openapi: Any = None
    #: 업로드한 스펙 원문(JSON 또는 YAML). 해석은 kinetic-action 이 한다 (swagger2 → OpenAPI 3 변환 포함).
    openapi_text: str = ""
    auth: SystemAuth | None = None
    timeout_ms: int | None = None
    retries: int | None = None
    health_path: str = ""


class SystemPatchBody(BaseModel):
    model_config = {"extra": "allow"}

    display_name: str | None = None
    description: str | None = None
    owner_team: str | None = None
    contact: str | None = None
    tags: list[str] | None = None
    icon: str | None = None
    base_url: str | None = None
    environments: list[SystemEnvironment] | None = None
    active_environment: str | None = None
    openapi_url: str | None = None
    auth: SystemAuth | None = None
    timeout_ms: int | None = None
    retries: int | None = None
    health_path: str | None = None


class QueryBody(BaseModel):
    """계약 §9.2 조회 본문."""

    operation_id: str
    path_params: dict = Field(default_factory=dict)
    query: dict = Field(default_factory=dict)


class OperationBody(BaseModel):
    operation_id: str
    method: str = "POST"
    path: str
    summary: str = ""
    parameters: list = Field(default_factory=list)
    request_body_schema: Any = None


def _auth_payload(auth: SystemAuth | None) -> dict | None:
    """kind 에 맞는 필드만 싣는다. 빈 값은 뺀다 — 비밀 값 자리는 애초에 없다.

    login_token 은 저장 전에 검증한다 (`definition.validate_system_auth`) — env 자리에 값을
    적는 실수를 실행기까지 보내지 않는다. 어기면 `AuthConfigError`(422).
    """

    if auth is None:
        return None
    kind = (auth.kind or "none").strip()
    payload: dict[str, Any] = {"kind": kind}
    fields = {
        "api_key": ("header", "query_param", "secret_env"),
        "bearer": ("header", "secret_env"),
        "basic": ("secret_env",),
        "oauth2_client_credentials": ("token_url", "client_id", "client_secret_env", "scopes"),
        "login_token": (
            "token_url", "login_body", "username_field", "username_env", "password_field",
            "password_env", "token_path", "header", "ttl_seconds",
        ),
    }.get(kind, ())
    for field in fields:
        value = getattr(auth, field)
        if isinstance(value, str):
            value = value.strip()
        elif isinstance(value, list):
            value = [str(v).strip() for v in value if str(v).strip()]
        if value:
            payload[field] = value
    if kind == "login_token" and auth.scheme is not None:
        payload["scheme"] = auth.scheme.strip()
    return validate_system_auth(payload)


def _clean(value: Any) -> Any:
    return value.strip() if isinstance(value, str) else value


def _system_body(body: SystemBody) -> dict:
    """계약 §3·§8 `POST /systems` 본문. 빈 선택 필드는 싣지 않는다.

    `openapi` 가 문자열이면 JSON 으로 풀어 보고, 안 되면 `openapi_text`(YAML 일 수 있다)로 넘긴다.
    """

    data = body.model_dump(exclude={"auth", "openapi", "environments"})
    payload: dict[str, Any] = {}
    for key, value in data.items():
        value = _clean(value)
        if value in (None, "", []):
            continue
        if key == "tags":
            value = [str(t).strip() for t in value if str(t).strip()]
            if not value:
                continue
        payload[key] = value
    payload["name"] = body.name.strip()
    environments = [
        {"name": e.name.strip(), "base_url": e.base_url.strip()}
        for e in body.environments
        if e.name.strip() and e.base_url.strip()
    ]
    if environments:
        payload["environments"] = environments
        active = payload.get("active_environment") or environments[0]["name"]
        payload["active_environment"] = active
        if not payload.get("base_url"):
            match = next((e for e in environments if e["name"] == active), environments[0])
            payload["base_url"] = match["base_url"]
    openapi = body.openapi
    if isinstance(openapi, str):
        text = openapi.strip()
        openapi = None
        if text:
            try:
                openapi = json.loads(text)
            except ValueError:
                payload.setdefault("openapi_text", text)
    if openapi:
        payload["openapi"] = openapi
    auth = _auth_payload(body.auth)
    if auth:
        payload["auth"] = auth
    return payload


def _as_json_str(value: Any, fallback: str) -> str:
    if value is None:
        return fallback
    if isinstance(value, str):
        return value or fallback
    return json.dumps(value, ensure_ascii=False)


async def _proxy(fn, *args) -> Any:
    """kinetic-action 호출. 거절·장애는 계약 §3 의 `{error:{code,message}}` 와 상태코드로."""

    try:
        return await anyio.to_thread.run_sync(lambda: fn(*args))
    except kinetic_client.KineticError as exc:
        return JSONResponse(status_code=exc.status, content=exc.as_payload())


def _auth_error(exc: AuthConfigError) -> JSONResponse:
    return JSONResponse(
        status_code=422, content={"error": {"code": "invalid_params", "message": str(exc)}}
    )


def _patch_body(body: SystemPatchBody) -> dict:
    payload = {
        k: _clean(v)
        for k, v in body.model_dump(exclude={"auth", "environments"}).items()
        if v is not None
    }
    if body.environments is not None:
        payload["environments"] = [
            {"name": e.name.strip(), "base_url": e.base_url.strip()}
            for e in body.environments
            if e.name.strip() and e.base_url.strip()
        ]
    auth = _auth_payload(body.auth)
    if auth:
        payload["auth"] = auth
    return payload


# ---------------------------------------------------------------------------
# 정의 CRUD (SQLite)
# ---------------------------------------------------------------------------

@router.get("/api/schema/classes/{class_name}/actions")
async def list_class_actions(class_name: str):
    from ..ontology.tools import action_list

    return json.loads(await anyio.to_thread.run_sync(lambda: action_list(class_name)))


@router.put("/api/schema/classes/{class_name}/actions/{action_name}")
async def put_class_action(class_name: str, action_name: str, body: ActionBody):
    """만들거나 고친다. 고칠 때마다 version 이 오른다."""

    from ..ontology.tools import action_create

    result = await anyio.to_thread.run_sync(
        lambda: action_create(
            class_name,
            action_name,
            system=body.system,
            operation_id=body.operation_id,
            description=body.description,
            parameters=_as_json_str(body.parameters, "{}"),
            arg_mapping=_as_json_str(body.arg_mapping, "{}"),
            effect=body.effect,
            key_property=body.key_property,
            confirm_threshold=body.confirm_threshold,
            max_targets=body.max_targets,
            policy=_as_json_str(body.policy, "[]"),
            compensate=body.compensate,
            writeback_property=body.writeback_property,
            schema_name=body.schema_name,
            steps=_as_json_str(body.steps, "") if body.steps else "",
            golden_command=body.golden_command or "",
        )
    )
    payload = json.loads(result)
    if payload.get("error"):
        return JSONResponse(status_code=422, content=payload)
    return payload


@router.delete("/api/schema/classes/{class_name}/actions/{action_name}")
async def delete_class_action(class_name: str, action_name: str, schema_name: str = ""):
    from ..ontology.tools import action_delete

    payload = json.loads(
        await anyio.to_thread.run_sync(lambda: action_delete(class_name, action_name, schema_name))
    )
    if payload.get("error"):
        return JSONResponse(status_code=404, content=payload)
    return payload


# ---------------------------------------------------------------------------
# 실행기 프록시 (계약 §3)
# ---------------------------------------------------------------------------

@router.get("/api/act/health")
async def act_health():
    """화면이 "왜 안 되는지" 를 말할 수 있게. 토큰 값은 싣지 않는다 — `sub`·`roles` 만."""

    identity = kinetic_client.token_identity()
    base = {"url": kinetic_client.origin(), "identity": identity}
    try:
        await anyio.to_thread.run_sync(kinetic_client.health)
    except kinetic_client.KineticError as exc:
        return {**base, "reachable": False, "error": exc.message}
    return {**base, "reachable": True}


@router.get("/api/act/systems")
async def act_systems():
    return await _proxy(kinetic_client.list_systems)


@router.post("/api/act/systems")
async def act_register_system(body: SystemBody):
    """시스템(마이크로서비스) 등록. kinetic_admin 역할이 필요하다 — 없으면 403 이 그대로 간다."""

    try:
        payload = _system_body(body)
    except AuthConfigError as exc:
        return _auth_error(exc)
    return await _proxy(kinetic_client.register_system, payload)


@router.post("/api/act/systems/test")
async def act_test_system(body: SystemBody):
    """저장하지 않는 연결 테스트 (계약 §8) — 스펙 파싱 결과·헬스·필요한 환경변수 존재 여부."""

    try:
        payload = _system_body(body)
    except AuthConfigError as exc:
        return _auth_error(exc)
    return await _proxy(kinetic_client.test_system, payload)


@router.get("/api/act/systems/{name}")
async def act_get_system(name: str):
    return await _proxy(kinetic_client.get_system, name)


@router.patch("/api/act/systems/{name}")
async def act_update_system(name: str, body: SystemPatchBody):
    try:
        payload = _patch_body(body)
    except AuthConfigError as exc:
        return _auth_error(exc)
    return await _proxy(kinetic_client.update_system, name, payload)


@router.delete("/api/act/systems/{name}")
async def act_delete_system(name: str):
    """지운다. 응답의 `used_by` 는 그 시스템을 쓰던 발행 액션 — 화면이 경고로 보인다."""

    return await _proxy(kinetic_client.delete_system, name)


@router.post("/api/act/systems/{name}/refresh")
async def act_refresh_system(name: str):
    return await _proxy(kinetic_client.refresh_system, name)


@router.get("/api/act/systems/{name}/health")
async def act_system_health(name: str):
    return await _proxy(kinetic_client.system_health, name)


@router.post("/api/act/systems/{name}/query")
async def act_query_system(name: str, body: QueryBody):
    """등록 시스템의 **GET operation** 을 바로 부른다 (계약 §9.2) — 계획·승인 없음, 읽기 전용.

    GET 이 아닌 operation 은 실행기가 422 `not_readonly` 로 거절한다. 쓰기는 오직 액션.
    """

    return await _proxy(
        kinetic_client.query_system, name, body.operation_id, body.path_params, body.query
    )


@router.get("/api/act/systems/{name}/operations")
async def act_operations(name: str):
    return await _proxy(kinetic_client.list_operations, name)


@router.post("/api/act/systems/{name}/operations")
async def act_add_operation(name: str, body: OperationBody):
    """수동 API 등록 (OpenAPI 가 없는 서비스용). 같은 operationId 는 교체된다."""

    payload = body.model_dump()
    if payload.get("request_body_schema") in (None, "", {}):
        payload.pop("request_body_schema", None)
    payload["method"] = str(payload.get("method") or "POST").upper()
    return await _proxy(kinetic_client.add_operation, name, payload)


@router.delete("/api/act/systems/{name}/operations/{operation_id}")
async def act_delete_operation(name: str, operation_id: str):
    return await _proxy(kinetic_client.delete_operation, name, operation_id)


@router.get("/api/act/actions")
async def act_actions(class_name: str = ""):
    """발행돼 실행기가 아는 액션 중 **스튜디오 토큰 주체**에게 보이는 것."""

    return await _proxy(kinetic_client.list_actions, class_name)


@router.post("/api/act/plans")
async def act_plan(body: PlanBody):
    """dry-run. plan 을 만들 뿐 실행하지 않는다."""

    return await _proxy(
        kinetic_client.create_plan, body.class_name, body.action, body.where, body.params
    )


@router.post("/api/act/plans/by-ids")
async def act_plan_by_ids(body: PlanByIdsBody):
    return await _proxy(
        kinetic_client.create_plan_by_ids, body.class_name, body.action, body.ids, body.params
    )


@router.get("/api/act/plans/{plan_id}")
async def act_get_plan(plan_id: str):
    return await _proxy(kinetic_client.get_plan, plan_id)


@router.post("/api/act/plans/{plan_id}/approve")
async def act_approve_plan(plan_id: str, body: ApproveBody | None = None):
    """**사람의 승인.** 에이전트 도구에는 이 경로가 없다 (계약 §3)."""

    return await _proxy(kinetic_client.approve_plan, plan_id, (body.note if body else ""))


@router.post("/api/act/plans/{plan_id}/execute")
async def act_execute_plan(plan_id: str):
    """실행은 plan 작성자만 할 수 있다 — 화면에서 만든 plan(작성자 = 스튜디오 토큰 주체)용."""

    return await _proxy(kinetic_client.execute_plan, plan_id)


@router.get("/api/act/runs/{run_id}")
async def act_get_run(run_id: str):
    return await _proxy(kinetic_client.get_run, run_id)


@router.post("/api/act/runs/{run_id}/compensate")
async def act_compensate_run(run_id: str, body: CompensateBody | None = None):
    """취소(보상). 원상 복구 방향이라 승인이 없다 — plan 작성자 또는 approver (계약 §1.3)."""

    return await _proxy(kinetic_client.compensate_run, run_id, (body.reason if body else ""))
