"""The skill's workflows, run as SKILL.md describes them (spec 0012): a fake home and a real git
repo. Each ends with a clean check and a local commit, and pushes nothing."""

from __future__ import annotations

import subprocess

import pytest
import yaml
from conftest import write

from dotkit import files, repo, software
from dotkit.config import Config, Shells
from dotkit.tasks.links import desired_links


def git(cwd, *argv):
    return subprocess.run(["git", *argv], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def ctx(make_ctx, monkeypatch):
    for key, value in (("NAME", "Ada Lovelace"), ("EMAIL", "ada@example.com")):
        monkeypatch.setenv(f"GIT_AUTHOR_{key}", value)
        monkeypatch.setenv(f"GIT_COMMITTER_{key}", value)
    clean = lambda repo_path, paths=None: {"ok": True, "findings": ""}  # noqa: E731 (the hooks run in e2e)
    monkeypatch.setattr(repo, "check", clean)
    monkeypatch.setattr(files, "check", clean)
    c = make_ctx(Config(shells=Shells(default="bash", install=("bash",)), modules=("ghostty",)))
    write(c.repo / "home/ghostty/.config/ghostty/config.ghostty", "theme = Dracula\n")
    git(c.repo, "init", "-q", "-b", "main")
    git(c.repo, "add", ".")
    git(c.repo, "commit", "-qm", "upstream")
    for target, source in desired_links(c).items():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(source)
    return c


def _committed_and_not_pushed(ctx, message):
    assert git(ctx.repo, "log", "-1", "--format=%s").strip() == message
    assert git(ctx.repo, "remote").strip() == ""  # nothing to push to, nothing pushed


def test_show_line_numbers_in_vim(ctx):
    vimrc = write(ctx.home / ".vimrc", "syntax on\n")
    assert files.which(ctx, str(vimrc))["module"] is None  # 1. not managed yet
    files.adopt(ctx, [str(vimrc)])  # 2. bring it in
    mine = ctx.repo / files.which(ctx, str(vimrc))["source"]
    mine.write_text(mine.read_text() + "set number\n")  # ...and change it in the repo
    assert "set number" in vimrc.read_text()  # 3. the link shows the change
    result = repo.save(ctx.repo, message="vim: show line numbers")  # 4. save
    assert result["committed"] == ["user/modules/vim/.vimrc"]
    _committed_and_not_pushed(ctx, "vim: show line numbers")


def test_use_a_different_ghostty_theme(ctx):
    config = ctx.home / ".config/ghostty/config.ghostty"
    assert files.which(ctx, str(config))["layer"] == "upstream"  # 1. a shared file
    edited = files.edit(ctx, str(config))  # 2. becomes the user's own copy
    mine = ctx.repo / edited["source"]
    mine.write_text("theme = Catppuccin Mocha\n")
    assert config.read_text() == "theme = Catppuccin Mocha\n"  # 3. applied through the link
    assert (ctx.repo / "home/ghostty/.config/ghostty/config.ghostty").read_text() == "theme = Dracula\n"
    result = repo.save(ctx.repo, message="ghostty: Catppuccin Mocha")  # 4. only user/ is committed
    assert result["committed"] == ["user/modules/ghostty/.config/ghostty/config.ghostty"]
    _committed_and_not_pushed(ctx, "ghostty: Catppuccin Mocha")


def test_install_a_tool(ctx, monkeypatch):
    monkeypatch.setattr(software, "_mise_has", lambda name: name == "ripgrep")
    software.add(ctx, "ripgrep")  # 2. software goes into the repo, not apt
    assert yaml.safe_load((ctx.repo / "user/config.yaml").read_text())["tools"] == {"ripgrep": "latest"}
    repo.save(ctx.repo, message="add ripgrep")  # 4. save
    _committed_and_not_pushed(ctx, "add ripgrep")
