from __future__ import annotations

import argparse
import re
from pathlib import Path

import pytest

from dotkit import cli
from dotkit.config import ConfigError
from dotkit.tasks import TASKS, Change, Task


class Counter(Task):
    name = "counter"
    summary = "test task"
    once = True

    def __init__(self, setting):
        self.setting = setting
        self.applied = 0

    def fingerprint(self, ctx):
        return self.setting

    def plan(self, ctx):
        return [Change("do it", self._apply)]

    def _apply(self):
        self.applied += 1


def _args(command="apply", rerun=()):
    return argparse.Namespace(command=command, rerun=list(rerun))


def test_once_task_runs_once_then_again_when_fingerprint_changes(make_ctx, capsys):
    ctx = make_ctx()
    task = Counter("a")
    cli.Runner(ctx, _args()).run([task])
    cli.Runner(ctx, _args()).run([task])
    assert task.applied == 1
    assert "done" in capsys.readouterr().out

    task.setting = "b"
    cli.Runner(ctx, _args()).run([task])
    assert task.applied == 2

    cli.Runner(ctx, _args(rerun=["counter"])).run([task])
    assert task.applied == 3


def test_plan_never_applies(make_ctx, capsys):
    task = Counter("a")
    cli.Runner(make_ctx(), _args("plan")).run([task])
    assert task.applied == 0
    assert "Plan: 0 to add, 1 to change, 0 to remove (1 task)." in capsys.readouterr().out


def test_failure_returns_nonzero_and_shows_output(make_ctx, capsys):
    from dotkit.system import CommandError

    class Boom(Counter):
        def _apply(self):
            raise CommandError(["x"], 3, "line1\nreason")

    assert cli.Runner(make_ctx(), _args()).run([Boom("a")]) == 1
    out = capsys.readouterr().out
    assert "`x` exited with 3" in out and "reason" in out


def _select(**kw):
    defaults = {"only": [], "skip": [], "rerun": [], "no_once": False, "once_only": False}
    return [t.name for t in cli._select(argparse.Namespace(**{**defaults, **kw}))]


def test_task_selection():
    assert _select(only=["links", "git"]) == ["links", "git"]
    assert "nvidia" not in _select(no_once=True)
    assert "nvidia" in _select(no_once=True, rerun=["nvidia"])
    once = ("upgrade", "snapshots", "cinnamon", "nvidia", "ssh", "harden")
    assert all(t in once for t in _select(once_only=True))
    with pytest.raises(ConfigError, match="unknown task 'nope'"):
        _select(skip=["nope"])


def test_every_task_is_documented_in_features():
    features = Path("FEATURES.md").read_text()
    documented = set(re.findall(r"^\| `([a-z]+)`", features, re.M))
    assert documented == {t.name for t in TASKS}


def test_cloud_links_the_local_overlay_once(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "REPO", tmp_path)
    monkeypatch.setenv("DOTFILES_MACHINE_DIR", str(tmp_path))
    (tmp_path / "cloud.yaml").write_text("upgrade: false")
    config = tmp_path / "config.yaml"
    cli._use_cloud_overlay(config)
    cli._use_cloud_overlay(config)  # rerunning keeps the link
    overlay = tmp_path / "config.local.yaml"
    assert overlay.is_symlink() and overlay.read_text() == "upgrade: false"


def test_cloud_keeps_an_existing_local_overlay(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "REPO", tmp_path)
    monkeypatch.setenv("DOTFILES_MACHINE_DIR", str(tmp_path))
    (tmp_path / "config.local.yaml").write_text("upgrade: true")
    with pytest.raises(ConfigError, match="already exists"):
        cli._use_cloud_overlay(tmp_path / "config.yaml")


def test_a_closed_output_pipe_is_not_reported_as_a_task_failure(make_ctx):
    class Quiet(Counter):
        def plan(self, ctx):
            raise BrokenPipeError

    with pytest.raises(BrokenPipeError):
        cli.Runner(make_ctx(), _args("plan")).run([Quiet("a")])


def test_hardware_prints_the_facts_and_a_prefilled_website_link(monkeypatch, capsys):
    from dataclasses import replace as _replace

    from conftest import FACTS

    from dotkit.hardware import Hardware

    hw = Hardware(gpu="nvidia-legacy", hybrid=True, laptop=True, secure_boot=True, ram_gb=16, root_fs="btrfs")
    monkeypatch.setattr(cli, "detect", lambda: _replace(FACTS, distro_id="fedora", hardware=hw))
    assert cli.main(["hardware"]) == 0
    out = capsys.readouterr().out
    assert "GPU          an older NVIDIA GPU (GTX 10 or older), hybrid laptop" in out
    assert "Secure Boot  on" in out
    assert "https://dot.kamal.sh/?os=fedora&gpu=nvidia-legacy&hybrid=1&arch=amd64&machine=laptop" in out


def test_json_plan_prints_only_one_json_document(make_ctx, capsys):
    import json

    args = argparse.Namespace(command="plan", rerun=[], json=True)
    assert cli.Runner(make_ctx(), args).run([Counter("a")]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["changes"] == [
        {"task": "counter", "action": "change", "summary": "do it", "status": "planned"}
    ]


def test_machine_files_live_in_the_machine_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("DOTFILES_MACHINE_DIR", str(tmp_path / "m"))
    assert cli._machine_dir() == tmp_path / "m"
    monkeypatch.delenv("DOTFILES_MACHINE_DIR")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert cli._machine_dir() == tmp_path / "xdg/dotfiles"


def test_old_machine_files_next_to_the_repo_move_once(monkeypatch, tmp_path):
    repo, machine = tmp_path / "repo", tmp_path / "machine"
    repo.mkdir()
    (repo / "cloud.yaml").write_text("upgrade: false\n")
    (repo / "profile.yaml").write_text("profile: {role: server}\n")
    (repo / "config.local.yaml").symlink_to("cloud.yaml")
    monkeypatch.setenv("DOTFILES_MACHINE_DIR", str(machine))
    moved = cli._migrate_machine_files(repo / "config.yaml")
    assert sorted(moved) == ["config.local.yaml", "profile.yaml"]
    assert (machine / "profile.yaml").read_text() == "profile: {role: server}\n"
    assert (machine / "config.local.yaml").resolve() == (repo / "cloud.yaml").resolve()
    assert not (repo / "profile.yaml").exists() and not (repo / "config.local.yaml").is_symlink()
    assert cli._migrate_machine_files(repo / "config.yaml") == []  # nothing left to move


def _git_repo(path):
    import subprocess

    path.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    (path / "config.yaml").write_text(Path("config.yaml").read_text())
    return path


def test_doctor_json(monkeypatch, tmp_path, capsys):
    import json

    monkeypatch.setattr(cli, "REPO", _git_repo(tmp_path / "r"))
    assert cli.main(["doctor", "--json"]) == 1  # problems found
    checks = {c["name"]: c for c in json.loads(capsys.readouterr().out)["checks"]}
    assert checks["user layer"] == {"name": "user layer", "ok": False, "fix": "run `dots init`"}


def test_init_private_needs_a_yes_without_a_terminal(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "REPO", _git_repo(tmp_path / "r"))
    monkeypatch.setattr(cli.onboard, "terminal", lambda: None)
    assert cli.main(["init", "--private"]) == 2
    assert "-y" in capsys.readouterr().err


def test_repo_errors_exit_1_with_the_reason(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "REPO", _git_repo(tmp_path / "r"))
    assert cli.main(["save", "--push", "-m", "x"]) == 1
    assert "dots init --private" in capsys.readouterr().err


def test_file_and_software_commands_answer_in_json(make_ctx, monkeypatch, capsys):
    import json

    from conftest import write

    from dotkit import files

    ctx = make_ctx()
    monkeypatch.setattr(cli, "_context", lambda args: ctx)
    monkeypatch.setattr(files, "check", lambda repo, paths=None: {"ok": True, "findings": ""})
    vimrc = write(ctx.home / ".vimrc", "set number\n")
    assert cli.main(["adopt", "--json", str(vimrc)]) == 0
    assert json.loads(capsys.readouterr().out)["module"] == "vim"  # ~/.vimrc -> vim
    assert cli.main(["which", "--json", str(vimrc)]) == 0
    assert json.loads(capsys.readouterr().out)["layer"] == "user"
    assert cli.main(["edit", "--json", str(ctx.home / ".nope")]) == 1  # not managed
    assert "dots adopt" in capsys.readouterr().err
