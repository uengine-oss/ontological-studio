"""The library's promise: install it and nothing else comes with it.

That promise is load-bearing — hosts drop this package into an existing app and
expect no version fights — and it is exactly the kind of promise that erodes
one convenient import at a time. So it is checked mechanically rather than by
review: every module under ``src/cliagents`` may import the standard library
and its own siblings, nothing more.

Hosts that use this library are out of scope, of course — they have real
dependency trees. This is only about what ``pip install cliagents`` drags in.
"""

from __future__ import annotations

import ast
import pathlib
import sys

import cliagents

LIBRARY_ROOT = pathlib.Path(cliagents.__file__).parent

#: Modules that ship with CPython. ``sys.stdlib_module_names`` is exact and
#: version-aware, which beats maintaining a hand-written allowlist that would
#: quietly rot.
STDLIB = sys.stdlib_module_names


def _modules() -> list[pathlib.Path]:
    return sorted(LIBRARY_ROOT.rglob("*.py"))


def _top_level_imports(source: str) -> set[str]:
    """Absolute top-level module names imported by ``source``.

    Relative imports (``from .errors import …``) are the library talking to
    itself and are not dependencies.
    """
    found: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative — same package
                continue
            if node.module:
                found.add(node.module.split(".")[0])
    return found


def test_the_library_imports_nothing_outside_the_standard_library():
    offenders: dict[str, set[str]] = {}
    for path in _modules():
        external = {
            name
            for name in _top_level_imports(path.read_text(encoding="utf-8"))
            if name not in STDLIB and name != "cliagents"
        }
        if external:
            offenders[str(path.relative_to(LIBRARY_ROOT))] = external

    assert not offenders, (
        "cliagents must stay dependency-free, but these modules import third-party "
        f"packages: {offenders}. A host that needs it can depend on it itself."
    )


def test_the_check_would_actually_catch_a_dependency():
    """A guard nobody has seen fail is a guard nobody should trust."""
    assert _top_level_imports("import requests") == {"requests"}
    assert _top_level_imports("from .errors import CliAgentsError") == set()
