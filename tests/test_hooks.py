from __future__ import annotations

from pathlib import Path

from conftest import write

from dotkit.config import Config
from dotkit.hooks import find_blocked
from dotkit.tasks.hooks import HOOK_TYPES, MARKER, Hooks


def test_blocked_words_whole_word_case_insensitive(tmp_path):
    f = write(tmp_path / "a.txt", "ok line\nworks at ACME now\nacmecorp is fine\n")
    assert find_blocked([str(f)], ("acme",)) == [f"{f}:2: contains blocked word 'ACME'"]


def test_no_words_means_no_hits(tmp_path):
    f = write(tmp_path / "a.txt", "anything\n")
    assert find_blocked([str(f)], ()) == []


def test_hooks_task_installs_until_hook_present(make_ctx, monkeypatch):
    from dotkit.tasks import hooks

    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr(hooks, "_uv", lambda: ["uv"])  # uv from mise; pre-commit not yet installed
    ctx = make_ctx(Config())
    (ctx.repo / ".git" / "hooks").mkdir(parents=True)
    assert Hooks().enabled(ctx)
    assert [c.summary.split(" (")[0] for c in Hooks().plan(ctx)] == [
        "install pre-commit",
        "install the repo's commit checks",
    ]
    write(ctx.home / ".local/bin/pre-commit")  # what uv tool install puts there
    write(ctx.repo / ".git/hooks/pre-commit", f"#!/bin/sh\n# {MARKER}\n")
    # A clone from before commit-msg and pre-push existed: still pending.
    assert [c.summary.split(" (")[0] for c in Hooks().plan(ctx)] == ["install the repo's commit checks"]
    for hook in HOOK_TYPES:
        write(ctx.repo / ".git/hooks" / hook, f"#!/bin/sh\n# {MARKER}\n")
    assert Hooks().plan(ctx) == []


def test_hook_types_match_the_pre_commit_config():
    import yaml

    config = yaml.safe_load(Path(".pre-commit-config.yaml").read_text())
    assert tuple(config["default_install_hook_types"]) == HOOK_TYPES
    assert config["default_stages"] == ["pre-commit"]  # only secret checks opt in to other stages
    late = {
        hook.get("alias", hook["id"])
        for repo in config["repos"]
        for hook in repo["hooks"]
        if set(hook.get("stages", [])) & {"commit-msg", "pre-push"}
    }
    assert late == {"gitleaks-message", "gitleaks-push", "blocked-words"}


def test_public_config_does_not_grant_passwordless_sudo():
    from dotkit.config import load

    assert not load(Path("config.yaml")).sudo_nopasswd


def test_hooks_task_disabled_without_git_or_by_config(make_ctx):
    ctx = make_ctx(Config())
    assert not Hooks().enabled(ctx)  # no .git
    (ctx.repo / ".git").mkdir()
    assert not Hooks().enabled(make_ctx(Config(pre_commit=False)))


def test_blocked_words_read_without_validating_the_rest(tmp_path):
    from dotkit.hooks import blocked_words

    base = write(tmp_path / "config.yaml", "blocked_words: [a]\nnot_a_real_key: 1\n")
    local = write(tmp_path / "config.local.yaml", "blocked_words: [acme, '']\nprofile: {role: x}\n")
    assert blocked_words(base, tmp_path / "missing.yaml") == ("a",)
    assert blocked_words(base, local) == ("acme",)
    write(local, "blocked_words: null\n")
    assert blocked_words(base, local) == ()


def test_the_commit_hook_reads_blocked_words_from_the_machine_dir(tmp_path, monkeypatch, capsys):
    # After spec 0011 config.local.yaml lives in ~/.config/dotfiles/; the hook must still see it.
    from dotkit import hooks

    machine = tmp_path / "machine"
    machine.mkdir()
    (machine / "config.local.yaml").write_text("blocked_words: [acme-secret-project]\n")
    monkeypatch.setenv("DOTFILES_MACHINE_DIR", str(machine))
    msg = tmp_path / "msg"
    msg.write_text("work on acme-secret-project\n")
    assert hooks.main([str(msg)]) == 1


def test_pre_commit_comes_from_uv_not_pipx_and_after_mise(make_ctx, monkeypatch):
    from dotkit.tasks import TASKS, hooks

    calls = []
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr(hooks, "_uv", lambda: ["uv"])
    monkeypatch.setattr(hooks, "run", lambda argv, **kw: calls.append(list(argv)))
    ctx = make_ctx(Config())
    (ctx.repo / ".git" / "hooks").mkdir(parents=True)
    assert "pipx" not in Hooks().packages(ctx)
    install = Hooks().plan(ctx)[0]
    assert install.summary == "install pre-commit (uv tool install)"
    install.apply()
    assert calls == [["uv", "tool", "install", "pre-commit"]]
    names = [t.name for t in TASKS]
    assert names.index("hooks") > names.index("mise")  # uv comes from mise


def test_a_hook_whose_pre_commit_is_gone_is_reinstalled(make_ctx, monkeypatch, tmp_path):
    # e.g. hooks made by a pipx pre-commit that has since been removed: every commit would fail.
    from dotkit.tasks import hooks

    monkeypatch.setattr(hooks, "_uv", lambda: ["uv"])
    ctx = make_ctx(Config())
    write(ctx.home / ".local/bin/pre-commit")
    python = tmp_path / "venv/bin/python"
    for hook in HOOK_TYPES:
        write(ctx.repo / ".git/hooks" / hook, f"#!/bin/sh\n# {MARKER}\nINSTALL_PYTHON={python}\n")
    assert [c.summary.split(" (")[0] for c in Hooks().plan(ctx)] == ["install the repo's commit checks"]
    write(python)  # the Python the hooks were made with exists again: nothing to do
    assert Hooks().plan(ctx) == []
