"""Dotfiles back and forth (spec 0011): which, edit, adopt, release, scan.

The user's files live in user/modules/<module>/ (their layer); upstream's in home/<module>/.
`edit` copies an upstream file into the user's layer before it changes, so upstream
updates never collide with it. Every module folder in user/modules/ is linked.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from .adopt import AdoptError, _check, _files, _guess_module
from .repo import RepoError, check
from .tasks.base import Context
from .tasks.links import desired_links

MODULE_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
# Never suggested by `scan`: caches, app data, package managers, keys.
SCAN_SKIP = {
    ".cache",
    ".local",
    ".var",
    ".npm",
    ".cargo",
    ".rustup",
    ".mozilla",
    ".pki",
    ".ssh",
    ".gnupg",
    ".vscode",
    ".java",
    ".gradle",
    ".m2",
    ".nv",
    ".dotnet",
    ".docker",
    ".kube",
    ".aws",
    ".azure",
    ".oh-my-zsh",
    ".bash_history",
    ".zsh_history",
    ".python_history",
    ".lesshst",
    ".wget-hsts",
    ".viminfo",
    ".sudo_as_admin_successful",
    ".dotfiles",
    ".Xauthority",
    ".ICEauthority",
    ".xsession-errors",
    # Managed another way: shells (managed block), git (machine-local identity), distro defaults.
    ".bashrc",
    ".zshrc",
    ".gitconfig",
    ".profile",
    ".bash_logout",
}
SCAN_SKIP_CONFIG = {
    "google-chrome",
    "BraveSoftware",
    "Code",
    "discord",
    "Slack",
    "chromium",
    "Microsoft",
    "pulse",
    "dconf",
    "ibus",
    "mise",
    "dotfiles",
    "gh",
    "autostart",
    "systemd",
}
# Generated caches, logs and backups: never settings worth keeping.
SCAN_NOISE = re.compile(
    r"^\.(zcompdump.*|xsession-errors.*|vscode.*)$|(\.(old|bak|backup|zwc|swp|tmp|log)|~)$"
)
RISKY = re.compile(
    r"(?i)(^|/)(\.env(\..*)?|\.netrc|\.pgpass|\.npmrc|\.pypirc|\.doppler|.*credential.*|.*token.*|.*secret.*"
    r"|.*auth.*|.*\.pem|.*\.key)$"
)
SCAN_MAX_BYTES = 1_000_000  # bigger folders are app data, not settings


class FilesError(Exception):
    pass


def _user(ctx: Context) -> Path:
    return ctx.repo / "user" / "modules"


def _module_of(ctx: Context, source: Path) -> tuple[str, str]:
    """(module, layer) for a source file in the repo."""
    rel = source.relative_to(ctx.repo).parts
    return (rel[2], "user") if rel[:2] == ("user", "modules") else (rel[1], "upstream")


def _target(path: str) -> Path:
    return Path(path).expanduser().absolute()


def which(ctx: Context, path: str) -> dict[str, Any]:
    target = _target(path)
    source = desired_links(ctx).get(target)
    if source is None:
        return {"path": ctx.show(target), "module": None, "layer": None, "source": None}
    module, layer = _module_of(ctx, source)
    return {
        "path": ctx.show(target),
        "module": module,
        "layer": layer,
        "source": str(source.relative_to(ctx.repo)),
    }


def edit(ctx: Context, path: str) -> dict[str, Any]:
    """Make the file the user's own: an upstream file is copied into user/modules first."""
    found = which(ctx, path)
    if found["module"] is None:
        raise FilesError(
            f"{found['path']} isn't managed by the dotfiles; bring it in with `dots adopt {path}`"
        )
    target = _target(path)
    copied = found["layer"] == "upstream"
    if copied:
        source = ctx.repo / found["source"]
        mine = _user(ctx) / found["module"] / source.relative_to(ctx.repo / "home" / found["module"])
        mine.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, mine)
        target.unlink()
        target.symlink_to(mine)
        found = which(ctx, path)
    return {**found, "copied": copied}


def adopt(ctx: Context, paths: list[str], *, module: str | None = None) -> dict[str, Any]:
    """Move files into user/modules/<module>/ and link them back; refuses secrets."""
    try:
        sources = [_check(_target(p), ctx.repo, ctx.home) for p in paths]
        name = module or _guess(sources, ctx.home)
    except AdoptError as exc:
        raise FilesError(str(exc)) from None
    if not MODULE_NAME.match(name):
        raise FilesError(f"invalid module name {name!r} (use a-z, 0-9, ., _ and -)")
    files = sorted({f for s in sources for f in _files(s)})
    moves = [(f, _user(ctx) / name / f.relative_to(ctx.home)) for f in files]
    taken = [str(dest.relative_to(ctx.repo)) for _, dest in moves if dest.exists()]
    if not files or taken:
        raise FilesError(
            f"already in your layer: {', '.join(taken)}" if taken else "no regular files to adopt"
        )
    for source, dest in moves:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(source, dest)
        source.symlink_to(dest)
    try:
        result = check(ctx.repo, [str(dest.relative_to(ctx.repo)) for _, dest in moves])
    except RepoError as exc:
        result = {"ok": False, "findings": f"can't check for secrets, so nothing was adopted: {exc}"}
    if not result["ok"]:
        for source, dest in moves:
            source.unlink()
            shutil.move(dest, source)
            _prune(dest.parent, _user(ctx))
        raise FilesError(f"not adopted: secrets or personal data found\n{result['findings']}")
    return {"module": name, "adopted": [ctx.show(s) for s, _ in moves]}


def _guess(sources: list[Path], home: Path) -> str:
    """~/.vimrc -> vim, ~/.tmux.conf -> tmux; ~/.config/<tool>/... as before."""
    if len(sources) == 1 and sources[0].parent == home:
        name = sources[0].name.lstrip(".")
        for ending in (".conf", ".toml", ".yaml", ".yml", ".json", ".ini", "rc"):
            if name.endswith(ending) and len(name) > len(ending):
                return name[: -len(ending)]
        return name
    return _guess_module(sources, home)


def release(ctx: Context, path: str) -> dict[str, Any]:
    """Give a file of the user's layer back as a real file (the reverse of adopt)."""
    found = which(ctx, path)
    if found["module"] is None:
        raise FilesError(f"{found['path']} isn't managed by the dotfiles")
    if found["layer"] != "user":
        raise FilesError(
            f"{found['path']} is a shared file from home/{found['module']}/; turn that module off instead, "
            "or `dots edit` it to keep your own copy"
        )
    target, source = _target(path), ctx.repo / found["source"]
    target.unlink()
    shutil.move(source, target)
    _prune(source.parent, _user(ctx))
    return {"released": found["path"], "module": found["module"]}


def _prune(folder: Path, stop: Path) -> None:
    """Remove empty folders from ``folder`` up to (not including) ``stop``."""
    while folder != stop and folder.is_relative_to(stop) and folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
        folder = folder.parent


def _small(path: Path) -> bool:
    total = 0
    for f in path.rglob("*") if path.is_dir() else [path]:
        if f.is_file() and not f.is_symlink():
            total += f.stat().st_size
            if total > SCAN_MAX_BYTES:
                return False
    return True


def _unmanaged(path: Path) -> bool:
    """Has at least one real (not linked) file."""
    if path.is_symlink():
        return False
    if path.is_file():
        return True
    return any(f.is_file() and not f.is_symlink() for f in path.rglob("*"))


def scan(ctx: Context) -> dict[str, Any]:
    """Dotfiles in $HOME that nothing manages yet and look like settings worth keeping."""
    candidates = []
    entries = [
        p
        for p in ctx.home.iterdir()
        if p.name.startswith(".") and p.name not in SCAN_SKIP and not SCAN_NOISE.search(p.name)
    ]
    config = ctx.home / ".config"
    if config.is_dir():
        entries += [
            p for p in config.iterdir() if p.name not in SCAN_SKIP_CONFIG and not SCAN_NOISE.search(p.name)
        ]
    for path in sorted(entries):
        if path == config or not _unmanaged(path) or not _small(path):
            continue
        candidates.append({"path": ctx.show(path), "risky": bool(RISKY.search(path.name))})
    return {"candidates": candidates}
