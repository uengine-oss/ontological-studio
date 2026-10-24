"""Is this agent's CLI actually on the machine?

Detection is PATH-based (``shutil.which``) and cached with a TTL, because the
terminal picker asks for it on every workspace open. The cache is explicitly
bustable so a user who just installed an agent can re-check without
restarting the host application.
"""

from __future__ import annotations

import shutil
import time
from dataclasses import dataclass

__all__ = ["AgentAvailability", "DetectionCache", "default_cache"]


@dataclass(frozen=True)
class AgentAvailability:
    """One detection result."""

    agent_id: str
    display_name: str
    installed: bool
    #: Absolute path to the resolved executable, when found.
    executable_path: str | None
    #: Unix timestamp of the probe that produced this result.
    detected_at: float
    #: Shown to the user when ``installed`` is False.
    install_hint: str = ""
    #: False for agents that have no runnable CLI at all (e.g. editor-only
    #: targets). Such agents are never "not installed" — they are N/A.
    runnable: bool = True


class DetectionCache:
    """TTL cache over ``shutil.which`` lookups.

    ``ttl_seconds=0`` disables caching entirely, which is what tests want.
    """

    def __init__(self, ttl_seconds: float = 30.0) -> None:
        self.ttl_seconds = ttl_seconds
        self._entries: dict[str, tuple[float, str | None]] = {}

    def which(self, executable: str, *, refresh: bool = False) -> str | None:
        now = time.time()
        if not refresh and self.ttl_seconds > 0:
            hit = self._entries.get(executable)
            if hit is not None and (now - hit[0]) < self.ttl_seconds:
                return hit[1]
        resolved = shutil.which(executable)
        self._entries[executable] = (now, resolved)
        return resolved

    def invalidate(self, executable: str | None = None) -> None:
        """Drop one entry, or the whole cache when ``executable`` is None."""
        if executable is None:
            self._entries.clear()
        else:
            self._entries.pop(executable, None)


#: Process-wide cache used by providers that aren't given one explicitly.
default_cache = DetectionCache()
