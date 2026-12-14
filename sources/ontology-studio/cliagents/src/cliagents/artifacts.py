"""Logical project artifacts, independent of any one agent's file layout.

The host application renders *content* and names it by role — "this is the
project constitution", "this is a skill called ddd-principles". The provider
decides *where* that lands: ``CLAUDE.md`` vs ``AGENTS.md``,
``.claude/skills/x.md`` vs ``.agents/skills/x/SKILL.md``.

That split is the whole point: adding an agent never touches the code that
writes the content.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

__all__ = [
    "ArtifactKind",
    "Artifact",
    "ArtifactBundle",
    "McpServer",
    "PlacedArtifact",
    "EmitResult",
]


class ArtifactKind(str, Enum):
    #: The always-on project instruction file (CLAUDE.md / AGENTS.md / .cursorrules).
    CONSTITUTION = "constitution"
    #: Reusable guidance the agent loads on demand.
    SKILL = "skill"
    #: An explicitly invokable command / prompt.
    COMMAND = "command"
    #: A role definition ("subagent" in Claude Code terms).
    ROLE_AGENT = "role_agent"
    #: Agent-neutral file written verbatim at ``name`` (PRD.md, specs/**, README.md…).
    DOC = "doc"


@dataclass(frozen=True)
class Artifact:
    """One rendered file, named by role rather than by path.

    ``name`` is a logical, extension-less identifier for every kind except
    :attr:`ArtifactKind.DOC`, where it is the literal repo-relative path.
    :attr:`ArtifactKind.CONSTITUTION` ignores ``name`` entirely.
    """

    kind: ArtifactKind
    name: str
    content: str
    #: One-line summary. Agents whose format requires frontmatter (Codex
    #: ``SKILL.md``) get it filled in from here; formats that don't need it
    #: ignore it.
    description: str = ""
    #: Supporting files, keyed by path relative to the artifact's own folder
    #: (``references/parsing.md``). A skill whose body defers detail to
    #: reference material is only complete if that material travels with it, so
    #: providers place these alongside the main file rather than dropping them.
    #: Ignored by layouts that put the artifact at a bare path with no folder
    #: of its own.
    files: dict[str, str] = field(default_factory=dict)
    #: Provider-neutral capability data used when rendering native subagents.
    #: Hosts may attach ``skills`` and ``mcp_servers``; ordinary artifacts keep
    #: this empty and preserve the original rendering contract.
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class McpServer:
    """A stdio MCP server to register with the agent."""

    name: str
    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)


@dataclass
class ArtifactBundle:
    """An ordered set of artifacts to hand to a provider.

    The ``add_*`` helpers exist so callers read as a description of the
    package rather than as enum plumbing.
    """

    artifacts: list[Artifact] = field(default_factory=list)

    # -- builders ---------------------------------------------------------

    def add(
        self,
        kind: ArtifactKind,
        name: str,
        content: str,
        description: str = "",
        files: dict[str, str] | None = None,
        metadata: dict[str, object] | None = None,
    ) -> "ArtifactBundle":
        self.artifacts.append(
            Artifact(
                kind=kind,
                name=name,
                content=content,
                description=description,
                files=dict(files or {}),
                metadata=dict(metadata or {}),
            )
        )
        return self

    def add_constitution(self, content: str) -> "ArtifactBundle":
        return self.add(ArtifactKind.CONSTITUTION, "constitution", content)

    def add_skill(
        self,
        name: str,
        content: str,
        description: str = "",
        files: dict[str, str] | None = None,
    ) -> "ArtifactBundle":
        return self.add(ArtifactKind.SKILL, name, content, description, files)

    def add_command(self, name: str, content: str, description: str = "") -> "ArtifactBundle":
        return self.add(ArtifactKind.COMMAND, name, content, description)

    def add_role_agent(
        self,
        name: str,
        content: str,
        description: str = "",
        metadata: dict[str, object] | None = None,
    ) -> "ArtifactBundle":
        return self.add(
            ArtifactKind.ROLE_AGENT,
            name,
            content,
            description,
            metadata=metadata,
        )

    def add_doc(self, path: str, content: str) -> "ArtifactBundle":
        return self.add(ArtifactKind.DOC, path, content)

    # -- queries ----------------------------------------------------------

    def of_kind(self, kind: ArtifactKind) -> list[Artifact]:
        return [a for a in self.artifacts if a.kind == kind]

    @property
    def constitution(self) -> Artifact | None:
        found = self.of_kind(ArtifactKind.CONSTITUTION)
        return found[0] if found else None

    def __len__(self) -> int:  # pragma: no cover - trivial
        return len(self.artifacts)


@dataclass(frozen=True)
class PlacedArtifact:
    """An artifact after the provider resolved its repo-relative path."""

    artifact: Artifact
    path: str
    #: Resolved locations for :attr:`Artifact.files`, keyed by the same
    #: artifact-relative path. Empty when the layout gives this artifact no
    #: folder to put companions in.
    companions: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class EmitResult:
    """What :meth:`AgentProvider.emit` wrote."""

    agent_id: str
    placed: list[PlacedArtifact]
    #: Artifacts dropped because the provider has no place for that kind.
    skipped: list[Artifact] = field(default_factory=list)
    #: Supporting files dropped because the layout has no folder for them.
    #: Reported rather than silently lost — a skill missing its references
    #: still runs, just worse.
    skipped_files: list[str] = field(default_factory=list)

    @property
    def paths(self) -> list[str]:
        out: list[str] = []
        for placed in self.placed:
            out.append(placed.path)
            out.extend(sorted(placed.companions.values()))
        return out
