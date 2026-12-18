"""The `dots` command (spec 0011), installed from this repo with uv as an editable tool, so
it always runs the repo's current code. uv itself comes from mise (`tools` in config.yaml)."""

from __future__ import annotations

import shutil
import tomllib
from functools import partial
from pathlib import Path

from .. import completion
from ..system import output, run
from .base import Change, Context, Task

NAME = "dotsmith"  # the package, its uv tool folder and its command


class Dots(Task):
    name = "dots"
    summary = "Install the dotsmith command (alias `dots`) from this repo, with tab completion"

    def enabled(self, ctx: Context) -> bool:
        return ctx.config.dots_command

    def plan(self, ctx: Context) -> list[Change]:
        uv = _uv()
        if uv is None:
            ctx.note("dots: uv isn't installed yet (it comes from `tools` in config.yaml); rerun after mise")
            return []
        tool_dir = _tool_dir(uv)
        shells = [s for s in ctx.config.shells.install if s in completion.SHELLS]
        summary = f"write tab completion for dotsmith and dots ({', '.join(shells)})"
        write = Change(summary, partial(_write_completion, ctx, tool_dir, shells))
        if _installed_from(tool_dir) != ctx.repo.resolve():
            argv = [*uv, "tool", "install", "--force", "--editable", str(ctx.repo)]
            install = f"install the dotsmith command (uv tool install --editable {ctx.repo})"
            return [Change(install, partial(run, argv)), *([write] if shells else [])]
        exe = _command(tool_dir)
        stale = [s for s in shells if _read(_completion_file(ctx, s)) != _script(exe, s)]
        return [write] if stale else []


def _uv() -> list[str] | None:
    """How to run uv: on PATH, or through mise in the run that just installed it."""
    if shutil.which("uv"):
        return ["uv"]
    if shutil.which("mise"):
        return ["mise", "exec", "--", "uv"]
    return None


def _tool_dir(uv: list[str]) -> Path:
    return Path(output([*uv, "tool", "dir"]).strip() or Path.home() / ".local/share/uv/tools")


def _completion_file(ctx: Context, shell: str) -> Path:
    return ctx.home / ".config" / "dotfiles" / f"completion.{shell}"


def _read(path: Path) -> str:
    try:
        return path.read_text()
    except OSError:
        return ""


def _script(exe: Path | None, shell: str) -> str:
    return output([str(exe), "completion", shell]) if exe else ""


def _write_completion(ctx: Context, tool_dir: Path, shells: list[str]) -> None:
    """Generated once here, so starting a shell only reads a file (spec 0011)."""
    exe = _command(tool_dir)
    for shell in shells:
        path = _completion_file(ctx, shell)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_script(exe, shell))


def _receipt(tool_dir: Path) -> dict:
    try:
        return tomllib.loads((tool_dir / NAME / "uv-receipt.toml").read_text())["tool"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return {}


def _command(tool_dir: Path) -> Path | None:
    """The installed dotsmith command, when it exists."""
    paths = [
        Path(e["install-path"]) for e in _receipt(tool_dir).get("entrypoints", []) if e.get("name") == NAME
    ]
    return next((p for p in paths if p.exists()), None)


def _installed_from(tool_dir: Path) -> Path | None:
    """The repo an installed dotsmith was installed (editable) from, when its command exists."""
    requirements = _receipt(tool_dir).get("requirements", [])
    editable = next((r.get("editable") for r in requirements if r.get("name") == NAME), None)
    if not editable or _command(tool_dir) is None:
        return None
    return Path(editable).resolve()
