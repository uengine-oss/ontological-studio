"""Nothing survives the turn: closing, dropping and exiting all clean up.

Every test here asserts against the real process table (`os.kill(pid, 0)`),
not against a flag on the object — the bug this module exists to prevent is
precisely an object that believes it is finished while the process is not.
"""

from __future__ import annotations

import gc
import os
import signal
import subprocess
import sys
import textwrap

import pytest

from cliagents import ManagedProcess, active_processes, shutdown_all
from cliagents.processes import _POSIX

posix_only = pytest.mark.skipif(not _POSIX, reason="requires a POSIX host")


def _python(script: str) -> list[str]:
    return [sys.executable, "-u", "-c", textwrap.dedent(script)]


#: Ignores SIGTERM and never exits on its own — the shape of an agent that is
#: mid-tool-call when the user walks away.
STUBBORN = """
    import signal, sys, time
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    print("ready", flush=True)
    while True:
        time.sleep(0.05)
"""


# ── the ordinary path ──────────────────────────────────────────────────────


def test_spawn_streams_stdout_and_reports_the_exit_code():
    with ManagedProcess.spawn(_python("print('hello')")) as proc:
        assert [line.strip() for line in proc.lines()] == ["hello"]
        assert proc.wait(timeout=5) == 0
    assert proc.returncode == 0


def test_write_pushes_into_a_running_process():
    proc = ManagedProcess.spawn(_python("""
        import sys
        for line in sys.stdin:
            print(f"echo:{line.strip()}", flush=True)
    """))
    try:
        proc.write("안녕\n")
        assert next(proc.lines()).strip() == "echo:안녕"
    finally:
        proc.close()


def test_stderr_is_available_without_reading_it_at_the_end():
    with ManagedProcess.spawn(_python("""
        import sys
        sys.stderr.write("boom\\n")
        sys.exit(3)
    """)) as proc:
        assert proc.wait(timeout=5) == 3
        assert "boom" in proc.stderr_text()


# ── the failures that leave processes behind ───────────────────────────────


@posix_only
def test_close_kills_a_process_that_would_never_exit_on_its_own(running):
    proc = ManagedProcess.spawn(_python(STUBBORN))
    pid = proc.pid
    assert next(proc.lines()).strip() == "ready"

    proc.close(timeout=0.3)  # SIGTERM is ignored, so this must escalate

    assert not running(pid), "the CLI outlived close()"


@posix_only
def test_close_is_idempotent(running):
    proc = ManagedProcess.spawn(_python(STUBBORN))
    proc.close(timeout=0.3)
    proc.close(timeout=0.3)
    assert not running(proc.pid)


@posix_only
def test_dropping_the_object_without_closing_still_kills_the_process(wait_gone):
    """The abandoned-generator case: a client disconnects mid-turn.

    Nothing calls `close()`, the last reference goes away, and without a
    finalizer the agent CLI simply keeps running — which is the symptom this
    whole module exists for.
    """

    proc = ManagedProcess.spawn(_python(STUBBORN))
    pid = proc.pid
    assert next(proc.lines()).strip() == "ready"

    del proc
    gc.collect()

    assert wait_gone(pid), "the CLI survived being dropped"


@posix_only
def test_a_child_of_the_agent_is_killed_too(running, wait_gone):
    """Agents spawn MCP servers and shells; those are what stay resident."""

    proc = ManagedProcess.spawn(_python("""
        import subprocess, sys, time
        child = subprocess.Popen([sys.executable, "-u", "-c",
                                  "import time\\nwhile True: time.sleep(0.05)"])
        print(child.pid, flush=True)
        while True:
            time.sleep(0.05)
    """))
    grandchild = int(next(proc.lines()).strip())
    assert running(grandchild)

    proc.close(timeout=0.3)

    assert wait_gone(grandchild), "the agent's own child kept running"


@posix_only
def test_a_flood_of_stderr_does_not_deadlock_the_turn():
    """The 64 KB pipe buffer: unread stderr stops the child writing stdout."""

    proc = ManagedProcess.spawn(_python("""
        import sys
        sys.stderr.write("x" * 500_000)
        sys.stderr.flush()
        print("finished", flush=True)
    """), stderr_limit=1024)
    try:
        # Without a concurrent drain this line never arrives.
        assert next(proc.lines()).strip() == "finished"
        assert proc.wait(timeout=10) == 0
    finally:
        proc.close()

    text = proc.stderr_text()
    assert "chars dropped" in text, "the retention limit must be honoured"
    assert len(text) < 4000


@posix_only
def test_close_leaves_no_zombie():
    proc = ManagedProcess.spawn(_python(STUBBORN))
    pid = proc.pid
    proc.close(timeout=0.3)

    with pytest.raises(ChildProcessError):
        os.waitpid(pid, 0)  # already reaped


def test_wait_reports_a_timeout_as_none_rather_than_raising():
    proc = ManagedProcess.spawn(_python(STUBBORN))
    try:
        assert proc.wait(timeout=0.1) is None
        assert proc.is_alive()
    finally:
        proc.close(timeout=0.3)


# ── the registry ───────────────────────────────────────────────────────────


@posix_only
def test_shutdown_all_closes_what_the_host_still_holds(running):
    procs = [ManagedProcess.spawn(_python(STUBBORN)) for _ in range(3)]
    pids = [p.pid for p in procs]
    assert all(p in active_processes() for p in procs)

    assert shutdown_all(timeout=0.3) >= 3

    assert not any(running(pid) for pid in pids)
    assert all(p not in active_processes() for p in procs)


@posix_only
def test_a_closed_process_leaves_the_registry():
    proc = ManagedProcess.spawn(_python("print('x')"))
    proc.close()
    assert proc not in active_processes()


@posix_only
def test_the_registry_survives_an_object_that_refuses_to_close():
    class _Rude(ManagedProcess):
        def close(self, timeout=None):  # noqa: D102
            raise RuntimeError("nope")

    proc = ManagedProcess.spawn(_python(STUBBORN))
    proc.__class__ = _Rude
    try:
        shutdown_all(timeout=0.2)  # must not propagate
    finally:
        proc.__class__ = ManagedProcess
        proc.close(timeout=0.3)


# ── signalling ─────────────────────────────────────────────────────────────


@posix_only
def test_terminate_group_reports_an_already_dead_process():
    from cliagents import terminate_group

    proc = ManagedProcess.spawn(_python("pass"))
    pid = proc.pid
    proc.close()
    assert terminate_group(pid, signal.SIGTERM) is False


@posix_only
def test_terminate_group_never_signals_our_own_group():
    """A pid that does not lead its own group must be signalled alone."""

    from cliagents import terminate_group

    # This process shares our group; if the helper signalled the group we would
    # be killing the test runner.
    child = subprocess.Popen(_python("import time\nwhile True: time.sleep(0.05)"))
    try:
        assert terminate_group(child.pid, signal.SIGTERM) is True
        assert child.wait(timeout=5) is not None
    finally:
        if child.poll() is None:  # pragma: no cover - defensive
            child.kill()
            child.wait()


def test_spawn_rejects_an_empty_argv():
    with pytest.raises(ValueError):
        ManagedProcess.spawn([])


def test_spawn_refuses_a_missing_executable_instead_of_falling_back():
    with pytest.raises(FileNotFoundError):
        ManagedProcess.spawn(["definitely-not-a-real-agent-cli-xyz"])
