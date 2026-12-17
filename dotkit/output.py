"""Plan and apply output in Terraform's style (spec 0011).

Each change has an action: `+` add (green), `~` change (yellow), `-` remove (red), `-/+`
replace. Changes are indented under their task; skipped items are grey `#` lines; plan ends
with `Plan: 2 to add, 1 to change, 0 to remove.` and apply with `Apply complete! …`.
`--json` prints the same information as one JSON document and nothing else.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from typing import Any, TextIO

# The first word of a change's summary says what it does, when the task doesn't.
ADD_VERBS = {"install", "add", "create", "link", "use", "enable", "generate", "copy", "make", "clone"}
REMOVE_VERBS = {"remove", "uninstall", "delete", "purge", "prune", "unlink", "disable", "drop"}
REPLACE_VERBS = {"replace", "move", "reinstall", "swap"}
SYMBOLS = {"add": "+", "change": "~", "remove": "-", "replace": "-/+"}
COLORS = {"+": "32", "~": "33", "-": "31", "!": "31"}


def action_of(change: Any) -> str:
    """add, change, remove or replace: the change's own `action`, else its first verb."""
    if getattr(change, "action", ""):
        return change.action
    verb = change.summary.split(maxsplit=1)[0].lower() if change.summary else ""
    if verb in ADD_VERBS:
        return "add"
    if verb in REMOVE_VERBS:
        return "remove"
    if verb in REPLACE_VERBS:
        return "replace"
    return "change"


def _elapsed(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole}s" if whole < 60 else f"{whole // 60}m{whole % 60}s"


class Output:
    def __init__(
        self,
        stream: TextIO | None = None,
        *,
        color: bool | None = None,
        json_mode: bool = False,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.stream = stream or sys.stdout
        if color is None:
            color = self.stream.isatty() and "NO_COLOR" not in os.environ
        self.color = color and not json_mode
        self.json = json_mode
        self.clock = clock
        self.counts = {"add": 0, "change": 0, "remove": 0}
        self.items: list[dict[str, str]] = []
        self.skips: list[str] = []
        self.notes: list[str] = []
        self._started: float = 0.0
        self._planned_any = False
        self.tasks: list[str] = []  # tasks with at least one change, in order

    # -- building blocks ---------------------------------------------------------------

    def _print(self, text: str = "") -> None:
        if not self.json:
            print(text, file=self.stream, flush=True)

    def paint(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.color and text else text

    def symbol(self, action: str) -> str:
        if action == "replace":
            return f"{self.paint(COLORS['-'], '-')}/{self.paint(COLORS['+'], '+')}"
        mark = SYMBOLS[action]
        return self.paint(COLORS[mark], mark)

    def _task(self, task: str) -> None:
        if task not in self.tasks:
            self.tasks.append(task)

    def _count(self, action: str) -> None:
        if action == "replace":  # as in Terraform: one removed, one added
            self.counts["add"] += 1
            self.counts["remove"] += 1
        else:
            self.counts[action] += 1

    # -- plan --------------------------------------------------------------------------

    def plan_task(self, task: str, changes: list[Any]) -> None:
        """A task and its changes, indented under it."""
        actions = [action_of(c) for c in changes]
        if not self._planned_any:
            self._print()
            self._planned_any = True
        self._task(task)
        task_action = actions[0] if len(set(actions)) == 1 else "change"
        self._print(f"  {self.symbol(task_action)} {task}")
        for change, action in zip(changes, actions, strict=True):
            self._count(action)
            self.items.append(
                {"task": task, "action": action, "summary": change.summary, "status": "planned"}
            )
            self._print(f"      {self.symbol(action)} {change.summary}")

    # -- apply -------------------------------------------------------------------------

    def start(self, task: str, change: Any) -> None:
        action = action_of(change)
        self._count(action)
        self._task(task)
        self.items.append({"task": task, "action": action, "summary": change.summary, "status": "running"})
        self._started = self.clock()
        self._print(f"  {self.symbol(action)} {task}: {change.summary}…")

    def done(self, task: str, change: Any) -> None:
        self.items[-1]["status"] = "done"
        took = self.paint("2", f"(done after {_elapsed(self.clock() - self._started)})")
        self._print(f"  {self.symbol(action_of(change))} {task}: {change.summary} {took}")

    def failed(self, task: str, change: Any, error: str) -> None:
        if self.items:
            self.items[-1]["status"] = "failed"
        took = f"(failed after {_elapsed(self.clock() - self._started)})"
        self._print(f"  {self.paint(COLORS['!'], '!')} {task}: {change.summary} {self.paint('31', took)}")
        for line in error.strip().splitlines()[-25:]:
            self._print(f"      {line}")

    # -- the end -----------------------------------------------------------------------

    def skipped(self, lines: list[str]) -> None:
        if not lines:
            return
        self.skips += lines
        self._print()
        for line in lines:
            self._print(f"  {self.paint('2', f'# {line}')}")

    def note(self, line: str) -> None:
        self.notes.append(line)

    def finish(self, *, applying: bool) -> None:
        c = self.counts
        n = len(self.tasks)
        tasks = f"({n} task{'' if n == 1 else 's'})"
        if self.json:
            doc = {
                "changes": self.items,
                "skipped": self.skips,
                "notes": self.notes,
                "summary": {**c, "tasks": n},
            }
            print(json.dumps(doc, indent=2), file=self.stream, flush=True)
            return
        self._print()
        if not any(c.values()):
            self._print("No changes. This machine matches the configuration.")
        elif applying:
            done = f"{c['add']} added, {c['change']} changed, {c['remove']} removed {tasks}."
            self._print(self.paint("32", "Apply complete!") + f" {done}")
        else:
            self._print(f"Plan: {c['add']} to add, {c['change']} to change, {c['remove']} to remove {tasks}.")
        for line in self.notes:
            self._print(self.paint("33", "note: ") + line)
