"""Choosing a preset on a machine: the picker, --preset, what profile.yaml keeps."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
import yaml
from conftest import FACTS

from dotkit import cli, onboard
from dotkit.config import ConfigError, User
from dotkit.onboard import Hardware

HW = Hardware(ram_gb=16, cpus=8, desktop=True, gpu="")
CONFIG = """\
packages: [git]
personas:
  node: {about: Node.js, packages: [nodejs]}
  python: {about: Python, packages: [python3]}
apps:
  jan: {about: AI app, when: [desktop], apt: [jan]}
"""
NODE = """\
about: A Node.js developer machine
profile: {role: desktop, personas: [node], docker: true, skip_apps: [jan]}
"""
SERVER = "about: A small server\nprofile: {role: server, docker: false}\n"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "home").mkdir(parents=True)
    (repo / "presets").mkdir()
    (repo / "config.yaml").write_text(CONFIG)
    (repo / "presets" / "node-dev.yaml").write_text(NODE)
    (repo / "presets" / "small-server.yaml").write_text(SERVER)
    monkeypatch.setattr(cli, "REPO", repo)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DOTFILES_MACHINE_DIR", str(repo))  # profile.yaml beside the test config
    monkeypatch.setattr(cli, "detect", lambda: FACTS)
    monkeypatch.setattr(onboard.Hardware, "probe", classmethod(lambda cls, facts: HW))
    monkeypatch.setattr(onboard, "git_identity", lambda: User(name="Ada Lovelace", email="ada@example.com"))
    monkeypatch.setattr(onboard, "terminal", lambda: None)
    return repo


def _run(repo: Path, *argv: str):
    return cli._context(cli._parse(["--config", str(repo / "config.yaml"), *argv]))


def _saved(repo: Path) -> dict:
    return yaml.safe_load((repo / "profile.yaml").read_text())


def _terminal(monkeypatch, text: str) -> None:
    monkeypatch.setattr(onboard, "terminal", lambda: io.StringIO(text))


def test_preset_flag_with_yes_asks_nothing_and_applies_the_preset(repo):
    ctx = _run(repo, "plan", "-y", "--preset", "node-dev")
    assert ctx.config.profile.personas == ("node",) and ctx.config.preset == "node-dev"
    assert "jan" not in ctx.config.apps  # skip_apps from the preset


def test_profile_yaml_keeps_the_preset_and_only_what_differs(repo):
    _run(repo, "plan", "-y", "--preset", "node-dev", "--docker")
    saved = _saved(repo)
    assert saved["preset"] == "node-dev"
    for key in ("role", "personas", "docker", "skip_apps"):  # all equal to the preset
        assert key not in saved["profile"], key
    _run(repo, "plan", "-y", "--role", "server")
    assert _saved(repo)["profile"]["role"] == "server"


def test_a_preset_update_reaches_the_machine_and_a_customization_survives(repo):
    _run(repo, "plan", "-y", "--preset", "node-dev", "--role", "server")
    (repo / "presets" / "node-dev.yaml").write_text(
        "about: A Node.js developer machine\nprofile: {role: desktop, personas: [node, python]}\n"
    )
    ctx = _run(repo, "plan", "-y")
    assert ctx.config.profile.personas == ("node", "python")  # the preset's new answer
    assert ctx.config.profile.role == "server"  # this machine's own answer stays


def test_flags_beat_the_preset(repo):
    ctx = _run(repo, "plan", "-y", "--preset", "node-dev", "--persona", "python")
    assert ctx.config.profile.personas == ("python",)
    assert _saved(repo)["profile"]["personas"] == ["python"]


def test_preset_none_clears_the_preset(repo):
    _run(repo, "plan", "-y", "--preset", "node-dev")
    ctx = _run(repo, "plan", "-y", "--preset", "none")
    assert ctx.config.preset == "" and "preset" not in _saved(repo)


def test_an_unknown_preset_lists_what_exists(repo):
    with pytest.raises(ConfigError, match=r"no preset 'nope'.*node-dev, small-server"):
        _run(repo, "plan", "-y", "--preset", "nope")


def test_a_preset_from_the_users_own_folder_and_from_a_path(repo, tmp_path):
    mine = repo / "user" / "presets"  # the user's own presets live in their repo (spec 0011)
    mine.mkdir(parents=True)
    (mine / "mine.yaml").write_text("about: Mine\nprofile: {personas: [python]}\n")
    assert _run(repo, "plan", "-y", "--preset", "mine").config.profile.personas == ("python",)
    own = tmp_path / "own.yaml"
    own.write_text("about: Own\nprofile: {personas: [node]}\n")
    assert _run(repo, "plan", "-y", "--preset", str(own)).config.profile.personas == ("node",)


def test_picker_lists_presets_and_customize_and_asks_only_what_is_left(repo, monkeypatch, capsys):
    _terminal(monkeypatch, "1\n\n\nn\n")  # preset 1; name, email; change anything: no
    ctx = _run(repo, "plan")
    out = capsys.readouterr().out
    assert "node-dev" in out and "small-server" in out and "Customize" in out
    assert "A Node.js developer machine" in out
    assert "Desktop or server?" not in out and "Personas" not in out  # the preset answers these
    assert "Change anything?" in out
    assert ctx.config.preset == "node-dev"
    assert ctx.config.user == User(name="Ada Lovelace", email="ada@example.com")
    assert _saved(repo)["user"]["name"] == "Ada Lovelace"


def test_change_anything_yes_asks_everything_with_the_preset_values_as_defaults(repo, monkeypatch, capsys):
    _terminal(monkeypatch, "1\n\n\ny\ns\n")  # preset 1, identity, change: yes, role: server
    ctx = _run(repo, "plan")
    assert "Desktop or server?" in capsys.readouterr().out
    assert ctx.config.profile.role == "server"
    assert _saved(repo)["profile"]["role"] == "server"


def test_customize_asks_every_question_and_saves_no_preset(repo, monkeypatch, capsys):
    _terminal(monkeypatch, "c\ns\n")
    ctx = _run(repo, "plan")
    assert "Desktop or server?" in capsys.readouterr().out
    assert ctx.config.preset == "" and "preset" not in _saved(repo)


def test_yes_and_no_terminal_never_show_the_picker(repo, capsys):
    ctx = _run(repo, "plan", "-y")
    assert "Customize" not in capsys.readouterr().out and ctx.config.preset == ""


def test_setup_offers_the_picker_again_with_the_saved_preset_as_default(repo, monkeypatch, capsys):
    _run(repo, "plan", "-y", "--preset", "small-server")
    _terminal(monkeypatch, "\n\n\nn\n")  # Enter keeps the saved preset
    ctx = _run(repo, "setup")
    assert ctx.config.preset == "small-server"
    assert "[2]" in capsys.readouterr().out  # the saved preset is the default


def test_an_old_profile_without_a_preset_is_not_disturbed(repo):
    (repo / "profile.yaml").write_text(
        "profile: {role: server, gpu: false, docker: false, heavy: false, harden: none, "
        "cinnamon: false, personas: []}\n"
    )
    ctx = _run(repo, "plan", "-y")
    assert ctx.config.preset == "" and ctx.config.profile.role == "server"


def test_a_profile_from_the_local_overlay_is_used_without_questions_or_a_file(repo, monkeypatch):
    (repo / "config.local.yaml").write_text("profile: {role: server, personas: [node]}\n")
    _terminal(monkeypatch, "")
    ctx = _run(repo, "apply")
    assert ctx.config.profile.role == "server" and ctx.config.preset == ""
    assert not (repo / "profile.yaml").exists()
