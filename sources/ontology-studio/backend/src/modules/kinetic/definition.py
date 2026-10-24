"""액션 정의 검증 — 저장 전에 한 곳에서 한다 (계약 §1).

저장소(`session_store.upsert_class_action`)·에이전트 도구(`action_create`)·REST 가 모두 이
함수를 거친다. 검증을 호출부마다 두면 한쪽만 느슨해지고, 느슨한 쪽으로 들어온 정의가 발행되어
kinetic-action 에서야 실패한다 — 그때는 고칠 사람이 없다.

이 모듈은 의존성이 없다(표준 라이브러리만). 저장소가 import 해도 순환이 생기지 않게 하기
위해서다.
"""

from __future__ import annotations

import json
import re
from typing import Any

#: 액션 이름. 계약 §1 — 영문·숫자·`_`, 영문으로 시작.
ACTION_NAME_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")

#: arg_mapping 키. `<위치>.<이름>` — body 는 점 경로 허용 (계약 §1.1).
ARG_KEY_PATTERN = re.compile(r"^(path|query|header|body)\.[A-Za-z0-9_.-]+$")

#: 노드 속성명으로 쓸 수 있는 이름 (writeback_property · key_property). 한글 허용 —
#: 발행 모듈의 라벨 규칙과 같다.
PROPERTY_PATTERN = re.compile(r"^[A-Za-z_가-힣][A-Za-z0-9_가-힣]*$")

#: 단계 이름 (계약 §1.3).
STEP_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")

#: arg_mapping 값 표현식의 뿌리 (계약 §1.1). `$` 로 시작하지 않는 문자열은 리터럴이다.
#: `$steps.<단계>.response…` 와 `$cancel.reason` 은 별도로 판정한다 — 어느 단계를 가리킬 수
#: 있는지, 보상 매핑인지가 위치에 따라 달라서.
_SIMPLE_ROOTS = re.compile(
    r"^\$(?:this\.\$key|this\.[^\s.][^\s]*|params\.[^\s]+|actor\.[^\s]+|run\.id|plan\.id"
    r"|before\.[^\s]+)$"
)
_STEPS_REF = re.compile(r"^\$steps\.([a-z][a-z0-9_]*)\.response(?:\.[^\s]+)?$")
CANCEL_REASON = "$cancel.reason"

EFFECTS = ("read", "write")
POLICY_KEYS = {"roles", "when", "description"}

#: 기본값. confirm_threshold 0 = **항상 사람 승인** — 정의를 빠뜨렸을 때 안전한 쪽이다.
DEFAULT_CONFIRM_THRESHOLD = 0
DEFAULT_MAX_TARGETS = 50
DEFAULT_PARAMETERS = {"type": "object", "properties": {}}


class ActionDefinitionError(ValueError):
    """정의가 계약을 어긴다. 메시지는 사람(과 에이전트)이 읽고 고칠 수 있어야 한다."""


def _loads(value: Any, what: str) -> Any:
    """JSON 문자열이면 풀고, 이미 구조면 그대로 둔다."""

    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except ValueError as exc:
            raise ActionDefinitionError(f"{what} 이(가) 올바른 JSON 이 아닙니다: {exc}") from exc
    return value


def validate_parameters(value: Any) -> dict:
    """JSON Schema(object). 비어 있으면 인자 없는 액션으로 본다."""

    schema = _loads(value, "parameters")
    if schema is None or schema == {}:
        return dict(DEFAULT_PARAMETERS)
    if not isinstance(schema, dict):
        raise ActionDefinitionError("parameters 는 JSON Schema 객체여야 합니다.")
    if schema.get("type") != "object":
        raise ActionDefinitionError(
            'parameters 는 {"type": "object", "properties": {...}} 형태의 JSON Schema 여야 합니다.'
        )
    props = schema.get("properties", {})
    if not isinstance(props, dict):
        raise ActionDefinitionError("parameters.properties 는 객체여야 합니다.")
    for name, spec in props.items():
        if not PROPERTY_PATTERN.match(str(name)):
            raise ActionDefinitionError(f"파라미터 이름 '{name}' 은(는) 쓸 수 없습니다.")
        if not isinstance(spec, dict):
            raise ActionDefinitionError(f"파라미터 '{name}' 의 스키마는 객체여야 합니다.")
    required = schema.get("required", [])
    if not isinstance(required, list) or not all(isinstance(r, str) for r in required):
        raise ActionDefinitionError("parameters.required 는 문자열 배열이어야 합니다.")
    missing = [r for r in required if r not in props]
    if missing:
        raise ActionDefinitionError(
            f"parameters.required 에 선언되지 않은 파라미터가 있습니다: {', '.join(missing)}"
        )
    return schema


def _check_expression(
    expr: str,
    where: str,
    *,
    step_names: set[str] | None,
    compensation: bool,
) -> None:
    """`$` 로 시작하는 값의 뿌리를 확인한다. 오타 난 표현식이 리터럴로 나가는 것을 막는다.

    `step_names` 가 None 이면 단일 단계(구형) 정의 — `$steps` 를 쓸 수 없다. 집합이면 그
    안의 단계만 가리킬 수 있다 (전진 단계는 **앞 단계**, 보상은 자기 단계까지).
    """

    if not expr.startswith("$"):
        return
    if _SIMPLE_ROOTS.match(expr):
        return
    if expr == CANCEL_REASON:
        if compensation:
            return
        raise ActionDefinitionError(f"{where}: $cancel.reason 은 보상(compensation) 매핑에서만 씁니다.")
    match = _STEPS_REF.match(expr)
    if match:
        if step_names is None:
            raise ActionDefinitionError(f"{where}: $steps.… 는 다단계(steps) 정의에서만 씁니다.")
        if match.group(1) not in step_names:
            raise ActionDefinitionError(
                f"{where}: '{match.group(1)}' 단계를 참조할 수 없습니다 "
                "(앞 단계만 — 보상은 자기 단계까지)."
            )
        return
    raise ActionDefinitionError(
        f"{where}: 표현식 '{expr}' 의 뿌리를 알 수 없습니다. "
        "$this.<속성> · $this.$key · $params.<이름> · $actor.<클레임> · $run.id · $plan.id · "
        "$before.<속성> · $steps.<단계>.response.<경로> · $cancel.reason(보상만) 중 하나이거나, "
        "리터럴이면 $ 없이 적거나 {\"$literal\": <값>} 으로 씁니다."
    )


def validate_arg_mapping(
    value: Any,
    *,
    what: str = "arg_mapping",
    step_names: set[str] | None = None,
    compensation: bool = False,
) -> dict:
    """키는 `<path|query|header|body>.<이름>`, 값은 표현식 문자열 또는 `{"$literal": v}`."""

    mapping = _loads(value, what)
    if mapping is None:
        return {}
    if not isinstance(mapping, dict):
        raise ActionDefinitionError(f"{what} 은 객체여야 합니다.")
    for key, expr in mapping.items():
        if not ARG_KEY_PATTERN.match(str(key)):
            raise ActionDefinitionError(
                f"{what} 키 '{key}' 가 규칙에 맞지 않습니다. "
                "path.<이름> · query.<이름> · header.<이름> · body.<점 경로> 중 하나여야 합니다."
            )
        if isinstance(expr, str):
            _check_expression(
                expr.strip(), f"{what}['{key}']", step_names=step_names, compensation=compensation
            )
            continue
        if isinstance(expr, dict) and set(expr.keys()) == {"$literal"}:
            continue
        raise ActionDefinitionError(
            f"{what}['{key}'] 값은 표현식 문자열(예: $this.code, $params.reason) 또는 "
            '{"$literal": <값>} 이어야 합니다.'
        )
    return mapping


def validate_steps(value: Any) -> list:
    """다단계(사가) 정의 (계약 §1.3). 비어 있으면 빈 배열 — 구형 단일 단계 정의로 본다.

    - `name` 은 `^[a-z][a-z0-9_]*$`, 액션 안에서 유일.
    - `system`·`operation_id` 필수. `title` 선택.
    - `compensation` 선택 — `{system?, operation_id, arg_mapping}`. system 을 비우면 그 단계의
      시스템으로 본다. 보상 매핑만 `$cancel.reason` 을 쓸 수 있다.
    - `$steps.<이름>` 은 전진 매핑에서는 **앞 단계**만, 보상 매핑에서는 자기 단계까지 가리킨다.
    """

    steps = _loads(value, "steps")
    if steps is None:
        return []
    if not isinstance(steps, list):
        raise ActionDefinitionError("steps 는 단계 객체의 배열이어야 합니다.")
    seen: list[str] = []
    cleaned: list[dict] = []
    for index, step in enumerate(steps):
        where = f"steps[{index}]"
        if not isinstance(step, dict):
            raise ActionDefinitionError(f"{where} 는 객체여야 합니다.")
        name = str(step.get("name") or "").strip()
        if not STEP_NAME_PATTERN.match(name):
            raise ActionDefinitionError(
                f"{where}.name '{name}' 은(는) 쓸 수 없습니다. 영문 소문자로 시작하고 소문자·숫자·밑줄만 씁니다."
            )
        if name in seen:
            raise ActionDefinitionError(f"단계 이름 '{name}' 이(가) 중복됩니다.")
        system = str(step.get("system") or "").strip()
        if not system:
            raise ActionDefinitionError(f"{where}({name}).system 이 비어 있습니다.")
        operation_id = str(step.get("operation_id") or "").strip()
        if not operation_id:
            raise ActionDefinitionError(f"{where}({name}).operation_id 가 비어 있습니다.")
        title = step.get("title") or ""
        if not isinstance(title, str):
            raise ActionDefinitionError(f"{where}({name}).title 은 문자열이어야 합니다.")
        mapping = validate_arg_mapping(
            step.get("arg_mapping"),
            what=f"{where}({name}).arg_mapping",
            step_names=set(seen),
        )
        entry: dict[str, Any] = {
            "name": name,
            "title": title.strip(),
            "system": system,
            "operation_id": operation_id,
            "arg_mapping": mapping,
        }
        comp = _loads(step.get("compensation"), f"{where}({name}).compensation")
        if comp not in (None, {}):
            if not isinstance(comp, dict):
                raise ActionDefinitionError(f"{where}({name}).compensation 은 객체여야 합니다.")
            comp_op = str(comp.get("operation_id") or "").strip()
            if not comp_op:
                raise ActionDefinitionError(f"{where}({name}).compensation.operation_id 가 비어 있습니다.")
            entry["compensation"] = {
                "system": str(comp.get("system") or "").strip() or system,
                "operation_id": comp_op,
                "arg_mapping": validate_arg_mapping(
                    comp.get("arg_mapping"),
                    what=f"{where}({name}).compensation.arg_mapping",
                    step_names={*seen, name},
                    compensation=True,
                ),
            }
        seen.append(name)
        cleaned.append(entry)
    return cleaned


def validate_policy(value: Any) -> list:
    """규칙 배열. 규칙이 없으면 **아무도 실행하지 못한다** (기본 거부, 계약 §1.2)."""

    rules = _loads(value, "policy")
    if rules is None:
        return []
    if not isinstance(rules, list):
        raise ActionDefinitionError("policy 는 규칙의 배열이어야 합니다.")
    cleaned = []
    for index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise ActionDefinitionError(f"policy[{index}] 는 객체여야 합니다.")
        unknown = set(rule.keys()) - POLICY_KEYS
        if unknown:
            raise ActionDefinitionError(
                f"policy[{index}] 에 알 수 없는 키가 있습니다: {', '.join(sorted(unknown))} "
                "(roles · when · description 만 씁니다)"
            )
        roles = rule.get("roles")
        if roles is not None and (
            not isinstance(roles, list) or not all(isinstance(r, str) and r for r in roles)
        ):
            raise ActionDefinitionError(f"policy[{index}].roles 는 문자열 배열이어야 합니다.")
        when = rule.get("when")
        if when is not None and not isinstance(when, str):
            raise ActionDefinitionError(f"policy[{index}].when 은 CEL 식 문자열이어야 합니다.")
        description = rule.get("description")
        if description is not None and not isinstance(description, str):
            raise ActionDefinitionError(f"policy[{index}].description 은 문자열이어야 합니다.")
        entry: dict[str, Any] = {}
        if roles:
            entry["roles"] = list(roles)
        if when and when.strip():
            entry["when"] = when.strip()
        if description:
            entry["description"] = description
        cleaned.append(entry)
    return cleaned


def _int(value: Any, what: str, minimum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ActionDefinitionError(f"{what} 는 정수여야 합니다.") from exc
    if isinstance(value, float) and value != number:
        raise ActionDefinitionError(f"{what} 는 정수여야 합니다.")
    if number < minimum:
        raise ActionDefinitionError(f"{what} 는 {minimum} 이상이어야 합니다.")
    return number


def validate_action(
    *,
    action_name: str,
    system: str = "",
    operation_id: str = "",
    description: str = "",
    parameters: Any = None,
    key_property: str = "",
    arg_mapping: Any = None,
    effect: str = "write",
    confirm_threshold: Any = DEFAULT_CONFIRM_THRESHOLD,
    max_targets: Any = DEFAULT_MAX_TARGETS,
    policy: Any = None,
    compensate: str = "",
    writeback_property: str = "",
    steps: Any = None,
) -> dict:
    """정의 전체를 검증하고 정규화된 dict 를 돌려준다. 어기면 `ActionDefinitionError`.

    `steps` 가 있으면 그것이 원천이다 — `system`·`operation_id`·`arg_mapping` 은 **첫 단계의
    값으로 덮어쓴다** (계약 §1.3 하위 호환: 구형 소비자는 첫 단계만 본다).
    """

    name = (action_name or "").strip()
    if not ACTION_NAME_PATTERN.match(name):
        raise ActionDefinitionError(
            f"액션 이름 '{action_name}' 은(는) 쓸 수 없습니다. 영문으로 시작하고 영문·숫자·밑줄만 씁니다."
        )
    clean_steps = validate_steps(steps)
    if clean_steps:
        first = clean_steps[0]
        system = first["system"]
        operation_id = first["operation_id"]
        arg_mapping = first["arg_mapping"]
    system = (system or "").strip()
    if not system:
        raise ActionDefinitionError("system(서비스 레지스트리 이름)이 비어 있습니다.")
    operation_id = (operation_id or "").strip()
    if not operation_id:
        raise ActionDefinitionError("operation_id 가 비어 있습니다.")
    effect = (effect or "write").strip()
    if effect not in EFFECTS:
        raise ActionDefinitionError(f"effect 는 {' | '.join(EFFECTS)} 중 하나여야 합니다.")
    key_property = (key_property or "").strip()
    if key_property and not PROPERTY_PATTERN.match(key_property):
        raise ActionDefinitionError(f"key_property '{key_property}' 은(는) 속성명으로 쓸 수 없습니다.")
    writeback_property = (writeback_property or "").strip()
    if writeback_property and not PROPERTY_PATTERN.match(writeback_property):
        raise ActionDefinitionError(
            f"writeback_property '{writeback_property}' 은(는) 속성명으로 쓸 수 없습니다."
        )
    compensate = (compensate or "").strip()
    if compensate and not ACTION_NAME_PATTERN.match(compensate):
        raise ActionDefinitionError(f"compensate '{compensate}' 은(는) 액션 이름이 아닙니다.")

    return {
        "action_name": name,
        "description": (description or "").strip(),
        "parameters": validate_parameters(parameters),
        "key_property": key_property,
        "system": system,
        "operation_id": operation_id,
        "arg_mapping": validate_arg_mapping(arg_mapping),
        "steps": clean_steps,
        "effect": effect,
        "confirm_threshold": _int(confirm_threshold, "confirm_threshold", 0),
        "max_targets": _int(max_targets, "max_targets", 1),
        "policy": validate_policy(policy),
        "compensate": compensate,
        "writeback_property": writeback_property,
    }


# ---------------------------------------------------------------------------
# 시스템 인증 설정 (계약 §8 · §9.1) — 비밀은 env **이름**만
# ---------------------------------------------------------------------------

#: 환경변수 이름. 값(비밀번호·토큰 자체)을 이 자리에 적는 실수를 막는다.
ENV_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
#: 로그인 본문 필드 이름 · 응답 토큰 위치(점 경로).
LOGIN_FIELD_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
TOKEN_PATH_PATTERN = re.compile(r"^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$")
_ENV_FIELDS = ("secret_env", "client_secret_env", "username_env", "password_env")


class AuthConfigError(ValueError):
    """시스템 인증 설정이 계약을 어긴다 (→ 422 invalid_params)."""


def validate_system_auth(auth: dict | None) -> dict | None:
    """`auth` 페이로드를 검증해 그대로(정규화해) 돌려준다.

    - 모든 kind: `*_env` 자리는 환경변수 이름 형식만.
    - `login_token`(계약 §9.1): `token_url` http(s) 필수, `username_env`·`password_env` 필수,
      `login_body` 는 JSON 객체(문자열이면 푼다), 필드 이름·`token_path` 형식, `ttl_seconds` 양의 정수.
      기본값(loginId · password · token · Authorization · Bearer)은 비어 있으면 실행기가 채운다.
    """

    if not auth:
        return auth
    for field in _ENV_FIELDS:
        value = auth.get(field)
        if value and not ENV_NAME_PATTERN.match(str(value)):
            raise AuthConfigError(
                f"auth.{field} '{value}' 은(는) 환경변수 이름이 아닙니다 — 비밀 값이 아니라 "
                "그 값을 담은 환경변수 이름(영문·숫자·_)을 적습니다."
            )
    if auth.get("kind") != "login_token":
        return auth
    token_url = str(auth.get("token_url") or "")
    if not re.match(r"^https?://\S+$", token_url):
        raise AuthConfigError("login_token 의 token_url(로그인 주소)은 http(s) URL 이어야 합니다.")
    for field in ("username_env", "password_env"):
        if not auth.get(field):
            raise AuthConfigError(f"login_token 에는 auth.{field}(환경변수 이름)가 필요합니다.")
    for field in ("username_field", "password_field"):
        value = auth.get(field)
        if value and not LOGIN_FIELD_PATTERN.match(str(value)):
            raise AuthConfigError(f"auth.{field} '{value}' 은(는) 필드 이름으로 쓸 수 없습니다.")
    token_path = auth.get("token_path")
    if token_path and not TOKEN_PATH_PATTERN.match(str(token_path)):
        raise AuthConfigError(f"auth.token_path '{token_path}' 은(는) 점 경로가 아닙니다 (예: token, data.accessToken).")
    header = auth.get("header")
    if header and not re.match(r"^[A-Za-z0-9-]+$", str(header)):
        raise AuthConfigError(f"auth.header '{header}' 은(는) 헤더 이름이 아닙니다.")
    body = auth.get("login_body")
    if body is not None:
        if isinstance(body, str):
            try:
                body = json.loads(body) if body.strip() else None
            except ValueError as exc:
                raise AuthConfigError(f"auth.login_body 가 올바른 JSON 이 아닙니다: {exc}") from exc
        if body is not None and not isinstance(body, dict):
            raise AuthConfigError("auth.login_body 는 JSON 객체여야 합니다 (예: {\"tenant\": \"standard\"}).")
        secret_key = str(auth.get("password_field") or "password")
        if isinstance(body, dict) and secret_key in body:
            raise AuthConfigError(
                f"auth.login_body 에 '{secret_key}' 를 넣지 않습니다 — 비밀번호는 password_env 로만."
            )
        cleaned = dict(auth)
        if body:
            cleaned["login_body"] = body
        else:
            cleaned.pop("login_body", None)
        auth = cleaned
    ttl = auth.get("ttl_seconds")
    if ttl is not None and (not isinstance(ttl, int) or isinstance(ttl, bool) or ttl <= 0):
        raise AuthConfigError("auth.ttl_seconds 는 양의 정수여야 합니다.")
    return auth
