"""The user's ~/.dotfiles as a repo (spec 0011): init, update, check, save, doctor.

The user changes only `user/`; upstream (our repo, the `upstream` remote) ships everything
else. So merging upstream never conflicts with the user's own work, and `save` commits only
`user/`. Each function returns a dict, printed as text or, with --json, as JSON.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

USER_LAYOUT = ("modules", "presets")
USER_CONFIG = """\
# Your own settings, shared by all your machines (spec 0011). Merged over config.yaml and the
# preset, under each machine's profile. Same keys as config.yaml, e.g.:
#   aliases: {gs: git status}
#   apps: {zed: null}          # null removes something config.yaml or a preset adds
#   modules: [vim]             # links user/modules/vim/ into $HOME
"""
# Hooks that keep secrets and personal data out of the user's layer (.pre-commit-config.yaml).
CHECKS = (
    ("--hook-stage", "manual", "gitleaks-user"),  # scans user/, staged or not
    ("forbidden-files",),
    ("blocked-words",),
)


class RepoError(Exception):
    pass


def _git(repo: Path, *argv: str, check: bool = True) -> str:
    result = subprocess.run(["git", *argv], cwd=repo, capture_output=True, text=True, check=False)
    if check and result.returncode != 0:
        raise RepoError(f"`git {' '.join(argv)}` failed: {(result.stderr or result.stdout).strip()}")
    return result.stdout


def _gh(*argv: str) -> str:
    try:
        result = subprocess.run(["gh", *argv], capture_output=True, text=True, check=False)
    except FileNotFoundError:
        raise RepoError("the GitHub CLI (gh) isn't installed") from None
    if result.returncode != 0:
        raise RepoError(f"`gh {' '.join(argv)}` failed: {(result.stderr or result.stdout).strip()}")
    return result.stdout


def _remote(repo: Path, name: str) -> str:
    return _git(repo, "remote", "get-url", name, check=False).strip()


def _same(a: str, b: str) -> bool:
    def norm(url: str) -> str:
        return url.strip().rstrip("/").removesuffix(".git").lower()

    return bool(a) and norm(a) == norm(b)


def _changed(repo: Path) -> list[str]:
    """Tracked files changed in the work tree (not new files), repo-relative."""
    lines = _git(repo, "status", "--porcelain", "--untracked-files=no").splitlines()
    return [line[3:].split(" -> ")[-1] for line in lines if line.strip()]


def _user_files(repo: Path) -> list[str]:
    tracked = _git(repo, "ls-files", "user/").split()
    new = _git(repo, "ls-files", "--others", "--exclude-standard", "user/").split()
    return sorted({*tracked, *new})


# -- commands ----------------------------------------------------------------------------


def init(repo: Path, *, upstream: str, private: bool = False, name: str = "dotfiles") -> dict[str, Any]:
    """Create user/ and name our repo `upstream`; with ``private``, make the user's own private
    GitHub copy (`origin`). A fork of a public repo can't be private, so it's a copy."""
    created = []
    user = repo / "user"
    for folder in USER_LAYOUT:
        if not (user / folder).is_dir():
            (user / folder).mkdir(parents=True)
            created.append(f"user/{folder}/")
    if not (user / "config.yaml").exists():
        (user / "config.yaml").write_text(USER_CONFIG)
        created.append("user/config.yaml")
    if not _remote(repo, "upstream"):
        _git(repo, "remote", "add", "upstream", upstream)
    if private and _same(_remote(repo, "origin"), upstream):
        _git(repo, "remote", "remove", "origin")
        _gh("repo", "create", name, "--private", "--source", str(repo), "--remote", "origin", "--push")
    origin = _remote(repo, "origin")
    return {
        "repo": str(repo),
        "upstream": _remote(repo, "upstream"),
        "origin": origin,
        "private_copy": bool(origin) and not _same(origin, upstream),
        "created": created,
    }


def update(repo: Path) -> dict[str, Any]:
    """Merge upstream's newest into the user's repo. Never with local edits outside user/,
    and a conflict is backed out completely."""
    outside = [p for p in _changed(repo) if not p.startswith("user/")]
    if outside:
        raise RepoError(
            f"local edits outside user/: {', '.join(outside)}. Move each into your own layer with "
            "`dots edit <path>` (or commit it), then rerun; nothing was changed"
        )
    remote = "upstream" if _remote(repo, "upstream") else "origin"
    _git(repo, "fetch", "--quiet", remote)
    branch = next(
        (
            b
            for b in ("main", "master")
            if _git(repo, "rev-parse", "--verify", "-q", f"{remote}/{b}", check=False)
        ),
        None,
    )
    if branch is None:
        raise RepoError(f"{remote} has no main or master branch")
    ref = f"{remote}/{branch}"
    count = int(_git(repo, "rev-list", "--count", f"HEAD..{ref}").strip() or 0)
    if count:
        merged = subprocess.run(
            ["git", "merge", "--no-edit", "--quiet", ref],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
        if merged.returncode != 0:
            files = _git(repo, "diff", "--name-only", "--diff-filter=U").split()
            _git(repo, "merge", "--abort", check=False)
            raise RepoError(
                f"conflict with {ref} in {', '.join(files) or 'the merge'}: those files were edited both "
                "here and upstream. Nothing was changed; move your edits into user/ (`dots edit`) and rerun"
            )
    return {"merged": count, "from": ref}


def _run_hooks(argv: list[str], cwd: Path) -> tuple[int, str]:
    try:
        # uv installs pre-commit into ~/.local/bin, which a plain script's PATH may lack.
        local_bin = str(Path.home() / ".local" / "bin")
        env = {**os.environ, "PATH": os.pathsep.join([os.environ.get("PATH", ""), local_bin])}
        result = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False, env=env)
    except FileNotFoundError:
        raise RepoError("pre-commit isn't installed; `./install.sh` sets it up (the hooks task)") from None
    return result.returncode, (result.stdout + result.stderr).strip()


def check(repo: Path, paths: list[str] | None = None) -> dict[str, Any]:
    """Secrets and personal data in the user's layer, with the repo's own commit checks."""
    files = paths if paths is not None else _user_files(repo)
    if not files:
        return {"ok": True, "findings": ""}
    findings = []
    for hook in CHECKS:
        argv = ["pre-commit", "run", *hook]
        if hook[0] != "--hook-stage":
            argv += ["--files", *files]
        code, out = _run_hooks(argv, repo)
        if code != 0:
            findings.append(out)
    return {"ok": not findings, "findings": "\n".join(findings)}


def save(repo: Path, *, message: str, push: bool = False) -> dict[str, Any]:
    """Check the user's layer, commit it (only user/), and push it when asked."""
    upstream = _remote(repo, "upstream")
    origin = _remote(repo, "origin")
    if push and (not upstream or _same(origin, upstream)):
        raise RepoError("origin is the shared upstream repo, not yours: run `dots init --private` first")
    result = check(repo)
    if not result["ok"]:
        raise RepoError(f"not saved: secrets or personal data found\n{result['findings']}")
    _git(repo, "add", "--all", "user/")
    staged = _git(repo, "diff", "--cached", "--name-only").split()
    outside = [p for p in _changed(repo) if not p.startswith("user/")]
    if staged:
        _git(repo, "commit", "--quiet", "-m", message)
        if push:
            _git(repo, "push", "--quiet", "origin", "HEAD")
    return {"committed": staged, "outside_user": outside, "pushed": push and bool(staged)}


def doctor(repo: Path) -> dict[str, Any]:
    """Health of the user's repo: each check with ok and what to do when it isn't."""
    upstream, origin = _remote(repo, "upstream"), _remote(repo, "origin")
    home_repo = Path.home() / ".dotfiles"
    checks = [
        (
            "location",
            repo.resolve() == home_repo.resolve(),
            f"move it: mv {repo} ~/.dotfiles && ~/.dotfiles/install.sh (links and dots are repaired)",
        ),
        ("user layer", (repo / "user").is_dir(), "run `dots init`"),
        ("upstream remote", bool(upstream), "run `dots init`"),
        (
            "private copy",
            bool(origin) and bool(upstream) and not _same(origin, upstream),
            "run `dots init --private` to keep your changes in your own private repo",
        ),
        (
            "edits only in user/",
            not [p for p in _changed(repo) if not p.startswith("user/")],
            "use `dots edit`",
        ),
    ]
    return {"checks": [{"name": n, "ok": ok, "fix": "" if ok else fix} for n, ok, fix in checks]}
