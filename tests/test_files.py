"""`dots which`, `edit`, `adopt`, `release`, `scan` (spec 0011)."""

from __future__ import annotations

import pytest
from conftest import write

from dotkit import files
from dotkit.config import Config, Shells
from dotkit.tasks.links import desired_links


@pytest.fixture
def ctx(make_ctx, monkeypatch):
    monkeypatch.setattr(files, "check", lambda repo, paths=None: {"ok": True, "findings": ""})
    return make_ctx(Config(shells=Shells(default="bash", install=("bash",)), modules=("git",)))


def _link_all(ctx):
    for target, source in desired_links(ctx).items():
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink() or target.exists():
            target.unlink()
        target.symlink_to(source)


def test_which_names_the_module_and_layer_of_a_managed_file(ctx):
    write(ctx.repo / "home/git/.config/git/config", "upstream\n")
    _link_all(ctx)
    found = files.which(ctx, str(ctx.home / ".config/git/config"))
    assert found == {
        "path": "~/.config/git/config",
        "module": "git",
        "layer": "upstream",
        "source": "home/git/.config/git/config",
    }


def test_which_says_when_a_file_is_not_managed(ctx):
    write(ctx.home / ".vimrc", "set number\n")
    assert files.which(ctx, str(ctx.home / ".vimrc"))["module"] is None


def test_edit_copies_an_upstream_file_into_the_user_layer_and_relinks_it(ctx):
    write(ctx.repo / "home/git/.config/git/config", "upstream\n")
    _link_all(ctx)
    result = files.edit(ctx, str(ctx.home / ".config/git/config"))
    mine = ctx.repo / "user/modules/git/.config/git/config"
    assert result["source"] == "user/modules/git/.config/git/config" and result["copied"] is True
    assert mine.read_text() == "upstream\n"
    assert (ctx.home / ".config/git/config").resolve() == mine
    assert files.edit(ctx, str(ctx.home / ".config/git/config"))["copied"] is False  # already yours


def test_edit_refuses_a_file_nothing_manages(ctx):
    write(ctx.home / ".vimrc", "x\n")
    with pytest.raises(files.FilesError, match="dots adopt"):
        files.edit(ctx, str(ctx.home / ".vimrc"))


def test_adopt_then_release_round_trips_a_file_byte_for_byte(ctx):
    original = b"set number\n\x00binary-safe\n"
    vimrc = ctx.home / ".vimrc"
    vimrc.write_bytes(original)
    result = files.adopt(ctx, [str(vimrc)], module="vim")
    assert result["module"] == "vim"
    assert vimrc.is_symlink() and vimrc.resolve() == ctx.repo / "user/modules/vim/.vimrc"
    assert ctx.home / ".vimrc" in desired_links(ctx)  # a user module is linked without config edits
    files.release(ctx, str(vimrc))
    assert not vimrc.is_symlink() and vimrc.read_bytes() == original
    assert not (ctx.repo / "user/modules/vim").exists()  # an emptied module goes away


def test_adopt_refuses_secrets_and_puts_everything_back(ctx, monkeypatch):
    monkeypatch.setattr(
        files, "check", lambda repo, paths=None: {"ok": False, "findings": ".netrc:1 password"}
    )
    netrc = write(ctx.home / ".netrc", "machine example.com password hunter2\n")
    with pytest.raises(files.FilesError, match=r"\.netrc:1 password"):
        files.adopt(ctx, [str(netrc)], module="net")
    assert not netrc.is_symlink() and "hunter2" in netrc.read_text()
    assert not (ctx.repo / "user/modules/net").exists()


def test_release_only_takes_back_the_users_own_files(ctx):
    write(ctx.repo / "home/git/.config/git/config", "upstream\n")
    _link_all(ctx)
    with pytest.raises(files.FilesError, match="shared"):
        files.release(ctx, str(ctx.home / ".config/git/config"))


def test_scan_lists_unmanaged_dotfiles_worth_adopting_and_flags_risky_ones(ctx):
    write(ctx.home / ".vimrc", "set number\n")
    write(ctx.home / ".config/htop/htoprc", "x\n")
    write(ctx.home / ".env", "TOKEN=x\n")
    write(ctx.home / ".cache/big/file", "x\n")  # caches are never suggested
    for noise in (
        ".zcompdump",
        ".zcompdump-host-5.9.zwc",
        ".xsession-errors.old",
        ".vscode-shared/x",
        ".bashrc.bak",
        ".config/monitors.xml~",
        ".claude.json.backup",  # editor and app backups
        ".bashrc",
        ".zshrc",
        ".gitconfig",
        ".profile",  # the installer manages these another way
    ):
        write(ctx.home / noise, "x\n")  # generated caches, logs and backups are never suggested
    write(ctx.repo / "home/git/.config/git/config", "upstream\n")
    _link_all(ctx)  # managed: not suggested
    found = {c["path"]: c for c in files.scan(ctx)["candidates"]}
    write(ctx.home / ".doppler/.doppler.yaml", "token: x\n")
    found = {c["path"]: c for c in files.scan(ctx)["candidates"]}
    assert set(found) == {"~/.vimrc", "~/.config/htop", "~/.env", "~/.doppler"}
    assert found["~/.env"]["risky"] and found["~/.doppler"]["risky"] and not found["~/.vimrc"]["risky"]


@pytest.mark.parametrize(
    ("name", "module"),
    [(".vimrc", "vim"), (".tmux.conf", "tmux"), (".gitconfig", "gitconfig"), (".zshrc", "zsh")],
)
def test_a_top_level_dotfile_gets_a_module_name_from_its_name(ctx, name, module):
    path = write(ctx.home / name, "x\n")
    assert files.adopt(ctx, [str(path)])["module"] == module


def test_adopt_refuses_when_it_cannot_check_for_secrets(ctx, monkeypatch):
    from dotkit.repo import RepoError

    def no_checker(repo, paths=None):
        raise RepoError("pre-commit isn't installed")

    monkeypatch.setattr(files, "check", no_checker)
    vimrc = write(ctx.home / ".vimrc", "set number\n")
    with pytest.raises(files.FilesError, match="can't check for secrets"):
        files.adopt(ctx, [str(vimrc)])
    assert not vimrc.is_symlink() and vimrc.read_text() == "set number\n"
