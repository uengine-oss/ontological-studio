"""Steering: talking to a turn while it runs.

The CLI-level tests run real processes — small Python fakes under
``tests/fakes`` that speak Claude Code's stream-json protocol and Codex's
exec JSONL — because the guarantees under test are about timing and pipes: a
steer must reach a CLI that is printing nothing, and must not be accepted into
an input that is about to close. A Popen double that replays canned lines
cannot get either of those wrong, so it cannot prove them right.

The real ``claude`` / ``codex`` binaries are never started here.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

from cliagents import (
    PTY_SUPPORTED,
    ClaudeCodeProvider,
    CodexProvider,
    DetectionCache,
    ExecEventKind,
    ExecRequest,
    SteerInbox,
    Steering,
    SteerReason,
    open_turn,
    registry,
)

FAKES = Path(__file__).parent / "fakes"

needs_posix = pytest.mark.skipif(not PTY_SUPPORTED, reason="fake CLIs need a POSIX host")


# --- harness ---------------------------------------------------------------


def _shim(tmp_path: Path, name: str, script: Path) -> Path:
    """An executable that runs ``script`` with this interpreter."""
    path = tmp_path / name
    path.write_text(
        f"#!{sys.executable}\n"
        "import runpy, sys\n"
        f"sys.argv[0] = {str(script)!r}\n"
        f"runpy.run_path({str(script)!r}, run_name='__main__')\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


def _claude(tmp_path: Path) -> ClaudeCodeProvider:
    provider = ClaudeCodeProvider(detection_cache=DetectionCache(ttl_seconds=0))
    provider.executable = str(_shim(tmp_path, "claude", FAKES / "fake_claude.py"))
    return provider


def _codex(tmp_path: Path, cls=CodexProvider) -> CodexProvider:
    provider = cls(detection_cache=DetectionCache(ttl_seconds=0))
    provider.executable = str(_shim(tmp_path, "codex", FAKES / "fake_codex.py"))
    return provider


class Watch:
    """Consumes a turn's events on a thread, timestamping each one."""

    def __init__(self, turn) -> None:
        self.turn = turn
        self.seen: list[tuple[float, object]] = []
        self._cond = threading.Condition()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        for event in self.turn.events():
            with self._cond:
                self.seen.append((time.time(), event))
                self._cond.notify_all()

    def wait_for(self, kind: ExecEventKind, *, count: int = 1, timeout: float = 10.0):
        deadline = time.time() + timeout
        with self._cond:
            while True:
                hits = [e for _, e in self.seen if e.kind is kind]
                if len(hits) >= count:
                    return hits[count - 1]
                remaining = deadline - time.time()
                if remaining <= 0:
                    raise AssertionError(f"no {kind.value} #{count} within {timeout}s: {self.kinds()}")
                self._cond.wait(remaining)

    def time_of(self, kind: ExecEventKind) -> float:
        return next(t for t, e in self.seen if e.kind is kind)

    def finish(self, timeout: float = 20.0):
        result = self.turn.result(timeout=timeout)
        self._thread.join(timeout=5)
        return result

    def events(self):
        return [e for _, e in self.seen]

    def kinds(self):
        return [e.kind.value for _, e in self.seen]

    def of(self, kind: ExecEventKind):
        return [e for e in self.events() if e.kind is kind]


def _log(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _env(tmp_path: Path, **extra: str) -> dict[str, str]:
    return {"FAKE_LOG": str(tmp_path / "fake.log"), **extra}


def _every_accepted_steer_is_accounted_for(watch: Watch) -> None:
    """The no-silent-drop invariant: accepted ⇒ later applied xor rejected."""
    accepted = [e.directive_id for e in watch.of(ExecEventKind.STEER_ACCEPTED)]
    applied = [e.directive_id for e in watch.of(ExecEventKind.STEER_APPLIED)]
    rejected = [e.directive_id for e in watch.of(ExecEventKind.STEER_REJECTED)]
    for directive_id in accepted:
        assert (directive_id in applied) != (directive_id in rejected), directive_id
    kinds = watch.kinds()
    for event in watch.of(ExecEventKind.STEER_APPLIED):
        first_accept = next(
            i for i, e in enumerate(watch.events())
            if e.kind is ExecEventKind.STEER_ACCEPTED and e.directive_id == event.directive_id
        )
        assert first_accept < watch.events().index(event), kinds


# --- capability ------------------------------------------------------------


def test_each_builtin_agent_declares_how_it_can_be_steered():
    assert registry.get("claude-code").steering is Steering.LIVE
    assert registry.get("codex").steering is Steering.RESUME


# --- the inbox -------------------------------------------------------------


def test_a_new_inbox_has_no_turn_to_steer():
    assert SteerInbox().accept("hi").reason is SteerReason.NO_ACTIVE_TURN


def test_empty_text_is_refused_before_anything_else():
    inbox = SteerInbox()
    inbox.open()
    assert inbox.accept("   ").reason is SteerReason.EMPTY_MESSAGE


def test_a_retried_client_id_returns_the_original_directive():
    inbox = SteerInbox()
    token = inbox.open()
    first = inbox.accept("use the archived table", client_id="c-1")
    again = inbox.accept("use the archived table", client_id="c-1")
    assert first.accepted and not first.duplicate
    assert again.accepted and again.duplicate
    assert again.directive_id == first.directive_id
    assert [d.text for d in inbox.take(token)] == ["use the archived table"]
    # Still recognised after it left the queue, and after the close: the
    # client is told its send landed, not that it failed.
    inbox.close(token)
    late = inbox.accept("use the archived table", client_id="c-1")
    assert late.duplicate and late.directive_id == first.directive_id


def test_close_hands_back_what_was_queued_and_refuses_what_comes_after():
    inbox = SteerInbox()
    token = inbox.open()
    inbox.accept("one")
    inbox.accept("two")
    assert [d.text for d in inbox.close(token)] == ["one", "two"]
    assert inbox.accept("three").reason is SteerReason.NO_ACTIVE_TURN
    inbox.reopen(token)
    assert inbox.accept("four").accepted


def test_a_late_close_from_a_finished_turn_does_not_close_the_next_one():
    inbox = SteerInbox()
    old = inbox.open()
    new = inbox.open()
    assert inbox.close(old) == []
    assert inbox.accept("still open").accepted
    assert inbox.take(old) == []
    assert [d.text for d in inbox.take(new)] == ["still open"]


def test_opening_a_turn_discards_steers_meant_for_the_previous_one():
    inbox = SteerInbox()
    inbox.open()
    inbox.accept("for the old work")
    token = inbox.open()
    assert inbox.take(token) == []


def test_the_result_payload_is_json_ready():
    inbox = SteerInbox()
    inbox.open()
    payload = inbox.accept("x", client_id="c").payload()
    assert payload["accepted"] is True and "directive_id" in payload
    json.dumps(payload)
    assert SteerInbox().accept("x").payload() == {"accepted": False, "reason": "no_active_turn"}


# --- Claude Code: live -------------------------------------------------------


@needs_posix
def test_a_steer_reaches_a_silent_cli_at_once_and_applies_at_the_tool_boundary(tmp_path):
    """Defect fixed: the old runner only wrote steers when a stdout line
    arrived, so a long silent tool call held them back for its whole length."""
    env = _env(tmp_path, FAKE_STEP="3.0")
    with open_turn(_claude(tmp_path), ExecRequest(prompt="count rows"), env=env) as turn:
        watch = Watch(turn)
        watch.wait_for(ExecEventKind.TOOL_START)
        sent_at = time.time()
        result = turn.steer("use the archived table")
        assert result.accepted

        accepted = watch.wait_for(ExecEventKind.STEER_ACCEPTED, timeout=1.0)
        assert accepted.directive_id == result.directive_id
        deadline = time.time() + 1.0
        while time.time() < deadline:
            arrived = [r for r in _log(tmp_path / "fake.log") if r.get("text") == "use the archived table"]
            if arrived:
                break
            time.sleep(0.02)
        assert arrived, "the steer was not written while the tool step was silent"
        assert arrived[0]["t"] - sent_at < 1.0

        outcome = watch.finish()

    assert outcome.ok, outcome
    assert outcome.text == "answer to: count rows | use the archived table"
    # Not cut: the tool finished, then the steer was taken in.
    assert watch.time_of(ExecEventKind.TOOL_END) <= watch.time_of(ExecEventKind.STEER_APPLIED)
    assert not watch.of(ExecEventKind.INTERRUPTED)
    assert not any(r.get("subtype") == "interrupt" for r in _log(tmp_path / "fake.log"))
    _every_accepted_steer_is_accounted_for(watch)


@needs_posix
def test_interrupt_true_stops_the_tool_in_flight(tmp_path):
    env = _env(tmp_path, FAKE_STEP="5.0")
    started = time.time()
    with open_turn(_claude(tmp_path), ExecRequest(prompt="build it"), env=env) as turn:
        watch = Watch(turn)
        watch.wait_for(ExecEventKind.TOOL_START)
        assert turn.steer("stop, build the other one", interrupt=True).accepted
        outcome = watch.finish()

    assert outcome.ok, outcome
    assert time.time() - started < 9, "the first tool step ran to the end"
    assert outcome.text == "answer to: stop, build the other one"
    assert len(watch.of(ExecEventKind.INTERRUPTED)) == 1
    log = _log(tmp_path / "fake.log")
    order = [r.get("subtype") or r.get("text") for r in log if r["kind"] == "stdin"]
    assert order == ["build it", "interrupt", "stop, build the other one"]
    assert [r["kind"] for r in log].count("tool_end") == 1  # only the steer's own turn
    _every_accepted_steer_is_accounted_for(watch)


@needs_posix
@pytest.mark.parametrize("mode", ["modern", "legacy"])
def test_two_quick_interrupts_do_not_fail_the_turn(tmp_path, mode):
    """Defect fixed: one `interrupted` flag let the second stop's error result
    count as the turn failing. A legacy CLI marks a stopped turn only with
    is_error, so this is decided by counting stops, not by reading a reason."""
    env = _env(tmp_path, FAKE_STEP="2.0", FAKE_MODE=mode)
    with open_turn(_claude(tmp_path), ExecRequest(prompt="start"), env=env) as turn:
        watch = Watch(turn)
        watch.wait_for(ExecEventKind.TOOL_START)
        turn.steer("first change", interrupt=True)
        turn.steer("second change", interrupt=True)
        outcome = watch.finish()

    assert not outcome.failed, watch.kinds()
    assert outcome.text == "answer to: second change"
    # Both stops cut a running turn: the opening one, then the first change's.
    assert len(watch.of(ExecEventKind.INTERRUPTED)) == 2
    assert [e.kind for e in watch.events() if e.kind.value.endswith("result")] == [
        ExecEventKind.RESULT
    ]
    _every_accepted_steer_is_accounted_for(watch)


@needs_posix
def test_several_steers_arrive_in_order(tmp_path):
    env = _env(tmp_path, FAKE_STEP="2.0")
    with open_turn(_claude(tmp_path), ExecRequest(prompt="draft"), env=env) as turn:
        watch = Watch(turn)
        watch.wait_for(ExecEventKind.TOOL_START)
        for text in ("one", "two", "three"):
            assert turn.steer(text).accepted
        outcome = watch.finish()

    assert outcome.text == "answer to: draft | one | two | three"
    assert [e.text for e in watch.of(ExecEventKind.STEER_APPLIED)] == ["one", "two", "three"]
    _every_accepted_steer_is_accounted_for(watch)


@needs_posix
def test_a_cli_that_reports_nothing_still_gets_every_steer_in_order(tmp_path):
    """Older builds run each message as its own turn and say nothing about
    their queue. The answers before the last are partial, not final."""
    env = _env(tmp_path, FAKE_STEP="1.0", FAKE_MODE="legacy")
    with open_turn(_claude(tmp_path), ExecRequest(prompt="draft"), env=env) as turn:
        watch = Watch(turn)
        watch.wait_for(ExecEventKind.TOOL_START)
        turn.steer("one")
        turn.steer("two")
        outcome = watch.finish()

    assert outcome.ok, watch.kinds()
    assert [e.text for e in watch.of(ExecEventKind.PARTIAL_RESULT)] == [
        "answer to: draft",
        "answer to: one",
    ]
    assert outcome.text == "answer to: two"
    assert len(watch.of(ExecEventKind.RESULT)) == 1
    assert len(watch.of(ExecEventKind.RUN_START)) == 1
    _every_accepted_steer_is_accounted_for(watch)


@needs_posix
def test_a_duplicate_client_id_is_one_steer(tmp_path):
    env = _env(tmp_path, FAKE_STEP="1.5")
    with open_turn(_claude(tmp_path), ExecRequest(prompt="go"), env=env) as turn:
        watch = Watch(turn)
        watch.wait_for(ExecEventKind.TOOL_START)
        first = turn.steer("narrow it to 2024", client_id="click-1")
        second = turn.steer("narrow it to 2024", client_id="click-1")
        outcome = watch.finish()

    assert second.duplicate and second.directive_id == first.directive_id
    assert len(watch.of(ExecEventKind.STEER_ACCEPTED)) == 1
    assert len(watch.of(ExecEventKind.STEER_APPLIED)) == 1
    assert outcome.text == "answer to: go | narrow it to 2024"
    sent = [
        r for r in _log(tmp_path / "fake.log")
        if r["kind"] == "stdin" and r.get("text") == "narrow it to 2024"
    ]
    assert len(sent) == 1


@needs_posix
def test_a_steer_after_the_turn_ended_is_refused(tmp_path):
    env = _env(tmp_path, FAKE_STEP="0.1")
    with open_turn(_claude(tmp_path), ExecRequest(prompt="go"), env=env) as turn:
        watch = Watch(turn)
        watch.finish()
        late = turn.steer("one more thing")

    assert not late.accepted
    assert late.reason is SteerReason.NO_ACTIVE_TURN
    assert not watch.of(ExecEventKind.STEER_ACCEPTED)


def _steer_when_logged(tmp_path: Path, mode: str, marker: str, attempt: int):
    """Open a turn, steer the moment the fake logs ``marker``, run it out."""
    log_path = tmp_path / f"race-{marker}-{attempt}.log"
    env = {
        "FAKE_LOG": str(log_path),
        "FAKE_STEP": "0.2",
        "FAKE_MODE": mode,
        "FAKE_ANSWER_DELAY": "0.3" if marker == "answering" else "0",
    }
    with open_turn(_claude(tmp_path), ExecRequest(prompt="go"), env=env) as turn:
        watch = Watch(turn)
        deadline = time.time() + 10
        while time.time() < deadline and not any(r["kind"] == marker for r in _log(log_path)):
            time.sleep(0.002)
        late = turn.steer(f"late {attempt}")
        outcome = watch.finish()
    _every_accepted_steer_is_accounted_for(watch)
    return late, outcome, watch


@needs_posix
@pytest.mark.parametrize("mode", ["modern", "legacy"])
def test_a_steer_just_before_the_final_answer_is_answered_not_lost(tmp_path, mode):
    """The agent has decided its answer but not printed it: the steer is
    accepted, and the turn must run on to answer it rather than end."""
    late, outcome, watch = _steer_when_logged(tmp_path, mode, "answering", 0)

    assert late.accepted, late
    assert watch.of(ExecEventKind.STEER_APPLIED)
    assert outcome.text == "answer to: late 0"
    assert [e.text for e in watch.of(ExecEventKind.PARTIAL_RESULT)] == ["answer to: go"]


@needs_posix
@pytest.mark.parametrize("mode", ["modern", "legacy"])
def test_a_steer_racing_the_end_of_the_turn_is_never_accepted_then_dropped(tmp_path, mode):
    """Defect fixed: a steer arriving after the last result but before
    teardown was reported delivered and then thrown away with the process.
    The inbox now closes before the input does, so whichever side of that
    moment a steer lands on, it is either refused or accepted *and* answered."""
    for attempt in range(4):
        late, outcome, watch = _steer_when_logged(tmp_path, mode, "result", attempt)
        if late.accepted:
            assert watch.of(ExecEventKind.STEER_APPLIED), watch.kinds()
            assert f"late {attempt}" in outcome.text
        else:
            assert late.reason is SteerReason.NO_ACTIVE_TURN
            assert not watch.of(ExecEventKind.STEER_ACCEPTED)


@needs_posix
def test_interrupt_alone_ends_the_turn_as_interrupted(tmp_path):
    env = _env(tmp_path, FAKE_STEP="5.0")
    with open_turn(_claude(tmp_path), ExecRequest(prompt="go"), env=env) as turn:
        watch = Watch(turn)
        watch.wait_for(ExecEventKind.TOOL_START)
        assert turn.interrupt()
        outcome = watch.finish(timeout=8)

    assert outcome.interrupted and not outcome.failed and not outcome.ok
    assert watch.events()[-1].kind is ExecEventKind.INTERRUPTED
    assert not watch.of(ExecEventKind.RESULT)


@needs_posix
def test_close_reports_steers_it_could_not_deliver(tmp_path):
    env = _env(tmp_path, FAKE_STEP="5.0")
    turn = open_turn(_codex(tmp_path), ExecRequest(prompt="go"), env=env)
    watch = Watch(turn)
    watch.wait_for(ExecEventKind.TOOL_START)
    turn.steer("after this run")
    turn.close()
    watch.finish(timeout=15)

    rejected = watch.of(ExecEventKind.STEER_REJECTED)
    assert [e.text for e in rejected] == ["after this run"]
    assert rejected[0].raw["reason"] == SteerReason.STEER_FAILED.value
    assert turn.steer("too late").reason is SteerReason.NO_ACTIVE_TURN


# --- Codex: resume -----------------------------------------------------------


def _codex_runs(tmp_path: Path) -> list[list[str]]:
    return [r["argv"] for r in _log(tmp_path / "fake.log") if r["kind"] == "argv"]


@needs_posix
def test_codex_takes_a_steer_by_resuming_the_session_after_the_run(tmp_path):
    env = _env(tmp_path, FAKE_STEP="1.0")
    with open_turn(_codex(tmp_path), ExecRequest(prompt="list files"), env=env) as turn:
        watch = Watch(turn)
        watch.wait_for(ExecEventKind.TOOL_START)
        assert turn.steer("only the python ones").accepted
        outcome = watch.finish()

    assert outcome.ok, watch.kinds()
    runs = _codex_runs(tmp_path)
    assert len(runs) == 2
    session = watch.of(ExecEventKind.RUN_START)[0].session_id
    assert runs[1][:2] == ["exec", "resume"]
    assert runs[1][-3:] == ["--", session, "only the python ones"]
    assert not any(r["kind"] == "sigint" for r in _log(tmp_path / "fake.log"))

    kinds = watch.kinds()
    assert kinds.index("partial_result") < kinds.index("steer_applied") < kinds.index("result")
    assert watch.of(ExecEventKind.PARTIAL_RESULT)[0].text == "answer to: list files"
    assert outcome.text == "answer to: only the python ones"
    assert outcome.session_id == session
    assert len(watch.of(ExecEventKind.RUN_START)) == 1
    _every_accepted_steer_is_accounted_for(watch)


@needs_posix
def test_codex_interrupt_true_stops_the_run_and_resumes_with_the_steer(tmp_path):
    env = _env(tmp_path, FAKE_STEP="6.0")
    started = time.time()
    with open_turn(_codex(tmp_path), ExecRequest(prompt="long job"), env=env, interrupt_grace=3) as turn:
        watch = Watch(turn)
        watch.wait_for(ExecEventKind.TOOL_START)
        assert turn.steer("change of plan", interrupt=True).accepted
        watch.wait_for(ExecEventKind.STEER_APPLIED, timeout=5)
        outcome = watch.finish()

    assert outcome.ok, watch.kinds()
    assert time.time() - started < 11
    log = _log(tmp_path / "fake.log")
    assert [r["prompt"] for r in log if r["kind"] == "sigint"] == ["long job"]
    assert len(watch.of(ExecEventKind.INTERRUPTED)) == 1
    assert outcome.text == "answer to: change of plan"


@needs_posix
def test_codex_two_quick_interrupts_stop_once_and_keep_both_steers_in_order(tmp_path):
    env = _env(tmp_path, FAKE_STEP="4.0")
    with open_turn(_codex(tmp_path), ExecRequest(prompt="job"), env=env, interrupt_grace=3) as turn:
        watch = Watch(turn)
        watch.wait_for(ExecEventKind.TOOL_START)
        turn.steer("first", interrupt=True)
        turn.steer("second", interrupt=True)
        outcome = watch.finish()

    assert not outcome.failed, watch.kinds()
    log = _log(tmp_path / "fake.log")
    assert sum(r["kind"] == "sigint" for r in log) == 1
    assert _codex_runs(tmp_path)[1][-1] == "first\n\nsecond"
    assert [e.text for e in watch.of(ExecEventKind.STEER_APPLIED)] == ["first", "second"]
    assert outcome.text == "answer to: first\n\nsecond"


@needs_posix
def test_codex_interrupt_alone_ends_the_turn_as_interrupted(tmp_path):
    env = _env(tmp_path, FAKE_STEP="6.0")
    with open_turn(_codex(tmp_path), ExecRequest(prompt="job"), env=env, interrupt_grace=3) as turn:
        watch = Watch(turn)
        watch.wait_for(ExecEventKind.TOOL_START)
        assert turn.interrupt()
        outcome = watch.finish(timeout=8)

    assert outcome.interrupted and not outcome.failed
    assert len(_codex_runs(tmp_path)) == 1
    assert turn.steer("now?").reason is SteerReason.NO_ACTIVE_TURN


# --- an agent that cannot be steered -----------------------------------------


class _UnsteerableCodex(CodexProvider):
    id = "unsteerable"
    steering = Steering.NONE


@needs_posix
def test_an_agent_without_steering_runs_but_refuses_steers_honestly(tmp_path):
    env = _env(tmp_path, FAKE_STEP="0.5")
    with open_turn(_codex(tmp_path, _UnsteerableCodex), ExecRequest(prompt="go"), env=env) as turn:
        assert turn.steering is Steering.NONE
        watch = Watch(turn)
        refused = turn.steer("change it")
        outcome = watch.finish()

    assert not refused.accepted and refused.reason is SteerReason.UNSUPPORTED
    assert outcome.ok and outcome.text == "answer to: go"
    assert not watch.of(ExecEventKind.STEER_ACCEPTED)
    assert len(_codex_runs(tmp_path)) == 1


_SPAWN_AND_WAIT = """
import json, subprocess, sys, time
child = subprocess.Popen(["sleep", "60"])
open(sys.argv[1], "w").write(str(child.pid))
print(json.dumps({"type": "thread.started", "thread_id": "t-1"}), flush=True)
time.sleep(60)
"""


class _Spawner(CodexProvider):
    """An agent that starts a process of its own (a shell, an MCP server)."""

    id = "spawner"
    steering = Steering.NONE

    def exec_argv(self, request):
        return [sys.executable, "-c", _SPAWN_AND_WAIT, request.prompt]


def _alive(pid: int) -> bool:
    import os

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@needs_posix
def test_closing_a_turn_takes_the_processes_its_agent_started(tmp_path):
    """The ManagedProcess guarantee holds for turns: nothing outlives close()."""
    pid_file = tmp_path / "child.pid"
    turn = open_turn(_Spawner(), ExecRequest(prompt=str(pid_file)), interrupt_grace=3)
    watch = Watch(turn)
    watch.wait_for(ExecEventKind.RUN_START)
    child = int(pid_file.read_text())
    assert _alive(child)
    turn.close()
    watch.finish(timeout=10)

    deadline = time.time() + 5
    while _alive(child) and time.time() < deadline:
        time.sleep(0.05)
    assert not _alive(child), "the agent's own child outlived the turn"


def test_an_empty_steer_is_refused_as_empty_even_when_unsupported():
    """Same order as the SDK: what is wrong with the request comes first."""
    from cliagents.turns import AgentTurn

    turn = AgentTurn.__new__(AgentTurn)
    turn.steering = Steering.NONE
    assert AgentTurn.steer(turn, "  ").reason is SteerReason.EMPTY_MESSAGE
