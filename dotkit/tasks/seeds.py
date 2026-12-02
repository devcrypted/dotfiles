"""Copy files from seed/<name>/ into $HOME where they do not exist yet.

For apps that rewrite their own settings (a browser's Preferences), so a symlink would be
overwritten. The repo only gives them a first-run state: an existing file is never touched.
"""

from __future__ import annotations

import shutil
from functools import partial
from pathlib import Path

from .base import Change, Context, Task


class Seeds(Task):
    name = "seeds"
    summary = "Copy each file in seed/<name>/ into $HOME where it does not exist yet"

    def enabled(self, ctx: Context) -> bool:
        return bool(ctx.config.seeds)

    def plan(self, ctx: Context) -> list[Change]:
        changes = []
        for seed in ctx.config.seeds:
            root = ctx.repo / "seed" / seed
            for source in sorted(p for p in root.rglob("*") if p.is_file()):
                target = ctx.home / source.relative_to(root)
                if not (target.exists() or target.is_symlink()):
                    changes.append(Change(f"seed {ctx.show(target)}", partial(_copy, source, target)))
        return changes


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
