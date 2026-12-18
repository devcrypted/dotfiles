"""The `dots` command, installed from this repo with uv (spec 0011)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from dotkit.config import Config
from dotkit.tasks import TASKS, dots
from dotkit.tasks.dots import Dots

RECEIPT = """[tool]
requirements = [{{ name = "dotsmith", editable = "{repo}" }}]
entrypoints = [{{ name = "dotsmith", install-path = "{bin}/dotsmith", from = "dotsmith" }}]
"""


def test_packaging_installs_the_dotsmith_command_with_current_dependencies():
    project = tomllib.loads(Path("pyproject.toml").read_text())
    assert project["project"]["scripts"] == {"dotsmith": "dotkit.cli:main"}
    assert project["project"]["dependencies"] == ["pyyaml>=6.0.5", "argcomplete>=3.9.1"]
    assert project["build-system"]["build-backend"] == "uv_build"


def test_runs_after_mise_which_installs_uv():
    names = [t.name for t in TASKS]
    assert names.index("dots") > names.index("mise")


@pytest.fixture
def ctx(make_ctx, monkeypatch, tmp_path):
    calls = []
    tool_dir, bin_dir = tmp_path / "tools", tmp_path / "bin"
    monkeypatch.setattr(dots, "_uv", lambda: ["uv"])
    monkeypatch.setattr(dots, "_tool_dir", lambda uv: tool_dir)
    monkeypatch.setattr(dots, "run", lambda argv, **kw: calls.append(list(argv)))
    monkeypatch.setattr(dots, "output", lambda argv, **kw: f"{argv[-1]} completion\n")
    c = make_ctx(Config(dots_command=True))
    c.calls, c.tool_dir, c.bin_dir = calls, tool_dir, bin_dir
    return c


def _installed(ctx, repo):
    receipt = ctx.tool_dir / "dotsmith" / "uv-receipt.toml"
    receipt.parent.mkdir(parents=True)
    receipt.write_text(RECEIPT.format(repo=repo, bin=ctx.bin_dir))
    ctx.bin_dir.mkdir()
    (ctx.bin_dir / "dotsmith").write_text("")


def test_installs_dotsmith_editable_from_this_repo(ctx):
    install, completion = Dots().plan(ctx)
    assert install.summary == f"install the dotsmith command (uv tool install --editable {ctx.repo})"
    assert completion.summary == "write tab completion for dotsmith and dots (bash)"
    install.apply()
    assert ctx.calls == [["uv", "tool", "install", "--force", "--editable", str(ctx.repo)]]


def test_nothing_to_do_when_installed_from_this_repo_with_completion(ctx):
    _installed(ctx, ctx.repo)
    (ctx.home / ".config/dotfiles").mkdir(parents=True)
    (ctx.home / ".config/dotfiles/completion.bash").write_text("bash completion\n")
    assert Dots().plan(ctx) == []


def test_missing_or_stale_completion_is_written_for_each_installed_shell(ctx):
    _installed(ctx, ctx.repo)
    [change] = Dots().plan(ctx)
    assert change.summary == "write tab completion for dotsmith and dots (bash)"
    change.apply()
    assert (ctx.home / ".config/dotfiles/completion.bash").read_text() == "bash completion\n"


def test_reinstalls_when_installed_from_another_clone(ctx):
    _installed(ctx, "/somewhere/else")
    assert "install the dotsmith command" in Dots().plan(ctx)[0].summary


def test_without_uv_it_says_so(ctx, monkeypatch):
    monkeypatch.setattr(dots, "_uv", lambda: None)
    assert Dots().plan(ctx) == []
    assert any("uv" in n for n in ctx.notes)


def test_can_be_switched_off(make_ctx):
    assert not Dots().enabled(make_ctx(Config(dots_command=False)))
