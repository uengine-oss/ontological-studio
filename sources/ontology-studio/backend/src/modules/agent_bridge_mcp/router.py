"""Mount the agent-bridge MCP servers onto the main FastAPI app.

Mounted in-process rather than run as a separate service: the tools it exposes
are the backend's own functions, so a second process would just be a proxy with
its own copy of every setting.
"""

from __future__ import annotations

from contextlib import AsyncExitStack, asynccontextmanager

from .server import MOUNT_PREFIX, build_server

#: Modes an external agent can be driven in, each on its own endpoint.
_MODES = ("build", "answer", "answer_nods", "brief_draft", "dashboard", "act")

_servers: dict[str, object] = {}


def endpoint_path(mode: str) -> str:
    """Repo-wide canonical URL path for ``mode``'s bridge endpoint."""

    return f"{MOUNT_PREFIX}/{mode}"


def mount(app) -> list[str]:
    """Mount one MCP endpoint per agent mode. Returns the paths mounted."""

    mounted: list[str] = []
    for mode in _MODES:
        server = build_server(mode)
        _servers[mode] = server
        app.mount(endpoint_path(mode), server.streamable_http_app())
        mounted.append(endpoint_path(mode))
    return mounted


@asynccontextmanager
async def lifespan():
    """Run the session managers of every mounted server.

    FastAPI does not propagate a mounted sub-app's lifespan, and a streamable
    HTTP session manager that never started rejects every request — so the host
    app has to enter these itself.
    """

    async with AsyncExitStack() as stack:
        for server in _servers.values():
            await stack.enter_async_context(server.session_manager.run())
        yield
