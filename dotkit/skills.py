"""Link Agent Skills into the AI tools on this machine (spec 0012).

skills/<name>/ (the project's, e.g. dotsmith) and user/skills/<name>/ (the user's own) are
linked into each found tool's skills folder. Only links that point into this repo are ever
changed or removed; anything else in those folders is left alone.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .tasks.base import Context


def _path(home: Path, text: str) -> Path:
    return home / text[2:] if text.startswith("~/") else Path(text)


def found(config: Any, home: Path) -> list[str]:
    """The AI tools on this machine: a command on PATH or a config folder present."""
    return [
        name
        for name, tool in config.ai_tools.items()
        if any(shutil.which(c) for c in tool.commands) or any(_path(home, d).exists() for d in tool.dirs)
    ]


def _skills(ctx: Context) -> list[Path]:
    roots = (ctx.repo / "skills", ctx.repo / "user" / "skills")
    return [
        d for root in roots if root.is_dir() for d in sorted(root.iterdir()) if (d / "SKILL.md").is_file()
    ]


def tools(ctx: Context) -> list[str]:
    return [t for t in found(ctx.config, ctx.home) if t not in ctx.config.skill.skip]


def desired(ctx: Context) -> dict[Path, Path]:
    """link in a tool's skills folder -> skill folder in the repo."""
    folders = {_path(ctx.home, ctx.config.ai_tools[t].skills) for t in tools(ctx)}
    return {folder / skill.name: skill for folder in sorted(folders) for skill in _skills(ctx)}


def _ours(link: Path, ctx: Context) -> bool:
    return link.is_symlink() and link.resolve().is_relative_to(ctx.repo.resolve())


def _existing(ctx: Context) -> list[Path]:
    """Every link of ours in any known skills folder."""
    folders = {_path(ctx.home, t.skills) for t in ctx.config.ai_tools.values()}
    return [p for f in folders if f.is_dir() for p in f.iterdir() if _ours(p, ctx)]


def status(ctx: Context) -> dict[str, Any]:
    want = desired(ctx)
    missing = [
        str(link) for link, src in want.items() if not (link.is_symlink() and link.resolve() == src.resolve())
    ]
    stale = [str(p) for p in _existing(ctx) if p not in want]
    return {"tools": tools(ctx), "skills": [s.name for s in _skills(ctx)], "missing": missing, "stale": stale}


def install(ctx: Context) -> dict[str, Any]:
    linked = []
    for link, source in desired(ctx).items():
        if link.is_symlink() and link.resolve() == source.resolve():
            continue
        if link.exists() and not _ours(link, ctx):
            ctx.note(f"skill: {ctx.show(link)} already exists and isn't ours; left as it is")
            continue
        link.parent.mkdir(parents=True, exist_ok=True)
        if link.is_symlink():
            link.unlink()
        link.symlink_to(source)
        linked.append(str(link))
    for path in _existing(ctx):
        if path not in desired(ctx):
            path.unlink()  # a skill or tool that's gone, or skipped on this machine
    return {"linked": linked, **status(ctx)}


def remove(ctx: Context) -> dict[str, Any]:
    removed = []
    for path in _existing(ctx):
        path.unlink()
        removed.append(str(path))
    return {"removed": removed}
