"""`dots init`, `update`, `check`, `save`, `doctor` (spec 0011), on real git repos."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from dotkit import repo as dotrepo


def git(cwd: Path, *argv: str) -> str:
    return subprocess.run(["git", *argv], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repos(tmp_path, monkeypatch):
    """`upstream` (our repo) and `mine` (the user's copy, cloned from it)."""
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Ada Lovelace")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "ada@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Ada Lovelace")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "ada@example.com")
    up = tmp_path / "upstream"
    up.mkdir()
    git(up, "init", "-q", "-b", "main")
    (up / "config.yaml").write_text("upgrade: true\n")
    (up / "home").mkdir()
    (up / "home" / "README").write_text("generic\n")
    git(up, "add", ".")
    git(up, "commit", "-qm", "upstream: first")
    mine = tmp_path / "mine"
    git(tmp_path, "clone", "-q", str(up), str(mine))
    return up, mine


def test_init_creates_the_user_layer_and_names_the_upstream(repos):
    up, mine = repos
    result = dotrepo.init(mine, upstream=str(up))
    assert (mine / "user" / "config.yaml").exists() and (mine / "user" / "modules").is_dir()
    assert git(mine, "remote", "get-url", "upstream").strip() == str(up)
    assert result["private_copy"] is False  # origin is still the shared repo


def test_init_private_renames_origin_and_creates_a_private_copy_with_gh(repos, monkeypatch):
    up, mine = repos
    calls = []
    monkeypatch.setattr(dotrepo, "_gh", lambda *argv: calls.append(list(argv)) or "")
    dotrepo.init(mine, upstream=str(up), private=True, name="dotfiles")
    assert calls == [
        ["repo", "create", "dotfiles", "--private", "--source", str(mine), "--remote", "origin", "--push"]
    ]
    assert git(mine, "remote", "get-url", "upstream").strip() == str(up)


def test_update_merges_upstream_into_a_copy_with_user_changes(repos):
    up, mine = repos
    dotrepo.init(mine, upstream=str(up))
    (mine / "user" / "config.yaml").write_text("aliases: {hi: echo hi}\n")
    git(mine, "add", "user")
    git(mine, "commit", "-qm", "mine: my alias")
    (up / "config.yaml").write_text("upgrade: false\n")
    git(up, "commit", "-qam", "upstream: a fix")
    result = dotrepo.update(mine)
    assert result["merged"] == 1
    assert (mine / "config.yaml").read_text() == "upgrade: false\n"
    assert (mine / "user" / "config.yaml").read_text() == "aliases: {hi: echo hi}\n"


def test_update_stops_on_local_edits_outside_user_and_loses_nothing(repos):
    up, mine = repos
    dotrepo.init(mine, upstream=str(up))
    (mine / "home" / "README").write_text("edited in place\n")
    with pytest.raises(dotrepo.RepoError, match=r"home/README.*dots edit"):
        dotrepo.update(mine)
    assert (mine / "home" / "README").read_text() == "edited in place\n"


def test_update_backs_out_of_a_conflict(repos):
    up, mine = repos
    dotrepo.init(mine, upstream=str(up))
    (mine / "config.yaml").write_text("upgrade: mine\n")
    git(mine, "commit", "-qam", "mine: edited upstream's file")
    (up / "config.yaml").write_text("upgrade: theirs\n")
    git(up, "commit", "-qam", "upstream: same line")
    with pytest.raises(dotrepo.RepoError, match=r"conflict.*config\.yaml"):
        dotrepo.update(mine)
    assert git(mine, "status", "--porcelain", "--untracked-files=no").strip() == ""  # merge fully backed out


def test_save_commits_only_the_user_layer_after_the_check(repos, monkeypatch):
    up, mine = repos
    dotrepo.init(mine, upstream=str(up))
    monkeypatch.setattr(dotrepo, "check", lambda repo, paths=None: {"ok": True, "findings": ""})
    (mine / "user" / "config.yaml").write_text("aliases: {hi: echo hi}\n")
    (mine / "home" / "README").write_text("edited in place\n")
    result = dotrepo.save(mine, message="My alias")
    assert result["committed"] == ["user/config.yaml"]
    assert result["outside_user"] == ["home/README"]
    assert git(mine, "log", "-1", "--format=%s").strip() == "My alias"
    assert "home/README" in git(mine, "status", "--porcelain")  # left for the user to decide


def test_save_refuses_when_the_check_finds_secrets(repos, monkeypatch):
    up, mine = repos
    dotrepo.init(mine, upstream=str(up))
    monkeypatch.setattr(
        dotrepo, "check", lambda repo, paths=None: {"ok": False, "findings": "token in user/x"}
    )
    (mine / "user" / "x").write_text("x\n")
    with pytest.raises(dotrepo.RepoError, match="token in user/x"):
        dotrepo.save(mine, message="x")
    assert "x" not in git(mine, "log", "--format=%s")


def test_save_never_pushes_to_the_shared_upstream(repos, monkeypatch):
    _up, mine = repos
    monkeypatch.setattr(dotrepo, "check", lambda repo, paths=None: {"ok": True, "findings": ""})
    (mine / "user").mkdir()
    (mine / "user" / "x").write_text("x\n")
    with pytest.raises(dotrepo.RepoError, match="dots init --private"):
        dotrepo.save(mine, message="x", push=True)


def test_check_runs_the_secret_and_pii_hooks_on_the_user_files(repos, monkeypatch):
    _up, mine = repos
    (mine / "user").mkdir()
    (mine / "user" / "config.yaml").write_text("x: 1\n")
    seen = []

    def fake(argv, cwd):
        seen.append(argv)
        return (1, "gitleaks: token found") if "gitleaks-user" in argv else (0, "")

    monkeypatch.setattr(dotrepo, "_run_hooks", fake)
    result = dotrepo.check(mine)
    assert result == {"ok": False, "findings": "gitleaks: token found"}
    assert seen[0] == ["pre-commit", "run", "--hook-stage", "manual", "gitleaks-user"]  # scans user/
    assert any("user/config.yaml" in argv and "blocked-words" in argv for argv in seen)


def test_the_gitleaks_user_hook_scans_the_user_folder():
    import yaml

    hooks = [
        h for r in yaml.safe_load(Path(".pre-commit-config.yaml").read_text())["repos"] for h in r["hooks"]
    ]
    [user] = [h for h in hooks if h.get("alias") == "gitleaks-user"]
    assert (
        user["stages"] == ["manual"] and "gitleaks dir" in user["entry"] and user["entry"].endswith(" user")
    )


def test_doctor_reports_each_check(repos):
    up, mine = repos
    dotrepo.init(mine, upstream=str(up))
    report = dotrepo.doctor(mine)
    names = {c["name"]: c["ok"] for c in report["checks"]}
    assert names["user layer"] is True
    assert names["private copy"] is False  # origin is still the shared repo


def test_doctor_says_how_to_move_a_repo_outside_dot_dotfiles(repos, monkeypatch, tmp_path):
    _up, mine = repos
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    report = {c["name"]: c for c in dotrepo.doctor(mine)["checks"]}
    assert report["location"]["ok"] is False
    assert f"mv {mine} ~/.dotfiles" in report["location"]["fix"]


def test_the_checks_find_pre_commit_in_local_bin_without_it_on_path(tmp_path, monkeypatch):
    # uv puts tools in ~/.local/bin, which a plain script's PATH may lack.
    home = tmp_path / "home"
    tool = home / ".local" / "bin" / "pre-commit"
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/bin/sh\necho found-it\n")
    tool.chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert dotrepo._run_hooks(["pre-commit", "run"], tmp_path) == (0, "found-it")
