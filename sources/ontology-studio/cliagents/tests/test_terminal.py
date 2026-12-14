"""Launching agents: correct argv, no silent substitution, clean PTY I/O."""

from __future__ import annotations

import os
import time

import pytest

from cliagents import (
    PTY_SUPPORTED,
    AgentNotInstalledError,
    ClaudeCodeProvider,
    CodexProvider,
    DetectionCache,
    PtySession,
    Surface,
    SurfaceNotSupportedError,
    Utf8StreamDecoder,
)

pty_only = pytest.mark.skipif(not PTY_SUPPORTED, reason="requires a POSIX host")


def _cache(**resolved):
    cache = DetectionCache(ttl_seconds=0)
    cache.which = lambda executable, refresh=False: resolved.get(executable)
    return cache


# ── argv construction ──────────────────────────────────────────────────────


def test_claude_code_launches_bare():
    provider = ClaudeCodeProvider(detection_cache=_cache(claude="/usr/bin/claude"))
    assert provider.launch_argv("/tmp") == ["claude"]


def test_codex_passes_the_working_root_explicitly():
    provider = CodexProvider(detection_cache=_cache(codex="/usr/bin/codex"))
    assert provider.launch_argv("/tmp") == ["codex", "--cd", "/tmp"]
    assert provider.launch_argv() == ["codex"]


def test_launching_a_missing_agent_raises_with_an_install_hint():
    """FR-009: never substitute a shell or another agent."""
    provider = CodexProvider(detection_cache=_cache(codex=None))
    with pytest.raises(AgentNotInstalledError) as excinfo:
        provider.launch_argv("/tmp")
    assert "npm install -g @openai/codex" in str(excinfo.value)
    assert excinfo.value.install_hint


def test_launch_env_sets_terminal_defaults_without_clobbering_the_caller():
    provider = ClaudeCodeProvider()
    env = provider.launch_env({"PATH": "/bin", "TERM": "dumb"})
    assert env["TERM"] == "dumb", "an explicit TERM wins"
    assert env["COLORTERM"] == "truecolor"
    assert env["PATH"] == "/bin"


def test_exec_env_merges_overrides_without_dropping_auth(monkeypatch):
    monkeypatch.setenv("CODEX_API_KEY", "secret")
    env = CodexProvider().exec_env({"CODEX_HOME": "/run/codex"})
    assert env["CODEX_API_KEY"] == "secret"
    assert env["CODEX_HOME"] == "/run/codex"


def test_non_runnable_agent_rejects_the_terminal_surface():
    from cliagents.provider import ArtifactLayout, ConventionProvider

    class ArtifactsOnly(ConventionProvider):
        id = "ao"
        display_name = "AO"
        executable = ""
        surfaces = frozenset({Surface.ARTIFACTS})
        layout = ArtifactLayout(constitution_filename="AO.md")

        def install_bridge(self, project_home, command, mcp_servers=None):  # pragma: no cover
            raise NotImplementedError

    provider = ArtifactsOnly()
    assert provider.runnable is False
    with pytest.raises(SurfaceNotSupportedError):
        provider.resolve_executable()


# ── UTF-8 chunk decoding ───────────────────────────────────────────────────


def test_decoder_holds_back_a_split_multibyte_character():
    """Korean/CJK/emoji output arrives split across PTY reads."""
    payload = "안녕하세요 🎉".encode()
    decoder = Utf8StreamDecoder()
    out = "".join(decoder.feed(payload[i : i + 3]) for i in range(0, len(payload), 3))
    assert out + decoder.flush() == "안녕하세요 🎉"


def test_decoder_passes_ascii_through_unchanged():
    decoder = Utf8StreamDecoder()
    assert decoder.feed(b"hello") == "hello"
    assert decoder.flush() == ""


def test_decoder_replaces_genuinely_invalid_bytes():
    decoder = Utf8StreamDecoder()
    assert "�" in decoder.feed(b"\xff\xfe ok")


# ── real PTY sessions ──────────────────────────────────────────────────────


@pty_only
def test_spawn_runs_a_command_and_streams_its_output():
    with PtySession.spawn(["/bin/echo", "hello from pty"]) as session:
        text = _drain(session)
    assert "hello from pty" in text


@pty_only
def test_spawn_honours_the_working_directory(tmp_path):
    (tmp_path / "marker.txt").write_text("x")
    with PtySession.spawn(["/bin/ls"], cwd=str(tmp_path)) as session:
        assert "marker.txt" in _drain(session)


@pty_only
def test_spawn_refuses_a_missing_executable_instead_of_falling_back():
    with pytest.raises(FileNotFoundError):
        PtySession.spawn(["definitely-not-a-real-agent-cli-xyz"])


@pty_only
def test_spawn_rejects_a_missing_working_directory(tmp_path):
    with pytest.raises(NotADirectoryError):
        PtySession.spawn(["/bin/echo", "x"], cwd=str(tmp_path / "gone"))


@pty_only
def test_interactive_write_and_read_round_trip():
    with PtySession.spawn(["/bin/cat"]) as session:
        session.write("한글 입력\n")
        assert "한글 입력" in _drain(session, until="한글 입력")
        assert session.is_alive()


@pty_only
def test_resize_does_not_disturb_a_live_session():
    with PtySession.spawn(["/bin/cat"]) as session:
        session.resize(rows=40, cols=120)
        session.write("ok\n")
        assert "ok" in _drain(session, until="ok")


@pty_only
def test_close_is_idempotent_and_reaps_the_child():
    session = PtySession.spawn(["/bin/cat"])
    session.close()
    session.close()
    assert session.is_alive() is False


@pty_only
def test_dropping_a_session_without_closing_still_kills_the_agent(wait_gone):
    """A host that loses a session — a request that raised, a socket that
    vanished — must not leave the agent running with nobody attached."""

    import gc

    session = PtySession.spawn(["/bin/cat"])
    pid = session.pid
    del session
    gc.collect()

    assert wait_gone(pid), "the agent survived its session being dropped"


@pty_only
def test_close_takes_the_whole_process_group_with_it(wait_gone):
    """Agents start helpers (MCP servers, shells); those are what stay behind."""

    session = PtySession.spawn(["/bin/sh", "-c", "sleep 60 & echo $!; wait"])
    helper = int(_drain(session, until="\n").strip())
    session.close()

    assert wait_gone(helper), "a process the agent started outlived close()"


@pty_only
def test_an_open_session_is_listed_until_it_is_closed():
    from cliagents import active_processes

    session = PtySession.spawn(["/bin/cat"])
    assert session in active_processes()
    session.close()
    assert session not in active_processes()


@pty_only
def test_read_returns_empty_when_nothing_is_pending():
    with PtySession.spawn(["/bin/cat"]) as session:
        assert session.read() == b""


@pty_only
def test_provider_argv_actually_launches(tmp_path):
    """End-to-end: a provider's argv is something a PTY can really run."""
    from cliagents.provider import ArtifactLayout, ConventionProvider

    class EchoAgent(ConventionProvider):
        id = "echo"
        display_name = "Echo"
        executable = "echo"
        surfaces = frozenset({Surface.TERMINAL})
        layout = ArtifactLayout(constitution_filename="E.md")

        def launch_argv(self, workdir=None):
            self.resolve_executable()
            return ["echo", "launched-by-provider"]

        def install_bridge(self, project_home, command, mcp_servers=None):  # pragma: no cover
            raise NotImplementedError

    provider = EchoAgent()
    with PtySession.spawn(provider.launch_argv(str(tmp_path)), cwd=str(tmp_path)) as session:
        assert "launched-by-provider" in _drain(session)


def _drain(session: PtySession, until: str = "", timeout: float = 5.0) -> str:
    """Read until the child exits, ``until`` appears, or we time out."""
    deadline = time.time() + timeout
    out = ""
    while time.time() < deadline:
        out += session.read_text()
        if until and until in out:
            return out
        if not until and out and not session.is_alive():
            return out + session.read_text()
        time.sleep(0.02)
    return out


@pytest.mark.skipif(PTY_SUPPORTED, reason="non-POSIX only")
def test_spawn_is_unavailable_off_posix():  # pragma: no cover - platform guard
    with pytest.raises(RuntimeError):
        PtySession.spawn(["cmd"])


def test_pty_support_flag_matches_the_platform():
    assert PTY_SUPPORTED == (os.name == "posix")
