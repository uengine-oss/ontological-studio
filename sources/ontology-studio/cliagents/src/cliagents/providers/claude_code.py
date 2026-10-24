"""Claude Code — https://claude.com/claude-code

Conventions: ``CLAUDE.md`` at the project root, ``.claude/skills``,
``.claude/commands``, ``.claude/agents``, and a project-scoped ``.mcp.json``.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..artifacts import Artifact, McpServer
from ..provider import ArtifactLayout, BridgeInstallResult, ConventionProvider
from ..surfaces import ConfigScope, Surface

__all__ = ["ClaudeCodeProvider"]


class ClaudeCodeProvider(ConventionProvider):
    id = "claude-code"
    display_name = "Claude Code"
    executable = "claude"
    surfaces = frozenset({Surface.TERMINAL, Surface.ARTIFACTS, Surface.BRIDGE})
    install_hint = "Install with: npm install -g @anthropic-ai/claude-code"

    layout = ArtifactLayout(
        constitution_filename="CLAUDE.md",
        # A folder, not a flat file: Claude Code discovers skills as
        # `<name>/SKILL.md`, and only a folder can carry the reference material
        # a skill body defers to.
        skill_path=".claude/skills/{name}/SKILL.md",
        command_path=".claude/commands/{name}.md",
        role_agent_path=".claude/agents/{name}.md",
    )

    #: Claude Code reads MCP servers from a per-project file, so wiring one
    #: project never affects another.
    mcp_config_filename = ".mcp.json"
    mcp_scope = ConfigScope.PROJECT

    def install_bridge(
        self,
        project_home: str,
        command: Artifact,
        mcp_servers: list[McpServer] | None = None,
    ) -> BridgeInstallResult:
        self.require(Surface.BRIDGE)
        home = Path(project_home).expanduser()
        if not home.is_dir():
            raise ValueError("project_home_not_a_directory")

        # --- slash command (idempotent overwrite) ---
        rel = self.layout.command_path.format(name=command.name)
        command_path = home / rel
        command_path.parent.mkdir(parents=True, exist_ok=True)
        newly_installed = not command_path.exists()
        command_path.write_text(self.render(command), encoding="utf-8")

        # --- .mcp.json (idempotent merge, unrelated servers preserved) ---
        mcp_path = home / self.mcp_config_filename
        registered_new = False
        names: list[str] = []
        if mcp_servers:
            config: dict = {}
            if mcp_path.exists():
                try:
                    config = json.loads(mcp_path.read_text(encoding="utf-8")) or {}
                except json.JSONDecodeError:
                    # A corrupt file must not abort the install; we rebuild it
                    # rather than propagate a parse error to the user.
                    config = {}
            servers = config.get("mcpServers")
            if not isinstance(servers, dict):
                servers = {}
            for server in mcp_servers:
                if server.name not in servers:
                    registered_new = True
                entry: dict = {"command": server.command, "args": list(server.args)}
                if server.env:
                    entry["env"] = dict(server.env)
                servers[server.name] = entry
                names.append(server.name)
            config["mcpServers"] = servers
            mcp_path.write_text(
                json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
            )

        return BridgeInstallResult(
            agent_id=self.id,
            command_path=str(command_path),
            invocation=f"/{command.name}",
            command_installed=newly_installed,
            mcp_config_path=str(mcp_path) if mcp_servers else None,
            mcp_registered=registered_new,
            scope=self.mcp_scope,
            servers=names,
        )
