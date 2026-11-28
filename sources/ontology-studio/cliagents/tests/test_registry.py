"""Registry = the single extension point (factory behaviour)."""

from __future__ import annotations

import pytest

from cliagents import (
    AgentRegistry,
    AmbiguousAgentError,
    ArtifactLayout,
    ClaudeCodeProvider,
    CodexProvider,
    ConventionProvider,
    DetectionCache,
    NoAgentAvailableError,
    Surface,
    UnknownAgentError,
)
from cliagents.artifacts import Artifact, McpServer
from cliagents.provider import BridgeInstallResult
from cliagents.surfaces import ConfigScope


class _EditorOnly(ConventionProvider):
    """An agent with no runnable CLI — exercises surface filtering."""

    id = "editor-only"
    display_name = "Editor Only"
    executable = ""
    surfaces = frozenset({Surface.ARTIFACTS})
    layout = ArtifactLayout(constitution_filename=".editorrules")

    def install_bridge(self, project_home, command, mcp_servers=None):  # pragma: no cover
        raise NotImplementedError


class _FakeInstalled(ConventionProvider):
    id = "fake"
    display_name = "Fake"
    executable = "fake-agent-cli"
    surfaces = frozenset({Surface.TERMINAL, Surface.ARTIFACTS, Surface.BRIDGE})
    layout = ArtifactLayout(constitution_filename="FAKE.md", skill_path="fake/{name}.md")

    def install_bridge(
        self, project_home: str, command: Artifact, mcp_servers: list[McpServer] | None = None
    ) -> BridgeInstallResult:
        return BridgeInstallResult(
            agent_id=self.id,
            command_path=None,
            invocation=f"/{command.name}",
            command_installed=True,
            mcp_config_path=None,
            mcp_registered=False,
            scope=ConfigScope.PROJECT,
        )


def _cache_with(**resolved: str | None) -> DetectionCache:
    cache = DetectionCache(ttl_seconds=0)
    cache._entries = {name: (float("inf"), path) for name, path in resolved.items()}

    def which(executable, *, refresh=False):
        return resolved.get(executable)

    cache.which = which  # type: ignore[method-assign]
    return cache


def test_default_registry_ships_claude_code_and_codex():
    from cliagents import registry

    assert registry.ids() == ["claude-code", "codex"]


def test_unknown_agent_lists_what_is_registered():
    reg = AgentRegistry()
    reg.register(_FakeInstalled())
    with pytest.raises(UnknownAgentError) as excinfo:
        reg.get("nope")
    assert "fake" in str(excinfo.value)


def test_duplicate_registration_needs_explicit_replace():
    reg = AgentRegistry()
    reg.register(_FakeInstalled())
    with pytest.raises(ValueError):
        reg.register(_FakeInstalled())
    reg.register(_FakeInstalled(), replace=True)  # explicit is fine


def test_surface_filtering_hides_non_runnable_agents_from_the_terminal():
    """FR-005 / US4-2: an agent that declares no terminal support never shows
    up in a terminal picker, but still appears as an artifact target."""
    reg = AgentRegistry()
    reg.register(_EditorOnly())
    reg.register(_FakeInstalled())

    assert [p.id for p in reg.for_surface(Surface.TERMINAL)] == ["fake"]
    assert [p.id for p in reg.for_surface(Surface.ARTIFACTS)] == ["editor-only", "fake"]


def test_registering_one_provider_exposes_it_on_every_declared_surface():
    """SC-005: one registration, every surface it declared, no per-surface edits.

    Iterates the provider's own ``surfaces`` rather than the whole enum, so
    adding a surface to the library does not silently turn this into an
    assertion about a surface the fixture never claimed to support.
    """
    provider = _FakeInstalled()
    reg = AgentRegistry()
    before = {s: len(reg.for_surface(s)) for s in Surface}
    reg.register(provider)
    for surface in Surface:
        expected = before[surface] + (1 if surface in provider.surfaces else 0)
        assert len(reg.for_surface(surface)) == expected


def test_resolve_auto_selects_the_only_installed_agent():
    """FR-007: one installed agent needs no user choice."""
    reg = AgentRegistry()
    cache = _cache_with(**{"fake-agent-cli": "/usr/bin/fake-agent-cli", "claude": None})
    reg.register(_FakeInstalled(detection_cache=cache))
    reg.register(ClaudeCodeProvider(detection_cache=cache))

    assert reg.resolve(surface=Surface.TERMINAL).id == "fake"


def test_resolve_refuses_to_guess_between_two_installed_agents():
    reg = AgentRegistry()
    cache = _cache_with(**{"fake-agent-cli": "/usr/bin/fake", "claude": "/usr/bin/claude"})
    reg.register(_FakeInstalled(detection_cache=cache))
    reg.register(ClaudeCodeProvider(detection_cache=cache))

    with pytest.raises(AmbiguousAgentError):
        reg.resolve(surface=Surface.TERMINAL)


def test_resolve_reports_install_hints_when_nothing_is_installed():
    """US1-4: no silent shell fallback — the user gets install guidance."""
    reg = AgentRegistry()
    cache = _cache_with(claude=None, codex=None)
    reg.register(ClaudeCodeProvider(detection_cache=cache))
    reg.register(CodexProvider(detection_cache=cache))

    with pytest.raises(NoAgentAvailableError) as excinfo:
        reg.resolve(surface=Surface.TERMINAL)
    hints = excinfo.value.hints
    assert set(hints) == {"claude-code", "codex"}
    assert all(hints.values()), "every uninstalled agent must carry an install hint"


def test_resolve_honours_fallback_before_auto_selection():
    """FR-015 / FR-023: the remembered default wins over auto-detection."""
    reg = AgentRegistry()
    cache = _cache_with(claude="/usr/bin/claude", codex="/usr/bin/codex")
    reg.register(ClaudeCodeProvider(detection_cache=cache))
    reg.register(CodexProvider(detection_cache=cache))

    assert reg.resolve(None, surface=Surface.TERMINAL, fallback="codex").id == "codex"


def test_artifacts_surface_does_not_require_installation():
    """You can generate files for an agent you have not installed yet."""
    reg = AgentRegistry()
    cache = _cache_with(codex=None)
    reg.register(CodexProvider(detection_cache=cache))

    assert reg.resolve("codex", surface=Surface.ARTIFACTS).id == "codex"


def test_availability_reports_every_agent_not_only_installed_ones():
    """FR-003: uninstalled agents are shown as such, not hidden."""
    reg = AgentRegistry()
    cache = _cache_with(claude="/usr/bin/claude", codex=None)
    reg.register(ClaudeCodeProvider(detection_cache=cache))
    reg.register(CodexProvider(detection_cache=cache))

    results = {a.agent_id: a for a in reg.availability(Surface.TERMINAL)}
    assert results["claude-code"].installed is True
    assert results["codex"].installed is False
    assert results["codex"].install_hint
