"""Where emitted artifacts go.

Two destinations cover the real cases: write straight into a project
directory, or stream into a zip the user downloads. Both share one protocol so
a provider's placement logic is written once.
"""

from __future__ import annotations

import os
import tempfile
import zipfile
from pathlib import Path
from typing import Protocol, runtime_checkable

__all__ = ["ArtifactSink", "DirectorySink", "ZipSink", "MemorySink"]


@runtime_checkable
class ArtifactSink(Protocol):
    """Accepts ``(repo-relative path, text)`` pairs."""

    def write(self, path: str, content: str) -> None: ...


class DirectorySink:
    """Write files under ``root``, creating parent directories as needed.

    Paths are resolved and checked against ``root`` so a malformed relative
    path can never escape the target project.
    """

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root).expanduser().resolve()
        self.written: list[str] = []

    def write(self, path: str, content: str) -> None:
        target = (self.root / path).resolve()
        if not target.is_relative_to(self.root):
            raise ValueError(f"artifact path escapes the project root: {path!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        # Atomic-ish replace so a crash mid-write never leaves a half file.
        fd, tmp = tempfile.mkstemp(dir=str(target.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
            os.replace(tmp, target)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        self.written.append(path)


class ZipSink:
    """Write into an already-open :class:`zipfile.ZipFile`."""

    def __init__(self, zip_file: zipfile.ZipFile) -> None:
        self.zip_file = zip_file
        self.written: list[str] = []

    def write(self, path: str, content: str) -> None:
        self.zip_file.writestr(path, content)
        self.written.append(path)


class MemorySink:
    """Collect ``{path: content}`` — used by tests and by preview endpoints
    that need the planned file list without touching disk."""

    def __init__(self) -> None:
        self.files: dict[str, str] = {}

    def write(self, path: str, content: str) -> None:
        self.files[path] = content

    @property
    def written(self) -> list[str]:
        return list(self.files)
