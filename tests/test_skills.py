"""The dotsmith skill for AI tools (spec 0012)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest
from conftest import write

from dotkit import skills
from dotkit.config import AiTool, Config, Profile, load
from dotkit.tasks import TASKS
from dotkit.tasks.skill import Skill

REPO = Path(__file__).resolve().parent.parent
SKILL = REPO / "skills" / "dotsmith" / "SKILL.md"


def _frontmatter(text: str) -> dict[str, str]:
    import yaml

    match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert match, "SKILL.md starts with YAML frontmatter"
    return yaml.safe_load(match.group(1))


def test_skill_md_follows_the_agent_skills_format():
    text = SKILL.read_text()
    meta = _frontmatter(text)
    assert meta["name"] == "dotsmith" == SKILL.parent.name  # the name matches its folder
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", meta["name"]) and len(meta["name"]) <= 64
    assert 0 < len(meta["description"]) <= 1024
    assert len(text.splitlines()) < 500  # the spec's guidance: keep SKILL.md short


def test_the_skill_only_names_commands_dotsmith_has():
    from dotkit.cli import COMMANDS

    used = set(re.findall(r"`dotsmith ([a-z]+)", SKILL.read_text()))
    assert used, "the skill shows the commands to run"
    assert used <= {*COMMANDS, "skill"}, used - {*COMMANDS, "skill"}


def test_the_skill_calls_dotsmith_not_the_dots_alias():
    # Assistants run commands in non-interactive shells, where aliases don't exist.
    assert not re.search(r"`dots ", SKILL.read_text())


def test_the_skill_contributes_back_only_with_an_issue_on_a_yes():
    text = SKILL.read_text().lower()
    assert "gh issue create" in text and "gh issue list" in text
    assert "real bug" in text and "only on a yes" in text


def test_ai_tools_are_data_with_three_skill_folders():
    tools = load(REPO / "config.yaml", home_dir=REPO / "home").ai_tools
    folders = {t.skills for t in tools.values()}
    assert folders == {"~/.agents/skills", "~/.claude/skills", "~/.gemini/config/skills"}
    assert tools["claude-code"].skills == "~/.claude/skills"
    assert {"codex", "cursor", "opencode", "github-copilot", "gemini-cli"} <= set(tools)


TOOLS = {
    "claude-code": AiTool(commands=("claude",), dirs=("~/.claude",), skills="~/.claude/skills"),
    "codex": AiTool(commands=("codex",), dirs=("~/.codex",), skills="~/.agents/skills"),
    "cursor": AiTool(commands=("cursor",), dirs=("~/.cursor",), skills="~/.agents/skills"),
}


@pytest.fixture
def ctx(make_ctx, monkeypatch):
    monkeypatch.setattr(skills.shutil, "which", lambda name: "/usr/bin/claude" if name == "claude" else None)
    c = make_ctx(Config(ai_tools=TOOLS, profile=Profile(ai_skill=True)))
    write(c.repo / "skills/dotsmith/SKILL.md", "---\nname: dotsmith\ndescription: x\n---\n")
    (c.home / ".codex").mkdir()
    return c


def test_tools_are_found_by_command_or_config_folder(ctx):
    assert skills.found(ctx.config, ctx.home) == ["claude-code", "codex"]


def test_install_links_each_skill_into_each_found_tools_folder_once(ctx):
    write(ctx.repo / "user/skills/mine/SKILL.md", "---\nname: mine\ndescription: y\n---\n")
    links = skills.desired(ctx)
    assert links == {
        ctx.home / ".agents/skills/dotsmith": ctx.repo / "skills/dotsmith",
        ctx.home / ".agents/skills/mine": ctx.repo / "user/skills/mine",
        ctx.home / ".claude/skills/dotsmith": ctx.repo / "skills/dotsmith",
        ctx.home / ".claude/skills/mine": ctx.repo / "user/skills/mine",
    }
    skills.install(ctx)
    skills.install(ctx)  # idempotent
    assert (ctx.home / ".claude/skills/dotsmith").resolve() == ctx.repo / "skills/dotsmith"
    assert skills.status(ctx)["missing"] == []


def test_a_tool_can_be_skipped_per_machine(ctx):
    from dataclasses import replace

    from dotkit.config import SkillSettings

    ctx.config = replace(ctx.config, skill=SkillSettings(skip=("codex",)))
    assert all(".agents" not in str(t) for t in skills.desired(ctx))


def test_remove_deletes_only_our_own_links(ctx):
    skills.install(ctx)
    theirs = ctx.home / ".claude/skills/other"
    theirs.symlink_to(ctx.home)  # another tool's skill
    write(ctx.home / ".agents/skills/their-file/SKILL.md", "x")
    skills.remove(ctx)
    assert not (ctx.home / ".claude/skills/dotsmith").exists()
    assert theirs.is_symlink() and (ctx.home / ".agents/skills/their-file/SKILL.md").exists()


def test_an_existing_folder_of_the_same_name_is_never_replaced(ctx):
    write(ctx.home / ".claude/skills/dotsmith/SKILL.md", "someone else's")
    skills.install(ctx)
    assert (ctx.home / ".claude/skills/dotsmith/SKILL.md").read_text() == "someone else's"
    assert any("dotsmith" in n for n in ctx.notes)


def test_the_task_keeps_links_in_place_and_follows_the_answer(ctx):
    names = [t.name for t in TASKS]
    assert names.index("skill") > names.index("dots")
    [change] = Skill().plan(ctx)
    assert change.summary == "link the dotsmith skill for claude-code, codex"
    change.apply()
    assert Skill().plan(ctx) == []
    from dataclasses import replace

    ctx.config = replace(ctx.config, profile=Profile(ai_skill=False))
    assert [c.summary for c in Skill().plan(ctx)] == ["remove the dotsmith skill links"]


def test_nothing_found_means_nothing_to_do(make_ctx, monkeypatch):
    monkeypatch.setattr(skills.shutil, "which", lambda name: None)
    c = make_ctx(Config(ai_tools=TOOLS, profile=Profile(ai_skill=True)))
    assert not Skill().enabled(c) or Skill().plan(c) == []


def test_cli_skill_status_json(make_ctx, monkeypatch, capsys, ctx):
    import json

    from dotkit import cli

    monkeypatch.setattr(cli, "_context", lambda args: ctx)
    assert cli.main(["skill", "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["tools"] == ["claude-code", "codex"]
    assert subprocess  # (imported for parity with other CLI tests)
