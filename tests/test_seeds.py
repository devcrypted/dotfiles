"""Seeds: files copied into $HOME only when absent, for apps that rewrite their own config."""

from __future__ import annotations

from dataclasses import replace

import pytest
from conftest import apply, write

from dotkit.config import App, Config, ConfigError, Profile, Shells, load, resolve
from dotkit.tasks.seeds import Seeds


def _ctx(make_ctx, *seeds):
    ctx = make_ctx(Config(shells=Shells(default="bash", install=("bash",)), seeds=seeds))
    write(ctx.repo / "seed/example/.config/Example/Default/Preferences", '{"a": 1}\n')
    write(ctx.repo / "seed/example/.config/Example/notes.txt", "hello\n")
    return ctx


def test_the_task_is_off_without_seeds(make_ctx):
    assert not Seeds().enabled(make_ctx())
    assert Seeds().enabled(_ctx(make_ctx, "example"))


def test_missing_files_are_copied_with_their_folders(make_ctx):
    ctx = _ctx(make_ctx, "example")
    changes = Seeds().plan(ctx)
    assert [c.summary for c in changes] == [
        "seed ~/.config/Example/Default/Preferences",
        "seed ~/.config/Example/notes.txt",
    ]
    apply(changes)
    assert (ctx.home / ".config/Example/Default/Preferences").read_text() == '{"a": 1}\n'
    assert not (ctx.home / ".config/Example/Default/Preferences").is_symlink()


def test_a_second_run_changes_nothing(make_ctx):
    ctx = _ctx(make_ctx, "example")
    apply(Seeds().plan(ctx))
    assert Seeds().plan(ctx) == []


def test_an_existing_file_is_never_overwritten_even_when_it_differs(make_ctx):
    ctx = _ctx(make_ctx, "example")
    write(ctx.home / ".config/Example/Default/Preferences", "the app's own\n")
    apply(Seeds().plan(ctx))
    assert (ctx.home / ".config/Example/Default/Preferences").read_text() == "the app's own\n"
    assert (ctx.home / ".config/Example/notes.txt").exists()


def test_the_rule_is_simply_copy_when_absent_so_a_deleted_file_is_seeded_again(make_ctx):
    ctx = _ctx(make_ctx, "example")
    apply(Seeds().plan(ctx))
    (ctx.home / ".config/Example/notes.txt").unlink()
    assert [c.summary for c in Seeds().plan(ctx)] == ["seed ~/.config/Example/notes.txt"]


# -- config ------------------------------------------------------------------------------------


def test_an_app_names_the_seed_that_goes_with_it():
    config = Config(
        apps={"example": App(flatpak="org.example.App", seed="example")},
        profile=Profile(),
    )
    assert resolve(config, nvidia_gpu=False).seeds == ("example",)
    skipped = replace(config, profile=Profile(skip_apps=("example",)))
    assert resolve(skipped, nvidia_gpu=False).seeds == ()


def test_a_seed_that_is_not_in_the_repo_is_refused(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "seed").mkdir()
    base = tmp_path / "config.yaml"
    base.write_text("seeds: [nope]")
    with pytest.raises(ConfigError, match=r"seeds: no such seed 'nope'"):
        load(base, home_dir=tmp_path / "home")
    (tmp_path / "seed/nope").mkdir()
    assert load(base, home_dir=tmp_path / "home").seeds == ("nope",)


def test_an_apps_seed_is_checked_too(tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "seed").mkdir()
    base = tmp_path / "config.yaml"
    base.write_text("apps: {x: {flatpak: a.b.C, seed: missing}}")
    with pytest.raises(ConfigError, match=r"apps.x.seed: no such seed 'missing'"):
        load(base, home_dir=tmp_path / "home")
