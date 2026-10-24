"""Own a headless agent process, not just start it.

:class:`~cliagents.terminal.PtySession` covers the interactive case, where a
host drives a terminal and closes it when the user does. This is the other
half — a CLI started for one turn, streamed to completion, and then actually
cleaned up. Three failure modes all look the same from the outside ("the agent
is still running"), and a bare :class:`subprocess.Popen` has none of them
solved:

* **Nobody closes it.** A host that streams a turn as a generator abandons that
  generator the moment its client disconnects. ``Popen`` has no destructor that
  kills anything, and an agent CLI reading ``stream-json`` off an open stdin has
  no reason to exit on its own — so it stays, indefinitely.
* **stderr fills up.** The pipe holds ~64 KB. A CLI chatty enough to fill it
  blocks on the write, the host blocks reading stdout, and neither side ever
  moves again.
* **Its children outlive it.** An agent spawns MCP servers and shells. Signal
  the CLI's pid alone and those keep running with the workspace held open.

So every process here starts in its own process group, has its stderr drained
for as long as it lives, and gets cleaned up from three places: :meth:`close`,
a finalizer if the object is dropped without one, and interpreter exit.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import weakref
from collections.abc import Iterator

__all__ = [
    "ManagedProcess",
    "active_processes",
    "shutdown_all",
    "terminate_group",
]

_POSIX = os.name == "posix"

#: How long a SIGKILLed process gets before we stop waiting for it. It cannot
#: refuse the signal; this only covers the kernel actually reaping it.
_KILL_GRACE_SECONDS = 5.0

#: Everything spawned and not yet closed. A WeakSet so an object the host drops
#: leaves on its own — its finalizer handles the process — rather than being
#: kept alive here forever.
_LIVE: "weakref.WeakSet" = weakref.WeakSet()
_LIVE_LOCK = threading.Lock()


def _track(obj: object) -> None:
    with _LIVE_LOCK:
        _LIVE.add(obj)


def _untrack(obj: object) -> None:
    with _LIVE_LOCK:
        _LIVE.discard(obj)


def active_processes() -> list:
    """Every session and process spawned through this package and still open.

    Includes :class:`ManagedProcess` and
    :class:`~cliagents.terminal.PtySession` alike — both answer ``close()``.
    """

    with _LIVE_LOCK:
        return list(_LIVE)


def shutdown_all(timeout: float = 5.0) -> int:
    """Close everything still open. Returns how many were closed.

    For a host to call when it shuts down: a web server reloading, a desktop
    app quitting. Individual finalizers cover the objects a host merely loses
    track of, but a process the host is *still* holding at exit is only reached
    from here.
    """

    closed = 0
    for obj in active_processes():
        try:
            obj.close(timeout=timeout)
        except Exception:  # pragma: no cover - shutdown must not raise
            continue
        closed += 1
    return closed


def terminate_group(pid: int, sig: int) -> bool:
    """Signal ``pid``'s whole process group. False if it is already gone.

    The group, not the pid: an agent CLI is the root of a small tree (MCP
    servers, shells it ran), and those are exactly the processes that stay
    resident when only the root is signalled.

    Falls back to signalling the single pid when the child is not its own group
    leader — signalling *that* group would mean signalling ourselves.
    """

    if not _POSIX:  # pragma: no cover - platform guard
        return False
    try:
        leads_its_own_group = os.getpgid(pid) == pid
    except OSError:
        leads_its_own_group = False
    try:
        if leads_its_own_group:
            os.killpg(pid, sig)
        else:
            os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _stop(popen: "subprocess.Popen", timeout: float) -> int | None:
    """SIGTERM the group, then SIGKILL it. Returns the exit code, or None.

    Shared by :meth:`ManagedProcess.close` and the finalizer, so a process that
    was abandoned dies exactly the same way as one that was closed properly.
    """

    if popen.poll() is not None:
        return popen.returncode
    if terminate_group(popen.pid, signal.SIGTERM):
        try:
            return popen.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            pass
    terminate_group(popen.pid, signal.SIGKILL)
    try:
        return popen.wait(timeout=_KILL_GRACE_SECONDS)
    except subprocess.TimeoutExpired:  # pragma: no cover - unreachable in practice
        return None


def _abandoned(popen: "subprocess.Popen", timeout: float) -> None:
    """Last resort: the owning object was dropped without ``close()``.

    Runs from :func:`weakref.finalize`, which also fires at interpreter exit —
    so a host that forgets a process still does not leak it past its own life.
    """

    _stop(popen, timeout)
    for pipe in (popen.stdin, popen.stdout, popen.stderr):
        _close_quietly(pipe)


def _close_quietly(pipe) -> None:
    if pipe is None:
        return
    try:
        pipe.close()
    except (OSError, ValueError):
        pass


class _StderrBuffer:
    """What the child said on stderr, kept to a bounded tail.

    Deliberately owns no reference back to the :class:`ManagedProcess`: the
    draining thread holds this and the pipe, and a thread that held the process
    would pin it alive for as long as the child ran — which is exactly when the
    finalizer needs to be able to fire.
    """

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._parts: list[str] = []
        self._length = 0
        self._dropped = 0
        self._lock = threading.Lock()

    def add(self, chunk: str) -> None:
        with self._lock:
            self._parts.append(chunk)
            self._length += len(chunk)
            # Keep the tail: when a CLI dies noisily, the last thing it said is
            # the reason it died.
            while self._length > self._limit and len(self._parts) > 1:
                dropped = self._parts.pop(0)
                self._length -= len(dropped)
                self._dropped += len(dropped)

    def text(self) -> str:
        with self._lock:
            text = "".join(self._parts)
            dropped = self._dropped
        return f"…[{dropped} chars dropped]…{text}" if dropped else text


def _drain(stream, buffer: _StderrBuffer) -> None:
    """Read ``stream`` until EOF. The thread body — no process reference here."""

    try:
        for chunk in iter(lambda: stream.read(4096), ""):
            buffer.add(chunk)
    except (OSError, ValueError):
        return  # the pipe was closed under us; nothing left to read


class ManagedProcess:
    """A child process that is always cleaned up, however the turn ends.

    ::

        with ManagedProcess.spawn(argv, cwd=workdir, env=env) as proc:
            proc.write(prompt)
            for line in proc.lines():
                ...
        # left the block by any route — return, exception, GeneratorExit —
        # and the CLI and everything it started are gone.
    """

    def __init__(
        self,
        popen: "subprocess.Popen",
        *,
        argv: list[str],
        stderr_limit: int = 64 * 1024,
        close_timeout: float = 5.0,
    ) -> None:
        self.argv = list(argv)
        self._popen = popen
        self._close_timeout = close_timeout
        self._stderr = _StderrBuffer(stderr_limit)
        self._close_lock = threading.Lock()
        self._closed = False
        self._drainer = threading.Thread(
            target=_drain,
            args=(popen.stderr, self._stderr),
            name=f"cliagents-stderr-{popen.pid}",
            daemon=True,
        )
        self._drainer.start()
        self._finalizer = weakref.finalize(self, _abandoned, popen, close_timeout)
        _track(self)

    # -- lifecycle -------------------------------------------------------

    @classmethod
    def spawn(
        cls,
        argv: list[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        stderr_limit: int = 64 * 1024,
        close_timeout: float = 5.0,
    ) -> "ManagedProcess":
        """Start ``argv`` with pipes on all three streams.

        Raises :class:`FileNotFoundError` if the executable is missing, like
        ``Popen`` does — nothing is substituted for a failed launch.
        """

        if not argv:
            raise ValueError("argv must not be empty")
        popen = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            # Its own session, so cleanup can reach the whole tree. Without
            # this the agent's MCP servers and shells are in *our* group and
            # can only be signalled one pid at a time — which is how they end
            # up outliving the turn.
            start_new_session=_POSIX,
        )
        return cls(popen, argv=argv, stderr_limit=stderr_limit, close_timeout=close_timeout)

    def close(self, timeout: float | None = None) -> int | None:
        """Stop the process and its group, reap it, release the pipes.

        Idempotent, and safe to call on a process that already exited — then it
        is only the pipes and the bookkeeping that get released. Returns the
        exit code (``None`` only if the kernel never reported one).
        """

        with self._close_lock:
            if self._closed:
                return self._popen.returncode
            self._closed = True

        self.close_stdin()
        code = _stop(self._popen, self._close_timeout if timeout is None else timeout)
        # The child is gone, so stderr is at EOF and the drainer returns on its
        # own. Join before closing the pipe under it.
        self._drainer.join(timeout=1.0)
        _close_quietly(self._popen.stdout)
        _close_quietly(self._popen.stderr)
        self._finalizer.detach()
        _untrack(self)
        return code

    def __enter__(self) -> "ManagedProcess":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # -- io --------------------------------------------------------------

    @property
    def stdout(self):
        """The child's stdout, for line-by-line iteration."""

        return self._popen.stdout

    def lines(self) -> Iterator[str]:
        """Iterate stdout lines, ending quietly if the pipe is closed underneath."""

        stream = self._popen.stdout
        if stream is None:  # pragma: no cover - always piped by spawn()
            return
        try:
            yield from stream
        except ValueError:
            return  # closed by a concurrent close(); EOF is the honest answer

    def write(self, payload: str) -> None:
        """Push text into the child's stdin, tolerating a child already gone.

        A dead child is not an error to report here — the read loop is about to
        surface why it died, and that is the better message.
        """

        stdin = self._popen.stdin
        if stdin is None:
            return
        try:
            stdin.write(payload)
            stdin.flush()
        except (BrokenPipeError, ValueError, OSError):
            pass

    def close_stdin(self) -> None:
        """Signal end-of-input. Many CLIs only exit once this happens."""

        _close_quietly(self._popen.stdin)

    def stderr_text(self) -> str:
        """Everything the child wrote to stderr, up to the retention limit.

        Available at any time and without blocking, because stderr is drained
        continuously rather than read at the end — reading it at the end is what
        deadlocks once the pipe buffer fills.
        """

        return self._stderr.text()

    # -- state -----------------------------------------------------------

    @property
    def pid(self) -> int:
        return self._popen.pid

    @property
    def returncode(self) -> int | None:
        return self._popen.returncode

    def is_alive(self) -> bool:
        return self._popen.poll() is None

    def wait(self, timeout: float | None = None) -> int | None:
        """Wait for exit. ``None`` on timeout rather than an exception.

        A timeout here is a normal outcome — the caller's next move is to
        :meth:`close`, not to handle an error.
        """

        try:
            return self._popen.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None
