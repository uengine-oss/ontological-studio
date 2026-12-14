"""Steering: change a running turn's direction without starting it over.

A user watching an agent work often spots the wrong turn before the agent
does — "not that table, the archived one". Stopping the run throws away
everything it has done; sending a fresh message afterwards arrives too late.
Steering hands the running turn a new instruction and keeps its context.

This module is the provider-neutral half: the inbox a host pushes steers into,
the answer it gets back, and the reasons a steer can be refused. *When* a steer
can safely reach the model differs per CLI, so delivery belongs to the turn
runner and each provider's adapter (:mod:`cliagents.turns`). The rules here are
the ones every adapter keeps:

Received is not applied
    ``steer_accepted`` means "queued". The agent is still doing what it was
    told before. ``steer_applied`` follows only when the instruction actually
    reaches the agent's next decision. Merging the two would let a screen show
    "done" for an instruction the work never saw.

A running tool is not cut by default
    A half-written file or a half-made external call is worse than a direction
    change that lands a few seconds later. A steer waits for the next safe
    point unless the caller asks for ``interrupt=True``.

Late is refused, never dropped
    When a turn starts wrapping up, its inbox closes first. A steer that
    arrives after that is refused with ``no_active_turn`` — the alternative is
    "accepted" followed by nothing, which is the one outcome a user cannot
    detect. Whatever was queued *before* the close is handed back to the
    closer, so nothing accepted vanishes silently either.

Retries are idempotent
    A steer carrying a ``client_id`` that was already accepted (a double click,
    a client retry after a timeout) is not queued again; the caller gets the
    original directive id back with ``duplicate=True``.

A turn token guards the box
    A host may keep one inbox per conversation across turns. A late ``close``
    from a turn that is already over must not close the next turn's inbox, so
    open/close/take/reopen take the token the turn opened with.

Everything is stdlib and thread-safe: steers arrive on request threads while
the turn runs on its own.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum

__all__ = [
    "Steering",
    "SteerReason",
    "SteerDirective",
    "SteerResult",
    "SteerInbox",
    "LiveSignals",
]

logger = logging.getLogger(__name__)


class Steering(str, Enum):
    """How a provider's running turn can take a message mid-flight."""

    #: The CLI keeps reading input while it works. A steer is written into the
    #: running process and the CLI takes it in at its next safe point (Claude
    #: Code's ``--input-format stream-json``).
    LIVE = "live"
    #: The CLI cannot be written to once started, but a session can be
    #: continued. A steer waits for the current run to end (or stops it when
    #: ``interrupt=True``) and the same session is resumed with it (Codex's
    #: ``exec resume``).
    RESUME = "resume"
    #: No way in. Steers are refused with :attr:`SteerReason.UNSUPPORTED`.
    NONE = "none"


class SteerReason(str, Enum):
    """Why a steer was refused, or why an accepted one could not be applied."""

    EMPTY_MESSAGE = "empty_message"
    #: The agent has no way to take a message mid-turn. Distinct from a
    #: failure: retrying will not help.
    UNSUPPORTED = "unsupported"
    #: No turn is running, or the turn is already wrapping up.
    NO_ACTIVE_TURN = "no_active_turn"
    #: The run is parked on a question to a human; answering it is the way to
    #: change direction. Reserved for hosts that model such a state — the CLI
    #: adapters here never produce it, since headless runs have nobody to ask.
    AWAITING_HUMAN_INPUT = "awaiting_human_input"
    #: Steering is implemented but this one could not be delivered (the agent
    #: exited, refused it, or has no session to continue). A retry may work.
    STEER_FAILED = "steer_failed"


@dataclass(frozen=True)
class SteerDirective:
    """One accepted instruction."""

    text: str
    directive_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    #: The caller's own id for this send, used to recognise retries.
    client_id: str | None = None
    #: Stop the step in flight instead of waiting for the next safe point.
    interrupt: bool = False
    received_at: float = field(default_factory=time.time)


@dataclass(frozen=True)
class SteerResult:
    """The answer to one ``steer()`` call.

    ``accepted`` is not "applied" — see the module docstring. A host shows
    this as "received" and waits for the ``steer_applied`` event.
    """

    accepted: bool
    directive_id: str = ""
    #: True when ``client_id`` matched an earlier send; ``directive_id`` is
    #: then that earlier send's id, and no new event is emitted.
    duplicate: bool = False
    reason: SteerReason | None = None
    detail: str = ""
    #: The accepted directive (the original one, for a duplicate).
    directive: SteerDirective | None = field(default=None, compare=False, repr=False)

    @classmethod
    def ok(cls, directive: SteerDirective, *, duplicate: bool = False) -> SteerResult:
        return cls(
            accepted=True,
            directive_id=directive.directive_id,
            duplicate=duplicate,
            directive=directive,
        )

    @classmethod
    def reject(cls, reason: SteerReason, detail: str = "") -> SteerResult:
        return cls(accepted=False, reason=reason, detail=detail)

    def payload(self) -> dict:
        """JSON-ready form, for an HTTP response body."""
        out: dict = {"accepted": self.accepted}
        if self.directive_id:
            out["directive_id"] = self.directive_id
        if self.duplicate:
            out["duplicate"] = True
        if self.reason is not None:
            out["reason"] = self.reason.value
        if self.detail:
            out["detail"] = self.detail
        return out


class SteerInbox:
    """Steers waiting for one turn's next safe point.

    One inbox serves one turn at a time. A host that wants one per
    conversation keeps a dict of these and passes the conversation's inbox to
    each turn it opens; the turn token keeps consecutive turns from closing
    each other's box.

    A new inbox is closed: there is no turn to steer until one opens it.
    """

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._pending: list[SteerDirective] = []
        #: client_id -> the directive it produced, for the current open period.
        self._seen: dict[str, SteerDirective] = {}
        self._closed = True
        self._token = ""

    # -- turn boundaries -------------------------------------------------

    def open(self, token: str | None = None) -> str:
        """Start a turn: empty the box, forget earlier client ids, open it.

        Anything left from a previous turn is discarded on purpose — an
        instruction meant for that turn's work applied to the next one would
        land in a context the user never aimed it at. Returns the token the
        turn must present to close or take.
        """
        token = token or uuid.uuid4().hex
        with self._cond:
            if self._pending:
                logger.warning(
                    "steering: discarding %d steer(s) left from an earlier turn",
                    len(self._pending),
                )
            self._pending = []
            self._seen = {}
            self._closed = False
            self._token = token
            self._cond.notify_all()
        return token

    def close(self, token: str | None = None) -> list[SteerDirective]:
        """Stop accepting and hand back whatever was still queued.

        The caller decides what the leftovers mean — a turn runner that can
        still deliver them does, one that cannot reports each one as not
        applied. A ``token`` that is not the current turn's makes this a
        no-op, so a late close from a finished turn cannot shut the next one.
        """
        with self._cond:
            if token and self._token and token != self._token:
                return []
            self._closed = True
            leftovers, self._pending = self._pending, []
            self._cond.notify_all()
        if leftovers:
            logger.warning(
                "steering: inbox closed with %d steer(s) not yet delivered: %s",
                len(leftovers),
                ", ".join(d.directive_id for d in leftovers),
            )
        return leftovers

    def reopen(self, token: str | None = None) -> None:
        """Accept again after a close, keeping the token and the client ids.

        For a runner that closed at what looked like the end and then found
        it had another round to run.
        """
        with self._cond:
            if token and self._token and token != self._token:
                return
            self._closed = False
            self._cond.notify_all()

    # -- producer side ---------------------------------------------------

    def accept(
        self,
        text: str,
        *,
        client_id: str | None = None,
        interrupt: bool = False,
        token: str | None = None,
    ) -> SteerResult:
        """Queue a steer, or say why not.

        Checked in this order: empty text; a ``client_id`` already seen this
        turn (answered with the original id even after the inbox closed, so a
        client retrying a send that did land is not told it failed); closed.
        """
        message = (text or "").strip()
        if not message:
            return SteerResult.reject(SteerReason.EMPTY_MESSAGE)
        with self._cond:
            if token and self._token and token != self._token:
                return SteerResult.reject(SteerReason.NO_ACTIVE_TURN)
            if client_id is not None and client_id in self._seen:
                return SteerResult.ok(self._seen[client_id], duplicate=True)
            if self._closed:
                return SteerResult.reject(SteerReason.NO_ACTIVE_TURN)
            directive = SteerDirective(text=message, client_id=client_id, interrupt=interrupt)
            self._pending.append(directive)
            if client_id is not None:
                self._seen[client_id] = directive
            self._cond.notify_all()
            return SteerResult.ok(directive)

    # -- consumer side ---------------------------------------------------

    def take(self, token: str | None = None) -> list[SteerDirective]:
        """Remove and return everything queued, oldest first.

        Taking is not applying: the runner reports ``steer_applied`` once the
        instruction is actually in front of the agent.
        """
        with self._cond:
            if token and self._token and token != self._token:
                return []
            taken, self._pending = self._pending, []
            return taken

    def pending(self, token: str | None = None) -> list[SteerDirective]:
        """Snapshot of what is queued, e.g. for a reconnecting client."""
        with self._cond:
            if token and self._token and token != self._token:
                return []
            return list(self._pending)

    def wait(self, token: str | None = None, timeout: float | None = None) -> bool:
        """Block until something is queued or the box closes.

        Returns True when there is something to take. False means the box
        closed (or now belongs to another turn) with nothing left — a writer
        thread's cue to stop.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._cond:
            while True:
                if token and self._token and token != self._token:
                    return False
                if self._pending:
                    return True
                if self._closed:
                    return False
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return False
                self._cond.wait(remaining)

    @property
    def closed(self) -> bool:
        with self._cond:
            return self._closed

    @property
    def token(self) -> str:
        with self._cond:
            return self._token


@dataclass(frozen=True)
class LiveSignals:
    """What one output frame of a live CLI says about its input queue.

    A :attr:`Steering.LIVE` provider translates its own protocol into this so
    the turn runner can decide, without knowing the CLI, when a steer was
    taken in and when the turn may be closed. Fields a CLI does not report
    stay at their defaults; ``queued=None`` means "not reported", not zero.
    """

    #: This frame ends one of the CLI's own turns (it answered, or stopped).
    turn_ended: bool = False
    #: ...and that turn was stopped by an interrupt rather than finishing.
    aborted: bool = False
    #: ...and the CLI marked it as an error.
    errored: bool = False
    #: Messages the CLI still holds and will run without further input.
    queued: int | None = None
    #: Ids of input messages the CLI has now taken into a turn.
    consumed: tuple[str, ...] = ()
    #: ``(id, why)`` for input messages the CLI will never run.
    dropped: tuple[tuple[str, str], ...] = ()
    #: The frame proves the CLI reports consumption by id at all. Until one
    #: such frame is seen, a runner cannot wait for consumption reports.
    reports_consumption: bool = False
