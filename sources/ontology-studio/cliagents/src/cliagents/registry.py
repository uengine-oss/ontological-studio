"""The factory: one place agents are registered, every surface reads from it.

``registry.for_surface(Surface.TERMINAL)`` drives the terminal picker,
``for_surface(Surface.ARTIFACTS)`` the project-setup target list, and so on —
so registering a provider once exposes it everywhere it declared support,
with no per-surface edits.
"""

from __future__ import annotations

from .detection import AgentAvailability
from .errors import AmbiguousAgentError, NoAgentAvailableError, UnknownAgentError
from .provider import AgentProvider
from .surfaces import Surface

__all__ = ["AgentRegistry", "registry", "register", "get", "for_surface", "resolve"]


class AgentRegistry:
    """An ordered collection of providers, keyed by id.

    Order is registration order, which is also the order surfaces display
    them in — so the built-in agents lead and locally registered ones follow.
    """

    def __init__(self) -> None:
        self._providers: dict[str, AgentProvider] = {}

    # -- registration ----------------------------------------------------

    def register(self, provider: AgentProvider, *, replace: bool = False) -> AgentProvider:
        if not provider.id:
            raise ValueError("provider.id must be set")
        if provider.id in self._providers and not replace:
            raise ValueError(
                f"agent {provider.id!r} is already registered — pass replace=True to override"
            )
        self._providers[provider.id] = provider
        return provider

    def unregister(self, agent_id: str) -> None:
        self._providers.pop(agent_id, None)

    # -- lookup ----------------------------------------------------------

    def get(self, agent_id: str) -> AgentProvider:
        try:
            return self._providers[agent_id]
        except KeyError:
            raise UnknownAgentError(agent_id, list(self._providers)) from None

    def __contains__(self, agent_id: object) -> bool:
        return agent_id in self._providers

    def all(self) -> list[AgentProvider]:
        return list(self._providers.values())

    def ids(self) -> list[str]:
        return list(self._providers)

    def for_surface(self, surface: Surface) -> list[AgentProvider]:
        return [p for p in self._providers.values() if p.supports(surface)]

    # -- detection -------------------------------------------------------

    def availability(
        self, surface: Surface | None = None, *, refresh: bool = False
    ) -> list[AgentAvailability]:
        """Detection results for every agent (optionally one surface only).

        This is what a picker UI renders: installed agents selectable, the
        rest shown with their install hint rather than hidden.
        """
        providers = self.for_surface(surface) if surface else self.all()
        return [p.detect(refresh=refresh) for p in providers]

    def installed(self, surface: Surface, *, refresh: bool = False) -> list[AgentProvider]:
        return [p for p in self.for_surface(surface) if p.detect(refresh=refresh).installed]

    # -- selection -------------------------------------------------------

    def resolve(
        self,
        agent_id: str | None = None,
        *,
        surface: Surface,
        fallback: str | None = None,
        require_installed: bool | None = None,
        refresh: bool = False,
    ) -> AgentProvider:
        """Pick the provider to use for ``surface``.

        Resolution order: explicit ``agent_id`` → ``fallback`` → the single
        installed candidate. With several candidates and no preference this
        raises rather than guessing.

        ``require_installed`` defaults to True for the terminal surface (you
        cannot run what isn't there) and False elsewhere (artifacts for an
        agent you haven't installed yet are perfectly useful).
        """
        if require_installed is None:
            require_installed = surface is Surface.TERMINAL

        chosen_id = agent_id or fallback
        if chosen_id:
            provider = self.get(chosen_id)
            provider.require(surface)
            if require_installed and not provider.detect(refresh=refresh).installed:
                # Surface the install hint via the provider's own error.
                provider.resolve_executable(refresh=refresh)  # type: ignore[attr-defined]
            return provider

        candidates = self.for_surface(surface)
        if require_installed:
            candidates = [p for p in candidates if p.detect(refresh=refresh).installed]
        if not candidates:
            raise NoAgentAvailableError(
                surface.value,
                {p.id: p.install_hint for p in self.for_surface(surface)},
            )
        if len(candidates) > 1:
            raise AmbiguousAgentError(surface.value, [p.id for p in candidates])
        return candidates[0]


#: Process-wide registry, pre-populated with the built-in providers.
registry = AgentRegistry()


def register(provider: AgentProvider, *, replace: bool = False) -> AgentProvider:
    """Register into the default registry."""
    return registry.register(provider, replace=replace)


def get(agent_id: str) -> AgentProvider:
    return registry.get(agent_id)


def for_surface(surface: Surface) -> list[AgentProvider]:
    return registry.for_surface(surface)


def resolve(agent_id: str | None = None, **kwargs) -> AgentProvider:
    return registry.resolve(agent_id, **kwargs)


def _install_builtins() -> None:
    """Register the agents shipped with this package."""
    from .providers.claude_code import ClaudeCodeProvider
    from .providers.codex import CodexProvider

    for provider_cls in (ClaudeCodeProvider, CodexProvider):
        registry.register(provider_cls(), replace=True)
