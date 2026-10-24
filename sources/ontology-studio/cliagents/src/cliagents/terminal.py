"""Run an agent as an interactive PTY session.

Deliberately synchronous and fd-level: the host owns the event loop and the
transport (WebSocket, SSE, curses…). What lives here is the part every host
would otherwise reimplement — forking onto a PTY, sizing it, decoding output
without slicing multi-byte characters in half, and shutting down cleanly.
"""

from __future__ import annotations

import os
import signal
import struct
import sys
import time
import weakref

from .processes import _track, _untrack, terminate_group

__all__ = ["PTY_SUPPORTED", "PtySession", "Utf8StreamDecoder"]

PTY_SUPPORTED = os.name == "posix"

if PTY_SUPPORTED:
    import fcntl
    import pty
    import termios


class Utf8StreamDecoder:
    """Decode a byte stream that arrives in arbitrary chunks.

    A naive ``bytes.decode(errors="replace")`` per read corrupts any Korean,
    CJK or emoji character that straddles a chunk boundary. This holds back
    the trailing incomplete sequence until its remaining bytes arrive.
    """

    def __init__(self) -> None:
        self._leftover = b""

    def feed(self, data: bytes) -> str:
        combined = self._leftover + data
        self._leftover = b""
        end = len(combined)
        # Walk back at most 4 bytes (max UTF-8 sequence length) looking for
        # the start of a sequence that isn't complete yet.
        for i in range(min(4, end)):
            byte = combined[end - 1 - i]
            if byte < 0x80:
                break  # ASCII — the buffer ends on a clean boundary
            if byte >= 0xC0:
                expected = 2 if byte < 0xE0 else 3 if byte < 0xF0 else 4
                available = i + 1
                if available < expected:
                    self._leftover = combined[end - available :]
                    combined = combined[: end - available]
                break
        return combined.decode("utf-8", errors="replace")

    def flush(self) -> str:
        """Decode whatever is still held back (call at EOF)."""
        rest, self._leftover = self._leftover, b""
        return rest.decode("utf-8", errors="replace") if rest else ""


class PtySession:
    """A child process attached to a pseudo-terminal.

    ``master_fd`` is non-blocking, so a host can poll it from an async loop::

        session = PtySession.spawn(provider.launch_argv(), cwd=workdir)
        data = session.read()          # b"" when nothing is pending
        session.write("ls\\n")
        session.resize(rows=40, cols=120)
        session.close()
    """

    def __init__(self, pid: int, master_fd: int, argv: list[str]) -> None:
        self.pid = pid
        self.master_fd = master_fd
        self.argv = argv
        self._closed = False
        self._reaped = False
        self._decoder = Utf8StreamDecoder()
        # A host that drops a session without closing it — a request that
        # raised, a websocket that vanished — would otherwise leave the agent
        # running with nobody reading it. This fires on garbage collection and
        # again at interpreter exit.
        self._finalizer = weakref.finalize(self, _abandoned_pty, pid, master_fd)
        _track(self)

    # -- lifecycle -------------------------------------------------------

    @classmethod
    def spawn(
        cls,
        argv: list[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> "PtySession":
        """Fork ``argv`` onto a new PTY.

        Raises :class:`FileNotFoundError` in the parent if the executable is
        missing — checked *before* forking, so the caller gets a real
        exception instead of a child that dies silently. Nothing is
        substituted for a failed launch.
        """
        if not PTY_SUPPORTED:
            raise RuntimeError("PTY sessions require a POSIX host")
        if not argv:
            raise ValueError("argv must not be empty")

        import shutil

        if shutil.which(argv[0]) is None:
            raise FileNotFoundError(f"{argv[0]!r} not found on PATH")

        if cwd is not None:
            cwd = os.path.abspath(os.path.expanduser(cwd))
            if not os.path.isdir(cwd):
                raise NotADirectoryError(cwd)

        child_env = dict(env if env is not None else os.environ)
        child_env.setdefault("TERM", "xterm-256color")

        master_fd, slave_fd = pty.openpty()
        pid = os.fork()
        if pid == 0:  # pragma: no cover - child process
            try:
                os.close(master_fd)
                os.setsid()
                if cwd:
                    os.chdir(cwd)
                fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)
                os.dup2(slave_fd, 0)
                os.dup2(slave_fd, 1)
                os.dup2(slave_fd, 2)
                if slave_fd > 2:
                    os.close(slave_fd)
                os.execvpe(argv[0], argv, child_env)
            except BaseException:
                # Never fall through into the parent's code path, and never
                # substitute a shell: report and die.
                try:
                    os.write(2, f"cliagents: failed to exec {argv[0]}\n".encode())
                finally:
                    os._exit(127)

        os.close(slave_fd)
        flags = fcntl.fcntl(master_fd, fcntl.F_GETFL)
        fcntl.fcntl(master_fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)
        return cls(pid=pid, master_fd=master_fd, argv=list(argv))

    # -- io --------------------------------------------------------------

    def read(self, max_bytes: int = 16384) -> bytes:
        """Drain everything currently available. ``b""`` if nothing is ready.

        Returns ``b""`` on EOF too; use :meth:`is_alive` to tell them apart.
        """
        chunks: list[bytes] = []
        while True:
            try:
                data = os.read(self.master_fd, max_bytes)
            except BlockingIOError:
                break
            except OSError as exc:
                if exc.errno == 5:  # EIO — the child exited
                    break
                raise
            if not data:
                break
            chunks.append(data)
        return b"".join(chunks)

    def read_text(self, max_bytes: int = 16384) -> str:
        """Like :meth:`read` but UTF-8 safe across chunk boundaries."""
        return self._decoder.feed(self.read(max_bytes))

    def write(self, data: str | bytes) -> int:
        payload = data.encode("utf-8") if isinstance(data, str) else data
        return os.write(self.master_fd, payload)

    def resize(self, rows: int, cols: int) -> None:
        fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        try:
            os.kill(self.pid, signal.SIGWINCH)
        except ProcessLookupError:
            pass

    # -- state -----------------------------------------------------------

    def is_alive(self) -> bool:
        if self._reaped:
            return False
        try:
            pid, _status = os.waitpid(self.pid, os.WNOHANG)
        except ChildProcessError:
            self._reaped = True
            return False
        if pid != 0:
            self._reaped = True
            return False
        return True

    def close(self, timeout: float = 1.0) -> None:
        """Terminate the session, reap the child, and release the fd.

        SIGTERM alone is not enough to consider the session gone: the child
        needs a moment to exit, and reaping it immediately with ``WNOHANG``
        leaves a zombie behind. We give it ``timeout`` seconds to go quietly,
        then SIGKILL and wait for real. Safe to call twice.

        The signals go to the process *group*. ``spawn`` puts the child in its
        own session, so the group is exactly the agent and whatever it started —
        signalling the agent's pid alone leaves its helpers running.
        """
        if self._closed:
            return
        self._closed = True
        self._finalizer.detach()
        _untrack(self)
        try:
            os.close(self.master_fd)
        except OSError:
            pass
        if not terminate_group(self.pid, signal.SIGTERM):
            self._reap()
            return

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self.is_alive():
                return
            time.sleep(0.01)

        terminate_group(self.pid, signal.SIGKILL)
        self._reap()

    def _reap(self) -> None:
        """Block until the kernel has cleared the child, so no zombie remains."""
        try:
            os.waitpid(self.pid, 0)
        except (ChildProcessError, OSError):
            pass
        self._reaped = True

    def __enter__(self) -> "PtySession":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _abandoned_pty(pid: int, master_fd: int, timeout: float = 1.0) -> None:
    """Clean up a session whose owner was garbage collected or never closed.

    Deliberately a module function taking plain ints: a bound method would keep
    the session alive and the finalizer would never run.
    """
    try:
        os.close(master_fd)
    except OSError:
        pass
    if terminate_group(pid, signal.SIGTERM):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if os.waitpid(pid, os.WNOHANG)[0] != 0:
                    return
            except (ChildProcessError, OSError):
                return
            time.sleep(0.01)
        terminate_group(pid, signal.SIGKILL)
    try:
        os.waitpid(pid, 0)
    except (ChildProcessError, OSError):
        pass


if not PTY_SUPPORTED:  # pragma: no cover - platform guard
    sys.modules[__name__].__doc__ = (__doc__ or "") + "\n\nPTY support is unavailable here."
