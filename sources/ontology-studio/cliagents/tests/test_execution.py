"""The exec surface: one contract, two dialects.

Every test below the contract section runs against *both* providers, because
the point of the surface is that a host can swap agents without touching its
own code. A behaviour only one of them exhibits is a leak, not a feature.

The dialect fixtures are trimmed transcripts of real runs (Claude Code 2.1,
Codex 0.144) — invented shapes would test the parser against our imagination
rather than against the CLIs.
"""

from __future__ import annotations

import io
import json
import subprocess

import pytest

from cliagents import (
    ExecEventKind,
    ExecRequest,
    Permission,
    Surface,
    registry,
    run_exec,
    stream_exec,
)
from cliagents.errors import SurfaceNotSupportedError
from cliagents.execution import ExecParser

EXEC_AGENTS = ["claude-code", "codex"]


# --- fixtures: real stdout, trimmed ---------------------------------------

CLAUDE_STREAM = [
    {
        "type": "system",
        "subtype": "init",
        "session_id": "sess-1",
        "model": "claude-haiku-4-5-20251001",
        "tools": ["Read", "Write"],
    },
    {
        "type": "stream_event",
        "event": {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "thinking_delta", "thinking": "I should write it"},
        },
        "session_id": "sess-1",
    },
    {
        "type": "stream_event",
        "event": {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "text_delta", "text": "Writing the file"},
        },
        "session_id": "sess-1",
    },
    {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "Writing the file"},
                {
                    "type": "tool_use",
                    "id": "toolu_1",
                    "name": "Write",
                    "input": {"file_path": "/ws/a.txt", "content": "hi"},
                },
            ],
            "usage": {"input_tokens": 10, "output_tokens": 5},
        },
        "session_id": "sess-1",
    },
    {
        "type": "user",
        "message": {
            "role": "user",
            "content": [
                {"tool_use_id": "toolu_1", "type": "tool_result", "content": "File created"}
            ],
        },
        "session_id": "sess-1",
        "tool_use_result": {"type": "create", "filePath": "/ws/a.txt", "content": "hi"},
    },
    {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "done",
        "session_id": "sess-1",
        "usage": {"input_tokens": 18, "output_tokens": 549},
        "total_cost_usd": 0.0264,
    },
]

CODEX_STREAM = [
    {"type": "thread.started", "thread_id": "019fd0d7-029c-7820-969d-9c40a396dfe0"},
    {"type": "turn.started"},
    {
        "type": "item.started",
        "item": {"id": "item_0", "item_type": "command_execution", "command": ["bash", "-lc", "ls"], "status": "in_progress"},
    },
    {
        "type": "item.completed",
        "item": {
            "id": "item_0",
            "item_type": "command_execution",
            "command": ["bash", "-lc", "ls"],
            "aggregated_output": "a.txt\n",
            "exit_code": 0,
            "status": "completed",
        },
    },
    {
        "type": "item.completed",
        "item": {
            "id": "item_1",
            "item_type": "file_change",
            "status": "completed",
            "changes": {"/ws/a.txt": {"kind": "add"}},
        },
    },
    {
        "type": "item.completed",
        "item": {"id": "item_2", "item_type": "agent_message", "text": "done"},
    },
    {
        "type": "turn.completed",
        "usage": {"input_tokens": 120, "cached_input_tokens": 0, "output_tokens": 30},
    },
]

STREAMS = {"claude-code": CLAUDE_STREAM, "codex": CODEX_STREAM}


class _FakeProc:
    """A Popen stand-in that replays canned stdout lines.

    Uses real file objects rather than iterators: the runner closes both pipes
    and drains stderr on a thread, and a double that cannot be closed would let
    a leak through the tests.
    """

    def __init__(self, lines: list[str], *, returncode: int = 0, stderr: str = "") -> None:
        self.stdout = io.StringIO("".join(lines))
        self.stderr = io.StringIO(stderr)
        self.returncode = returncode
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):  # pragma: no cover - only on early exit
        self.terminated = True

    def wait(self, timeout=None):  # pragma: no cover - only on early exit
        return self.returncode


def _popen_replaying(payloads: list[dict], *, returncode: int = 0, stderr: str = "", extra_lines=()):
    lines = [json.dumps(p) + "\n" for p in payloads] + list(extra_lines)
    captured: dict = {}

    def _popen(argv, **kwargs):
        captured["argv"] = argv
        captured["kwargs"] = kwargs
        return _FakeProc(lines, returncode=returncode, stderr=stderr)

    _popen.captured = captured
    return _popen


def _kinds(events) -> list[ExecEventKind]:
    return [e.kind for e in events]


# --- the contract, held by every exec agent -------------------------------


@pytest.mark.parametrize("agent_id", EXEC_AGENTS)
def test_exec_agents_declare_the_surface(agent_id: str):
    provider = registry.get(agent_id)
    assert provider.supports(Surface.EXEC)
    assert provider.delegatable


@pytest.mark.parametrize("agent_id", EXEC_AGENTS)
def test_a_run_reports_session_final_answer_and_usage(agent_id: str):
    """SC: whichever agent ran it, a host reads the outcome the same way."""
    provider = registry.get(agent_id)
    popen = _popen_replaying(STREAMS[agent_id])

    result = run_exec(provider, ExecRequest(prompt="write a.txt"), popen=popen)

    assert result.ok
    assert result.text == "done"
    assert result.session_id
    assert result.usage and result.usage.get("output_tokens")
    assert result.agent_id == agent_id


@pytest.mark.parametrize("agent_id", EXEC_AGENTS)
def test_a_run_reports_tool_use_and_file_changes(agent_id: str):
    """Progress is legible without knowing which CLI produced it."""
    provider = registry.get(agent_id)
    popen = _popen_replaying(STREAMS[agent_id])

    events = list(stream_exec(provider, ExecRequest(prompt="write a.txt"), popen=popen))
    kinds = _kinds(events)

    assert ExecEventKind.RUN_START in kinds
    assert ExecEventKind.TOOL_END in kinds
    assert ExecEventKind.RESULT in kinds

    files = [e for e in events if e.kind is ExecEventKind.FILE_CHANGE]
    assert [(f.path, f.change) for f in files] == [("/ws/a.txt", "created")]

    tool_ends = [e for e in events if e.kind is ExecEventKind.TOOL_END]
    assert all(e.tool for e in tool_ends), "a finished tool must say which tool it was"


@pytest.mark.parametrize("agent_id", EXEC_AGENTS)
def test_every_event_carries_the_session_even_when_the_cli_omits_it(agent_id: str):
    """Resuming needs the id, and only some lines carry it."""
    provider = registry.get(agent_id)
    popen = _popen_replaying(STREAMS[agent_id])

    events = list(stream_exec(provider, ExecRequest(prompt="hi"), popen=popen))
    after_start = events[events.index(next(e for e in events if e.kind is ExecEventKind.RUN_START)) :]

    assert all(e.session_id for e in after_start)
    assert len({e.session_id for e in after_start}) == 1


@pytest.mark.parametrize("agent_id", EXEC_AGENTS)
def test_unknown_events_are_passed_through_not_dropped(agent_id: str):
    """A CLI upgrade must degrade to 'uncategorised', never to 'invisible'."""
    provider = registry.get(agent_id)
    payloads = list(STREAMS[agent_id]) + [{"type": "something.invented.next.release", "text": "hi"}]
    popen = _popen_replaying(payloads)

    events = list(stream_exec(provider, ExecRequest(prompt="hi"), popen=popen))

    unknown = [e for e in events if e.kind is ExecEventKind.UNKNOWN]
    assert any(e.raw.get("type") == "something.invented.next.release" for e in unknown)


@pytest.mark.parametrize("agent_id", EXEC_AGENTS)
def test_non_json_stdout_survives_as_text(agent_id: str):
    """CLIs print warnings to stdout; swallowing them hides the explanation."""
    provider = registry.get(agent_id)
    popen = _popen_replaying(STREAMS[agent_id], extra_lines=["warning: model deprecated\n"])

    events = list(stream_exec(provider, ExecRequest(prompt="hi"), popen=popen))

    assert any(
        e.kind is ExecEventKind.UNKNOWN and "model deprecated" in e.text for e in events
    )


@pytest.mark.parametrize("agent_id", EXEC_AGENTS)
def test_stdin_is_closed_so_a_job_cannot_hang_waiting_for_input(agent_id: str):
    """Both CLIs read stdin when it is not a TTY."""
    provider = registry.get(agent_id)
    popen = _popen_replaying(STREAMS[agent_id])

    list(stream_exec(provider, ExecRequest(prompt="hi"), popen=popen))

    assert popen.captured["kwargs"]["stdin"] is subprocess.DEVNULL


@pytest.mark.parametrize("agent_id", EXEC_AGENTS)
def test_permission_level_reaches_the_argv(agent_id: str):
    """Every level must produce a distinct invocation — otherwise 'read only'
    is a label the host believes and the CLI ignores."""
    provider = registry.get(agent_id)
    if not provider.detect(refresh=True).installed:
        pytest.skip(f"{agent_id} is not installed on this machine")

    argvs = {
        level: " ".join(provider.exec_argv(ExecRequest(prompt="hi", permission=level)))
        for level in Permission
    }
    assert len(set(argvs.values())) == len(Permission)


@pytest.mark.parametrize("agent_id", EXEC_AGENTS)
def test_model_and_resume_reach_the_argv(agent_id: str):
    provider = registry.get(agent_id)
    if not provider.detect(refresh=True).installed:
        pytest.skip(f"{agent_id} is not installed on this machine")

    argv = provider.exec_argv(
        ExecRequest(prompt="hi", model="some-model", resume_session="sess-9")
    )
    assert "some-model" in argv
    assert "sess-9" in argv
    # The prompt must survive as one argument, not be split across the argv.
    assert "hi" in argv


@pytest.mark.parametrize("agent_id", EXEC_AGENTS)
def test_a_failed_run_is_reported_as_failed(agent_id: str):
    """Exit codes disagree between agents; ``failed`` is the honest answer."""
    provider = registry.get(agent_id)
    popen = _popen_replaying(STREAMS[agent_id], returncode=1, stderr="boom\n")

    result = run_exec(provider, ExecRequest(prompt="hi"), popen=popen)

    assert not result.ok
    assert result.failed
    assert "boom" in result.stderr


@pytest.mark.parametrize("agent_id", EXEC_AGENTS)
def test_exec_env_does_not_pretend_there_is_a_terminal(agent_id: str):
    provider = registry.get(agent_id)
    env = provider.exec_env({"PATH": "/usr/bin"})
    assert env["TERM"] == "dumb"
    assert env["NO_COLOR"] == "1"


def _codex_with_fake_binary():
    """A Codex provider whose executable resolves anywhere, for argv shape tests."""
    import sys

    from cliagents import CodexProvider, DetectionCache

    provider = CodexProvider(detection_cache=DetectionCache(ttl_seconds=0))
    provider.executable = sys.executable
    return provider


def test_codex_resume_passes_only_flags_the_resume_subcommand_accepts():
    """`codex exec resume --help` lists neither --sandbox nor --cd, and passing
    them after `resume` is a parse error — so resuming a session must express
    them another way or the follow-up never starts."""
    provider = _codex_with_fake_binary()
    argv = provider.exec_argv(
        ExecRequest(
            prompt="go on",
            workdir="/ws",
            resume_session="019f-sess",
            permission=Permission.READ_ONLY,
        )
    )
    after_resume = argv[argv.index("resume") + 1 :]
    assert "--sandbox" not in after_resume
    assert "--cd" not in after_resume
    assert 'sandbox_mode="read-only"' in after_resume
    assert argv[-3:] == ["--", "019f-sess", "go on"]


def test_codex_prompts_are_never_read_as_flags_or_subcommands():
    provider = _codex_with_fake_binary()
    for prompt in ("- also fix the tests", "review"):
        argv = provider.exec_argv(ExecRequest(prompt=prompt))
        assert argv[-2:] == ["--", prompt]


# --- dialect specifics ----------------------------------------------------


def test_claude_reports_a_blocked_tool_as_a_permission_request():
    provider = registry.get("claude-code")
    payloads = [
        CLAUDE_STREAM[0],
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "tool_use", "id": "toolu_9", "name": "Bash", "input": {"command": "rm -rf /"}}
                ]
            },
            "session_id": "sess-1",
        },
        {
            "type": "user",
            "message": {
                "content": [
                    {
                        "tool_use_id": "toolu_9",
                        "type": "tool_result",
                        "is_error": True,
                        "content": "Claude requested permissions to use Bash, but you haven't granted it yet.",
                    }
                ]
            },
            "session_id": "sess-1",
        },
        CLAUDE_STREAM[-1],
    ]
    events = list(
        stream_exec(provider, ExecRequest(prompt="hi"), popen=_popen_replaying(payloads))
    )

    asks = [e for e in events if e.kind is ExecEventKind.PERMISSION_REQUEST]
    assert len(asks) == 1
    assert asks[0].tool == "Bash"


def test_codex_reports_a_declined_command_as_a_permission_request():
    provider = registry.get("codex")
    payloads = [
        CODEX_STREAM[0],
        {
            "type": "item.completed",
            "item": {
                "id": "item_9",
                "item_type": "command_execution",
                "command": ["bash", "-lc", "curl example.com"],
                "status": "declined",
            },
        },
        CODEX_STREAM[-1],
    ]
    events = list(
        stream_exec(provider, ExecRequest(prompt="hi"), popen=_popen_replaying(payloads))
    )

    asks = [e for e in events if e.kind is ExecEventKind.PERMISSION_REQUEST]
    assert len(asks) == 1
    assert "curl example.com" in asks[0].text


def test_claude_streams_text_incrementally_without_repeating_the_recap():
    """Deltas *and* the assistant recap would double every sentence."""
    provider = registry.get("claude-code")
    events = list(
        stream_exec(provider, ExecRequest(prompt="hi"), popen=_popen_replaying(CLAUDE_STREAM))
    )
    text = "".join(e.text for e in events if e.kind is ExecEventKind.ASSISTANT_TEXT)
    assert text == "Writing the file"


def test_codex_closes_a_run_with_its_last_message_since_it_sends_no_result():
    provider = registry.get("codex")
    result = run_exec(provider, ExecRequest(prompt="hi"), popen=_popen_replaying(CODEX_STREAM))
    assert result.text == "done"


def test_codex_turn_failure_does_not_get_overwritten_by_a_synthesised_result():
    provider = registry.get("codex")
    payloads = [
        CODEX_STREAM[0],
        {"type": "item.completed", "item": {"id": "i", "item_type": "agent_message", "text": "partial"}},
        {"type": "error", "message": "You've hit your usage limit."},
        {"type": "turn.failed", "error": {"message": "You've hit your usage limit."}},
    ]
    result = run_exec(provider, ExecRequest(prompt="hi"), popen=_popen_replaying(payloads))

    assert result.failed
    assert "usage limit" in result.text


# --- base behaviour -------------------------------------------------------


def test_a_provider_without_the_surface_refuses_rather_than_improvises():
    provider = registry.get("claude-code")
    surfaces = provider.surfaces
    try:
        type(provider).surfaces = frozenset({Surface.ARTIFACTS})
        with pytest.raises(SurfaceNotSupportedError):
            provider.exec_argv(ExecRequest(prompt="hi"))
    finally:
        type(provider).surfaces = surfaces


def test_the_default_parser_categorises_nothing_but_loses_nothing():
    events = ExecParser().feed({"type": "whatever", "payload": 1})
    assert _kinds(events) == [ExecEventKind.UNKNOWN]
    assert events[0].raw == {"type": "whatever", "payload": 1}
    assert ExecParser().finalize() == []
