from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

# Allow `pytest` from a checkout without installing the package first.
SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


def _running(pid: int) -> bool:
    """Is ``pid`` a live process? A finished-but-unreaped zombie counts as gone.

    Asked of the operating system rather than of our own objects: the bug these
    tests guard against is an object that believes the turn is over while the
    process is still there.
    """

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # pragma: no cover - somebody else's process
        return True
    if os.name != "posix":  # pragma: no cover - platform guard
        return True
    state = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
    ).stdout.strip()
    return bool(state) and not state.startswith("Z")


def _wait_gone(pid: int, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _running(pid):
            return True
        time.sleep(0.02)
    return False


@pytest.fixture(scope="session")
def running():
    """`running(pid)` — is that process still in the table right now?"""

    return _running


@pytest.fixture(scope="session")
def wait_gone():
    """`wait_gone(pid)` — did that process leave the table within the timeout?"""

    return _wait_gone
