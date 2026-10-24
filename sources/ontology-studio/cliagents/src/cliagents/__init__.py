"""cliagents — one interface for CLI coding agents.

Claude Code, Codex and anything you register yourself, behind a single
strategy interface plus a registry that every surface reads from::

    from cliagents import Surface, registry, ArtifactBundle, DirectorySink

    # Which agents can actually run here? (terminal picker)
    for a in registry.availability(Surface.TERMINAL):
        print(a.agent_id, a.installed or a.install_hint)

    # Launch one interactively…
    agent = registry.resolve("codex", surface=Surface.TERMINAL)
    session = PtySession.spawn(agent.launch_argv(workdir), cwd=workdir)

    # …or run one headless turn. Either way the process — and everything it
    # started — is cleaned up on close, on drop, and at exit.
    with ManagedProcess.spawn(argv, cwd=workdir) as proc:
        for line in proc.lines():
            ...

    # Write the same logical artifacts wherever that agent reads them.
    bundle = ArtifactBundle().add_constitution(text).add_skill("ddd", guide)
    agent.emit(bundle, DirectorySink(project_dir))

Adding an agent means one provider subclass and one ``register()`` call. No
surface needs to know it exists.
"""

from __future__ import annotations

from .artifacts import (
    Artifact,
    ArtifactBundle,
    ArtifactKind,
    EmitResult,
    McpServer,
    PlacedArtifact,
)
from .detection import AgentAvailability, DetectionCache
from .errors import (
    AgentNotInstalledError,
    AmbiguousAgentError,
    BridgeInstallError,
    CliAgentsError,
    NoAgentAvailableError,
    SurfaceNotSupportedError,
    UnknownAgentError,
)
from .processes import ManagedProcess, active_processes, shutdown_all, terminate_group
from .provider import AgentProvider, ArtifactLayout, BridgeInstallResult, ConventionProvider
from .providers import ClaudeCodeProvider, CodexProvider
from .registry import AgentRegistry, for_surface, get, register, registry, resolve
from .registry import _install_builtins as _install
from .sinks import ArtifactSink, DirectorySink, MemorySink, ZipSink
from .surfaces import ConfigScope, Surface
from .terminal import PTY_SUPPORTED, PtySession, Utf8StreamDecoder

__version__ = "0.1.0"

_install()

__all__ = [
    "__version__",
    # surfaces
    "Surface",
    "ConfigScope",
    # artifacts
    "Artifact",
    "ArtifactKind",
    "ArtifactBundle",
    "PlacedArtifact",
    "EmitResult",
    "McpServer",
    # sinks
    "ArtifactSink",
    "DirectorySink",
    "ZipSink",
    "MemorySink",
    # providers
    "AgentProvider",
    "ConventionProvider",
    "ArtifactLayout",
    "BridgeInstallResult",
    "ClaudeCodeProvider",
    "CodexProvider",
    # registry
    "AgentRegistry",
    "registry",
    "register",
    "get",
    "for_surface",
    "resolve",
    # detection
    "AgentAvailability",
    "DetectionCache",
    # terminal
    "PtySession",
    "Utf8StreamDecoder",
    "PTY_SUPPORTED",
    # processes
    "ManagedProcess",
    "active_processes",
    "shutdown_all",
    "terminate_group",
    # errors
    "CliAgentsError",
    "UnknownAgentError",
    "AgentNotInstalledError",
    "SurfaceNotSupportedError",
    "NoAgentAvailableError",
    "AmbiguousAgentError",
    "BridgeInstallError",
]
