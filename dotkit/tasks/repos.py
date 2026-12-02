"""Third-party package repositories declared under `apt_repos` (Debian family) or
`dnf_repos` (Fedora)."""

from __future__ import annotations

from functools import partial

from .base import Change, Context, Task


class Repos(Task):
    name = "repos"
    summary = "Add each `apt_repos`/`dnf_repos` entry (signed) and install its packages"

    def enabled(self, ctx: Context) -> bool:
        return bool(ctx.pm.declared(ctx.config) or ctx.state.get(ctx.pm.state_key))

    def plan(self, ctx: Context) -> list[Change]:
        pm, kind, changes = ctx.pm, ctx.facts.pm_name, []
        declared = pm.declared(ctx.config)
        duplicates = pm.duplicates()
        for name, other in duplicates.items():
            summary = f"remove {kind} repo {name}: {other} already provides it"
            changes.append(Change(summary, partial(pm.remove_repo, name)))
        for name, repo in declared.items():
            if not pm.current(name, repo):
                changes.append(Change(f"add {kind} repo {name}", partial(pm.add, name, repo)))
            missing = pm.missing(repo.packages)
            if missing:
                summary = f"install from {name}: {' '.join(missing)}"
                changes.append(Change(summary, partial(pm.install, missing)))
        # Repos we added earlier but that were removed from the config. Their packages
        # stay installed: removing software is a decision to make by hand.
        for name in sorted(set(ctx.state.get(pm.state_key, [])) - declared.keys() - duplicates.keys()):
            changes.append(Change(f"remove {kind} repo {name}", partial(pm.remove_repo, name)))
        return changes

    def commit(self, ctx: Context) -> None:
        ctx.state.put(ctx.pm.state_key, sorted(ctx.pm.declared(ctx.config)))
