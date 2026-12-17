"""The `dots` command (spec 0011), installed from this repo with uv as an editable tool, so
it always runs the repo's current code. uv itself comes from mise (`tools` in config.yaml)."""

from __future__ import annotations

import shutil
import tomllib
from functools import partial
from pathlib import Path

from ..system import output, run
from .base import Change, Context, Task


class Dots(Task):
    name = "dots"
    summary = "Install the `dots` command from this repo (uv tool install --editable)"

    def enabled(self, ctx: Context) -> bool:
        return ctx.config.dots_command

    def plan(self, ctx: Context) -> list[Change]:
        uv = _uv()
        if uv is None:
            ctx.note("dots: uv isn't installed yet (it comes from `tools` in config.yaml); rerun after mise")
            return []
        if _installed_from(_tool_dir(uv)) == ctx.repo.resolve():
            return []
        argv = [*uv, "tool", "install", "--force", "--editable", str(ctx.repo)]
        summary = f"install the dots command (uv tool install --editable {ctx.repo})"
        return [Change(summary, partial(run, argv))]


def _uv() -> list[str] | None:
    """How to run uv: on PATH, or through mise in the run that just installed it."""
    if shutil.which("uv"):
        return ["uv"]
    if shutil.which("mise"):
        return ["mise", "exec", "--", "uv"]
    return None


def _tool_dir(uv: list[str]) -> Path:
    return Path(output([*uv, "tool", "dir"]).strip() or Path.home() / ".local/share/uv/tools")


def _installed_from(tool_dir: Path) -> Path | None:
    """The repo an installed `dots` was installed (editable) from, when its command exists."""
    try:
        receipt = tomllib.loads((tool_dir / "dots" / "uv-receipt.toml").read_text())["tool"]
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return None
    commands = [Path(e["install-path"]) for e in receipt.get("entrypoints", []) if e.get("name") == "dots"]
    editable = next(
        (r.get("editable") for r in receipt.get("requirements", []) if r.get("name") == "dots"), None
    )
    if not editable or not any(c.exists() for c in commands):
        return None
    return Path(editable).resolve()
