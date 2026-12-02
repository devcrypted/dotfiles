"""System packages from the distro archive."""

from __future__ import annotations

from ..config import names_for
from .base import Change, Context, Task


class Packages(Task):
    name = "packages"
    summary = "Install `packages` plus whatever enabled tasks need, in one package-manager transaction"

    def plan(self, ctx: Context) -> list[Change]:
        from . import TASKS  # late import: the registry imports this module

        wanted = list(ctx.config.packages)  # already resolved to this family's names
        for task in TASKS:
            if task.enabled(ctx):
                wanted += names_for(task.packages(ctx), ctx.facts.family)
        missing = ctx.pm.missing(wanted)
        if not missing:
            return []
        summary = f"install {len(missing)} package(s): {' '.join(missing)}"
        return [Change(summary, lambda: ctx.pm.install(missing))]
