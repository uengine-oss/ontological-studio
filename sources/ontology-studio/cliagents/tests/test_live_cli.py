"""Smoke tests against the real agent CLIs, skipped when they aren't installed.

These do not start an interactive session (that would need credentials and a
human); they prove the executable a provider resolves is the real thing and
that a PTY spawn of it actually produces output.
"""

from __future__ import annotations

import os
import shutil
import time

import pytest

from cliagents import (
    PTY_SUPPORTED,
    ExecEventKind,
    ExecRequest,
    Permission,
    PtySession,
    Surface,
    registry,
    run_exec,
)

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


@pytest.mark.parametrize("agent_id", ["claude-code", "codex"])
def test_a_real_headless_run_produces_normalised_events(agent_id: str, tmp_path):
    """The end of the contract that fixtures cannot prove: that these argv and
    these parsers match what the installed CLI actually does.

    Off by default — it spends real tokens and takes tens of seconds. Turn on
    with ``CLIAGENTS_LIVE_EXEC=1`` when changing exec_argv or a parser, which
    is exactly when a canned transcript stops being evidence.
    """
    if os.environ.get("CLIAGENTS_LIVE_EXEC") != "1":
        pytest.skip("set CLIAGENTS_LIVE_EXEC=1 to run live exec tests")

    provider = registry.get(agent_id)
    if not provider.detect(refresh=True).installed:
        pytest.skip(f"{agent_id} is not installed on this machine")

    request = ExecRequest(
        prompt="Write a file named live.txt containing the word hi, then reply exactly: done",
        workdir=str(tmp_path),
        permission=Permission.WORKSPACE_WRITE,
    )
    result = run_exec(provider, request)

    assert result.ok, f"{agent_id} run failed: {result.text or result.stderr}"
    assert result.session_id, "no session id — resuming this run would be impossible"
    assert (tmp_path / "live.txt").exists(), "the agent was not able to write to its workdir"
    assert any(e.kind is ExecEventKind.FILE_CHANGE for e in result.events)
    assert result.text
