"""Keep the dotsmith skill linked into the AI tools found (spec 0012), when the machine's
profile says yes (`ai_skill`, asked once on the first run)."""

from __future__ import annotations

from functools import partial

from .. import skills
from .base import Change, Context, Task


class Skill(Task):
    name = "skill"
    summary = "Link the dotsmith skill into the AI tools on this machine (Claude Code, Codex, Cursor, ...)"

    def enabled(self, ctx: Context) -> bool:
        return bool(ctx.config.ai_tools)

    def plan(self, ctx: Context) -> list[Change]:
        wanted = ctx.config.profile.ai_skill if ctx.config.profile else True
        state = skills.status(ctx)
        if not wanted:
            if skills._existing(ctx):
                return [Change("remove the dotsmith skill links", partial(skills.remove, ctx))]
            return []
        if state["tools"] and (state["missing"] or state["stale"]):
            summary = f"link the dotsmith skill for {', '.join(state['tools'])}"
            return [Change(summary, partial(skills.install, ctx))]
        return []
