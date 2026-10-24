"""자연어 요청 → `DashboardSpec` 패치.

**LLM 이 하는 일은 하나뿐이다 — 사용자의 말을 패치로 옮기는 것.** 위젯 종류를 고르지도,
질의를 짜지도, 코드를 실행하지도 않는다. 낸 패치는 결정적 검증(`spec_store.apply_patch`)을
통과해야 하고, 통과해도 **적용되지 않는다** — diff 를 사람이 승인해야 적용된다.

지시문은 `skills/dashboard-edit/SKILL.md` 하나가 원천이다. 여기서는 **값만** 라벨 블록으로
넘긴다 (constitution — "지시문과 값을 섞지 않는다"). 이 파일에 프롬프트 문장을 적으면
스킬 파일과 두 벌이 되고, 한쪽만 고쳐진 채로 갈라진다.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ...shared.kernel.settings import get_settings
from .models import DashboardSpec

SKILL_NAME = "dashboard-edit"

#: CLI 에이전트 한 턴의 상한. 넘으면 UI 가 멈춰 있는 것처럼 보인다.
CLI_TIMEOUT_SECONDS = 180

#: agent-bridge 에 붙일 때 쓰는 서버 이름. `cliagents_backend` 와 같게 맞춘다 —
#: 도구 이름이 `mcp__<서버>__<도구>` 로 만들어지므로 이름이 다르면 허용 목록이 어긋난다.
MCP_SERVER_NAME = "ontology-studio"

#: 이 모드가 주는 도구. `agent_bridge_mcp` 의 `dashboard` 엔드포인트가 노출하는 것과
#: **같은 함수 객체**다 (spec 004 FR-011).
BRIDGE_TOOLS = ("dashboard_get", "widget_recommend", "dashboard_patch")


def _bridge_url() -> str:
    """`agent_bridge_mcp` 의 dashboard 엔드포인트. 백엔드 자신에 붙는다."""

    settings = get_settings()
    host = settings.backend_host
    # 0.0.0.0 은 바인드 주소지 접속 주소가 아니다 (constitution VI).
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    return f"http://{host}:{settings.backend_port}/mcp/agent-bridge/dashboard/"

#: 모델이 낼 것의 형태. 지시문이 아니라 **계약**이라 여기 둔다 — 스킬은 사람이 읽는
#: 방법론이고, 이것은 파서가 의존하는 구조다.
_RESPONSE_CONTRACT = (
    '{"patch": [ ... ], "note": "한 문장 설명"}\n'
    '패치 항목은 넷 중 하나입니다.\n'
    '  값 바꾸기     {"op":"set",    "widget_id":"w1", "field":"time_grain", "value":"month"}\n'
    '  목록에 더하기 {"op":"add",    "widget_id":"w1", "field":"dimensions", "value":"plant_type"}\n'
    '  위젯 더하기   {"op":"add",    "value":{"id":"w9","class_name":"UsSubstation"}}\n'
    '  위젯 지우기   {"op":"remove", "widget_id":"w1"}\n'
    'measures 는 객체 목록입니다: [{"property":"generation_mwh","agg":"sum"}]. '
    'agg 는 count/sum/avg/min/max 중 하나입니다.'
)


class AskUnavailable(RuntimeError):
    """LLM 을 부를 수 없다. 설정이 없거나 호출이 실패했다."""


def _skill_body() -> str:
    from ..agent_session.skill_registry import load_skill

    return load_skill(SKILL_NAME).body


def load_compose_skill() -> str:
    """자동 구성의 지시문. 편집과 다른 일이므로 스킬도 다르다 (spec 005)."""

    from ..agent_session.skill_registry import load_skill

    return load_skill("dashboard-compose").body


def _context_block(spec: DashboardSpec, graph_map: dict, profiles: dict,
                   widget_id: str) -> str:
    """에이전트에게 넘기는 **값**. 문장이 아니라 사실만 담는다."""

    widgets = []
    for w in spec.widgets:
        entry = {
            "id": w.id, "class_name": w.class_name, "widget_kind": w.widget_kind,
            "rule": w.rule, "dimensions": w.dimensions,
            "measures": [{"property": m.property, "agg": m.agg} for m in w.measures],
            "time_grain": w.time_grain, "pinned": w.pinned, "title": w.title,
        }
        if w.id == widget_id:
            entry["selected"] = True
        widgets.append(entry)

    classes = {}
    for name, prof in profiles.items():
        classes[name] = {
            "properties": [
                {"name": p.name, "role": p.role, "type": p.type,
                 "distinct_count": p.distinct_count}
                for p in prof.properties
            ],
        }
    for c in graph_map.get("classes") or []:
        classes.setdefault(c["class_name"], {"property_names": c.get("property_names") or []})

    return (
        "[대시보드]\n" + json.dumps(
            {"name": spec.name, "widgets": widgets,
             "params": list(spec.params.keys()),
             "global_filters": [g.model_dump() for g in spec.global_filters]},
            ensure_ascii=False, indent=1)
        + "\n\n[선택된 위젯]\n" + (widget_id or "(없음 — 대시보드 전체가 대상입니다)")
        + "\n\n[사용 가능한 클래스와 속성]\n"
        + json.dumps(classes, ensure_ascii=False, indent=1)[:6000]
        + "\n\n[응답 형식]\n" + _RESPONSE_CONTRACT
    )


def _extract_json(text: str) -> dict | None:
    """모델이 코드 펜스나 설명을 섞어도 JSON 을 건진다. 없으면 None.

    **정규식으로 자르지 않는다.** `\{.*?\}` 는 비탐욕적이라 중첩 객체의 **첫** `}` 에서
    끊긴다 — `{"patch":[{"op":"set","value":[{"property":"x"}]}]}` 에서
    `…"property":"x"}` 까지만 잘려 파싱이 실패한다. 실측으로 겪었고, 증상은
    "에이전트가 답을 안 했다" 로 보여서 원인을 짚기 어려웠다.

    그래서 여는 괄호부터 **균형이 맞는 곳까지** 직접 센다. 문자열 안의 괄호와 이스케이프도
    건너뛴다.

    **없는 것이 오류는 아니다.** 에이전트가 "그 속성은 없습니다" 라고 거절하는 것은 옳은
    행동이고, 그때는 산문으로 답한다.
    """

    if not text:
        return None

    for start in range(len(text)):
        if text[start] != "{":
            continue
        depth = 0
        in_string = False
        escaped = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        parsed = json.loads(text[start:i + 1])
                    except ValueError:
                        break          # 이 시작점은 아니다. 다음 `{` 부터 다시
                    if isinstance(parsed, dict):
                        return parsed
                    break
        # 균형이 안 맞으면 다음 여는 괄호를 시도한다
    return None


def _call_cli(system: str, user: str) -> str:
    """설치된 CLI 에이전트(claude-code · codex)를 **한 턴** 부른다.

    이쪽이 기본이다. 이유가 둘이다.

    1. **API 키가 필요 없다.** CLI 는 자기 `$HOME` 의 인증 상태를 쓴다. 실제로 이 환경의
       `OPENAI_API_KEY` 는 만료돼 401 이 났는데, CLI 경로는 그것과 무관하다.
    2. spec 004 가 만든 경로를 재사용한다. 에이전트 백엔드를 `AGENT_BACKEND` 로 갈아
       끼우는 것이 이 플랫폼의 규약이고, 대시보드만 자기 LLM 을 직접 부르면 그 규약에서
       벗어난다.

    스트리밍도 MCP 도 붙이지 않는다 — 여기서 필요한 것은 한 번의 질문과 한 번의 JSON
    답이고, 도구는 이미 서버가 검증 단계에서 대신 지킨다.
    """

    import subprocess

    settings = get_settings()
    agent_id = (settings.external_agent_id or "claude-code").strip()
    try:
        from cliagents import Surface, registry
    except ImportError as exc:  # pragma: no cover
        raise AskUnavailable(f"cliagents 를 불러올 수 없습니다: {exc}") from exc

    try:
        provider = registry.resolve(agent_id, surface=Surface.TERMINAL)
        executable = provider.resolve_executable()
    except Exception as exc:  # noqa: BLE001
        raise AskUnavailable(
            f"CLI 에이전트 '{agent_id}' 를 찾지 못했습니다: {exc}. "
            "설치하거나 인스펙터에서 직접 고칠 수 있습니다.") from exc

    prompt = f"{system}\n\n---\n\n{user}"
    if agent_id == "codex":
        argv = [executable, "exec", "--skip-git-repo-check", prompt]
    else:
        # 도구를 하나도 주지 않는다. 이 턴이 할 일은 JSON 을 만드는 것뿐이다.
        argv = [executable, "-p", prompt, "--output-format", "text",
                "--allowed-tools", ""]

    try:
        done = subprocess.run(argv, capture_output=True, text=True,
                              timeout=CLI_TIMEOUT_SECONDS)
    except FileNotFoundError as exc:
        raise AskUnavailable(f"'{executable}' 을 실행할 수 없습니다: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise AskUnavailable(
            f"CLI 에이전트가 {CLI_TIMEOUT_SECONDS}초 안에 답하지 않았습니다.") from exc

    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip()[:300]
        raise AskUnavailable(f"CLI 에이전트가 실패했습니다 (exit {done.returncode}): {detail}")
    return done.stdout or ""


def stream_cli(system: str, user: str):
    """CLI 에이전트를 부르면서 **진행을 이벤트로 흘린다.**

    이벤트 이름은 `cliagents_backend` 와 같게 맞춘다 — `token` · `tool_start` ·
    `tool_result` · `error`. 화면이 두 곳에서 같은 모양으로 로그를 그리게 하기 위해서다.
    새 어휘를 만들면 프론트에 분기가 하나 더 생긴다.

    마지막에 `("final", 전체 텍스트)` 를 낸다 — 파싱은 호출자가 한다.
    """

    import subprocess

    settings = get_settings()
    agent_id = (settings.external_agent_id or "claude-code").strip()
    try:
        from cliagents import Surface, registry
    except ImportError as exc:  # pragma: no cover
        raise AskUnavailable(f"cliagents 를 불러올 수 없습니다: {exc}") from exc
    try:
        provider = registry.resolve(agent_id, surface=Surface.TERMINAL)
        executable = provider.resolve_executable()
    except Exception as exc:  # noqa: BLE001
        raise AskUnavailable(
            f"CLI 에이전트 '{agent_id}' 를 찾지 못했습니다: {exc}") from exc

    prompt = f"{system}\n\n---\n\n{user}"
    if agent_id == "codex":
        # codex 의 exec 는 구조화 스트림을 주지 않는다. 줄 단위로 흘린다.
        argv = [executable, "exec", "--skip-git-repo-check", prompt]
        structured = False
    else:
        # **도구를 준다.** 안 주면 스킬의 "위젯 종류를 직접 고르지 말고
        # `widget_recommend` 를 불러라" 가 죽은 지시가 된다 — 에이전트는 부를 수단이
        # 없으니 자기가 고르고, 결정성이 거기서 깨진다.
        #
        # `--strict-mcp-config` 로 사용자 머신의 다른 서버를 물려받지 않게 한다
        # (`cliagents_backend` 와 같은 이유).
        mcp_config = json.dumps({"mcpServers": {
            MCP_SERVER_NAME: {"type": "http", "url": _bridge_url()},
        }})
        argv = [executable, "-p", prompt,
                "--output-format", "stream-json", "--verbose",
                "--mcp-config", mcp_config, "--strict-mcp-config",
                "--allowed-tools", ",".join(
                    f"mcp__{MCP_SERVER_NAME}__{t}" for t in BRIDGE_TOOLS)]
        structured = True

    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, bufsize=1)
    collected: list[str] = []
    try:
        for line in proc.stdout:
            line = line.rstrip("\n")
            if not line:
                continue
            if not structured:
                collected.append(line)
                yield "token", {"text": line}
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("type")
            if kind == "assistant":
                for block in (event.get("message") or {}).get("content") or []:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text" and block.get("text"):
                        collected.append(block["text"])
                        yield "token", {"text": block["text"]}
                    elif block.get("type") == "tool_use":
                        yield "tool_start", {"tool_call_id": block.get("id", ""),
                                             "name": block.get("name", ""),
                                             "args": block.get("input") or {}}
            elif kind == "user":
                for block in (event.get("message") or {}).get("content") or []:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        yield "tool_result", {"tool_call_id": block.get("tool_use_id", ""),
                                              "content": str(block.get("content"))[:400]}
            elif kind == "result":
                if event.get("is_error"):
                    yield "error", {"message": str(event.get("result"))[:400]}
                elif event.get("result"):
                    collected.append(str(event["result"]))
    finally:
        proc.stdout.close()
        code = proc.wait()
        err = (proc.stderr.read() or "").strip()
        proc.stderr.close()

    if code != 0:
        raise AskUnavailable(f"CLI 에이전트가 실패했습니다 (exit {code}): {err[:300]}")
    yield "final", {"text": "\n".join(collected)}


def _call_openai(system: str, user: str) -> str:
    """`AGENT_BACKEND=deepagents` 일 때의 경로. API 키를 쓴다."""

    settings = get_settings()
    if not settings.openai_api_key:
        raise AskUnavailable(
            "OPENAI_API_KEY 가 없어 자연어 편집을 쓸 수 없습니다. "
            "AGENT_BACKEND=cliagents 로 CLI 에이전트를 쓰거나, "
            "인스펙터에서 직접 고칠 수 있습니다.")
    try:
        from openai import OpenAI
    except ImportError as exc:  # pragma: no cover
        raise AskUnavailable(f"openai 패키지를 불러올 수 없습니다: {exc}") from exc

    kwargs: dict[str, Any] = {"api_key": settings.openai_api_key}
    if settings.openai_base_url:
        kwargs["base_url"] = settings.openai_base_url
    client = OpenAI(**kwargs)
    model = (settings.major_model or "").split(":")[-1] or "gpt-4.1"
    try:
        completion = client.chat.completions.create(
            model=model,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
            response_format={"type": "json_object"},
        )
    except Exception as exc:  # noqa: BLE001
        raise AskUnavailable(f"모델 호출에 실패했습니다: {exc}") from exc
    return completion.choices[0].message.content or ""


def _call_model(system: str, user: str) -> str:
    """`AGENT_BACKEND` 가 고른다 — 스튜디오의 다른 경로와 같은 스위치다 (spec 004).

    CLI 가 없으면 API 키 경로로 넘어간다. 둘 다 없으면 그 사실을 말한다.
    """

    backend = (get_settings().agent_backend or "").strip().lower()
    if backend == "deepagents":
        return _call_openai(system, user)
    try:
        return _call_cli(system, user)
    except AskUnavailable as cli_error:
        try:
            return _call_openai(system, user)
        except AskUnavailable as api_error:
            raise AskUnavailable(f"{cli_error} / 대체 경로도 실패: {api_error}") from cli_error


async def ask(dashboard_id: str, question: str, widget_id: str = "") -> dict:
    """자연어 → 검증된 패치 제안. **적용하지 않는다.**"""

    from . import spec_store
    from .profile import build_profile, fetch_map

    spec = spec_store.load(dashboard_id)
    graph_map = await fetch_map()

    profiles = {}
    for widget in spec.widgets:
        if widget.class_name in profiles:
            continue
        try:
            profiles[widget.class_name] = await build_profile(
                widget.class_name, widget.schema_name, graph_map=graph_map)
        except Exception:  # noqa: BLE001 - 프로파일이 없어도 요청은 처리한다
            continue

    system = _skill_body()
    user = f"[사용자 요청]\n{question}\n\n" + _context_block(
        spec, graph_map, profiles, widget_id)

    raw = _call_model(system, user)
    parsed = _extract_json(raw)
    if parsed is None:
        # 에이전트가 패치 대신 말로 답했다 — 대개 요청을 거절한 것이다. 그대로 전한다.
        return {"valid": False, "applied": False, "diff": [], "errors": [],
                "patch": [], "no_patch": True,
                "note": raw.strip()[:600] or "에이전트가 답하지 않았습니다.",
                "question": question}

    patch = parsed.get("patch") or []
    if not isinstance(patch, list):
        return {"valid": False, "applied": False, "diff": [], "patch": [],
                "errors": [{"path": "$.patch", "reason": "patch 가 목록이 아닙니다."}],
                "note": parsed.get("note", ""), "question": question}

    patch = await _engine_owns_widget_kind(patch)

    result = spec_store.apply_patch(spec, patch, graph_map)
    result.pop("draft", None)
    result["applied"] = False        # 언제나. 승인해야 적용된다 (FR-052)
    result["patch"] = patch
    result["note"] = parsed.get("note", "")
    result["question"] = question
    return result


async def ask_stream(dashboard_id: str, question: str, widget_id: str = ""):
    """`ask` 와 같은 일을 하되 **진행을 흘린다.**

    검증·diff 는 그대로다 — 흘리는 것은 에이전트가 무엇을 하고 있는지이고, 결론은 마지막
    `result` 이벤트 하나다. 중간 로그를 보고 사용자가 판단하지 않는다.
    """

    from . import spec_store
    from .profile import build_profile, fetch_map

    spec = spec_store.load(dashboard_id)
    graph_map = await fetch_map()

    profiles = {}
    for widget in spec.widgets:
        if widget.class_name in profiles:
            continue
        try:
            profiles[widget.class_name] = await build_profile(
                widget.class_name, widget.schema_name, graph_map=graph_map)
        except Exception:  # noqa: BLE001
            continue

    system = _skill_body()
    user = f"[사용자 요청]\n{question}\n\n" + _context_block(
        spec, graph_map, profiles, widget_id)

    backend = (get_settings().agent_backend or "").strip().lower()
    raw = ""
    if backend == "deepagents":
        yield "tool_start", {"name": "openai.chat", "args": {"model": "major"}}
        raw = _call_openai(system, user)
    else:
        try:
            for kind, payload in stream_cli(system, user):
                if kind == "final":
                    raw = payload["text"]
                else:
                    yield kind, payload
        except AskUnavailable as cli_error:
            yield "token", {"text": f"CLI 경로 실패 — API 키 경로로 넘어갑니다. ({cli_error})"}
            raw = _call_openai(system, user)

    parsed = _extract_json(raw)
    if parsed is None:
        yield "result", {"valid": False, "applied": False, "diff": [], "errors": [],
                         "patch": [], "no_patch": True,
                         "note": raw.strip()[:600] or "에이전트가 답하지 않았습니다.",
                         "question": question}
        return

    patch = parsed.get("patch") or []
    if not isinstance(patch, list):
        yield "result", {"valid": False, "applied": False, "diff": [], "patch": [],
                         "errors": [{"path": "$.patch", "reason": "patch 가 목록이 아닙니다."}],
                         "note": parsed.get("note", ""), "question": question}
        return

    patch = await _engine_owns_widget_kind(patch)

    result = spec_store.apply_patch(spec, patch, graph_map)
    result.pop("draft", None)
    result["applied"] = False
    result["patch"] = patch
    result["note"] = parsed.get("note", "")
    result["question"] = question
    yield "result", result


async def _engine_owns_widget_kind(patch: list) -> list:
    """위젯을 **더하는** 패치는 종류를 엔진에게 다시 묻는다.

    스킬이 "위젯 종류를 직접 고르지 말고 `widget_recommend` 를 불러라" 고 적어 두었지만,
    지시는 지켜지지 않을 수 있다 — 실측에서 MCP 연결이 늦어 도구를 못 쓰자 에이전트가
    스스로 `table` 을 골랐다. 그러면 "같은 데이터는 언제나 같은 위젯" 이라는 전제가
    조용히 깨진다.

    그래서 **클래스 이름만 받고 나머지는 엔진이 채운다.** 지시가 아니라 구조로 막는다.
    사용자가 종류를 명시했다면 `set` 으로 오므로 이 경로를 타지 않는다.
    """

    from . import service

    out = []
    for op in patch:
        action = (op.get("op") or "set").lower()
        value = op.get("value")
        if action not in ("add", "append") or op.get("field") or not isinstance(value, dict):
            out.append(op)
            continue
        class_name = value.get("class_name")
        if not class_name:
            out.append(op)
            continue
        try:
            rec = await service.recommend_for(class_name, value.get("schema_name"))
        except Exception:  # noqa: BLE001 - 추천이 안 되면 에이전트 안을 그대로 검증에 맡긴다
            out.append(op)
            continue
        if rec.get("guard") or not rec.get("primary"):
            out.append(op)
            continue
        widget = dict(rec["primary"])
        # 에이전트가 정해도 되는 것은 자리와 제목뿐이다.
        if isinstance(value.get("layout"), dict):
            widget["layout"] = value["layout"]
        if value.get("title"):
            widget["title"] = value["title"]
        out.append({**op, "value": widget})
    return out
