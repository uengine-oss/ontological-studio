"""The three surfaces an agent can plug into.

A provider declares which of these it supports; every host-side selector
(terminal picker, project-setup target list, bridge install target) filters
the registry by surface rather than hard-coding agent ids.
"""

from __future__ import annotations

from enum import Enum

__all__ = ["Surface", "ConfigScope"]


class Surface(str, Enum):
    #: Runs as an interactive CLI session in a PTY.
    TERMINAL = "terminal"
    #: Reads project instruction/skill/command files written to the repo.
    ARTIFACTS = "artifacts"
    #: Can be wired to an MCP server + an invokable command.
    BRIDGE = "bridge"
    #: Runs headless: takes a prompt, emits machine-readable events, exits.
    #: Distinct from TERMINAL because an agent can be great at one and have no
    #: story for the other — a picker for "delegate this job" must not offer
    #: an agent that only knows how to hold a conversation with a human.
    EXEC = "exec"


class ConfigScope(str, Enum):
    """Where a bridge registration ended up.

    Agents differ here — Claude Code keeps MCP servers in a per-project
    ``.mcp.json`` while Codex keeps them in the user-global
    ``$CODEX_HOME/config.toml``. Callers surface this to the user so they know
    whether the wiring applies to one project or to their whole machine.
    """

    PROJECT = "project"
    USER_GLOBAL = "user_global"
