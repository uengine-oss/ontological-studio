"""The strategy interface every agent implements.

:class:`AgentProvider` is the *only* branch point in a host application. A new
agent is one subclass (usually one :class:`ArtifactLayout` and a couple of
overrides) and one :func:`cliagents.registry.register` call; every surface
that filters the registry picks it up with no further edits.

:class:`ConventionProvider` covers the common shape — a CLI on PATH plus
path-template-based artifact placement — so concrete providers stay short.
"""

from __future__ import annotations

import os
import posixpath
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .artifacts import (
    Artifact,
    ArtifactBundle,
    ArtifactKind,
    EmitResult,
    McpServer,
    PlacedArtifact,
)
from .detection import AgentAvailability, DetectionCache, default_cache
from .errors import AgentNotInstalledError, SurfaceNotSupportedError
from .sinks import ArtifactSink
from .steering import LiveSignals, SteerDirective, Steering
from .surfaces import ConfigScope, Surface

if TYPE_CHECKING:  # pragma: no cover - import cycle guard
    from .execution import ExecParser, ExecRequest

__all__ = [
    "ArtifactLayout",
    "BridgeInstallResult",
    "AgentProvider",
    "ConventionProvider",
]


@dataclass(frozen=True)
class ArtifactLayout:
    """Where each artifact kind lives in a project, for one agent.

    Path templates take a single ``{name}`` placeholder. ``None`` means the
    agent has no equivalent for that kind — those artifacts are reported as
    skipped rather than silently dropped.
    """

    constitution_filename: str
    skill_path: str | None = None
    command_path: str | None = None
    role_agent_path: str | None = None

    def path_for(self, artifact: Artifact) -> str | None:
        if artifact.kind is ArtifactKind.DOC:
            return artifact.name
        if artifact.kind is ArtifactKind.CONSTITUTION:
            return self.constitution_filename
        template = {
            ArtifactKind.SKILL: self.skill_path,
            ArtifactKind.COMMAND: self.command_path,
            ArtifactKind.ROLE_AGENT: self.role_agent_path,
        }[artifact.kind]
        if template is None:
            return None
        return template.format(name=artifact.name)


@dataclass(frozen=True)
class BridgeInstallResult:
    """Outcome of wiring a command + MCP servers into a project."""

    agent_id: str
    command_path: str | None
    invocation: str
    command_installed: bool
    mcp_config_path: str | None
    mcp_registered: bool
    #: Whether the MCP registration applies to this project only or to the
    #: user's whole machine. Callers are expected to show this.
    scope: ConfigScope
    servers: list[str] = field(default_factory=list)


class AgentProvider(ABC):
    """One coding agent, across every surface it supports."""

    #: Stable identifier used in APIs, settings and persisted state.
    id: str = ""
    display_name: str = ""
    #: Surfaces this agent participates in.
    surfaces: frozenset[Surface] = frozenset()
    #: Name of the CLI to look for on PATH. Empty for non-runnable agents.
    executable: str = ""
    install_hint: str = ""

    # -- capability ------------------------------------------------------

    def supports(self, surface: Surface) -> bool:
        return surface in self.surfaces

    def require(self, surface: Surface) -> None:
        if not self.supports(surface):
            raise SurfaceNotSupportedError(self.id, surface.value)

    @property
    def runnable(self) -> bool:
        """True when the agent has a CLI that can be launched."""
        return bool(self.executable) and Surface.TERMINAL in self.surfaces

    @property
    def delegatable(self) -> bool:
        """True when the agent can be handed a job without a human present."""
        return bool(self.executable) and Surface.EXEC in self.surfaces

    # -- detection -------------------------------------------------------

    @abstractmethod
    def detect(self, *, refresh: bool = False) -> AgentAvailability: ...

    # -- terminal --------------------------------------------------------

    @abstractmethod
    def launch_argv(self, workdir: str | None = None) -> list[str]:
        """Argv for an interactive session rooted at ``workdir``.

        Raises :class:`AgentNotInstalledError` rather than falling back to a
        shell or another agent — a silent substitution is worse than a clear
        failure with an install hint.
        """

    def launch_env(self, base: dict[str, str] | None = None) -> dict[str, str]:
        """Environment for the session. Terminal-friendly defaults."""
        env = dict(os.environ)
        env.update(base or {})
        env.setdefault("TERM", "xterm-256color")
        if not env.get("COLORTERM"):
            env["COLORTERM"] = "truecolor"
        return env

    # -- exec ------------------------------------------------------------

    def exec_argv(self, request: "ExecRequest") -> list[str]:
        """Argv for one headless run.

        Providers that declare :attr:`Surface.EXEC` must override this. The
        default exists so the abstract base stays implementable by agents that
        only do artifacts.
        """
        self.require(Surface.EXEC)
        raise NotImplementedError(f"{self.id} declares EXEC but has no exec_argv")

    def exec_env(self, base: dict[str, str] | None = None) -> dict[str, str]:
        """Environment for a headless run.

        The mirror image of :meth:`launch_env`: no TTY is attached, so the
        terminal hints are wrong here. Agents that colourise on ``TERM`` would
        otherwise write ANSI escapes into a log nobody renders.
        """
        env = dict(os.environ)
        env.update(base or {})
        env.setdefault("NO_COLOR", "1")
        env.setdefault("TERM", "dumb")
        return env

    def exec_parser(self) -> "ExecParser":
        """A fresh parser for one run's stdout.

        One per run, never shared: parsers carry run state (which tool call an
        id refers to, what the last message said), and a shared one would
        attribute one job's tool names to another's results.

        The base implementation passes everything through as
        :attr:`ExecEventKind.UNKNOWN`, which is the correct degradation for a
        provider that has not modelled its dialect yet — output is uncategorised
        but never lost.
        """
        from .execution import ExecParser

        self.require(Surface.EXEC)
        return ExecParser()

    # -- steering --------------------------------------------------------

    #: How a running turn of this agent can take a message mid-flight. The
    #: default claims nothing: defining the behaviour is not the same as
    #: every agent being able to do it, and ``steer()`` on a provider that
    #: leaves this alone is refused as ``unsupported``.
    steering: Steering = Steering.NONE

    def live_argv(self, request: "ExecRequest") -> list[str]:
        """Argv for a run that keeps reading messages from stdin.

        Required for :attr:`Steering.LIVE`. The prompt is *not* in the argv:
        the runner writes it as the first input message.
        """
        raise NotImplementedError(f"{self.id} declares live steering but has no live_argv")

    def live_message(self, text: str, message_id: str) -> str:
        """One stdin line carrying a user message. Required for LIVE.

        ``message_id`` should travel with the message when the CLI can echo
        it back, which is how the runner learns the message was taken in.
        """
        raise NotImplementedError(f"{self.id} declares live steering but has no live_message")

    def live_interrupt(self, request_id: str) -> str:
        """One stdin line asking the CLI to stop the step in flight."""
        raise NotImplementedError(f"{self.id} declares live steering but has no live_interrupt")

    def live_signals(self, payload: dict) -> LiveSignals:
        """Read one decoded stdout object for input-queue bookkeeping.

        The default reports nothing, which makes the runner fall back to its
        most conservative rules (applied on write; close input after every
        answer and let the CLI drain what it holds).
        """
        return LiveSignals()

    def steer_prompt(self, directives: list[SteerDirective]) -> str:
        """The prompt that carries queued steers into a resumed session.

        For :attr:`Steering.RESUME`. Several steers queued during one run go
        in together, oldest first, so their order survives. Override to add
        framing ("the user changed the instructions while you worked...").
        """
        return "\n\n".join(d.text for d in directives)

    # -- artifacts -------------------------------------------------------

    @abstractmethod
    def path_for(self, artifact: Artifact) -> str | None:
        """Repo-relative path for ``artifact``, or None if unsupported."""

    def render(self, artifact: Artifact) -> str:
        """Adapt content to this agent's file format. Default: verbatim."""
        return artifact.content

    def plan(self, bundle: ArtifactBundle) -> EmitResult:
        """Resolve every artifact to a path without writing anything.

        Used for previews ("files_to_generate") so what a user is shown and
        what gets written can never drift.
        """
        self.require(Surface.ARTIFACTS)
        placed: list[PlacedArtifact] = []
        skipped: list[Artifact] = []
        skipped_files: list[str] = []
        seen: dict[str, Artifact] = {}
        for artifact in bundle.artifacts:
            path = self.path_for(artifact)
            if path is None:
                skipped.append(artifact)
                continue
            clash = seen.get(path)
            if clash is not None:
                raise ValueError(
                    f"{self.id}: {artifact.kind.value} {artifact.name!r} and "
                    f"{clash.kind.value} {clash.name!r} both map to {path!r}"
                )
            seen[path] = artifact
            companions, unplaceable = self._place_companions(artifact, path)
            skipped_files.extend(unplaceable)
            placed.append(
                PlacedArtifact(artifact=artifact, path=path, companions=companions)
            )
        return EmitResult(
            agent_id=self.id,
            placed=placed,
            skipped=skipped,
            skipped_files=skipped_files,
        )

    def _place_companions(
        self, artifact: Artifact, path: str
    ) -> tuple[dict[str, str], list[str]]:
        """Resolve supporting files into the artifact's own folder.

        A layout like ``.claude/skills/{name}/SKILL.md`` gives the artifact a
        folder; one like ``AGENTS.md`` does not, and companions have nowhere to
        go that wouldn't collide with the project's own files.
        """
        if not artifact.files:
            return {}, []
        folder = posixpath.dirname(path)
        if not folder:
            return {}, [f"{artifact.name}/{rel}" for rel in sorted(artifact.files)]
        return {rel: f"{folder}/{rel}" for rel in sorted(artifact.files)}, []

    def emit(self, bundle: ArtifactBundle, sink: ArtifactSink) -> EmitResult:
        """Write every artifact through ``sink`` at this agent's paths."""
        result = self.plan(bundle)
        for item in result.placed:
            sink.write(item.path, self.render(item.artifact))
            for rel, target in item.companions.items():
                sink.write(target, item.artifact.files[rel])
        return result

    # -- bridge ----------------------------------------------------------

    @abstractmethod
    def install_bridge(
        self,
        project_home: str,
        command: Artifact,
        mcp_servers: list[McpServer] | None = None,
        *,
        env: dict[str, str] | None = None,
    ) -> BridgeInstallResult:
        """Install an invokable command and register MCP servers.

        Must be idempotent: re-running never duplicates entries and never
        discards registrations the user added themselves.
        """


class ConventionProvider(AgentProvider):
    """Base for agents that are "a CLI on PATH + a file layout"."""

    layout: ArtifactLayout

    def __init__(self, *, detection_cache: DetectionCache | None = None) -> None:
        self._cache = detection_cache or default_cache

    # -- detection -------------------------------------------------------

    def detect(self, *, refresh: bool = False) -> AgentAvailability:
        resolved = (
            self._cache.which(self.executable, refresh=refresh) if self.executable else None
        )
        return AgentAvailability(
            agent_id=self.id,
            display_name=self.display_name,
            installed=bool(resolved),
            executable_path=resolved,
            detected_at=time.time(),
            install_hint=self.install_hint,
            runnable=self.runnable,
        )

    def resolve_executable(self, *, refresh: bool = False) -> str:
        # Either running surface justifies needing the binary; an agent that
        # only takes delegated jobs still has to be installed to take them.
        if not (self.supports(Surface.TERMINAL) or self.supports(Surface.EXEC)):
            raise SurfaceNotSupportedError(self.id, Surface.EXEC.value)
        resolved = self._cache.which(self.executable, refresh=refresh)
        if not resolved:
            raise AgentNotInstalledError(self.id, self.executable, self.install_hint)
        return resolved

    # -- terminal --------------------------------------------------------

    def launch_argv(self, workdir: str | None = None) -> list[str]:
        self.resolve_executable()
        return [self.executable]

    # -- artifacts -------------------------------------------------------

    def path_for(self, artifact: Artifact) -> str | None:
        return self.layout.path_for(artifact)
