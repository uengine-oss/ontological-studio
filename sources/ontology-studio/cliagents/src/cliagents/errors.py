"""Exception hierarchy for :mod:`cliagents`.

Every failure a host application needs to distinguish gets its own type, so
callers can map them onto their own error surface (HTTP status, terminal
message, …) without string matching.
"""

from __future__ import annotations

__all__ = [
    "CliAgentsError",
    "UnknownAgentError",
    "AgentNotInstalledError",
    "SurfaceNotSupportedError",
    "NoAgentAvailableError",
    "AmbiguousAgentError",
    "BridgeInstallError",
]


class CliAgentsError(Exception):
    """Base class for everything this package raises."""


class UnknownAgentError(CliAgentsError):
    """The requested agent id is not registered."""

    def __init__(self, agent_id: str, known: list[str] | None = None) -> None:
        self.agent_id = agent_id
        self.known = list(known or [])
        known_txt = ", ".join(self.known) if self.known else "none"
        super().__init__(f"Unknown agent {agent_id!r} (registered: {known_txt})")


class AgentNotInstalledError(CliAgentsError):
    """The agent's CLI could not be found on this machine.

    Carries ``install_hint`` so the caller can show the user how to install it
    instead of silently falling back to something else.
    """

    def __init__(self, agent_id: str, executable: str, install_hint: str = "") -> None:
        self.agent_id = agent_id
        self.executable = executable
        self.install_hint = install_hint
        msg = f"{agent_id!r} is not installed ({executable!r} not found on PATH)"
        if install_hint:
            msg = f"{msg}. {install_hint}"
        super().__init__(msg)


class SurfaceNotSupportedError(CliAgentsError):
    """The agent does not declare support for the requested surface."""

    def __init__(self, agent_id: str, surface: str) -> None:
        self.agent_id = agent_id
        self.surface = surface
        super().__init__(f"Agent {agent_id!r} does not support the {surface!r} surface")


class NoAgentAvailableError(CliAgentsError):
    """No registered agent supports the surface / is installed."""

    def __init__(self, surface: str, hints: dict[str, str] | None = None) -> None:
        self.surface = surface
        self.hints = dict(hints or {})
        super().__init__(f"No agent is available for the {surface!r} surface")


class AmbiguousAgentError(CliAgentsError):
    """More than one agent is available and the caller gave no preference."""

    def __init__(self, surface: str, candidates: list[str]) -> None:
        self.surface = surface
        self.candidates = list(candidates)
        super().__init__(
            f"Multiple agents available for {surface!r}: {', '.join(self.candidates)} — pick one"
        )


class BridgeInstallError(CliAgentsError):
    """Installing the command / MCP registration failed."""
