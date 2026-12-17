"""System snapshots: Timeshift (Debian family) or Snapper (Fedora), set from `snapshots`.

One-time: runs again when `snapshots` changes or a snapshot tool gets installed, so
changes made later in the tool's own GUI are not fought on every run.
"""

from __future__ import annotations

import json
import shutil
from functools import partial
from pathlib import Path

from .. import system
from ..config import Exclude, Keep
from ..system import install_file, output, run
from .base import Change, Context, Task

TIMESHIFT_DIR = Path("/etc/timeshift")
SNAPPER_CONFIGS = Path("/etc/snapper/configs")
TOOLS = ("timeshift", "snapper")
KINDS = ("hourly", "daily", "weekly", "monthly", "boot")
TIMELINE = ("hourly", "daily", "weekly", "monthly")  # Snapper has no boot snapshots


class Snapshots(Task):
    name = "snapshots"
    summary = "Set how many Timeshift or Snapper snapshots to keep and what they leave out"
    once = True

    def enabled(self, ctx: Context) -> bool:
        return not ctx.facts.wsl and not system.in_container()

    def fingerprint(self, ctx: Context) -> object:
        snapshots = ctx.config.snapshots
        return {
            "keep": vars(snapshots.keep),
            "exclude": sorted(snapshots.exclude),
            "tools": [t for t in TOOLS if shutil.which(t)],
        }

    def plan(self, ctx: Context) -> list[Change]:
        snapshots, changes = ctx.config.snapshots, []
        kept = _describe(snapshots.keep)
        if shutil.which("timeshift"):
            path = TIMESHIFT_DIR / "timeshift.json"
            fresh = not path.exists()
            current = _read_json(TIMESHIFT_DIR / "default.json" if fresh else path)
            uuid, btrfs_root = _root()
            desired = timeshift_config(
                current, snapshots.keep, snapshots.exclude, uuid=uuid, btrfs_root=btrfs_root, fresh=fresh
            )
            if fresh or desired != current:
                summary = f"set up Timeshift: keep {kept}; exclude {len(snapshots.exclude)} folders"
                content = (json.dumps(desired, indent=2) + "\n").encode()
                changes.append(Change(summary, partial(install_file, path, content)))
        if shutil.which("snapper"):
            changes.append(Change(f"set up Snapper (root): keep {kept}", partial(_snapper, snapshots.keep)))
        return changes


def timeshift_config(
    current: dict,
    keep: Keep,
    exclude: dict[str, Exclude],
    *,
    uuid: str,
    btrfs_root: bool,
    fresh: bool = False,
) -> dict:
    """``current`` (Timeshift's JSON, all values strings) with schedules from ``keep`` and
    the excluded folders added. Exclusions only matter in rsync mode (ext4): in btrfs mode
    the `btrfs` task keeps those folders out with subvolumes. A fresh config also names
    the device: the root filesystem, in btrfs mode when root is Ubuntu's `@` subvolume."""
    out = dict(current)
    for kind in KINDS:
        count = getattr(keep, kind)
        out[f"schedule_{kind}"] = "true" if count else "false"
        if count:
            out[f"count_{kind}"] = str(count)
    patterns = list(out.get("exclude", []))
    patterns += [p for path in exclude if (p := f"{path.rstrip('/')}/**") not in patterns]
    out["exclude"] = patterns
    if fresh:
        out["backup_device_uuid"] = uuid
        out["btrfs_mode"] = "true" if btrfs_root else "false"
        out["do_first_run"] = "false"
    return out


def snapper_settings(keep: Keep) -> list[str]:
    """`snapper set-config` arguments for the root config."""
    create = any(getattr(keep, kind) for kind in TIMELINE)
    return [
        f"TIMELINE_CREATE={'yes' if create else 'no'}",
        "TIMELINE_CLEANUP=yes",
        *(f"TIMELINE_LIMIT_{kind.upper()}={getattr(keep, kind)}" for kind in TIMELINE),
        "TIMELINE_LIMIT_YEARLY=0",
    ]


def _snapper(keep: Keep) -> None:
    if not (SNAPPER_CONFIGS / "root").exists():
        run(["snapper", "-c", "root", "create-config", "/"], root=True)
    run(["snapper", "-c", "root", "set-config", *snapper_settings(keep)], root=True)
    timers = ["snapper-timeline.timer", "snapper-cleanup.timer"]
    if not any(getattr(keep, kind) for kind in TIMELINE):
        timers = timers[1:]
    run(["systemctl", "enable", "--now", *timers], root=True)


def _describe(keep: Keep) -> str:
    kept = [f"{getattr(keep, kind)} {kind}" for kind in KINDS if getattr(keep, kind)]
    return ", ".join(kept) or "no scheduled snapshots"


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _root() -> tuple[str, bool]:
    """The root filesystem's UUID, and whether it is btrfs subvolume `@` (Ubuntu layout)."""
    fields = output(["findmnt", "-n", "-o", "UUID,FSTYPE,OPTIONS", "/"]).split()
    uuid, fstype, options = [*fields, "", "", ""][:3]
    subvol = next((o.split("=", 1)[1] for o in options.split(",") if o.startswith("subvol=")), "")
    return uuid, fstype == "btrfs" and subvol.lstrip("/") == "@"
