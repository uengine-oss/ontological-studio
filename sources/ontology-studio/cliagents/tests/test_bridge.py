"""Command + MCP wiring: idempotent, non-destructive, scope-reporting."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass

import pytest

from cliagents import (
    Artifact,
    ArtifactKind,
    ClaudeCodeProvider,
    CodexProvider,
    ConfigScope,
    DetectionCache,
    McpServer,
)
from cliagents.errors import AgentNotInstalledError, BridgeInstallError

COMMAND = Artifact(
    kind=ArtifactKind.COMMAND,
    name="robo-implement",
    content="Implement the given scope.\n",
    description="Implement a design scope",
)
SERVER = McpServer(
    name="robo-architect",
    command="/usr/bin/python3",
    args=["/srv/mcp_server.py"],
    env={"ROBO_API_BASE": "http://127.0.0.1:8000"},
)


# ── Claude Code (project-scoped .mcp.json) ─────────────────────────────────


def test_claude_bridge_writes_command_and_registers_server(tmp_path):
    result = ClaudeCodeProvider().install_bridge(str(tmp_path), COMMAND, [SERVER])

    assert (tmp_path / ".claude/commands/robo-implement.md").read_text() == COMMAND.content
    config = json.loads((tmp_path / ".mcp.json").read_text())
    assert config["mcpServers"]["robo-architect"]["command"] == "/usr/bin/python3"
    assert result.scope is ConfigScope.PROJECT
    assert result.command_installed is True
    assert result.mcp_registered is True


def test_claude_bridge_is_idempotent(tmp_path):
    ClaudeCodeProvider().install_bridge(str(tmp_path), COMMAND, [SERVER])
    second = ClaudeCodeProvider().install_bridge(str(tmp_path), COMMAND, [SERVER])

    config = json.loads((tmp_path / ".mcp.json").read_text())
    assert list(config["mcpServers"]) == ["robo-architect"], "no duplicate entries"
    assert second.command_installed is False
    assert second.mcp_registered is False


def test_claude_bridge_preserves_user_added_servers(tmp_path):
    """FR-019: never clobber MCP servers the user wired up themselves."""
    (tmp_path / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"mine": {"command": "keep-me"}}, "other": 1})
    )
    ClaudeCodeProvider().install_bridge(str(tmp_path), COMMAND, [SERVER])

    config = json.loads((tmp_path / ".mcp.json").read_text())
    assert config["mcpServers"]["mine"] == {"command": "keep-me"}
    assert "robo-architect" in config["mcpServers"]
    assert config["other"] == 1


def test_claude_bridge_survives_a_corrupt_mcp_json(tmp_path):
    (tmp_path / ".mcp.json").write_text("{ not json")
    ClaudeCodeProvider().install_bridge(str(tmp_path), COMMAND, [SERVER])
    assert "robo-architect" in json.loads((tmp_path / ".mcp.json").read_text())["mcpServers"]


def test_bridge_rejects_a_missing_project_directory(tmp_path):
    with pytest.raises(ValueError, match="project_home_not_a_directory"):
        ClaudeCodeProvider().install_bridge(str(tmp_path / "nope"), COMMAND, [SERVER])


# ── Codex (project skill + user-global config.toml) ────────────────────────


@dataclass
class _Completed:
    returncode: int
    stdout: str = ""
    stderr: str = ""


class _FakeCodexCli:
    """Stands in for the `codex` binary; records the argv it was handed."""

    def __init__(self, existing: set[str] | None = None, fail: bool = False) -> None:
        self.existing = set(existing or ())
        self.fail = fail
        self.calls: list[list[str]] = []

    def __call__(self, argv, capture_output=False, text=False, env=None):
        self.env = env
        self.calls.append(list(argv))
        verb = argv[2]
        if verb == "get":
            return _Completed(0 if argv[3] in self.existing else 1)
        if verb == "add":
            if self.fail:
                return _Completed(1, stderr="boom")
            self.existing.add(argv[3])
            return _Completed(0)
        raise AssertionError(f"unexpected codex call: {argv}")


def _codex(installed: bool = True) -> CodexProvider:
    cache = DetectionCache(ttl_seconds=0)
    cache.which = lambda executable, refresh=False: "/usr/bin/codex" if installed else None
    return CodexProvider(detection_cache=cache)


def test_codex_bridge_installs_the_command_as_a_project_skill(tmp_path):
    cli = _FakeCodexCli()
    result = _codex().install_bridge(str(tmp_path), COMMAND, [SERVER], runner=cli)

    skill = tmp_path / ".agents/skills/robo-implement/SKILL.md"
    assert skill.exists()
    assert "description: Implement a design scope" in skill.read_text()
    assert result.command_installed is True


def test_codex_bridge_reports_user_global_scope(tmp_path):
    """FR-020: Codex stores MCP servers machine-wide — say so."""
    result = _codex().install_bridge(str(tmp_path), COMMAND, [SERVER], runner=_FakeCodexCli())
    assert result.scope is ConfigScope.USER_GLOBAL
    assert result.mcp_config_path.endswith("config.toml")


def test_codex_bridge_shells_out_to_codex_mcp_add(tmp_path):
    cli = _FakeCodexCli()
    _codex().install_bridge(str(tmp_path), COMMAND, [SERVER], runner=cli)

    add = next(c for c in cli.calls if c[2] == "add")
    assert add[:4] == ["codex", "mcp", "add", "robo-architect"]
    assert "--env" in add and "ROBO_API_BASE=http://127.0.0.1:8000" in add
    assert add[add.index("--") + 1 :] == ["/usr/bin/python3", "/srv/mcp_server.py"]


def test_codex_bridge_distinguishes_new_from_updated_registration(tmp_path):
    cli = _FakeCodexCli(existing={"robo-architect"})
    result = _codex().install_bridge(str(tmp_path), COMMAND, [SERVER], runner=cli)
    assert result.mcp_registered is False


def test_codex_bridge_is_idempotent(tmp_path):
    cli = _FakeCodexCli()
    first = _codex().install_bridge(str(tmp_path), COMMAND, [SERVER], runner=cli)
    second = _codex().install_bridge(str(tmp_path), COMMAND, [SERVER], runner=cli)

    assert first.mcp_registered is True
    assert second.mcp_registered is False
    assert second.command_installed is False


def test_codex_bridge_surfaces_cli_failures(tmp_path):
    with pytest.raises(BridgeInstallError, match="boom"):
        _codex().install_bridge(str(tmp_path), COMMAND, [SERVER], runner=_FakeCodexCli(fail=True))


def test_codex_bridge_needs_the_cli_only_for_mcp_registration(tmp_path):
    # No servers → no CLI needed; the skill file is pure filesystem work.
    result = _codex(installed=False).install_bridge(str(tmp_path), COMMAND, [])
    assert result.command_path.endswith("SKILL.md")
    assert result.mcp_config_path is None

    with pytest.raises(AgentNotInstalledError):
        _codex(installed=False).install_bridge(str(tmp_path), COMMAND, [SERVER])


def test_codex_home_follows_the_env_var(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "custom"))
    assert CodexProvider.codex_home() == tmp_path / "custom"


def test_codex_bridge_uses_the_isolated_home_and_keeps_auth(monkeypatch, tmp_path):
    monkeypatch.setenv("CODEX_API_KEY", "secret")
    isolated = tmp_path / "isolated"
    cli = _FakeCodexCli()
    result = _codex().install_bridge(
        str(tmp_path), COMMAND, [SERVER], env={"CODEX_HOME": str(isolated)}, runner=cli
    )
    assert result.mcp_config_path == str(isolated / "config.toml")
    assert cli.env["CODEX_HOME"] == str(isolated)
    assert cli.env["CODEX_API_KEY"] == "secret"


def test_real_subprocess_run_is_the_default_runner():
    """Guard against the injectable runner drifting from the real one."""
    import inspect

    default = inspect.signature(CodexProvider.install_bridge).parameters["runner"].default
    assert default is subprocess.run
