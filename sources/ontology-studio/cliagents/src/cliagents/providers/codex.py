"""OpenAI Codex CLI — https://developers.openai.com/codex

Conventions differ from Claude Code in three ways that matter:

* the instruction file is ``AGENTS.md``;
* skills, commands and role definitions all land in
  ``.agents/skills/<name>/SKILL.md`` (a directory per skill, with required
  ``name``/``description`` frontmatter) — Codex has no separate "commands" or
  "subagents" namespace, and custom prompts are deprecated in favour of skills;
* MCP servers live in the **user-global** ``$CODEX_HOME/config.toml``, not in
  the project. We register them through ``codex mcp add`` rather than
  hand-editing TOML, which keeps the write idempotent and leaves the user's
  other config (including comments) untouched.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from ..artifacts import Artifact, ArtifactKind, McpServer
from ..errors import AgentNotInstalledError, BridgeInstallError
from ..provider import ArtifactLayout, BridgeInstallResult, ConventionProvider
from ..surfaces import ConfigScope, Surface

__all__ = ["CodexProvider"]

_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\n(?P<body>.*?)\n---[ \t]*\n", re.DOTALL)


def _has_key(frontmatter: str, key: str) -> bool:
    return any(re.match(rf"{key}\s*:", line) for line in frontmatter.splitlines())


class CodexProvider(ConventionProvider):
    id = "codex"
    display_name = "Codex"
    executable = "codex"
    surfaces = frozenset({Surface.TERMINAL, Surface.ARTIFACTS, Surface.BRIDGE})
    install_hint = "Install with: npm install -g @openai/codex  (then run: codex login)"

    _SKILL_PATH = ".agents/skills/{name}/SKILL.md"
    layout = ArtifactLayout(
        constitution_filename="AGENTS.md",
        skill_path=_SKILL_PATH,
        # Codex folds commands and role definitions into skills.
        command_path=_SKILL_PATH,
        role_agent_path=_SKILL_PATH,
    )

    mcp_scope = ConfigScope.USER_GLOBAL

    # -- terminal --------------------------------------------------------

    def launch_argv(self, workdir: str | None = None) -> list[str]:
        self.resolve_executable()
        argv = [self.executable]
        if workdir:
            # Codex takes the working root explicitly, so the argv is valid
            # even for a host that does not chdir the child itself.
            argv += ["--cd", os.path.abspath(os.path.expanduser(workdir))]
        return argv

    # -- artifacts -------------------------------------------------------

    def render(self, artifact: Artifact) -> str:
        """Ensure ``SKILL.md`` files carry the frontmatter Codex requires.

        Codex needs both ``name`` and ``description``. Content authored for
        another agent often arrives with partial frontmatter — a Claude Code
        command file, for instance, declares ``description`` but no ``name``
        — so missing keys are filled in rather than the block being accepted
        wholesale or clobbered.
        """
        if artifact.kind in (ArtifactKind.CONSTITUTION, ArtifactKind.DOC):
            return artifact.content

        description = (
            artifact.description or _first_meaningful_line(artifact.content) or artifact.name
        )
        match = _FRONTMATTER_RE.match(artifact.content)
        if match is None:
            return (
                "---\n"
                f"name: {artifact.name}\n"
                f"description: {_escape_yaml(description)}\n"
                "---\n\n"
                f"{artifact.content}"
            )

        existing = match.group("body")
        missing: list[str] = []
        if not _has_key(existing, "name"):
            missing.append(f"name: {artifact.name}")
        if not _has_key(existing, "description"):
            missing.append(f"description: {_escape_yaml(description)}")
        if not missing:
            return artifact.content
        # Prepend the missing keys so they read first, keeping the author's
        # own entries and their order intact.
        return (
            "---\n"
            + "\n".join(missing)
            + "\n"
            + existing
            + "\n---\n"
            + artifact.content[match.end() :]
        )

    # -- bridge ----------------------------------------------------------

    def install_bridge(
        self,
        project_home: str,
        command: Artifact,
        mcp_servers: list[McpServer] | None = None,
        *,
        runner=subprocess.run,
    ) -> BridgeInstallResult:
        """Install the command as a project skill and register MCP servers.

        ``runner`` is injectable so callers (and tests) can supply their own
        subprocess policy.
        """
        self.require(Surface.BRIDGE)
        home = Path(project_home).expanduser()
        if not home.is_dir():
            raise ValueError("project_home_not_a_directory")

        # --- command → project-scoped skill (idempotent overwrite) ---
        rel = self._SKILL_PATH.format(name=command.name)
        command_path = home / rel
        command_path.parent.mkdir(parents=True, exist_ok=True)
        newly_installed = not command_path.exists()
        command_path.write_text(self.render(command), encoding="utf-8")

        # --- MCP servers → $CODEX_HOME/config.toml via the codex CLI ---
        registered_new = False
        names: list[str] = []
        if mcp_servers:
            if not self._cache.which(self.executable):
                raise AgentNotInstalledError(self.id, self.executable, self.install_hint)
            for server in mcp_servers:
                registered_new |= self._register_mcp_server(server, runner=runner)
                names.append(server.name)

        return BridgeInstallResult(
            agent_id=self.id,
            command_path=str(command_path),
            invocation=f"/{command.name}",
            command_installed=newly_installed,
            mcp_config_path=str(self.codex_home() / "config.toml") if mcp_servers else None,
            mcp_registered=registered_new,
            scope=self.mcp_scope,
            servers=names,
        )

    @staticmethod
    def codex_home() -> Path:
        return Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))

    def _register_mcp_server(self, server: McpServer, *, runner) -> bool:
        """Return True when the server was newly added (vs. updated).

        ``codex mcp add`` overwrites an existing entry of the same name and
        leaves every other section of ``config.toml`` intact, so re-running is
        safe; we only probe first to report accurately.
        """
        existed = (
            runner(
                [self.executable, "mcp", "get", server.name],
                capture_output=True,
                text=True,
            ).returncode
            == 0
        )
        argv = [self.executable, "mcp", "add", server.name]
        for key, value in server.env.items():
            argv += ["--env", f"{key}={value}"]
        argv += ["--", server.command, *server.args]

        completed = runner(argv, capture_output=True, text=True)
        if completed.returncode != 0:
            raise BridgeInstallError(
                f"`codex mcp add {server.name}` failed "
                f"(exit {completed.returncode}): {(completed.stderr or '').strip()}"
            )
        return not existed


def _first_meaningful_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip().lstrip("#").strip()
        if stripped:
            return stripped
    return ""


def _escape_yaml(value: str) -> str:
    """Keep a one-line description safe as an unquoted YAML scalar."""
    flat = " ".join(value.split())
    if flat and (flat[0] in "&*?|->%@`{[!#" or ": " in flat or flat.endswith(":")):
        return '"' + flat.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return flat
