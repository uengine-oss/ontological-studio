"""Smoke tests against the real agent CLIs, skipped when they aren't installed.

These do not start an interactive session (that would need credentials and a
human); they prove the executable a provider resolves is the real thing and
that a PTY spawn of it actually produces output.
"""

from __future__ import annotations

import shutil
import time

import pytest

from cliagents import PTY_SUPPORTED, PtySession, Surface, registry

pytestmark = pytest.mark.skipif(not PTY_SUPPORTED, reason="requires a POSIX host")


@pytest.mark.parametrize("agent_id", ["claude-code", "codex"])
def test_detection_matches_the_real_path(agent_id: str):
    provider = registry.get(agent_id)
    availability = provider.detect(refresh=True)
    assert availability.installed == (shutil.which(provider.executable) is not None)
    if availability.installed:
        assert availability.executable_path == shutil.which(provider.executable)


@pytest.mark.parametrize("agent_id", ["claude-code", "codex"])
def test_the_resolved_cli_really_runs(agent_id: str):
    provider = registry.get(agent_id)
    if not provider.detect(refresh=True).installed:
        pytest.skip(f"{agent_id} is not installed on this machine")

    # `--version` exercises the same executable resolution the interactive
    # launch uses, without needing auth or a TTY conversation.
    argv = [provider.launch_argv()[0], "--version"]
    with PtySession.spawn(argv) as session:
        output = ""
        deadline = time.time() + 20
        while time.time() < deadline:
            output += session.read_text()
            if output.strip() and not session.is_alive():
                break
            time.sleep(0.05)
    assert output.strip(), f"{agent_id} --version produced no output"


def test_at_least_one_terminal_agent_is_installed_here():
    installed = registry.installed(Surface.TERMINAL, refresh=True)
    if not installed:
        pytest.skip("no agent CLI installed on this machine")
    assert all(p.supports(Surface.TERMINAL) for p in installed)
