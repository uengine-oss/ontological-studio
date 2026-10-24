"""Skill packages: the single source for what an agent is told to do.

A skill is a folder — `SKILL.md` with YAML frontmatter, plus reference material
the body points at. That is the `agentskills.io` layout, which Claude Code,
Codex, and the in-process `deepagents` runtime all already understand, so the
same folder serves the studio at runtime *and* a user who copies it into their
own `~/.claude/skills/`.

Both agent backends reach skills through here and nowhere else. When the two
paths read different files, a fix on one side silently fails to reach the other
— which is exactly what happened before this module existed, where the CLI path
imported `service.load_skill` and the prompt's other half was assembled in
Python.

This module deliberately depends on nothing but the standard library and PyYAML.
The `cliagents` backend must stay free of langchain (spec 004 FR-030), and
importing `service` to read a skill put that guarantee one stray import away
from breaking.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

__all__ = [
    "SKILLS_ROOT",
    "SkillPackage",
    "SkillLoadError",
    "list_skills",
    "load_skill",
    "environment_binding_block",
]

#: `<ontology-studio>/skills` — five parents up from
#: `backend/src/modules/agent_session/skill_registry.py`.
SKILLS_ROOT = Path(__file__).resolve().parents[4] / "skills"

#: Per the Agent Skills specification.
_MAX_NAME = 64
_MAX_DESCRIPTION = 1024
_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

#: Distribution artifacts. They belong to the folder but not to the runtime —
#: syncing them into a sandbox would ship install metadata to the agent.
_NON_RUNTIME = {".mcp.json"}
_NON_RUNTIME_DIRS = {".claude-plugin"}

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.DOTALL)


class SkillLoadError(Exception):
    """A skill folder violates the package contract.

    Raised rather than skipped: a silently dropped skill leaves the system
    running with one fewer capability and nobody knowing which.
    """


@dataclass(frozen=True)
class SkillPackage:
    name: str
    description: str
    version: str
    #: Instructions with the frontmatter stripped. This is the system prompt.
    body: str
    #: Remaining frontmatter (compatibility, allowed-tools, license…).
    metadata: dict[str, str]
    path: Path
    #: Folder-relative path -> content, for every runtime file including
    #: `SKILL.md`. Sync and emit both work from this.
    files: dict[str, str] = field(default_factory=dict)

    @property
    def references(self) -> dict[str, str]:
        return {k: v for k, v in self.files.items() if k != "SKILL.md"}


def _split_frontmatter(text: str, where: str) -> tuple[dict, str]:
    match = _FRONTMATTER_RE.match(text)
    if not match:
        raise SkillLoadError(f"{where}: SKILL.md 에 YAML 프론트매터가 없습니다")
    try:
        parsed = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        raise SkillLoadError(f"{where}: 프론트매터 파싱 실패 — {exc}") from exc
    if not isinstance(parsed, dict):
        raise SkillLoadError(f"{where}: 프론트매터가 키-값 매핑이 아닙니다")
    return parsed, text[match.end():]


def _validate_name(name: object, folder: str, where: str) -> str:
    if not isinstance(name, str) or not name:
        raise SkillLoadError(f"{where}: name 누락")
    if len(name) > _MAX_NAME:
        raise SkillLoadError(f"{where}: name '{name}' 이 {_MAX_NAME}자를 넘습니다")
    if not _NAME_RE.match(name):
        raise SkillLoadError(
            f"{where}: name '{name}' 이 규격 위반 — 소문자·숫자·하이픈만 쓰고 "
            "'-' 로 시작/끝날 수 없으며 '--' 를 포함할 수 없습니다"
        )
    if name != folder:
        raise SkillLoadError(
            f"{where}: name '{name}' 이 폴더 이름 '{folder}' 와 다릅니다"
        )
    return name


def _read_runtime_files(folder: Path) -> dict[str, str]:
    files: dict[str, str] = {}
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(folder)
        if rel.parts[0] in _NON_RUNTIME_DIRS or rel.as_posix() in _NON_RUNTIME:
            continue
        try:
            files[rel.as_posix()] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            # Binary assets are legal in a skill folder but nothing here reads
            # them; carrying them as text would corrupt them.
            continue
    return files


def _load_folder(folder: Path) -> SkillPackage:
    where = f"skills/{folder.name}"
    skill_md = folder / "SKILL.md"
    if not skill_md.is_file():
        raise SkillLoadError(f"{where}: SKILL.md 없음")

    raw = skill_md.read_text(encoding="utf-8")
    meta, body = _split_frontmatter(raw, where)

    name = _validate_name(meta.get("name"), folder.name, where)

    description = meta.get("description")
    if not isinstance(description, str) or not description.strip():
        raise SkillLoadError(f"{where}: description 누락")
    if len(description) > _MAX_DESCRIPTION:
        raise SkillLoadError(
            f"{where}: description 이 {_MAX_DESCRIPTION}자를 넘습니다 "
            f"({len(description)}자)"
        )

    version = meta.get("version")
    if version is None or not str(version).strip():
        raise SkillLoadError(f"{where}: version 누락")

    if not body.strip():
        raise SkillLoadError(f"{where}: 본문 없음")

    rest = {
        k: v for k, v in meta.items()
        if k not in {"name", "description", "version"}
    }

    return SkillPackage(
        name=name,
        description=description.strip(),
        version=str(version).strip(),
        body=body.strip(),
        metadata=rest,
        path=folder,
        files=_read_runtime_files(folder),
    )


def list_skills(root: Path | None = None) -> list[SkillPackage]:
    """Every skill under `root`, by name.

    The list comes from scanning the directory. Hardcoding names would mean
    editing code to add a skill, and that list would become a second source of
    truth about which skills exist.
    """

    base = root or SKILLS_ROOT
    if not base.is_dir():
        return []
    found = []
    for folder in sorted(base.iterdir()):
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        if not (folder / "SKILL.md").is_file():
            # A folder without SKILL.md is not a malformed skill, it is not a
            # skill — `references/` fixtures and the like live here too.
            continue
        found.append(_load_folder(folder))
    return found


def load_skill(name: str, root: Path | None = None) -> SkillPackage:
    base = root or SKILLS_ROOT
    folder = base / name
    if not folder.is_dir():
        raise SkillLoadError(f"skills/{name}: 폴더가 없습니다 (찾은 위치: {base})")
    return _load_folder(folder)


def environment_binding_block(
    skill_dir: str, uploads: str, output: str
) -> str:
    """Where this run's directories actually are.

    Values only. The moment an explanatory sentence lands here it becomes a
    second place that tells the agent what to do, and the skill stops being the
    single source.
    """

    return (
        "[환경]\n"
        f"스킬 폴더: {skill_dir}\n"
        f"업로드: {uploads}\n"
        f"출력: {output}"
    )
