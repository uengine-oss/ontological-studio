"""Drive an external CLI coding agent instead of the in-process LangChain graph.

The studio's tools are not handed to this agent as Python callables — they are
served over MCP (`agent_bridge_mcp`), and the system prompt is handed over as a
skill file. So the CLI agent gets the same capabilities through the two channels
it natively understands.

This module deliberately imports **no** langchain / langgraph / deepagents. The
`cliagents` backend has to work on a machine where those packages are absent —
the external agent brings its own model, so nothing in this path needs them.

`cliagents` handles what differs between agents that is *not* about running them
headlessly: detection, where each agent reads its skill files from, and process
ownership (`ManagedProcess` — one child, in its own process group, cleaned up
however the turn ends). What stays here is what differs per agent: the argv and
the output parsing, in `_RUNNERS`.
"""

from __future__ import annotations

import json
import os
import queue
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from cliagents import ArtifactBundle, DirectorySink, ManagedProcess, Surface, registry

from ...shared.kernel.settings import get_settings
from ...shared.logging import SmartLogger
from .skill_registry import environment_binding_block, load_skill

#: Name the MCP server is registered under; the agent sees its tools prefixed
#: with this, so it appears in transcripts and allow-lists.
MCP_SERVER_NAME = "ontology-studio"

#: How long a single agent turn may take before it is killed.
TURN_TIMEOUT_SECONDS = 1800

#: Claude Code's built-in "ask the human" tool. Reported to the UI as its own
#: event rather than as tool activity, because it needs an answer, not a chip.
#:
#: Measured: Claude Code does **not** offer this tool in headless `-p` mode, so
#: today the branch never fires — an agent that wants a decision asks for it in
#: prose instead, and the user answers through the steering channel. The
#: handling stays because it costs almost nothing and the structured form is
#: strictly better UI whenever an agent does emit it.
ASK_USER_TOOL = "AskUserQuestion"


# ---------------------------------------------------------------------------
# LangGraph-shaped return values, without depending on LangGraph
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Message:
    """Duck-typed stand-in for a LangChain message.

    Consumers (`ontology_mcp.adapters._final_text`, `sources.NodeRecorder`)
    identify messages by `.type` / `.content` / `.tool_call_id` rather than by
    class, so plain objects carrying those attributes are enough.
    """

    type: str  # "ai" | "tool"
    content: str
    name: str = ""
    tool_call_id: str = ""
    tool_calls: list = field(default_factory=list)


@dataclass(frozen=True)
class _State:
    """What `.get_state()` returns — only `.values` is ever read."""

    values: dict


# ---------------------------------------------------------------------------
# Normalized turn events
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TurnEvent:
    """One thing that happened during a turn, in agent-neutral form.

    `kind` is one of: "token", "tool_start", "tool_result", "error".
    """

    kind: str
    data: dict


def _tool_display_name(raw: str) -> str:
    """Strip the MCP namespace prefix agents add to served tool names.

    Claude Code reports `mcp__ontology-studio__schema_get`; the UI and the
    logging in `generate_sse` expect the bare `schema_get` that the studio's own
    tool list uses.
    """

    if raw.startswith("mcp__"):
        return raw.rsplit("__", 1)[-1]
    return raw


def _emitted_skill_dir(provider, name: str) -> str:
    """Workspace-relative folder a provider places this skill's files in.

    Derived from the provider's own layout rather than hardcoded, so the path
    the agent is told about is by construction the path `emit` wrote to.
    """

    template = getattr(provider.layout, "skill_path", None)
    if not template:
        return name
    return os.path.dirname(template.format(name=name)) or name


def _host_environment_block(workspace: str, skill_dir: str) -> str:
    """Where this run's directories are, for an agent running on the host.

    Values only. The skill body says what to do with uploads and output; saying
    it again here would put half the instructions in Python, where a user who
    installed only the skill folder never sees them.
    """

    return "\n\n" + environment_binding_block(
        skill_dir=skill_dir,
        uploads=f"{workspace}/uploads",
        output=f"{workspace}/output",
    )


#: Tools that are the CLI's own bookkeeping rather than work on the project.
#: `ToolSearch` is how Claude Code discovers deferred MCP tools; reporting it
#: would put a step in the UI that corresponds to nothing the user asked for.
_INTERNAL_TOOLS = frozenset({"ToolSearch", "TodoWrite"})


def _is_reportable_tool(raw: str) -> bool:
    """Should this tool call show up as studio activity?

    Both the studio's MCP tools and the agent's own file/exec tools are real
    work now — it writes the parser with Write and runs it with Bash — so both
    are reported. Only internal machinery is hidden.
    """

    return raw not in _INTERNAL_TOOLS


def _as_text(value) -> str:
    """Flatten an MCP/Anthropic content field into plain text."""

    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for block in value:
            if isinstance(block, dict):
                parts.append(block.get("text") or block.get("content") or "")
            else:
                parts.append(str(block))
        return "".join(p for p in parts if isinstance(p, str))
    if value is None:
        return ""
    return str(value)


# ---------------------------------------------------------------------------
# Per-agent headless execution
# ---------------------------------------------------------------------------

def _run(argv: list[str], cwd: str, env: dict) -> ManagedProcess:
    """Start a CLI turn, streaming its stdout lines.

    `ManagedProcess` rather than a bare `Popen` for the lifecycle: its own
    process group (so the agent's MCP servers and shells go when it goes), a
    continuously drained stderr (an undrained pipe fills at ~64 KB and wedges
    the turn), and cleanup that still happens when nobody calls `close`.
    """

    return ManagedProcess.spawn(argv, cwd=cwd, env=env)


def _user_message(text: str) -> str:
    """One line of Claude Code's `stream-json` input format."""

    return json.dumps({
        "type": "user",
        "message": {"role": "user", "content": [{"type": "text", "text": text}]},
    }, ensure_ascii=False) + "\n"


def _claude_code_turn(ctx: "_TurnContext"):
    """Claude Code: `stream-json` in *both* directions.

    Input is streamed rather than passed as an argv prompt so the turn stays
    open to further user messages while the agent works — that is what makes
    mid-run steering possible. The process ends when we close stdin, which we
    do once the agent reports a result and nothing more is queued.

    MCP is passed inline with `--mcp-config` plus `--strict-mcp-config` so the
    turn cannot inherit unrelated servers from the user's machine, and the
    session id carries conversation history across turns.
    """

    mcp_config = json.dumps(
        {"mcpServers": {MCP_SERVER_NAME: {"type": "http", "url": ctx.mcp_url}}}
    )
    argv = [
        ctx.executable,
        "-p",
        "--input-format", "stream-json",
        "--output-format", "stream-json",
        "--verbose",
        "--mcp-config", mcp_config,
        "--strict-mcp-config",
        # No tool allow-list: the agent runs on the host with the studio's
        # workspace as its cwd, so its own Read/Write/Bash operate directly on
        # the files the studio serves. Forcing every file touch through the
        # sandbox tools would only add the `/workspace` indirection back.
        "--permission-mode", "bypassPermissions",
        "--append-system-prompt", ctx.system_prompt,
    ]
    if ctx.session_id:
        argv += ["--resume", ctx.session_id]
    else:
        # A fresh id per conversation rather than one derived from the thread:
        # a derived id would already exist after a backend restart, and Claude
        # Code rejects `--session-id` for a session it has seen before.
        new_session = str(uuid.uuid4())
        argv += ["--session-id", new_session]
        yield TurnEvent("session", {"session_id": new_session})

    proc = _run(argv, ctx.workspace, ctx.env)
    try:
        _send(proc, ctx.prompt)
        #: Messages pushed in that the agent has not answered yet.
        outstanding = 1
        #: True while we are waiting for the abort we asked for to come back.
        interrupted = False

        final_text = ""
        # Results carry only the call id, so remember which calls we reported.
        reported_calls: set[str] = set()
        for line in proc.lines():
            event = _parse_json_line(line)
            if event is None:
                continue
            kind = event.get("type")
            if kind == "assistant":
                for block in event.get("message", {}).get("content", []) or []:
                    if not isinstance(block, dict):
                        continue
                    if block.get("type") == "text" and block.get("text"):
                        yield TurnEvent("token", {"text": block["text"]})
                    elif block.get("type") == "tool_use":
                        name = block.get("name", "")
                        if name == ASK_USER_TOOL:
                            # The agent wants a decision. Surface it as its own
                            # event so the UI can render the choices, and let the
                            # answer come back through the steering channel.
                            yield TurnEvent("ask_user", {
                                "tool_call_id": block.get("id", ""),
                                "questions": (block.get("input") or {}).get("questions", []),
                            })
                            continue
                        if not _is_reportable_tool(name):
                            continue
                        reported_calls.add(block.get("id", ""))
                        yield TurnEvent("tool_start", {
                            "tool_call_id": block.get("id", ""),
                            "name": _tool_display_name(name),
                            "args": block.get("input") or {},
                        })
            elif kind == "user":
                for block in event.get("message", {}).get("content", []) or []:
                    if not isinstance(block, dict) or block.get("type") != "tool_result":
                        continue
                    if block.get("tool_use_id") not in reported_calls:
                        continue
                    yield TurnEvent("tool_result", {
                        "tool_call_id": block.get("tool_use_id", ""),
                        "content": _as_text(block.get("content")),
                    })
            elif kind == "result":
                if event.get("is_error"):
                    if interrupted:
                        # An interrupt we asked for reports as an error result.
                        # That is the steering working, not a failure.
                        interrupted = False
                        outstanding -= 1
                        continue
                    yield TurnEvent("error", {
                        "message": _as_text(event.get("result")) or "agent run failed",
                    })
                    break
                final_text = _as_text(event.get("result"))
                # Every message we pushed in gets its own result. Closing stdin
                # at the first one would cut off the steering we just sent, so
                # keep reading until the agent has answered all of them.
                outstanding -= 1
                if outstanding <= 0 and not ctx.has_steering():
                    break

            # Deliver anything the user typed mid-run as soon as we notice it.
            for text in ctx.drain_steering():
                yield TurnEvent("steered", {"text": text})
                # Stop the work in flight first, or the new instruction is only
                # read after the agent finishes what the user just cancelled.
                _interrupt(proc)
                _send(proc, text)
                outstanding += 1
                interrupted = True
                final_text = ""

        _close_stdin(proc)
        yield from _finish(proc, final_text, ctx)
    finally:
        # However this turn ended — a normal finish, an exception, or the host
        # abandoning the generator because its client disconnected — the CLI and
        # everything it started go with it. Claude Code reading `stream-json`
        # off an open stdin has no reason to ever exit by itself, so without
        # this a dropped turn stays resident for the life of the backend.
        proc.close()


def _send(proc: ManagedProcess, text: str) -> None:
    """Push a user message into a running turn."""

    proc.write(_user_message(text))


def _interrupt(proc: ManagedProcess) -> None:
    """Ask the agent to stop what it is doing, right now.

    Without this a steering message only lands once the agent finishes the task
    it is already on — which for a long build is far too late to be steering.
    The control channel is the same one the SDK's `interrupt()` uses.
    """

    proc.write(json.dumps({
        "type": "control_request",
        "request_id": f"steer-{uuid.uuid4().hex[:8]}",
        "request": {"subtype": "interrupt"},
    }) + "\n")


def _close_stdin(proc: ManagedProcess) -> None:
    proc.close_stdin()


def _codex_turn(ctx: "_TurnContext"):
    """Codex: `exec --json` events, with the final answer read from a file.

    The `--json` event schema has changed across Codex releases, so progress
    events are parsed best-effort while the answer itself comes from
    `--output-last-message`, which is stable.
    """

    last_message_file = Path(ctx.workspace) / ".ontology-studio-last-message.txt"
    # `codex exec resume` accepts a narrower flag set than `codex exec` — no
    # `--cd`, no `--sandbox`. Expressing both as `-c` overrides keeps one option
    # list valid for either form; the working root comes from the child's cwd.
    options = [
        "--json",
        "--skip-git-repo-check",
        "--output-last-message", str(last_message_file),
        # Measured: `approval_policy="never"` still leaves MCP tool calls
        # waiting for an approver that headless mode does not have, and they
        # come back as "user cancelled MCP tool call". This is the flag that
        # actually clears every prompt. Consistent with running on the host
        # filesystem by design — the studio is the sandbox boundary here.
        "--dangerously-bypass-approvals-and-sandbox",
        "-c", f'mcp_servers.{_CODEX_SERVER_KEY}.url="{ctx.mcp_url}"',
        "-c", f'mcp_servers.{_CODEX_SERVER_KEY}.tool_timeout_sec=180',
    ]
    prompt = f"{ctx.system_prompt}\n\n---\n\n{ctx.prompt}"
    # Codex assigns its own session ids, so a follow-up turn resumes the id its
    # previous turn reported. `--last` is not usable here: it picks the newest
    # session on the machine, which under concurrent studio sessions is somebody
    # else's conversation.
    if ctx.session_id:
        argv = [ctx.executable, "exec", "resume", *options, ctx.session_id, prompt]
    else:
        argv = [ctx.executable, "exec", *options, prompt]

    proc = _run(argv, ctx.workspace, ctx.env)
    try:
        # The prompt is an argv argument here, but Codex still treats an open
        # pipe as more input to come and blocks until it closes. It has no
        # streaming input mode, so close it straight away.
        _close_stdin(proc)
        for line in proc.lines():
            event = _parse_json_line(line)
            if event is None:
                continue
            session_id = _codex_session_id(event)
            if session_id:
                yield TurnEvent("session", {"session_id": session_id})
            for turn_event in _codex_events(event):
                yield turn_event

        final_text = ""
        if last_message_file.exists():
            final_text = last_message_file.read_text(encoding="utf-8", errors="replace").strip()
        yield from _finish(proc, final_text, ctx)
    finally:
        proc.close()


def _codex_session_id(event: dict) -> str:
    """Pull Codex's own session id out of whichever event announces it."""

    for container in (event, event.get("msg"), event.get("item"), event.get("thread")):
        if not isinstance(container, dict):
            continue
        for key in ("session_id", "conversation_id", "thread_id"):
            value = container.get(key)
            if isinstance(value, str) and value:
                return value
    return ""


def _codex_events(event: dict):
    """Best-effort mapping of one Codex JSONL event onto TurnEvents.

    Current Codex emits `{"type": "item.started"|"item.completed", "item": {...}}`;
    older builds used a flat `{"msg": {...}}`. Both are accepted, and anything
    unrecognized is skipped rather than guessed at.
    """

    envelope = event.get("type") or ""
    body = event.get("item") or event.get("msg") or event
    if not isinstance(body, dict):
        return
    kind = body.get("type") or ""
    call_id = str(body.get("id") or body.get("call_id") or "")

    if kind in ("agent_message", "agent_message_delta", "assistant_message"):
        # `item.started` for a message carries no text yet; only report the
        # completed one or the same sentence appears twice.
        if envelope == "item.started":
            return
        text = body.get("text") or body.get("message") or body.get("delta") or ""
        if text:
            yield TurnEvent("token", {"text": text})

    elif kind in ("mcp_tool_call", "command_execution", "function_call"):
        name = body.get("tool") or body.get("command") or body.get("name") or ""
        if not name:
            return
        if envelope == "item.completed":
            error = body.get("error") or {}
            yield TurnEvent("tool_result", {
                "tool_call_id": call_id,
                "name": _tool_display_name(str(name)),
                "content": _as_text(error.get("message")) if error
                           else _as_text(body.get("result") or body.get("output")),
            })
        else:
            yield TurnEvent("tool_start", {
                "tool_call_id": call_id,
                "name": _tool_display_name(str(name)),
                "args": body.get("arguments") or {},
            })

    elif kind in ("mcp_tool_call_begin",):
        invocation = body.get("invocation") or {}
        name = invocation.get("tool") or body.get("name") or ""
        if name:
            yield TurnEvent("tool_start", {
                "tool_call_id": call_id,
                "name": _tool_display_name(str(name)),
                "args": invocation.get("arguments") or {},
            })

    elif kind in ("mcp_tool_call_end", "function_call_output"):
        yield TurnEvent("tool_result", {
            "tool_call_id": call_id,
            "content": _as_text(body.get("result") or body.get("output")),
        })

    elif kind == "error":
        yield TurnEvent("error", {"message": _as_text(body.get("message")) or "codex reported an error"})


def _finish(proc: ManagedProcess, final_text: str, ctx: "_TurnContext"):
    """Wait for the process to end and emit the closing token / error event.

    Killing a timed-out or failed process is the caller's `finally` — this only
    decides what to report. `wait` returns None on timeout rather than raising,
    because a turn that ran too long is a message to the user, not an exception.
    """

    returncode = proc.wait(timeout=TURN_TIMEOUT_SECONDS)
    if returncode is None:
        yield TurnEvent("error", {"message": f"agent turn exceeded {TURN_TIMEOUT_SECONDS}s"})
        return

    if returncode != 0:
        # Read from the buffer the process drained all along: reading the pipe
        # only at the end is what lets a chatty CLI fill it and hang the turn.
        stderr = proc.stderr_text().strip()
        yield TurnEvent("error", {
            "message": f"{ctx.agent_id} exited with {returncode}: {stderr[:2000]}"
        })
        return

    # Emitted last so `generate_sse` has the complete answer even when the CLI
    # reported no incremental text.
    if final_text:
        yield TurnEvent("final", {"text": final_text})


def _parse_json_line(line: str) -> dict | None:
    line = line.strip()
    if not line or line[0] != "{":
        return None
    try:
        parsed = json.loads(line)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


_RUNNERS = {
    "claude-code": _claude_code_turn,
    "codex": _codex_turn,
}

#: Codex config keys are dotted TOML paths, so the server name cannot carry a
#: hyphen the way it does for Claude Code's JSON config.
_CODEX_SERVER_KEY = MCP_SERVER_NAME.replace("-", "_")

#: Agents whose headless mode accepts input while a turn is running.
#: `codex exec` takes its prompt once and streams only outwards, so a steering
#: message has nowhere to go — better to tell the caller than to queue something
#: no one will read.
_STEERABLE = frozenset({"claude-code"})


@dataclass(frozen=True)
class _TurnContext:
    agent_id: str
    executable: str
    workspace: str
    prompt: str
    system_prompt: str
    mcp_url: str
    #: Session id a previous turn on this thread established, else "". Whether
    #: the agent or we assign it on the first turn differs per agent, so the
    #: runner reports the id it ended up with via a "session" TurnEvent.
    session_id: str
    env: dict
    #: Messages the user sent while this turn was already running.
    steering: "queue.Queue[str]" = field(default_factory=lambda: queue.Queue())

    def drain_steering(self) -> list[str]:
        """Take everything queued right now, without blocking."""

        pending: list[str] = []
        while True:
            try:
                pending.append(self.steering.get_nowait())
            except queue.Empty:
                return pending

    def has_steering(self) -> bool:
        return not self.steering.empty()


# ---------------------------------------------------------------------------
# The adapter itself
# ---------------------------------------------------------------------------

class CliAgentAdapter:
    """Stands in for the compiled LangGraph agent, backed by a CLI process.

    Implements only what the studio actually calls on an agent: `stream`,
    `invoke` and `get_state`.
    """

    def __init__(self, mode: str) -> None:
        self.mode = mode
        settings = get_settings()
        self.agent_id = settings.external_agent_id
        if self.agent_id not in _RUNNERS:
            raise RuntimeError(
                f"EXTERNAL_AGENT_ID={self.agent_id!r} cannot be driven headlessly "
                f"(supported: {', '.join(sorted(_RUNNERS))})"
            )
        # Raises with an install hint rather than falling back to another agent.
        self.provider = registry.resolve(self.agent_id, surface=Surface.TERMINAL)
        self.executable = self.provider.resolve_executable()
        self._runner = _RUNNERS[self.agent_id]
        self._prepared: set[str] = set()
        self._last_text: dict[str, str] = {}
        self._cli_sessions: dict[str, str] = {}
        #: Per-thread inbox for messages typed while a turn is running.
        self._steering: dict[str, queue.Queue] = {}
        #: Threads with a turn in flight — a steering message only has somewhere
        #: to go while one is.
        self._running: set[str] = set()

    # -- wiring ----------------------------------------------------------

    #: 모드 → 스킬 폴더. 내장 경로(`service._create_*_agent`)와 **같은 대응**이어야 한다.
    #: 어긋나면 같은 모드가 백엔드마다 다른 지시문으로 돌고, 아무도 그 사실을 모른다.
    _SKILL_BY_MODE = {
        "build": "ontology-build",
        "brief_draft": "ontology-brief-draft",
        "act": "ontology-act",
    }

    @property
    def _skill_name(self) -> str:
        """모드의 지시문 파일.

        답변 계열은 도구 표면에 따라 갈린다 — 표준 MCP 경유면
        `ontologic-agentic-rag`, 내장 도구면 `ontology-answer` (spec 012 FR-020).
        내장 경로와 **같은 함수**를 본다.
        """

        from .mcp_answer_tools import answer_skill_name

        return self._SKILL_BY_MODE.get(self.mode) or answer_skill_name()

    def _skill(self):
        """The skill package, from the same registry the in-process agent uses.

        Reading it here rather than through `service` keeps this path free of
        anything that pulls in langchain (spec 004 FR-030), which importing
        `service` put one stray top-level import away from breaking.
        """

        name = self._skill_name
        if name == "ontology-act":
            # 질의·액션 통합 모드 — 답변 지시문 + 액션 지시문. 내장 경로와 같은 함수.
            from .mcp_answer_tools import act_skill_package

            return act_skill_package()
        return load_skill(name)

    def _system_prompt(self, workspace: str) -> str:
        pkg = self._skill()
        skill_dir = f"{workspace}/{_emitted_skill_dir(self.provider, pkg.name)}"
        return pkg.body + _host_environment_block(workspace, skill_dir)

    def _mcp_url(self) -> str:
        settings = get_settings()
        host = settings.backend_host
        # 0.0.0.0 is a bind address, not something a client can connect to.
        if host in ("0.0.0.0", "::", ""):
            host = "127.0.0.1"
        return f"http://{host}:{settings.backend_port}/mcp/agent-bridge/{self.mode}/"

    def _workspace(self, thread_id: str) -> str:
        """The real host directory holding `uploads/` and `output/`.

        An external CLI agent runs on the host, so it has no reason to go
        through the sandbox's `/workspace` indirection — pointing it straight at
        the directory the studio actually serves files from means the parser it
        writes and the JSON it produces land where the file panel reads them,
        and paths it sees are paths that exist.

        A workspace per conversation, not one shared by all of them. Sharing was
        the earlier choice and it mixed the work: parser scripts and parsed JSON
        from several conversations piled into one file panel until none of them
        could be told apart. A conversation is the unit of work, so it is the
        unit of the directory too.

        `workspace.session_scope` owns the layout, so the panel and the agent
        resolve the same path from the same code — reimplementing the join here
        is how the two drift apart.
        """

        from ..files import workspace as ws

        # thread_id 는 대화 키 `<session>:<mode>` 다. 업로드 API 는 `<session>` 으로 폴더를 고르므로
        # 모드 꼬리를 떼야 같은 폴더가 된다 — 붙인 채로 쓰면 `<session>build` 라는 다른 폴더가 생겨
        # 에이전트가 업로드한 파일을 못 찾는다(구축 실측에서 확인).
        session = thread_id.split(":", 1)[0]
        with ws.session_scope(session):
            root = ws.get_local_upload_root().parent
        (root / "uploads").mkdir(parents=True, exist_ok=True)
        (root / "output").mkdir(parents=True, exist_ok=True)
        return str(root)

    def _prepare(self, thread_id: str, workspace: str) -> None:
        """Write the skill folder where this agent reads it. Idempotent.

        The whole folder, not just `SKILL.md`: the body defers detail to
        `references/`, and instructions the agent cannot open are instructions
        it does not follow.
        """

        if thread_id in self._prepared:
            return
        pkg = self._skill()
        bundle = ArtifactBundle().add_skill(
            pkg.name,
            pkg.body,
            description=pkg.description,
            files=pkg.references,
        )
        result = self.provider.emit(bundle, DirectorySink(workspace))
        self._prepared.add(thread_id)
        SmartLogger.log(
            "INFO",
            "External CLI agent workspace prepared",
            category="agent_backend",
            params={
                "agent_id": self.agent_id,
                "mode": self.mode,
                "workspace": workspace,
                "skill_files": result.paths,
            },
        )

    # -- the agent interface ---------------------------------------------

    def stream(self, input_msg: dict, config: dict, stream_mode=None):
        """Yield `(event_mode, payload)` pairs, as LangGraph's `.stream()` does.

        Uses a distinct `"cli"` event mode: LangGraph's `updates` payloads are
        typed on LangChain message classes, which this backend must not build.
        """

        thread_id = _thread_id(config)
        workspace = self._workspace(thread_id)
        self._prepare(thread_id, workspace)

        ctx = _TurnContext(
            agent_id=self.agent_id,
            executable=self.executable,
            workspace=workspace,
            prompt=_prompt_text(input_msg),
            system_prompt=self._system_prompt(workspace),
            mcp_url=self._mcp_url(),
            session_id=self._cli_sessions.get(thread_id, ""),
            env=self.provider.launch_env(dict(os.environ)),
            steering=self._steering_for(thread_id),
        )

        collected = []
        # Steering can only be delivered while this is set.
        self._running.add(thread_id)
        try:
            for event in self._runner(ctx):
                if event.kind == "session":
                    self._cli_sessions[thread_id] = event.data["session_id"]
                    continue
                if event.kind == "final":
                    collected.append(event.data["text"])
                    yield "cli", {"kind": "token", "text": event.data["text"]}
                else:
                    if event.kind == "token":
                        collected.append(event.data.get("text", ""))
                    yield "cli", {"kind": event.kind, **event.data}
        finally:
            self._running.discard(thread_id)
            # Anything still queued was never delivered; drop it rather than
            # letting it surface in an unrelated later turn.
            ctx.drain_steering()

        self._last_text[thread_id] = "".join(collected).strip()

    def invoke(self, input_msg: dict, config: dict) -> dict:
        """Run one turn to completion and return `{"messages": [...]}`."""

        messages: list[_Message] = []
        for _event_mode, payload in self.stream(input_msg, config):
            kind = payload.get("kind")
            if kind == "tool_result":
                messages.append(_Message(
                    type="tool",
                    content=payload.get("content", ""),
                    name=payload.get("name", ""),
                    tool_call_id=payload.get("tool_call_id", ""),
                ))
            elif kind == "error":
                raise RuntimeError(payload.get("message", "agent run failed"))
        messages.append(_Message(type="ai", content=self._last_text.get(_thread_id(config), "")))
        return {"messages": messages}

    # -- human in the loop ------------------------------------------------

    def _steering_for(self, thread_id: str) -> "queue.Queue[str]":
        return self._steering.setdefault(thread_id, queue.Queue())

    def steer(self, session_id: str, mode: str, text: str) -> bool:
        """Deliver `text` into the turn already running on this thread.

        Returns False when no turn is running, so the caller can fall back to
        starting a normal one rather than silently dropping the message.
        """

        if self.agent_id not in _STEERABLE:
            return False
        thread_id = f"{session_id}:{mode}"
        if thread_id not in self._running:
            return False
        self._steering_for(thread_id).put(text)
        SmartLogger.log(
            "INFO",
            "Steering message delivered to a running CLI agent turn",
            category="agent_backend",
            params={"agent_id": self.agent_id, "thread_id": thread_id, "chars": len(text)},
        )
        return True

    def is_running(self, session_id: str, mode: str) -> bool:
        return f"{session_id}:{mode}" in self._running

    def forget_session(self, session_id: str) -> None:
        """Drop this session's CLI conversation so the next turn starts fresh.

        Called from `clear_session`. Without it, resetting a session in the UI
        leaves the CLI agent resuming its old conversation — it then reports the
        work as already done instead of doing it.
        """

        prefix = f"{session_id}:"
        for store in (self._cli_sessions, self._last_text):
            for thread_id in [k for k in store if k.startswith(prefix)]:
                store.pop(thread_id, None)
        # `_prepared` 도 함께 비운다. 잊은 세션이 다시 오면 워크스페이스를 다시 준비하는
        # 것이 맞고(emit 은 멱등이다), 무엇보다 **일회용 세션을 쓰는 호출자**
        # (`draft_build_brief`)가 매번 새 thread_id 를 만들기 때문에 지우지 않으면
        # 이 집합이 계속 자란다.
        self._prepared -= {k for k in self._prepared if k.startswith(prefix)}

    def get_state(self, config: dict) -> _State:
        """Return the last turn's answer in LangGraph's state shape."""

        text = self._last_text.get(_thread_id(config), "")
        return _State(values={"messages": [_Message(type="ai", content=text)] if text else []})


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _thread_id(config: dict) -> str:
    return ((config or {}).get("configurable") or {}).get("thread_id", "default")


def _safe_name(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in value)


def _prompt_text(input_msg: dict) -> str:
    """Pull the user text out of the LangGraph-style input dict."""

    for message in (input_msg or {}).get("messages", []) or []:
        content = getattr(message, "content", None)
        if content is None and isinstance(message, dict):
            content = message.get("content")
        if content:
            return content if isinstance(content, str) else str(content)
    return ""
