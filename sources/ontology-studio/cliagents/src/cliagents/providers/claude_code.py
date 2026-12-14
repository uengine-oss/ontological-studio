"""Claude Code — https://claude.com/claude-code

Conventions: ``CLAUDE.md`` at the project root, ``.claude/skills``,
``.claude/commands``, ``.claude/agents``, and a project-scoped ``.mcp.json``.

Headless runs use ``--print --output-format stream-json``, whose events are
Anthropic API message objects wrapped in a thin envelope: a ``system``/``init``
line opens the session, ``assistant`` lines carry content blocks (text,
thinking, tool_use), ``user`` lines carry tool results, and a single ``result``
line closes with the final answer and the bill.

Steering is live: with ``--input-format stream-json`` the CLI keeps reading
user messages from stdin while it works. A message that arrives mid-turn is
folded into the running turn at the next tool boundary rather than cutting the
tool; a ``control_request`` of subtype ``interrupt`` stops the step in flight.
Recent builds also say what they did with each message: ``command_lifecycle``
frames name it by the ``uuid`` the host sent (``queued`` → ``started`` →
``completed``, or ``cancelled`` / ``discarded`` / ``refused``), and every
``result`` lists the ``user_message_uuids`` it answered and a
``queued_turn_count`` of sends still waiting. Older builds report none of
this; the runner then falls back to rules that need none of it.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..artifacts import Artifact, ArtifactKind, McpServer
from ..execution import ExecEvent, ExecEventKind, ExecParser, ExecRequest, Permission
from ..provider import ArtifactLayout, BridgeInstallResult, ConventionProvider
from ..steering import LiveSignals, Steering
from ..surfaces import ConfigScope, Surface

__all__ = ["ClaudeCodeProvider"]

#: Tool results Claude Code returns when a tool was blocked by the permission
#: mode. Headless runs have nobody to ask, so the refusal arrives as an errored
#: tool result rather than a prompt — this is the only signal that the run
#: stopped for want of permission rather than for want of ability.
_PERMISSION_MARKERS = (
    "requested permissions",
    "haven't granted it yet",
    "permission denied",
    "user doesn't want to proceed",
)

#: Tools whose result payload describes a file mutation. Claude Code reports
#: these in ``tool_use_result`` with the path and the new content, which is
#: richer than watching the filesystem and correctly attributes the change to
#: the step that made it.
_FILE_RESULT_TYPES = {"create": "created", "update": "modified", "delete": "deleted"}


class ClaudeCodeProvider(ConventionProvider):
    id = "claude-code"
    display_name = "Claude Code"
    executable = "claude"
    surfaces = frozenset({Surface.TERMINAL, Surface.ARTIFACTS, Surface.BRIDGE, Surface.EXEC})
    install_hint = "Install with: npm install -g @anthropic-ai/claude-code"

    layout = ArtifactLayout(
        constitution_filename="CLAUDE.md",
        # A folder, not a flat file: Claude Code discovers skills as
        # `<name>/SKILL.md`, and only a folder can carry the reference material
        # a skill body defers to.
        skill_path=".claude/skills/{name}/SKILL.md",
        command_path=".claude/commands/{name}.md",
        role_agent_path=".claude/agents/{name}.md",
    )

    #: Claude Code reads MCP servers from a per-project file, so wiring one
    #: project never affects another.
    mcp_config_filename = ".mcp.json"
    mcp_scope = ConfigScope.PROJECT

    #: How a granted capability maps onto Claude Code's permission modes.
    #: ``plan`` is the read-only shape (it can inspect and propose, not act);
    #: ``acceptEdits`` auto-approves file edits but still gates commands;
    #: ``bypassPermissions`` gates nothing.
    _PERMISSION_MODES = {
        Permission.READ_ONLY: "plan",
        Permission.WORKSPACE_WRITE: "acceptEdits",
        Permission.COMMAND_EXEC: "bypassPermissions",
    }

    # -- exec ------------------------------------------------------------

    def exec_argv(self, request: ExecRequest) -> list[str]:
        self.require(Surface.EXEC)
        self.resolve_executable()
        argv = [
            self.executable,
            "--print",
            request.prompt,
            "--output-format",
            "stream-json",
            # stream-json refuses to run without it; without it there is no
            # per-step output at all, only a final blob.
            "--verbose",
            # Text arrives token by token instead of one block per turn, which
            # is the difference between a live-looking stream and a long pause.
            "--include-partial-messages",
            "--permission-mode",
            self._PERMISSION_MODES[request.permission],
        ]
        if request.model:
            argv += ["--model", request.model]
        if request.resume_session:
            argv += ["--resume", request.resume_session]
        argv += request.extra_args
        return argv

    def exec_parser(self) -> ExecParser:
        return _ClaudeCodeParser()

    # -- steering --------------------------------------------------------

    steering = Steering.LIVE

    def live_argv(self, request: ExecRequest) -> list[str]:
        """Same run as :meth:`exec_argv`, with the prompt moved to stdin.

        stream-json input keeps the process open to further user messages
        until stdin closes, which is what lets a steer in while it works.
        """
        self.require(Surface.EXEC)
        self.resolve_executable()
        argv = [
            self.executable,
            "--print",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--verbose",
            "--include-partial-messages",
            "--permission-mode",
            self._PERMISSION_MODES[request.permission],
        ]
        if request.model:
            argv += ["--model", request.model]
        if request.resume_session:
            argv += ["--resume", request.resume_session]
        argv += request.extra_args
        return argv

    def live_message(self, text: str, message_id: str) -> str:
        return (
            json.dumps(
                {
                    "type": "user",
                    "message": {"role": "user", "content": [{"type": "text", "text": text}]},
                    "parent_tool_use_id": None,
                    # Echoed back in command_lifecycle frames and in the
                    # result's user_message_uuids by builds that report them.
                    "uuid": message_id,
                },
                ensure_ascii=False,
            )
            + "\n"
        )

    def live_interrupt(self, request_id: str) -> str:
        return (
            json.dumps(
                {
                    "type": "control_request",
                    "request_id": request_id,
                    "request": {"subtype": "interrupt"},
                }
            )
            + "\n"
        )

    def live_signals(self, payload: dict) -> LiveSignals:
        kind = payload.get("type")
        if kind == "result":
            reason = str(payload.get("terminal_reason") or "")
            queued = payload.get("queued_turn_count")
            ids = _message_ids(payload)
            return LiveSignals(
                turn_ended=True,
                # `aborted_tools` / `aborted_streaming`: the turn was stopped,
                # not finished. Builds without the field leave it to the
                # runner's interrupt count.
                aborted=reason.startswith("aborted"),
                errored=bool(payload.get("is_error")),
                queued=queued if isinstance(queued, int) and not isinstance(queued, bool) else None,
                consumed=ids,
                reports_consumption="user_message_uuids" in payload,
            )
        if kind == "command_lifecycle" or (
            kind == "system" and payload.get("subtype") == "command_lifecycle"
        ):
            message_id = payload.get("command_uuid") or payload.get("uuid")
            state = str(payload.get("state") or "")
            if not isinstance(message_id, str) or not message_id:
                return LiveSignals(reports_consumption=True)
            if state in ("started", "completed"):
                return LiveSignals(consumed=(message_id,), reports_consumption=True)
            if state in ("cancelled", "discarded", "refused"):
                return LiveSignals(dropped=((message_id, state),), reports_consumption=True)
            return LiveSignals(reports_consumption=True)
        if kind == "assistant":
            ids = _message_ids(payload)
            if ids:
                return LiveSignals(consumed=ids, reports_consumption=True)
        return LiveSignals()

    def render(self, artifact: Artifact) -> str:
        if artifact.kind is not ArtifactKind.ROLE_AGENT:
            return artifact.content

        description = artifact.description or artifact.name
        lines = [
            "---",
            f"name: {json.dumps(artifact.name, ensure_ascii=False)}",
            f"description: {json.dumps(description, ensure_ascii=False)}",
        ]
        skills = artifact.metadata.get("skills")
        if isinstance(skills, list) and skills:
            lines.append("skills:")
            lines.extend(f"  - {json.dumps(str(name), ensure_ascii=False)}" for name in skills)
        servers = artifact.metadata.get("mcp_servers")
        if isinstance(servers, list) and servers:
            lines.append("mcpServers:")
            for server in servers:
                if not isinstance(server, McpServer):
                    continue
                spec: dict[str, object] = {
                    "type": "stdio",
                    "command": server.command,
                    "args": list(server.args),
                }
                if server.env:
                    spec["env"] = dict(server.env)
                inline = {server.name: spec}
                lines.append(
                    "  - " + json.dumps(inline, ensure_ascii=False, separators=(",", ":"))
                )
        return "\n".join([*lines, "---", "", artifact.content])

    def install_bridge(
        self,
        project_home: str,
        command: Artifact,
        mcp_servers: list[McpServer] | None = None,
        *,
        env: dict[str, str] | None = None,
    ) -> BridgeInstallResult:
        self.require(Surface.BRIDGE)
        home = Path(project_home).expanduser()
        if not home.is_dir():
            raise ValueError("project_home_not_a_directory")

        # --- slash command (idempotent overwrite) ---
        rel = self.layout.command_path.format(name=command.name)
        command_path = home / rel
        command_path.parent.mkdir(parents=True, exist_ok=True)
        newly_installed = not command_path.exists()
        command_path.write_text(self.render(command), encoding="utf-8")

        # --- .mcp.json (idempotent merge, unrelated servers preserved) ---
        mcp_path = home / self.mcp_config_filename
        registered_new = False
        names: list[str] = []
        if mcp_servers:
            config: dict = {}
            if mcp_path.exists():
                try:
                    config = json.loads(mcp_path.read_text(encoding="utf-8")) or {}
                except json.JSONDecodeError:
                    # A corrupt file must not abort the install; we rebuild it
                    # rather than propagate a parse error to the user.
                    config = {}
            servers = config.get("mcpServers")
            if not isinstance(servers, dict):
                servers = {}
            for server in mcp_servers:
                if server.name not in servers:
                    registered_new = True
                entry: dict = {"command": server.command, "args": list(server.args)}
                if server.env:
                    entry["env"] = dict(server.env)
                servers[server.name] = entry
                names.append(server.name)
            config["mcpServers"] = servers
            mcp_path.write_text(
                json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )

        return BridgeInstallResult(
            agent_id=self.id,
            command_path=str(command_path),
            invocation=f"/{command.name}",
            command_installed=newly_installed,
            mcp_config_path=str(mcp_path) if mcp_servers else None,
            mcp_registered=registered_new,
            scope=self.mcp_scope,
            servers=names,
        )


class _ClaudeCodeParser(ExecParser):
    """Reads one ``--output-format stream-json`` run.

    State is one map: tool calls announce a name and an id, results come back
    with only the id, and a host that wants to say "Bash finished" has to join
    them. Claude Code emits its own terminal ``result`` line, so nothing is
    owed at :meth:`finalize`.
    """

    def __init__(self) -> None:
        self._tool_names: dict[str, str] = {}

    def feed(self, payload: dict) -> list[ExecEvent]:
        kind = payload.get("type")
        session_id = payload.get("session_id")

        if kind == "system":
            return self._system(payload, session_id)
        if kind == "stream_event":
            return self._stream_event(payload, session_id)
        if kind == "assistant":
            return self._assistant(payload, session_id)
        if kind == "user":
            return self._user(payload, session_id)
        if kind == "result":
            return self._result(payload, session_id)
        return [ExecEvent(kind=ExecEventKind.UNKNOWN, session_id=session_id, raw=payload)]

    def _system(self, payload: dict, session_id: str | None) -> list[ExecEvent]:
        if payload.get("subtype") == "init":
            return [
                ExecEvent(
                    kind=ExecEventKind.RUN_START,
                    text=payload.get("model") or "",
                    session_id=session_id,
                    raw=payload,
                )
            ]
        # Hook output, status pings, thinking-token counters: real events, but
        # not ones a host has a lane for. Passed through uncategorised.
        return [ExecEvent(kind=ExecEventKind.UNKNOWN, session_id=session_id, raw=payload)]

    def _stream_event(self, payload: dict, session_id: str | None) -> list[ExecEvent]:
        """Incremental deltas. Only the text-bearing ones get a lane.

        Partial tool-call JSON (``input_json_delta``) is deliberately not
        surfaced: it is unparseable until complete, and the finished call
        arrives on the following ``assistant`` line anyway.
        """
        event = payload.get("event") or {}
        if event.get("type") != "content_block_delta":
            return [ExecEvent(kind=ExecEventKind.UNKNOWN, session_id=session_id, raw=payload)]
        delta = event.get("delta") or {}
        delta_type = delta.get("type")
        if delta_type == "text_delta":
            return [
                ExecEvent(
                    kind=ExecEventKind.ASSISTANT_TEXT,
                    text=delta.get("text") or "",
                    session_id=session_id,
                    raw=payload,
                )
            ]
        if delta_type == "thinking_delta":
            return [
                ExecEvent(
                    kind=ExecEventKind.THINKING,
                    text=delta.get("thinking") or "",
                    session_id=session_id,
                    raw=payload,
                )
            ]
        return [ExecEvent(kind=ExecEventKind.UNKNOWN, session_id=session_id, raw=payload)]

    def _assistant(self, payload: dict, session_id: str | None) -> list[ExecEvent]:
        """One assistant turn, which may hold prose and several tool calls.

        Text and thinking blocks are skipped: :meth:`ClaudeCodeProvider.exec_argv`
        always asks for partial messages, so this line is a *recap* of deltas
        already streamed and re-emitting it would double every sentence. Tool
        calls are not available any other way, so those are taken from here.
        """
        message = payload.get("message") or {}
        blocks = message.get("content")
        if not isinstance(blocks, list):
            return [ExecEvent(kind=ExecEventKind.UNKNOWN, session_id=session_id, raw=payload)]

        events: list[ExecEvent] = []
        for block in blocks:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            tool_id = block.get("id")
            name = block.get("name")
            if tool_id and name:
                self._tool_names[tool_id] = name
            events.append(
                ExecEvent(
                    kind=ExecEventKind.TOOL_START,
                    tool=name,
                    tool_input=block.get("input"),
                    tool_use_id=tool_id,
                    session_id=session_id,
                    raw=payload,
                )
            )
        usage = message.get("usage")
        if isinstance(usage, dict):
            events.append(
                ExecEvent(
                    kind=ExecEventKind.USAGE, session_id=session_id, usage=usage, raw=payload
                )
            )
        return events or [
            ExecEvent(kind=ExecEventKind.UNKNOWN, session_id=session_id, raw=payload)
        ]

    def _user(self, payload: dict, session_id: str | None) -> list[ExecEvent]:
        """Tool results, plus the file mutations they describe."""
        message = payload.get("message") or {}
        blocks = message.get("content")
        if not isinstance(blocks, list):
            return [ExecEvent(kind=ExecEventKind.UNKNOWN, session_id=session_id, raw=payload)]

        events: list[ExecEvent] = []
        for block in blocks:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            tool_id = block.get("tool_use_id")
            tool = self._tool_names.pop(tool_id, None) if tool_id else None
            content = block.get("content")
            is_error = bool(block.get("is_error"))
            text = _as_text(content)
            if is_error and _looks_like_permission_refusal(text):
                events.append(
                    ExecEvent(
                        kind=ExecEventKind.PERMISSION_REQUEST,
                        text=text,
                        tool=tool,
                        tool_use_id=tool_id,
                        session_id=session_id,
                        is_error=True,
                        raw=payload,
                    )
                )
                continue
            events.append(
                ExecEvent(
                    kind=ExecEventKind.TOOL_END,
                    text=text,
                    tool=tool,
                    tool_output=content,
                    tool_use_id=tool_id,
                    session_id=session_id,
                    is_error=is_error,
                    raw=payload,
                )
            )

        detail = payload.get("tool_use_result")
        if isinstance(detail, dict):
            change = _FILE_RESULT_TYPES.get(str(detail.get("type")))
            path = detail.get("filePath")
            if change and path:
                events.append(
                    ExecEvent(
                        kind=ExecEventKind.FILE_CHANGE,
                        path=path,
                        change=change,
                        text=detail.get("content") or "",
                        session_id=session_id,
                        raw=payload,
                    )
                )

        return events or [
            ExecEvent(kind=ExecEventKind.UNKNOWN, session_id=session_id, raw=payload)
        ]

    def _result(self, payload: dict, session_id: str | None) -> list[ExecEvent]:
        usage = payload.get("usage")
        cost = payload.get("total_cost_usd")
        merged: dict | None = None
        if isinstance(usage, dict) or cost is not None:
            merged = dict(usage) if isinstance(usage, dict) else {}
            if cost is not None:
                merged["total_cost_usd"] = cost
        return [
            ExecEvent(
                kind=ExecEventKind.RESULT,
                text=payload.get("result") or "",
                session_id=session_id,
                is_error=bool(payload.get("is_error")),
                usage=merged,
                raw=payload,
            )
        ]


def _as_text(content: object) -> str:
    """Flatten a tool_result body, which is a string or a block list."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        return "\n".join(p for p in parts if p)
    return ""


def _message_ids(payload: dict) -> tuple[str, ...]:
    """Input message ids a frame says it is answering."""
    ids: list[str] = []
    many = payload.get("user_message_uuids")
    if isinstance(many, list):
        ids.extend(i for i in many if isinstance(i, str) and i)
    one = payload.get("user_message_uuid")
    if isinstance(one, str) and one and one not in ids:
        ids.append(one)
    return tuple(ids)


def _looks_like_permission_refusal(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in _PERMISSION_MARKERS)
