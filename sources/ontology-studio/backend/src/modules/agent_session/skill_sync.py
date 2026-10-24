"""Put a skill's folder where the agent's file tools can reach it.

The in-process agent reads files through the sandbox (`sandbox_read`,
`execute`), so a skill folder sitting on the host is invisible to it under the
Docker backend. Progressive disclosure only works if the reference material the
body points at is actually readable — otherwise one backend follows the detailed
parser rules and the other doesn't, which is the divergence this whole feature
exists to prevent.

Copying into `.skills/` rather than alongside `uploads/` keeps skill files out
of the file panel, which lists the user's own uploads and outputs.
"""

from __future__ import annotations

from .skill_registry import SkillPackage

__all__ = ["SKILLS_SUBDIR", "sync_to_sandbox"]

#: Dot-prefixed: this is machinery, not the user's workspace.
SKILLS_SUBDIR = ".skills"


def sync_to_sandbox(pkg: SkillPackage, backend, workdir: str = "/workspace") -> str:
    """Write `pkg`'s runtime files under `<workdir>/.skills/<name>/`.

    Returns the skill folder path as the agent will see it. Idempotent: a file
    whose content already matches is left alone, so repeated session setup does
    not rewrite the tree.
    """

    root = f"{workdir.rstrip('/')}/{SKILLS_SUBDIR}/{pkg.name}"
    for rel, content in pkg.files.items():
        target = f"{root}/{rel}"
        if _already_current(backend, target, content):
            continue
        backend.write(target, content)
    return root


def _already_current(backend, path: str, content: str) -> bool:
    try:
        existing = backend.read(path)
    except Exception:
        # Missing file, unreadable path, backend hiccup — all mean "write it".
        return False
    current = getattr(existing, "file_data", None)
    return current == content
