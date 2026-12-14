"""Same logical bundle, different on-disk conventions per agent."""

from __future__ import annotations

import io
import zipfile

import pytest

from cliagents import (
    ArtifactBundle,
    ArtifactKind,
    ClaudeCodeProvider,
    CodexProvider,
    DirectorySink,
    MemorySink,
    Surface,
    SurfaceNotSupportedError,
    ZipSink,
)
from cliagents.provider import ArtifactLayout, ConventionProvider


def _bundle() -> ArtifactBundle:
    return (
        ArtifactBundle()
        .add_constitution("# Project constitution\n")
        .add_skill("ddd-principles", "# DDD principles\n", description="Apply DDD tactics")
        .add_command("implement-ddd-bc", "Implement a bounded context.\n")
        .add_role_agent("ddd-specialist", "You are a DDD specialist.\n")
        .add_doc("PRD.md", "# PRD\n")
        .add_doc("specs/context-map.md", "# Context map\n")
    )


def test_claude_code_layout():
    sink = MemorySink()
    ClaudeCodeProvider().emit(_bundle(), sink)
    assert set(sink.files) == {
        "CLAUDE.md",
        ".claude/skills/ddd-principles/SKILL.md",
        ".claude/commands/implement-ddd-bc.md",
        ".claude/agents/ddd-specialist.md",
        "PRD.md",
        "specs/context-map.md",
    }


def test_codex_layout():
    sink = MemorySink()
    CodexProvider().emit(_bundle(), sink)
    assert set(sink.files) == {
        "AGENTS.md",
        ".agents/skills/ddd-principles/SKILL.md",
        ".agents/skills/implement-ddd-bc/SKILL.md",
        ".codex/agents/ddd-specialist.toml",
        "PRD.md",
        "specs/context-map.md",
    }


def test_information_content_is_equivalent_across_agents():
    """SC-003 / FR-013: switching target agent moves files, never drops them."""
    claude, codex = MemorySink(), MemorySink()
    ClaudeCodeProvider().emit(_bundle(), claude)
    CodexProvider().emit(_bundle(), codex)

    assert len(claude.files) == len(codex.files)
    # Every payload survives the move (Codex prepends frontmatter).
    for original in _bundle().artifacts:
        assert any(original.content in text for text in claude.files.values())
        assert any(original.content in text for text in codex.files.values())


def test_codex_injects_required_skill_frontmatter():
    sink = MemorySink()
    CodexProvider().emit(_bundle(), sink)
    skill = sink.files[".agents/skills/ddd-principles/SKILL.md"]
    assert skill.startswith("---\nname: ddd-principles\ndescription: Apply DDD tactics\n---\n")


def test_native_subagent_formats_carry_scoped_capabilities():
    import tomllib

    from cliagents import McpServer

    bundle = ArtifactBundle().add_role_agent(
        "expense-reviewer",
        "Review the expense.",
        "Expense reviewer",
        metadata={
            "skills": ["expense-policy"],
            "mcp_servers": [McpServer("office", "npx", ["office-mcp"], {"TOKEN": "x"})],
        },
    )
    claude, codex = MemorySink(), MemorySink()
    ClaudeCodeProvider().emit(bundle, claude)
    CodexProvider().emit(bundle, codex)

    claude_text = claude.files[".claude/agents/expense-reviewer.md"]
    assert "skills:" in claude_text and "expense-policy" in claude_text
    assert "mcpServers:" in claude_text and '"office"' in claude_text
    codex_text = codex.files[".codex/agents/expense-reviewer.toml"]
    assert 'name = "expense-reviewer"' in codex_text
    assert '[mcp_servers."office"]' in codex_text
    parsed = tomllib.loads(codex_text)
    assert parsed["mcp_servers"]["office"]["env"]["TOKEN"] == "x"


def test_codex_derives_a_description_when_none_is_given():
    sink = MemorySink()
    bundle = ArtifactBundle().add_skill("frontend", "# Build the Vue frontend\n\nbody")
    CodexProvider().emit(bundle, sink)
    assert "description: Build the Vue frontend" in sink.files[".agents/skills/frontend/SKILL.md"]


def test_codex_leaves_complete_frontmatter_alone():
    sink = MemorySink()
    original = "---\nname: custom\ndescription: hand written\n---\n\nbody\n"
    CodexProvider().emit(ArtifactBundle().add_skill("custom", original), sink)
    assert sink.files[".agents/skills/custom/SKILL.md"] == original


def test_codex_fills_in_a_missing_name_key():
    """Claude Code command files declare `description` but no `name`; Codex
    requires both, so the gap is filled instead of shipping an invalid skill."""
    sink = MemorySink()
    original = "---\ndescription: Implement a scope\n---\n\n# Body\n"
    CodexProvider().emit(ArtifactBundle().add_command("robo-implement", original), sink)

    written = sink.files[".agents/skills/robo-implement/SKILL.md"]
    assert written.startswith("---\nname: robo-implement\ndescription: Implement a scope\n---\n")
    assert "# Body" in written
    assert written.count("description:") == 1, "the author's key must not be duplicated"


def test_codex_fills_in_a_missing_description_key():
    sink = MemorySink()
    original = "---\nname: kept\nmodel: opus\n---\n\nbody\n"
    bundle = ArtifactBundle().add_skill("kept", original, description="What it does")
    CodexProvider().emit(bundle, sink)

    written = sink.files[".agents/skills/kept/SKILL.md"]
    assert "description: What it does" in written
    assert "model: opus" in written, "unrelated frontmatter keys survive"
    assert written.count("name:") == 1


def test_claude_code_does_not_touch_content():
    sink = MemorySink()
    ClaudeCodeProvider().emit(ArtifactBundle().add_skill("x", "raw body"), sink)
    assert sink.files[".claude/skills/x/SKILL.md"] == "raw body"


def test_plan_matches_emit_so_previews_cannot_drift():
    """The 'files_to_generate' preview and the real write share one code path."""
    provider = CodexProvider()
    sink = MemorySink()
    plan = provider.plan(_bundle())
    provider.emit(_bundle(), sink)
    assert plan.paths == list(sink.files)


def test_unsupported_kinds_are_reported_not_silently_dropped():
    class NoCommands(ConventionProvider):
        id = "nc"
        display_name = "No Commands"
        executable = "nc-cli"
        surfaces = frozenset({Surface.ARTIFACTS})
        layout = ArtifactLayout(constitution_filename="NC.md", skill_path="nc/{name}.md")

        def install_bridge(self, project_home, command, mcp_servers=None):  # pragma: no cover
            raise NotImplementedError

    result = NoCommands().plan(ArtifactBundle().add_command("gone", "x").add_skill("kept", "y"))
    assert result.paths == ["nc/kept.md"]
    assert [a.name for a in result.skipped] == ["gone"]


def test_colliding_paths_raise_instead_of_overwriting():
    """Codex folds three kinds into one namespace — a clash must be loud."""
    bundle = ArtifactBundle().add_skill("dup", "a").add_command("dup", "b")
    with pytest.raises(ValueError, match="both map to"):
        CodexProvider().plan(bundle)


def test_emit_refuses_agents_that_do_not_support_artifacts():
    class TerminalOnly(ConventionProvider):
        id = "t"
        display_name = "T"
        executable = "t"
        surfaces = frozenset({Surface.TERMINAL})
        layout = ArtifactLayout(constitution_filename="T.md")

        def install_bridge(self, project_home, command, mcp_servers=None):  # pragma: no cover
            raise NotImplementedError

    with pytest.raises(SurfaceNotSupportedError):
        TerminalOnly().emit(ArtifactBundle().add_constitution("x"), MemorySink())


def test_directory_sink_writes_nested_paths(tmp_path):
    sink = DirectorySink(tmp_path)
    CodexProvider().emit(_bundle(), sink)
    assert (tmp_path / "AGENTS.md").read_text() == "# Project constitution\n"
    assert (tmp_path / ".agents/skills/ddd-principles/SKILL.md").exists()
    assert (tmp_path / "specs/context-map.md").read_text() == "# Context map\n"


def test_directory_sink_rejects_paths_escaping_the_project(tmp_path):
    sink = DirectorySink(tmp_path)
    with pytest.raises(ValueError, match="escapes"):
        sink.write("../evil.md", "nope")


def test_zip_sink_produces_the_same_paths(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        ClaudeCodeProvider().emit(_bundle(), ZipSink(zf))
    buffer.seek(0)
    with zipfile.ZipFile(buffer) as zf:
        assert "CLAUDE.md" in zf.namelist()
        assert ".claude/agents/ddd-specialist.md" in zf.namelist()


def test_two_agents_can_share_one_project_folder(tmp_path):
    """FR-014: setting up for a second agent never removes the first's files."""
    ClaudeCodeProvider().emit(_bundle(), DirectorySink(tmp_path))
    CodexProvider().emit(_bundle(), DirectorySink(tmp_path))

    assert (tmp_path / "CLAUDE.md").exists()
    assert (tmp_path / "AGENTS.md").exists()
    assert (tmp_path / ".claude/skills/ddd-principles/SKILL.md").exists()
    assert (tmp_path / ".agents/skills/ddd-principles/SKILL.md").exists()


def test_doc_artifacts_keep_their_literal_path():
    for provider in (ClaudeCodeProvider(), CodexProvider()):
        sink = MemorySink()
        provider.emit(ArtifactBundle().add_doc("a/b/c.md", "x"), sink)
        assert list(sink.files) == ["a/b/c.md"]


def test_bundle_query_helpers():
    bundle = _bundle()
    assert bundle.constitution.kind is ArtifactKind.CONSTITUTION
    assert len(bundle.of_kind(ArtifactKind.DOC)) == 2


def test_supporting_files_land_beside_the_skill(tmp_path):
    """A skill body that defers detail to references is incomplete without them."""

    provider = ClaudeCodeProvider()
    bundle = ArtifactBundle().add_skill(
        "x", "body", files={"references/a.md": "detail A", "scripts/run.py": "print(1)"}
    )
    result = provider.emit(bundle, DirectorySink(str(tmp_path)))

    assert (tmp_path / ".claude/skills/x/references/a.md").read_text() == "detail A"
    assert (tmp_path / ".claude/skills/x/scripts/run.py").read_text() == "print(1)"
    assert ".claude/skills/x/references/a.md" in result.paths


def test_a_layout_without_a_folder_reports_dropped_files(tmp_path):
    """Silently losing references would leave a skill that runs, just worse."""

    provider = ClaudeCodeProvider()
    bundle = ArtifactBundle().add(
        ArtifactKind.CONSTITUTION, "constitution", "body", files={"references/a.md": "x"}
    )
    result = provider.plan(bundle)

    assert result.placed[0].companions == {}
    assert result.skipped_files == ["constitution/references/a.md"]
