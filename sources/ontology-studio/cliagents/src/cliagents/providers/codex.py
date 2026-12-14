"""OpenAI Codex CLI — https://developers.openai.com/codex

Conventions differ from Claude Code in three ways that matter:

* the instruction file is ``AGENTS.md``;
* skills and commands land in ``.agents/skills/<name>/SKILL.md``;
* project-scoped custom subagents live in ``.codex/agents/<name>.toml``;
* MCP servers live in the **user-global** ``$CODEX_HOME/config.toml``, not in
  the project. We register them through ``codex mcp add`` rather than
  hand-editing TOML, which keeps the write idempotent and leaves the user's
  other config (including comments) untouched.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from ..artifacts import Artifact, ArtifactKind, McpServer
from ..errors import AgentNotInstalledError, BridgeInstallError
from ..execution import ExecEvent, ExecEventKind, ExecParser, ExecRequest, Permission
from ..provider import ArtifactLayout, BridgeInstallResult, ConventionProvider
from ..steering import Steering
from ..surfaces import ConfigScope, Surface

__all__ = ["CodexProvider"]

_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\n(?P<body>.*?)\n---[ \t]*\n", re.DOTALL)

#: Codex reports file edits as a map of path → change, using these verbs.
_CHANGE_VERBS = {"add": "created", "update": "modified", "delete": "deleted"}


def _has_key(frontmatter: str, key: str) -> bool:
    return any(re.match(rf"{key}\s*:", line) for line in frontmatter.splitlines())


class CodexProvider(ConventionProvider):
    id = "codex"
    display_name = "Codex"
    executable = "codex"
    surfaces = frozenset({Surface.TERMINAL, Surface.ARTIFACTS, Surface.BRIDGE, Surface.EXEC})
    install_hint = "Install with: npm install -g @openai/codex  (then run: codex login)"

    _SKILL_PATH = ".agents/skills/{name}/SKILL.md"
    layout = ArtifactLayout(
        constitution_filename="AGENTS.md",
        skill_path=_SKILL_PATH,
        # Commands are skills; role agents use Codex's native project schema.
        command_path=_SKILL_PATH,
        role_agent_path=".codex/agents/{name}.toml",
    )

    mcp_scope = ConfigScope.USER_GLOBAL

    # -- terminal --------------------------------------------------------

    def launch_argv(self, workdir: str | None = None) -> list[str]:
        self.resolve_executable()
        argv = [self.executable]
        if workdir:
            # Codex takes the working root explicitly, so the argv is valid
            # even for a host that does not chdir the child itself.
            argv += ["--cd", _absolute_workdir(workdir)]
        return argv

    # -- exec ------------------------------------------------------------

    #: Codex expresses capability as a sandbox policy, and the names line up
    #: closely enough that the mapping is one-to-one.
    _SANDBOX_MODES = {
        Permission.READ_ONLY: "read-only",
        Permission.WORKSPACE_WRITE: "workspace-write",
        Permission.COMMAND_EXEC: "danger-full-access",
    }

    def exec_argv(self, request: ExecRequest) -> list[str]:
        self.require(Surface.EXEC)
        self.resolve_executable()
        sandbox = self._SANDBOX_MODES[request.permission]
        argv = [self.executable, "exec"]
        if request.resume_session:
            # `codex exec resume` takes a narrower flag set than `codex exec`:
            # its help lists neither `--sandbox` nor `--cd`, and passing them
            # after `resume` is a parse error (codex 0.162). The sandbox goes in
            # as a config override instead, which both forms accept, and the
            # working root comes from the child's cwd, which the runner sets
            # from `request.workdir`.
            argv += [
                "resume",
                "--json",
                "--skip-git-repo-check",
                "-c",
                f'sandbox_mode="{sandbox}"',
            ]
        else:
            argv += [
                "--json",
                # Agent workspaces are plain directories, not clones. Without
                # this Codex refuses to start outside a Git repo.
                "--skip-git-repo-check",
                "--sandbox",
                sandbox,
            ]
            if request.workdir:
                argv += ["--cd", _absolute_workdir(request.workdir)]
        if request.model:
            argv += ["--model", request.model]
        argv += request.extra_args
        # Positionals last, behind `--`: without it a prompt that starts with a
        # dash ("- also fix the tests") is rejected as an unknown flag, and one
        # that equals a subcommand name ("review", "resume") is run as that
        # subcommand instead of being sent to the model.
        argv.append("--")
        if request.resume_session:
            argv.append(request.resume_session)
        argv.append(request.prompt)
        return argv

    def exec_parser(self) -> ExecParser:
        return _CodexParser()

    #: `codex exec` takes its prompt once and has no streaming input mode
    #: (`codex exec --help`: the prompt is an argument or stdin, read once).
    #: What it does have is `codex exec resume <SESSION_ID> [PROMPT]` —
    #: "Prompt to send after resuming the session". So a steer waits for the
    #: run to end, or stops it on request, and the session is continued with
    #: the steer as the next prompt.
    steering = Steering.RESUME

    # -- artifacts -------------------------------------------------------

    def render(self, artifact: Artifact) -> str:
        """Ensure ``SKILL.md`` files carry the frontmatter Codex requires.

        Codex needs both ``name`` and ``description``. Content authored for
        another agent often arrives with partial frontmatter — a Claude Code
        command file, for instance, declares ``description`` but no ``name``
        — so missing keys are filled in rather than the block being accepted
        wholesale or clobbered.
        """
        if artifact.kind in (ArtifactKind.CONSTITUTION, ArtifactKind.DOC):
            return artifact.content
        if artifact.kind is ArtifactKind.ROLE_AGENT:
            return _render_role_agent(artifact)

        description = (
            artifact.description or _first_meaningful_line(artifact.content) or artifact.name
        )
        match = _FRONTMATTER_RE.match(artifact.content)
        if match is None:
            return (
                "---\n"
                f"name: {artifact.name}\n"
                f"description: {_escape_yaml(description)}\n"
                "---\n\n"
                f"{artifact.content}"
            )

        existing = match.group("body")
        missing: list[str] = []
        if not _has_key(existing, "name"):
            missing.append(f"name: {artifact.name}")
        if not _has_key(existing, "description"):
            missing.append(f"description: {_escape_yaml(description)}")
        if not missing:
            return artifact.content
        # Prepend the missing keys so they read first, keeping the author's
        # own entries and their order intact.
        return (
            "---\n"
            + "\n".join(missing)
            + "\n"
            + existing
            + "\n---\n"
            + artifact.content[match.end() :]
        )

    # -- bridge ----------------------------------------------------------

    def install_bridge(
        self,
        project_home: str,
        command: Artifact,
        mcp_servers: list[McpServer] | None = None,
        *,
        env: dict[str, str] | None = None,
        runner=subprocess.run,
    ) -> BridgeInstallResult:
        """Install the command as a project skill and register MCP servers.

        ``runner`` is injectable so callers (and tests) can supply their own
        subprocess policy.
        """
        self.require(Surface.BRIDGE)
        home = Path(project_home).expanduser()
        if not home.is_dir():
            raise ValueError("project_home_not_a_directory")

        # --- command → project-scoped skill (idempotent overwrite) ---
        rel = self._SKILL_PATH.format(name=command.name)
        command_path = home / rel
        command_path.parent.mkdir(parents=True, exist_ok=True)
        newly_installed = not command_path.exists()
        command_path.write_text(self.render(command), encoding="utf-8")

        # --- MCP servers → $CODEX_HOME/config.toml via the codex CLI ---
        registered_new = False
        names: list[str] = []
        if mcp_servers:
            if not self._cache.which(self.executable):
                raise AgentNotInstalledError(self.id, self.executable, self.install_hint)
            for server in mcp_servers:
                registered_new |= self._register_mcp_server(server, runner=runner, env=env)
                names.append(server.name)

        return BridgeInstallResult(
            agent_id=self.id,
            command_path=str(command_path),
            invocation=f"/{command.name}",
            command_installed=newly_installed,
            mcp_config_path=str(self.codex_home(env) / "config.toml") if mcp_servers else None,
            mcp_registered=registered_new,
            scope=self.mcp_scope,
            servers=names,
        )

    @staticmethod
    def codex_home(env: dict[str, str] | None = None) -> Path:
        configured = (env or {}).get("CODEX_HOME") or os.environ.get("CODEX_HOME")
        return Path(configured or (Path.home() / ".codex"))

    def _register_mcp_server(self, server: McpServer, *, runner, env=None) -> bool:
        """Return True when the server was newly added (vs. updated).

        ``codex mcp add`` overwrites an existing entry of the same name and
        leaves every other section of ``config.toml`` intact, so re-running is
        safe; we only probe first to report accurately.
        """
        existed = (
            runner(
                [self.executable, "mcp", "get", server.name],
                capture_output=True,
                text=True,
                env=self.exec_env(env),
            ).returncode
            == 0
        )
        argv = [self.executable, "mcp", "add", server.name]
        for key, value in server.env.items():
            argv += ["--env", f"{key}={value}"]
        argv += ["--", server.command, *server.args]

        completed = runner(argv, capture_output=True, text=True, env=self.exec_env(env))
        if completed.returncode != 0:
            raise BridgeInstallError(
                f"`codex mcp add {server.name}` failed "
                f"(exit {completed.returncode}): {(completed.stderr or '').strip()}"
            )
        return not existed


def _toml(value: object) -> str:
    """JSON strings/arrays are valid TOML values for the shapes used here."""
    return json.dumps(value, ensure_ascii=False)


def _render_role_agent(artifact: Artifact) -> str:
    description = artifact.description or artifact.name
    lines = [
        f"name = {_toml(artifact.name)}",
        f"description = {_toml(description)}",
        "developer_instructions = \"\"\"\n"
        + artifact.content.replace('"""', '\\"\\"\\"')
        + "\n\"\"\"",
    ]
    servers = artifact.metadata.get("mcp_servers")
    if isinstance(servers, list):
        for server in servers:
            if not isinstance(server, McpServer):
                continue
            lines.extend(
                [
                    "",
                    f"[mcp_servers.{_toml(server.name)}]",
                    f"command = {_toml(server.command)}",
                    f"args = {_toml(list(server.args))}",
                ]
            )
            if server.env:
                lines.extend(
                    [
                        "",
                        f"[mcp_servers.{_toml(server.name)}.env]",
                        *[
                            f"{_toml(str(key))} = {_toml(str(value))}"
                            for key, value in server.env.items()
                        ],
                    ]
                )
    return "\n".join(lines) + "\n"


class _CodexParser(ExecParser):
    """Reads one ``codex exec --json`` run.

    The dialect is ``{"type": "thread.started" | "turn.*" | "item.*"}``, where
    content hangs off ``item`` and is discriminated a second time by
    ``item.item_type``. Items arrive as ``item.started`` → ``item.updated``* →
    ``item.completed``; only the first and last become tool lanes, since the
    updates restate the same item with more output filled in.

    Unlike Claude Code, Codex never restates the answer when a turn ends — the
    last ``agent_message`` *is* the answer. So this parser keeps it and closes
    the run with it at :meth:`finalize`, which is the whole reason parsers are
    per-run objects rather than functions.
    """

    def __init__(self) -> None:
        self._last_message = ""
        self._closed = False

    def feed(self, payload: dict) -> list[ExecEvent]:
        kind = payload.get("type")

        if kind == "thread.started":
            return [
                ExecEvent(
                    kind=ExecEventKind.RUN_START,
                    session_id=payload.get("thread_id"),
                    raw=payload,
                )
            ]
        if kind == "turn.completed":
            usage = payload.get("usage")
            return [
                ExecEvent(
                    kind=ExecEventKind.USAGE,
                    usage=usage if isinstance(usage, dict) else None,
                    raw=payload,
                )
            ]
        if kind == "turn.failed":
            self._closed = True
            error = payload.get("error")
            message = error.get("message") if isinstance(error, dict) else str(error or "")
            return [
                ExecEvent(
                    kind=ExecEventKind.RESULT,
                    text=message or "turn failed",
                    is_error=True,
                    raw=payload,
                )
            ]
        if kind == "error":
            return [
                ExecEvent(
                    kind=ExecEventKind.ERROR,
                    text=payload.get("message") or "",
                    is_error=True,
                    raw=payload,
                )
            ]
        if kind in ("item.started", "item.updated", "item.completed"):
            return self._item(kind, payload)
        return [ExecEvent(kind=ExecEventKind.UNKNOWN, raw=payload)]

    def finalize(self) -> list[ExecEvent]:
        """Close the run with the last thing the agent said.

        Skipped when the turn already failed — that event carried the outcome,
        and a second terminal event would overwrite the failure with prose.
        """
        if self._closed:
            return []
        return [ExecEvent(kind=ExecEventKind.RESULT, text=self._last_message)]

    def _item(self, kind: str, payload: dict) -> list[ExecEvent]:
        item = payload.get("item")
        if not isinstance(item, dict):
            return [ExecEvent(kind=ExecEventKind.UNKNOWN, raw=payload)]

        item_type = item.get("item_type") or item.get("type")
        completed = kind == "item.completed"
        item_id = item.get("id")

        if item_type == "agent_message":
            # Sent whole, once, on completion — no delta stream to double up.
            if not completed:
                return []
            text = item.get("text") or ""
            self._last_message = text
            return [ExecEvent(kind=ExecEventKind.ASSISTANT_TEXT, text=text, raw=payload)]
        if item_type == "reasoning":
            if not completed:
                return []
            return [
                ExecEvent(kind=ExecEventKind.THINKING, text=item.get("text") or "", raw=payload)
            ]
        if item_type == "todo_list":
            return [
                ExecEvent(kind=ExecEventKind.PLAN, tool_output=item.get("items"), raw=payload)
            ]
        if item_type == "command_execution":
            return self._command(item, item_id, completed, payload)
        if item_type == "mcp_tool_call":
            return self._mcp_call(item, item_id, completed, payload)
        if item_type == "file_change":
            return self._file_change(item, completed, payload)
        if item_type == "web_search":
            if not completed:
                return []
            return [
                ExecEvent(
                    kind=ExecEventKind.TOOL_END,
                    tool="web_search",
                    tool_input=item.get("query"),
                    tool_use_id=item_id,
                    raw=payload,
                )
            ]
        if item_type == "error":
            return [
                ExecEvent(
                    kind=ExecEventKind.ERROR,
                    text=item.get("message") or item.get("text") or "",
                    is_error=True,
                    raw=payload,
                )
            ]
        return [ExecEvent(kind=ExecEventKind.UNKNOWN, raw=payload)]

    def _command(
        self, item: dict, item_id: str | None, completed: bool, payload: dict
    ) -> list[ExecEvent]:
        command = item.get("command")
        if not completed:
            if item.get("status") == "in_progress":
                return [
                    ExecEvent(
                        kind=ExecEventKind.TOOL_START,
                        tool="shell",
                        tool_input=command,
                        tool_use_id=item_id,
                        raw=payload,
                    )
                ]
            return []
        # A sandbox refusal is the closest thing Codex has to "may I?" — the
        # command never ran, and the run will stall unless someone widens the
        # policy. That is what a permission request means here.
        if item.get("status") == "declined":
            return [
                ExecEvent(
                    kind=ExecEventKind.PERMISSION_REQUEST,
                    text=_command_text(command),
                    tool="shell",
                    tool_input=command,
                    tool_use_id=item_id,
                    is_error=True,
                    raw=payload,
                )
            ]
        exit_code = item.get("exit_code")
        return [
            ExecEvent(
                kind=ExecEventKind.TOOL_END,
                tool="shell",
                tool_input=command,
                tool_output=item.get("aggregated_output"),
                text=item.get("aggregated_output") or "",
                tool_use_id=item_id,
                is_error=bool(exit_code),
                raw=payload,
            )
        ]

    def _mcp_call(
        self, item: dict, item_id: str | None, completed: bool, payload: dict
    ) -> list[ExecEvent]:
        server = item.get("server") or ""
        tool = item.get("tool") or ""
        qualified = f"{server}/{tool}" if server else tool
        if not completed:
            if item.get("status") == "in_progress":
                return [
                    ExecEvent(
                        kind=ExecEventKind.TOOL_START,
                        tool=qualified,
                        tool_input=item.get("arguments"),
                        tool_use_id=item_id,
                        raw=payload,
                    )
                ]
            return []
        return [
            ExecEvent(
                kind=ExecEventKind.TOOL_END,
                tool=qualified,
                tool_input=item.get("arguments"),
                tool_output=item.get("result"),
                tool_use_id=item_id,
                is_error=item.get("status") == "failed",
                raw=payload,
            )
        ]

    def _file_change(self, item: dict, completed: bool, payload: dict) -> list[ExecEvent]:
        """One item can carry several paths, so it fans out to several events."""
        if not completed:
            return []
        changes = item.get("changes")
        if not isinstance(changes, dict):
            return [ExecEvent(kind=ExecEventKind.UNKNOWN, raw=payload)]
        events: list[ExecEvent] = []
        for path, change in changes.items():
            verb = change.get("kind") if isinstance(change, dict) else change
            events.append(
                ExecEvent(
                    kind=ExecEventKind.FILE_CHANGE,
                    path=path,
                    change=_CHANGE_VERBS.get(str(verb), str(verb)),
                    raw=payload,
                )
            )
        return events or [ExecEvent(kind=ExecEventKind.UNKNOWN, raw=payload)]


def _command_text(command: object) -> str:
    if isinstance(command, list):
        return " ".join(str(part) for part in command)
    return str(command or "")


def _absolute_workdir(workdir: str) -> str:
    # Preserve container/POSIX paths when provider planning is tested or
    # orchestrated from a Windows host.
    expanded = os.path.expanduser(workdir)
    return expanded if expanded.startswith("/") else os.path.abspath(expanded)


def _first_meaningful_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip().lstrip("#").strip()
        if stripped:
            return stripped
    return ""


def _escape_yaml(value: str) -> str:
    """Keep a one-line description safe as an unquoted YAML scalar."""
    flat = " ".join(value.split())
    if flat and (flat[0] in "&*?|->%@`{[!#" or ": " in flat or flat.endswith(":")):
        return '"' + flat.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return flat
