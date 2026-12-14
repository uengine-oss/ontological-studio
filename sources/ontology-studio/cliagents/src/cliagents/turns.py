"""Steerable turns: an exec run a host can talk to while it works.

:func:`cliagents.stream_exec` hands an agent a prompt and reads events back;
nothing can reach the run after launch. :func:`open_turn` runs the same
request as an :class:`AgentTurn`, which also takes *steers* — further user
messages delivered into the running turn — with the guarantees described in
:mod:`cliagents.steering`.

How a steer reaches the agent is the provider's ``steering`` capability:

``live`` (Claude Code)
    The CLI reads input while it works. A writer thread puts each steer on the
    CLI's stdin the moment it is accepted — not when the next stdout line
    happens to arrive, which during a long silent tool call could be minutes.
    The CLI takes it in at its next tool boundary; ``interrupt=True`` sends a
    stop request first so the step in flight is cut instead.

``resume`` (Codex)
    The CLI cannot be written to once started. A steer waits for the run to
    end — the safe point — and the same session is continued with the steer as
    the next prompt; ``interrupt=True`` stops the run first. Steers queued
    during one run go in together, in order.

``none``
    The turn runs like ``stream_exec`` and ``steer()`` is refused as
    ``unsupported``.

Either way the host sees one event stream: the normalised exec events plus
``steer_accepted`` / ``steer_applied`` / ``steer_rejected``, and exactly one
terminal outcome — :attr:`ExecEventKind.RESULT` for an answer, or
:attr:`ExecEventKind.INTERRUPTED` when a stop ended the turn. An answer that a
steer then carried on from arrives as :attr:`ExecEventKind.PARTIAL_RESULT`, so
"RESULT means done" stays true for a host that never steers.

The turn runs on its own threads from :func:`open_turn` on, whether or not
anyone is reading :meth:`AgentTurn.events`; use it as a context manager (or
call :meth:`AgentTurn.close`) so the CLI goes away with the turn.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import signal
import subprocess
import threading
import uuid
from collections.abc import Iterator
from dataclasses import replace

from .execution import ExecEvent, ExecEventKind, ExecRequest, ExecResult
from .processes import _POSIX, terminate_group
from .steering import LiveSignals, SteerDirective, SteerInbox, Steering, SteerReason, SteerResult
from .surfaces import Surface

__all__ = ["AgentTurn", "open_turn"]

logger = logging.getLogger(__name__)

_DONE = object()

#: Events that mean the agent did more work. A result held back as possibly
#: final is not final once one of these follows it.
_WORK = frozenset(
    {
        ExecEventKind.RUN_START,
        ExecEventKind.ASSISTANT_TEXT,
        ExecEventKind.THINKING,
        ExecEventKind.TOOL_START,
        ExecEventKind.TOOL_END,
        ExecEventKind.PLAN,
        ExecEventKind.PERMISSION_REQUEST,
        ExecEventKind.FILE_CHANGE,
        ExecEventKind.RESULT,
        ExecEventKind.INTERRUPTED,
    }
)

_OUTCOMES = frozenset(
    {ExecEventKind.RESULT, ExecEventKind.PARTIAL_RESULT, ExecEventKind.INTERRUPTED}
)


def open_turn(
    provider,
    request: ExecRequest,
    *,
    env: dict[str, str] | None = None,
    inbox: SteerInbox | None = None,
    popen=subprocess.Popen,
    interrupt_grace: float = 10.0,
) -> AgentTurn:
    """Start ``request`` as a turn that can be steered while it runs.

    The CLI is launched before this returns, so a missing executable raises
    here (:class:`~cliagents.AgentNotInstalledError`) rather than surfacing
    later as an event.

    ``inbox`` lets a host keep one :class:`SteerInbox` per conversation; the
    turn opens it with its own token and closes it when it ends. Without one
    the turn has a private inbox.

    ``interrupt_grace`` is how long a stopped process gets to wind down
    (persist its session, so it can be resumed) before it is terminated.
    """
    provider.require(Surface.EXEC)
    capability = Steering(getattr(provider, "steering", Steering.NONE))
    cls = _LiveTurn if capability is Steering.LIVE else _SegmentTurn
    turn = cls(
        provider,
        request,
        env=env,
        inbox=inbox,
        popen=popen,
        interrupt_grace=interrupt_grace,
    )
    turn._start()
    return turn


class AgentTurn:
    """One running turn. Created by :func:`open_turn`."""

    def __init__(
        self,
        provider,
        request: ExecRequest,
        *,
        env: dict[str, str] | None,
        inbox: SteerInbox | None,
        popen,
        interrupt_grace: float,
    ) -> None:
        self.provider = provider
        self.agent_id: str = provider.id
        #: What this agent can do with a steer: ``live``, ``resume`` or ``none``.
        self.steering: Steering = Steering(getattr(provider, "steering", Steering.NONE))
        self.request = request
        self._env = provider.exec_env(env)
        self._cwd = (
            os.path.abspath(os.path.expanduser(request.workdir)) if request.workdir else None
        )
        self._popen = popen
        self._grace = interrupt_grace

        self._lock = threading.RLock()
        self._out: queue.Queue = queue.Queue()
        self._history: list[ExecEvent] = []
        self._done = threading.Event()
        self._events_taken = False
        self._driver: threading.Thread | None = None

        self._inbox = inbox if inbox is not None else SteerInbox()
        self._token = self._inbox.open() if self.steering is not Steering.NONE else ""
        self._applied: set[str] = set()
        self._rejected: set[str] = set()

        self._session_id: str | None = None
        self._seen_run_start = False
        #: The latest result, held until it is known whether more work follows.
        self._held: ExecEvent | None = None
        self._last_outcome: ExecEvent | None = None
        self._closed_by_host = False
        self._returncode = -1
        self._stderr = ""

    # -- public API ------------------------------------------------------

    @property
    def session_id(self) -> str | None:
        """The agent's session id, once the CLI has reported it."""
        with self._lock:
            return self._session_id

    @property
    def done(self) -> bool:
        return self._done.is_set()

    def events(self) -> Iterator[ExecEvent]:
        """Every event of the turn, as it happens. Can be iterated once.

        Ends after the turn's terminal outcome. Leaving the loop early does not
        stop the turn — :meth:`close` does.
        """
        with self._lock:
            if self._events_taken:
                raise RuntimeError("AgentTurn.events() can only be iterated once")
            self._events_taken = True
        while True:
            item = self._out.get()
            if item is _DONE:
                return
            yield item

    def steer(
        self, text: str, *, client_id: str | None = None, interrupt: bool = False
    ) -> SteerResult:
        """Hand the running turn a new instruction.

        Returns at once. ``accepted`` means queued; ``steer_applied`` follows
        on the event stream when the agent actually takes it in. By default the
        step in flight finishes first; ``interrupt=True`` stops it.

        Refusals: ``empty_message``; ``unsupported`` (the agent cannot be
        steered); ``no_active_turn`` (the turn has ended or is wrapping up —
        never accepted-then-dropped). A ``client_id`` seen before in this turn
        returns the original directive id with ``duplicate=True``.
        """
        if not (text or "").strip():
            return SteerResult.reject(SteerReason.EMPTY_MESSAGE)
        if self.steering is Steering.NONE:
            return SteerResult.reject(
                SteerReason.UNSUPPORTED,
                f"{self.provider.display_name or self.agent_id} cannot take a message "
                "while a turn runs",
            )
        with self._lock:
            result = self._inbox.accept(
                text, client_id=client_id, interrupt=interrupt, token=self._token
            )
            if result.accepted and not result.duplicate and result.directive is not None:
                self._push(self._steer_event(ExecEventKind.STEER_ACCEPTED, result.directive))
                if interrupt:
                    self._on_interrupting_steer()
        return result

    def interrupt(self) -> bool:
        """Stop the step in flight.

        With no steer queued the turn then ends, its last event
        :attr:`ExecEventKind.INTERRUPTED`, and the session stays resumable.
        Returns False when there was nothing to stop.
        """
        if self._done.is_set():
            return False
        return self._interrupt_now()

    def close(self) -> None:
        """End the turn now: refuse further steers and stop the CLI.

        Steers accepted but not yet delivered are reported as
        ``steer_rejected`` rather than vanishing. Safe to call more than once,
        and from any thread.
        """
        with self._lock:
            already = self._closed_by_host
            self._closed_by_host = True
            if not already and self._token:
                for directive in self._inbox.close(self._token):
                    self._mark_rejected(
                        directive, SteerReason.STEER_FAILED, "the turn was closed"
                    )
        self._terminate()
        if self._driver is not None and self._driver is not threading.current_thread():
            self._driver.join(timeout=self._grace + 5)

    def result(self, timeout: float | None = None) -> ExecResult:
        """Wait for the turn to end and summarise it, like ``run_exec`` does.

        Raises :class:`TimeoutError` if it has not ended within ``timeout``.
        """
        if not self._done.wait(timeout):
            raise TimeoutError(f"{self.agent_id} turn still running")
        with self._lock:
            events = list(self._history)
            last = self._last_outcome
            returncode = self._returncode
            stderr = self._stderr
            session_id = self._session_id
        usage: dict | None = None
        for event in events:
            if event.usage:
                usage = {**(usage or {}), **event.usage}
        interrupted = last is not None and last.kind is ExecEventKind.INTERRUPTED
        final = last if last is not None and last.kind is ExecEventKind.RESULT else None
        failed = not interrupted and (final is None or final.is_error or returncode != 0)
        return ExecResult(
            agent_id=self.agent_id,
            returncode=returncode,
            text=final.text if final is not None else "",
            session_id=session_id,
            usage=usage,
            events=events,
            stderr=stderr,
            failed=failed,
            interrupted=interrupted,
        )

    def __enter__(self) -> AgentTurn:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- for the runners -------------------------------------------------

    def _start(self) -> None:
        raise NotImplementedError

    def _on_interrupting_steer(self) -> None:
        """Called under the lock when a steer with ``interrupt=True`` lands."""

    def _interrupt_now(self) -> bool:
        raise NotImplementedError

    def _terminate(self) -> None:
        raise NotImplementedError

    def _spawn_driver(self, target) -> None:
        def _guarded() -> None:
            try:
                target()
            except Exception as exc:  # pragma: no cover - defensive
                logger.exception("cliagents: %s turn runner failed", self.agent_id)
                self._emit(
                    ExecEvent(
                        kind=ExecEventKind.ERROR,
                        text=f"{type(exc).__name__}: {exc}",
                        is_error=True,
                    )
                )
            finally:
                self._end()

        self._driver = threading.Thread(
            target=_guarded, name=f"cliagents-turn-{self.agent_id}", daemon=True
        )
        self._driver.start()

    def _end(self) -> None:
        """Release the held answer, account for every steer, close the stream."""
        with self._lock:
            if self._held is not None:
                self._push(self._held)
                self._held = None
            if self._token:
                for directive in self._inbox.close(self._token):
                    self._mark_rejected(
                        directive,
                        SteerReason.STEER_FAILED,
                        "the turn ended before it could be delivered",
                    )
            self._unresolved_at_end()
        self._out.put(_DONE)
        self._done.set()

    def _unresolved_at_end(self) -> None:
        """Under the lock: report steers handed over but never taken in."""

    def _emit(self, event: ExecEvent) -> None:
        """One event from the agent's own output, in arrival order."""
        with self._lock:
            if event.session_id:
                self._session_id = event.session_id
            elif self._session_id:
                event = replace(event, session_id=self._session_id)
            work = event.kind in _WORK
            if event.kind is ExecEventKind.RUN_START:
                if self._seen_run_start:
                    # A resumed segment or a follow-up CLI turn announcing
                    # itself again. One turn, one start; the frame survives.
                    event = replace(event, kind=ExecEventKind.UNKNOWN)
                self._seen_run_start = True
            if work and self._held is not None:
                self._push(replace(self._held, kind=ExecEventKind.PARTIAL_RESULT))
                self._held = None
            if event.kind is ExecEventKind.RESULT:
                self._held = event
                return
            self._push(event)

    def _push(self, event: ExecEvent) -> None:
        with self._lock:
            self._history.append(event)
            if event.kind in _OUTCOMES:
                self._last_outcome = event
            self._out.put(event)

    def _steer_event(
        self,
        kind: ExecEventKind,
        directive: SteerDirective,
        reason: SteerReason | None = None,
        detail: str = "",
    ) -> ExecEvent:
        raw: dict = {
            "directive_id": directive.directive_id,
            "client_id": directive.client_id,
            "interrupt": directive.interrupt,
        }
        if reason is not None:
            raw["reason"] = reason.value
        if detail:
            raw["detail"] = detail
        return ExecEvent(
            kind=kind,
            text=directive.text,
            directive_id=directive.directive_id,
            session_id=self._session_id,
            raw=raw,
        )

    def _mark_applied(self, directive: SteerDirective) -> None:
        with self._lock:
            key = directive.directive_id
            if key in self._applied or key in self._rejected:
                return
            self._applied.add(key)
            self._push(self._steer_event(ExecEventKind.STEER_APPLIED, directive))

    def _mark_rejected(self, directive: SteerDirective, reason: SteerReason, detail: str) -> None:
        with self._lock:
            key = directive.directive_id
            if key in self._applied or key in self._rejected:
                return
            self._rejected.add(key)
            logger.warning(
                "steering: %s steer %s not applied (%s: %s)",
                self.agent_id,
                key,
                reason.value,
                detail,
            )
            self._push(self._steer_event(ExecEventKind.STEER_REJECTED, directive, reason, detail))


class _Child:
    """One CLI process: pipes, a stderr drain, and the ways to stop it.

    The CLI leads its own process group, and stopping it signals the group —
    the guarantee :class:`~cliagents.ManagedProcess` gives a plain headless
    run. An agent is the root of a small tree (the shells and MCP servers it
    started), and those are exactly what stays resident when only the root is
    signalled. Ctrl-C (``signal_interrupt``) goes to the group too, as it does
    from a terminal.
    """

    def __init__(self, argv: list[str], *, cwd, env, popen, stdin) -> None:
        self.proc = popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            encoding="utf-8",
            errors="replace",
            start_new_session=_POSIX,
        )
        self._stderr: list[str] = []
        self._write_lock = threading.Lock()
        self._stdin_open = stdin is subprocess.PIPE and self.proc.stdin is not None
        # Drained concurrently: a CLI that logs heavily to stderr would
        # otherwise fill the pipe and block its own stdout.
        self._drainer = threading.Thread(target=self._drain, daemon=True)
        self._drainer.start()

    def _drain(self) -> None:
        if self.proc.stderr is None:
            return
        try:
            for line in self.proc.stderr:
                self._stderr.append(line)
        except (OSError, ValueError):
            pass

    def lines(self) -> Iterator[str]:
        if self.proc.stdout is None:
            return
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if line:
                    yield line
        except (OSError, ValueError):
            return

    def write(self, text: str) -> None:
        with self._write_lock:
            if not self._stdin_open:
                raise BrokenPipeError("the agent's input is closed")
            self.proc.stdin.write(text)
            self.proc.stdin.flush()

    def close_stdin(self) -> None:
        with self._write_lock:
            if not self._stdin_open:
                return
            self._stdin_open = False
            try:
                self.proc.stdin.close()
            except (OSError, ValueError):
                pass

    def running(self) -> bool:
        return self.proc.poll() is None

    def signal_interrupt(self) -> bool:
        """Ask the CLI to stop the way Ctrl-C would, so it can save its state."""
        if not self.running():
            return False
        try:
            if _POSIX:
                return terminate_group(self.proc.pid, signal.SIGINT)
            self.proc.terminate()  # pragma: no cover - no SIGINT delivery to a child on Windows
        except OSError:
            return False
        return True

    def terminate(self, grace: float = 10.0) -> None:
        if not self.running():
            return
        if _POSIX:
            # SIGTERM the group, then SIGKILL it — the same escalation as
            # ManagedProcess.close, so a turn's tree dies the same way.
            if terminate_group(self.proc.pid, signal.SIGTERM):
                try:
                    self.proc.wait(timeout=grace)
                    return
                except subprocess.TimeoutExpired:  # pragma: no cover - last resort
                    pass
            terminate_group(self.proc.pid, signal.SIGKILL)
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:  # pragma: no cover - unreachable in practice
                pass
            return
        try:  # pragma: no cover - Windows
            self.proc.terminate()
            self.proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:  # pragma: no cover - last resort
            self.proc.kill()
            self.proc.wait()
        except OSError:  # pragma: no cover
            pass

    def finish(self) -> tuple[int, str]:
        """Reap after stdout has ended."""
        self.close_stdin()
        try:
            returncode = self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:  # pragma: no cover - last resort
            self.terminate(grace=5)
            returncode = self.proc.returncode
        self._drainer.join(timeout=5)
        for stream in (self.proc.stdout, self.proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except (OSError, ValueError):  # pragma: no cover
                    pass
        return returncode, "".join(self._stderr)


def _decode(parser, line: str) -> tuple[list[ExecEvent], dict | None]:
    """Like ``execution._parse_line``, also returning the decoded object."""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError:
        payload = None
    if not isinstance(payload, dict):
        return [ExecEvent(kind=ExecEventKind.UNKNOWN, text=line, raw={"line": line})], None
    return list(parser.feed(payload)), payload


class _LiveTurn(AgentTurn):
    """A CLI that reads input while it works (``Steering.LIVE``).

    Two threads besides the caller's. The *writer* waits on the inbox and puts
    each steer on stdin as soon as it is accepted. The *driver* reads stdout,
    learns from the provider's :class:`LiveSignals` which messages the CLI
    has taken in, and decides when the turn may end.

    Ending is the delicate part, because the CLI only exits once its stdin
    closes and stdin can only close once nothing more will be written. After
    each answer, under the same lock ``steer()`` takes: if nothing is queued
    here, nothing is being written, and the CLI owes nothing more, the inbox
    closes *first* and stdin second. A steer that loses that race is refused,
    not accepted into a pipe that is about to close.

    "Owes nothing more" is as precise as the CLI allows. One that reports
    consumption is waited on until every message written has been started or
    dropped, and while its result says sends are still queued. One that
    reports nothing gets stdin closed after the first answer: it then runs
    whatever it still holds and exits, which costs late steers (refused) but
    can neither hang nor lose anything already written.
    """

    def _start(self) -> None:
        argv = self.provider.live_argv(self.request)
        self._parser = self.provider.exec_parser()
        #: message id -> the steer it carries (None for the opening prompt).
        self._written: dict[str, SteerDirective | None] = {}
        #: Steers written, not yet reported started or dropped. The opening
        #: prompt is not tracked: the first answer is its answer by
        #: definition, and waiting on a report about it could only hang.
        self._unresolved: set[str] = set()
        self._reports = False
        self._last_queued: int | None = None
        #: Stops asked for whose stopped-turn result has not come back yet.
        #: A count, not a flag: two quick interrupts produce two of them.
        self._interrupts = 0
        self._in_flight = 0
        self._finishing = False
        self._work_since_answer = True

        self._child = _Child(
            argv, cwd=self._cwd, env=self._env, popen=self._popen, stdin=subprocess.PIPE
        )
        opening = str(uuid.uuid4())
        self._written[opening] = None
        try:
            self._child.write(self.provider.live_message(self.request.prompt, opening))
        except (OSError, ValueError):
            # Died on arrival; the driver reads the EOF and stderr says why.
            pass
        self._writer = threading.Thread(
            target=self._write_steers, name=f"cliagents-steer-{self.agent_id}", daemon=True
        )
        self._writer.start()
        self._spawn_driver(self._read)

    # -- input -----------------------------------------------------------

    def _write_steers(self) -> None:
        while self._inbox.wait(self._token):
            with self._lock:
                if self._finishing:
                    return
                batch = self._inbox.take(self._token)
                self._in_flight += len(batch)
            for directive in batch:
                try:
                    self._deliver(directive)
                finally:
                    with self._lock:
                        self._in_flight -= 1

    def _deliver(self, directive: SteerDirective) -> None:
        message_id = str(uuid.uuid4())
        try:
            if directive.interrupt:
                with self._lock:
                    self._interrupts += 1
                try:
                    self._child.write(self.provider.live_interrupt(f"steer-{message_id[:8]}"))
                except (OSError, ValueError):
                    with self._lock:
                        self._interrupts -= 1
                    raise
            with self._lock:
                # Registered before the write: a fast CLI can report the id
                # back before write() even returns.
                self._written[message_id] = directive
                self._unresolved.add(message_id)
            self._child.write(self.provider.live_message(directive.text, message_id))
        except (OSError, ValueError):
            with self._lock:
                self._unresolved.discard(message_id)
                self._mark_rejected(
                    directive, SteerReason.STEER_FAILED, "the agent's input is closed"
                )
            return
        with self._lock:
            if not self._reports:
                # A CLI that never says when it takes a message in: the best
                # available signal is that it is now in its input, where it
                # will be read at the next boundary.
                self._mark_applied(directive)

    # -- output ----------------------------------------------------------

    def _read(self) -> None:
        for line in self._child.lines():
            events, payload = _decode(self._parser, line)
            signals = self.provider.live_signals(payload) if payload is not None else LiveSignals()
            self._account(signals)
            if signals.turn_ended:
                with self._lock:
                    aborted = signals.aborted or (self._interrupts > 0 and signals.errored)
                    if aborted:
                        self._interrupts = max(0, self._interrupts - 1)
                    elif not signals.errored:
                        # A finished turn means any stop still counted hit
                        # nothing; it will produce no stopped-turn result.
                        self._interrupts = 0
                    self._last_queued = signals.queued
                    self._work_since_answer = False
                for event in events:
                    if aborted and event.kind is ExecEventKind.RESULT:
                        event = replace(event, kind=ExecEventKind.INTERRUPTED)
                    self._emit(event)
                self._maybe_finish()
                continue
            if any(e.kind in _WORK for e in events):
                with self._lock:
                    self._work_since_answer = True
            for event in events:
                self._emit(event)
            if signals.dropped:
                with self._lock:
                    idle = not self._work_since_answer
                if idle:
                    self._maybe_finish()
        for event in self._parser.finalize():
            self._emit(event)
        returncode, stderr = self._child.finish()
        with self._lock:
            self._returncode, self._stderr = returncode, stderr

    def _account(self, signals: LiveSignals) -> None:
        with self._lock:
            if signals.reports_consumption:
                self._reports = True
            for message_id in signals.consumed:
                self._unresolved.discard(message_id)
                directive = self._written.get(message_id)
                if directive is not None:
                    self._mark_applied(directive)
            for message_id, why in signals.dropped:
                self._unresolved.discard(message_id)
                directive = self._written.get(message_id)
                if directive is not None:
                    self._mark_rejected(
                        directive, SteerReason.STEER_FAILED, f"the agent reported it {why}"
                    )

    def _maybe_finish(self) -> None:
        with self._lock:
            if self._finishing:
                return
            if self._last_queued:
                return
            if self._reports and self._unresolved:
                return
            if self._in_flight or self._inbox.pending(self._token):
                return
            # Inbox first, under the lock steer() takes: from here a steer is
            # refused, so none can be accepted into an input about to close.
            for directive in self._inbox.close(self._token):  # pragma: no cover - checked empty
                self._mark_rejected(directive, SteerReason.NO_ACTIVE_TURN, "the turn was ending")
            self._finishing = True
        self._child.close_stdin()

    def _unresolved_at_end(self) -> None:
        if not self._reports:
            return
        for message_id in list(self._unresolved):
            directive = self._written.get(message_id)
            if directive is not None:
                self._mark_rejected(
                    directive,
                    SteerReason.STEER_FAILED,
                    "the agent ended without taking it in",
                )

    # -- control ---------------------------------------------------------

    def _interrupt_now(self) -> bool:
        with self._lock:
            if self._finishing or self._closed_by_host:
                return False
            self._interrupts += 1
        try:
            self._child.write(self.provider.live_interrupt(f"stop-{uuid.uuid4().hex[:8]}"))
        except (OSError, ValueError):
            with self._lock:
                self._interrupts -= 1
            return False
        return True

    def _terminate(self) -> None:
        with self._lock:
            self._finishing = True
        # Process first: a write blocked on a CLI that stopped reading holds
        # the input lock, and only the process going away releases it.
        self._child.terminate(grace=self._grace)
        self._child.close_stdin()


class _SegmentTurn(AgentTurn):
    """A CLI that takes one prompt per process (``Steering.RESUME`` / ``NONE``).

    Each process is a *segment*. When one ends, queued steers become the prompt
    of the next, which resumes the same session; with none queued the inbox
    closes and the turn is over. The end of a segment is the safe point: the
    agent has finished (or been stopped and has saved) its work, so nothing is
    cut that was not asked to be cut.

    For ``Steering.NONE`` the inbox is never used and this is a single
    segment — ``stream_exec`` with a stop button.
    """

    def _start(self) -> None:
        self._child: _Child | None = None
        self._stopping = False
        self._escalation: threading.Timer | None = None
        self._next_request = self.request
        self._next_argv = self.provider.exec_argv(self.request)
        self._launch()
        self._spawn_driver(self._run)

    def _launch(self) -> None:
        child = _Child(
            self._next_argv,
            cwd=self._cwd,
            env=self._env,
            popen=self._popen,
            stdin=subprocess.DEVNULL,
        )
        with self._lock:
            self._child = child
            self._stopping = False
            closed = self._closed_by_host
        if closed:
            # close() ran between segments, when there was no process to stop.
            child.terminate(grace=self._grace)

    def _run(self) -> None:
        while True:
            child = self._child
            parser = self.provider.exec_parser()
            for line in child.lines():
                events, _ = _decode(parser, line)
                for event in events:
                    self._emit(event)
            for event in parser.finalize():
                self._emit(event)
            returncode, stderr = child.finish()

            with self._lock:
                if self._escalation is not None:
                    self._escalation.cancel()
                    self._escalation = None
                self._returncode, self._stderr = returncode, stderr
                stopped = self._stopping
                self._child = None
                pending: list[SteerDirective] = []
                if self._token and not self._closed_by_host:
                    pending = self._inbox.take(self._token)
                    if pending and not self._session_id:
                        for directive in pending:
                            self._mark_rejected(
                                directive,
                                SteerReason.STEER_FAILED,
                                "the run reported no session to continue",
                            )
                        pending = []
                    if not pending:
                        # Same lock as steer(): from here a steer is refused.
                        for directive in self._inbox.close(self._token):  # pragma: no cover
                            self._mark_rejected(
                                directive, SteerReason.NO_ACTIVE_TURN, "the turn was ending"
                            )
                held, self._held = self._held, None
                if stopped:
                    self._push(
                        replace(held, kind=ExecEventKind.INTERRUPTED)
                        if held is not None
                        else ExecEvent(
                            kind=ExecEventKind.INTERRUPTED,
                            session_id=self._session_id,
                            raw={"returncode": returncode},
                        )
                    )
                elif pending and held is not None:
                    self._push(replace(held, kind=ExecEventKind.PARTIAL_RESULT))
                else:
                    self._held = held  # the final answer; released by _end()
                if not pending:
                    return
                self._next_request = replace(
                    self.request,
                    prompt=self.provider.steer_prompt(pending),
                    resume_session=self._session_id,
                )
            try:
                self._next_argv = self.provider.exec_argv(self._next_request)
                self._launch()
            except Exception as exc:
                with self._lock:
                    for directive in pending:
                        self._mark_rejected(
                            directive,
                            SteerReason.STEER_FAILED,
                            f"could not continue the session: {type(exc).__name__}: {exc}",
                        )
                raise
            with self._lock:
                # The steers are the prompt of the run that just started:
                # this is the moment they reach the agent's next decision.
                for directive in pending:
                    if self._closed_by_host:
                        self._mark_rejected(
                            directive, SteerReason.STEER_FAILED, "the turn was closed"
                        )
                    else:
                        self._mark_applied(directive)

    def _on_interrupting_steer(self) -> None:
        self._stop_segment()

    def _interrupt_now(self) -> bool:
        return self._stop_segment()

    def _stop_segment(self) -> bool:
        with self._lock:
            child = self._child
            if child is None or not child.running():
                return False
            if self._stopping:
                # Already on its way down; a second signal would only risk
                # cutting the save the first one asked for.
                return True
            self._stopping = True
        if not child.signal_interrupt():
            return False
        # Ctrl-C is a request; a CLI that ignores it is terminated after the
        # grace period. Cancelled as soon as the segment is reaped.
        timer = threading.Timer(self._grace, child.terminate)
        timer.daemon = True
        with self._lock:
            self._escalation = timer
        timer.start()
        return True

    def _terminate(self) -> None:
        with self._lock:
            child = self._child
        if child is not None:
            child.terminate(grace=self._grace)
