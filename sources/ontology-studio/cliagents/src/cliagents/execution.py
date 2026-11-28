"""Run an agent non-interactively and read back a normalised event stream.

The terminal surface (:mod:`cliagents.terminal`) hands a human a PTY. This one
hands a *program* a task: give it a prompt, get back structured events and a
final answer. It is what a job runner, a queue worker or a chat backend needs,
and it is deliberately not built on the PTY — terminal output is a rendering
(spinners, ANSI, redraws), not a protocol, and parsing it would break on the
next release of any agent.

Each agent already speaks a machine-readable dialect in its headless mode
(Claude Code's ``--output-format stream-json``, Codex's ``exec --json``). What
differs is *everything about the shape of it*. This module defines the shape a
host gets to program against, and providers translate their own dialect into
it — the same trade the artifact surface makes for file layouts.

Two rules the translation follows:

* **Never drop.** An event a provider does not recognise arrives as
  :attr:`ExecEventKind.UNKNOWN` with its payload intact, so a CLI upgrade that
  adds an event type degrades to "shown but uncategorised" instead of
  "silently lost".
* **Never invent.** A field the CLI did not report stays ``None``. Hosts can
  tell "no cost reported" from "cost was zero".
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from enum import Enum

__all__ = [
    "Permission",
    "ExecRequest",
    "ExecEventKind",
    "ExecEvent",
    "ExecParser",
    "ExecResult",
    "stream_exec",
    "run_exec",
]


class Permission(str, Enum):
    """How much the agent is allowed to do, in host terms.

    Providers translate these into their own flags. The names describe the
    *capability granted*, not any one CLI's vocabulary, because that is what a
    host has an opinion about — "may this job edit files?" is answerable
    without knowing what Codex calls its sandbox modes.
    """

    #: Look, don't touch. No writes, no commands.
    READ_ONLY = "read_only"
    #: May create and edit files under the working directory. The default:
    #: enough to produce work, not enough to reach the rest of the machine.
    WORKSPACE_WRITE = "workspace_write"
    #: May also run arbitrary commands. Only ever an explicit choice.
    COMMAND_EXEC = "command_exec"


@dataclass(frozen=True)
class ExecRequest:
    """One unit of work to hand an agent."""

    prompt: str
    #: Working root. The agent's file operations are relative to this, and
    #: under :attr:`Permission.WORKSPACE_WRITE` confined to it.
    workdir: str | None = None
    model: str | None = None
    permission: Permission = Permission.WORKSPACE_WRITE
    #: Continue an earlier conversation instead of starting fresh. Providers
    #: that cannot resume raise rather than silently starting over — losing
    #: context without saying so produces confidently wrong work.
    resume_session: str | None = None
    #: Escape hatch for flags this dataclass does not model. Appended last.
    extra_args: list[str] = field(default_factory=list)


class ExecEventKind(str, Enum):
    """The vocabulary hosts program against."""

    #: Session established. Carries :attr:`ExecEvent.session_id`.
    RUN_START = "run_start"
    #: Assistant prose, usually incremental.
    ASSISTANT_TEXT = "assistant_text"
    #: Model reasoning, where the agent exposes it.
    THINKING = "thinking"
    TOOL_START = "tool_start"
    TOOL_END = "tool_end"
    #: The agent's task list changed.
    PLAN = "plan"
    #: The agent wanted to do something it was not allowed to do. A host that
    #: can ask a human turns this into a question; one that cannot treats it
    #: as a hard stop with a reason.
    PERMISSION_REQUEST = "permission_request"
    #: A file was created, modified or deleted.
    FILE_CHANGE = "file_change"
    #: Token / cost accounting.
    USAGE = "usage"
    #: Terminal event carrying the final answer.
    RESULT = "result"
    ERROR = "error"
    #: Recognised as JSON, not as anything in particular. Passed through.
    UNKNOWN = "unknown"

    # -- steerable turns only (:func:`cliagents.open_turn`) --------------
    #: A steer was received and queued. Not yet seen by the agent.
    STEER_ACCEPTED = "steer_accepted"
    #: The steer reached the agent's next decision.
    STEER_APPLIED = "steer_applied"
    #: A steer that had been accepted will not be applied (the agent ended,
    #: refused it, or had no session to continue). ``raw["reason"]`` says why.
    STEER_REJECTED = "steer_rejected"
    #: The agent answered the work it had before a steer was taken in, and
    #: the turn goes on with the steer. Same fields as :attr:`RESULT`; not
    #: terminal.
    PARTIAL_RESULT = "partial_result"
    #: The step in flight was stopped on request (``interrupt=True`` or
    #: ``AgentTurn.interrupt()``). The turn continues if a steer follows;
    #: otherwise this is its last event.
    INTERRUPTED = "interrupted"


@dataclass(frozen=True)
class ExecEvent:
    """One normalised step of a run.

    Only :attr:`kind` and :attr:`raw` are always meaningful; the rest are
    populated when the underlying event carries that information.
    """

    kind: ExecEventKind
    #: Human-readable payload: prose for text, the final answer for
    #: :attr:`ExecEventKind.RESULT`, the message for errors.
    text: str = ""
    #: Tool name for tool events, ``server/tool`` for MCP calls.
    tool: str | None = None
    #: Tool arguments (start) or output (end), whichever the CLI reported.
    tool_input: object | None = None
    tool_output: object | None = None
    #: Correlates a :attr:`ExecEventKind.TOOL_END` with its start.
    tool_use_id: str | None = None
    #: Absolute or workspace-relative path for file events.
    path: str | None = None
    #: ``created`` / ``modified`` / ``deleted`` for file events.
    change: str | None = None
    session_id: str | None = None
    is_error: bool = False
    #: Token counts and cost, provider-specific keys, only when reported.
    usage: dict | None = None
    #: The original decoded object, so nothing a provider chose not to model
    #: is lost to the host.
    raw: dict = field(default_factory=dict)
    #: For steer events: which steer, as returned by ``AgentTurn.steer``.
    directive_id: str | None = None


class ExecParser:
    """Turns one agent's stdout dialect into :class:`ExecEvent` values.

    A parser instance belongs to a single run, because the translation is not
    line-local. A tool result identifies the call it answers by id, not by
    name, so reporting "Bash finished" means remembering what that id was. And
    an agent whose stream has no terminal event (Codex ends a turn without
    restating the answer) needs the last message it *did* send kept around to
    close the run with.

    Subclasses override :meth:`feed` and, where the CLI has no final event,
    :meth:`finalize`.
    """

    def feed(self, payload: dict) -> list[ExecEvent]:
        """Translate one decoded stdout object. Never returns None."""
        return [ExecEvent(kind=ExecEventKind.UNKNOWN, raw=payload)]

    def finalize(self) -> list[ExecEvent]:
        """Events owed at end of stream — typically a synthesised result.

        Called exactly once, after the last line. Parsers whose CLI emits its
        own terminal event return nothing here.
        """
        return []


@dataclass
class ExecResult:
    """Everything a completed run produced."""

    agent_id: str
    #: Exit status of the CLI process.
    returncode: int
    #: Final answer, as reported by the agent's own terminal event.
    text: str = ""
    session_id: str | None = None
    usage: dict | None = None
    events: list[ExecEvent] = field(default_factory=list)
    #: Anything the process wrote to stderr — the only place a CLI that dies
    #: before emitting JSON explains itself.
    stderr: str = ""
    #: True when the agent reported failure, independent of exit status:
    #: Codex exits 1 on a failed turn, Claude Code exits 0 with
    #: ``is_error``. Hosts should read this, not ``returncode``.
    failed: bool = False
    #: True when the turn ended because it was stopped on request, with no
    #: answer after the stop. Not a failure, and not a completed run either.
    interrupted: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.failed and not self.interrupted


def stream_exec(
    provider,
    request: ExecRequest,
    *,
    env: dict[str, str] | None = None,
    on_start=None,
    popen=subprocess.Popen,
) -> Iterator[ExecEvent]:
    """Run ``request`` and yield normalised events as the agent produces them.

    Synchronous and line-oriented on purpose: the host owns the event loop, so
    an asyncio caller runs this in a thread and an SSE endpoint forwards each
    event as it arrives.

    ``on_start`` receives the child process as soon as it exists. A host that
    runs this on a worker thread needs it: closing the generator only stops a
    run *between* events, and an agent that has gone silent is blocked inside
    the read with no event coming. Terminating the process from outside is the
    only thing that unblocks it — so the handle is offered rather than hidden,
    and teardown still happens here.

    stdin is closed. Every agent here reads stdin when it is not a TTY, and a
    job runner that leaves it open gets a process that waits forever for input
    nobody is going to type.
    """
    argv = provider.exec_argv(request)
    cwd = os.path.abspath(os.path.expanduser(request.workdir)) if request.workdir else None
    proc = popen(
        argv,
        cwd=cwd,
        env=provider.exec_env(env),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        encoding="utf-8",
        errors="replace",
    )
    if on_start is not None:
        on_start(proc)

    # stderr is drained concurrently: a CLI that logs heavily there would
    # otherwise fill the pipe buffer and block its own stdout.
    stderr_chunks: list[str] = []

    def _drain() -> None:
        if proc.stderr is None:
            return
        for line in proc.stderr:
            stderr_chunks.append(line)

    drainer = threading.Thread(target=_drain, daemon=True)
    drainer.start()

    parser = provider.exec_parser()
    session_id: str | None = None

    def _tagged(events: list[ExecEvent]) -> Iterator[ExecEvent]:
        nonlocal session_id
        for event in events:
            if event.session_id:
                session_id = event.session_id
            elif session_id:
                # Fill forward so every event can be attributed to a session,
                # not just the ones the CLI happened to tag.
                event = _with_session(event, session_id)
            yield event

    try:
        for line in proc.stdout or ():
            line = line.strip()
            if not line:
                continue
            yield from _tagged(_parse_line(parser, line))
        yield from _tagged(parser.finalize())
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:  # pragma: no cover - last resort
                proc.kill()
                proc.wait()
        drainer.join(timeout=5)
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()
        # Stash for run_exec, which needs both after the generator is done.
        _LAST_RUN.returncode = proc.returncode
        _LAST_RUN.stderr = "".join(stderr_chunks)


def _parse_line(parser: ExecParser, line: str) -> list[ExecEvent]:
    """Decode one stdout line, degrading rather than raising.

    A non-JSON line is not a bug to hide: agents print warnings and progress
    to stdout, and a host showing them beats a host that swallowed the one
    line explaining why nothing happened.
    """
    try:
        payload = json.loads(line)
    except json.JSONDecodeError:
        return [ExecEvent(kind=ExecEventKind.UNKNOWN, text=line, raw={"line": line})]
    if not isinstance(payload, dict):
        return [ExecEvent(kind=ExecEventKind.UNKNOWN, text=line, raw={"line": line})]
    return list(parser.feed(payload))


def _with_session(event: ExecEvent, session_id: str) -> ExecEvent:
    return replace(event, session_id=session_id)


class _LastRun:
    """Where :func:`stream_exec` leaves the process outcome for its caller.

    Generators cannot return a value to a ``for`` loop, and the exit status is
    only known after the last event. Kept thread-local so concurrent runs in a
    worker pool do not read each other's exit codes.
    """

    _state = threading.local()

    @property
    def returncode(self) -> int:
        return getattr(self._state, "returncode", -1)

    @returncode.setter
    def returncode(self, value: int) -> None:
        self._state.returncode = value

    @property
    def stderr(self) -> str:
        return getattr(self._state, "stderr", "")

    @stderr.setter
    def stderr(self, value: str) -> None:
        self._state.stderr = value


_LAST_RUN = _LastRun()


def run_exec(
    provider,
    request: ExecRequest,
    *,
    env: dict[str, str] | None = None,
    on_event=None,
    popen=subprocess.Popen,
) -> ExecResult:
    """Run to completion and collect the outcome.

    ``on_event`` is called with each event as it arrives, so a caller that
    wants both live progress and a final result does not have to choose.
    """
    events: list[ExecEvent] = []
    text = ""
    session_id: str | None = None
    usage: dict | None = None
    failed = False

    for event in stream_exec(provider, request, env=env, popen=popen):
        events.append(event)
        if on_event is not None:
            on_event(event)
        if event.session_id:
            session_id = event.session_id
        if event.usage:
            usage = {**(usage or {}), **event.usage}
        if event.kind is ExecEventKind.RESULT:
            text = event.text or text
            failed = failed or event.is_error
        elif event.kind is ExecEventKind.ERROR:
            failed = True
            if not text:
                text = event.text

    return ExecResult(
        agent_id=provider.id,
        returncode=_LAST_RUN.returncode,
        text=text,
        session_id=session_id,
        usage=usage,
        events=events,
        stderr=_LAST_RUN.stderr,
        failed=failed or _LAST_RUN.returncode != 0,
    )
