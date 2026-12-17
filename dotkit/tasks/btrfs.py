"""On a btrfs root: heavy folders in their own subvolumes, and stuck space given back.

Snapshots of a subvolume (Timeshift's `@`, Snapper's `root`) never include other
subvolumes, so every `snapshots.exclude` folder becomes a top-level subvolume of its own,
mounted through /etc/fstab. Existing data is copied in with reflinks where btrfs allows
(instant, no extra space). btrfs also keeps space allocated in half-empty chunks until a balance returns it;
`btrfs.balance` installs a monthly balance timer and runs it once when much is stuck.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import tempfile
from functools import partial
from pathlib import Path

from .. import system
from ..config import Exclude
from ..system import output, run
from .base import Change, Context, Task

FSTAB = Path("/etc/fstab")
UNIT_DIR = Path("/etc/systemd/system")
SERVICE = "dotfiles-btrfs-balance.service"
TIMER = "dotfiles-btrfs-balance.timer"
UNITS = (SERVICE, TIMER)
REPO_UNITS = Path("etc/systemd/system")  # under the repo; the balance options live there
_GIB = 1024**3
_MIN_STUCK = 10 * _GIB


class Btrfs(Task):
    name = "btrfs"
    summary = "On a btrfs root: keep heavy folders out of snapshots and give back stuck space"

    def enabled(self, ctx: Context) -> bool:
        return system.root_fs() == "btrfs" and not ctx.facts.wsl and not system.in_container()

    def plan(self, ctx: Context) -> list[Change]:
        changes = []
        if ctx.config.btrfs.balance:
            if not (_installed(ctx) and _enabled(TIMER)):
                summary = f"install a monthly btrfs balance timer ({TIMER})"
                changes.append(Change(summary, partial(_install, ctx)))
            stuck = stuck_bytes(*_data_space())
            if stuck:
                gib = stuck // _GIB
                summary = f"balance btrfs now: give back ~{gib} GiB held in half-empty chunks (takes minutes)"
                changes.append(Change(summary, partial(run, ["systemctl", "start", SERVICE], root=True)))
        elif (UNIT_DIR / TIMER).exists():
            changes.append(Change("remove the monthly btrfs balance timer", _uninstall))
        for path, entry in ctx.config.snapshots.exclude.items():
            if _separate(path):
                continue
            name = subvolume_name(path)
            if Path(path).exists():
                summary = f"move {path} into its own btrfs subvolume {name}, left out of snapshots"
                if entry.stop:
                    summary += f" (stops {', '.join(entry.stop)} while it moves)"
            else:
                summary = f"create {path} as a new, empty btrfs subvolume {name}, left out of snapshots"
            changes.append(Change(summary, partial(_move, ctx, path, entry)))
        return changes


def subvolume_name(path: str) -> str:
    """The top-level subvolume for ``path``: "/var/lib/docker" -> "@var-lib-docker"."""
    return "@" + path.strip("/").replace("/", "-")


def mount_options(root_options: str, name: str) -> str:
    """Root's mount options with its own subvolume swapped for ``name``."""
    kept = [o for o in root_options.split(",") if o and not o.startswith(("subvol=", "subvolid="))]
    return ",".join([*(kept or ["defaults"]), f"subvol=/{name}"])


def fstab_line(fstab: str, path: str, uuid: str, root_options: str) -> str | None:
    """The /etc/fstab line that mounts ``path``'s subvolume, or None when ``path`` is listed."""
    for line in fstab.splitlines():
        fields = line.split()
        if len(fields) >= 2 and not fields[0].startswith("#") and fields[1] == path:
            return None
    return f"UUID={uuid} {path} btrfs {mount_options(root_options, subvolume_name(path))} 0 0\n"


def stuck_bytes(total: int, used: int) -> int:
    """Space held in half-empty data chunks, when worth a balance: at least 10 GiB and
    more than half of the chunk space. After `-dusage=50` every chunk is over half full,
    so this never asks for a balance that can't help."""
    free = total - used
    return free if free >= _MIN_STUCK and free * 2 > total else 0


def _move(ctx: Context, path: str, entry: Exclude) -> None:
    name, exists = subvolume_name(path), Path(path).exists()
    if exists and (blockers := _blockers(path)):
        ctx.note(f"btrfs: skipped {path}: it holds {blockers[0]} (a subvolume or mount); move it by hand")
        return
    uuid, options = _root()
    stopped = [u for u in entry.stop if _active(u)]
    restart = [u for u in entry.restart if _active(u)]
    if stopped:
        run(["systemctl", "stop", *stopped], root=True)
    try:
        created = _create(uuid, name, path if exists else None)
        old = f"{path}.dotkit-old"
        if exists:
            run(["mv", path, old], root=True)
        run(["mkdir", "-p", path], root=True)
        try:
            run(["mount", "-o", mount_options(options, name), f"UUID={uuid}", path], root=True)
        except Exception:
            run(["rmdir", path], root=True, check=False)
            if exists:
                run(["mv", old, path], root=True)
            if created:
                _delete(uuid, name)
            raise
        if exists:
            # The mounted subvolume's own root takes the old folder's owner and mode.
            run(["chown", f"--reference={old}", path], root=True)
            run(["chmod", f"--reference={old}", path], root=True)
        if shutil.which("restorecon"):  # SELinux (Fedora): label the new mount point
            run(["restorecon", path], root=True, check=False)
        line = fstab_line(FSTAB.read_text(), path, uuid, options)
        if line:
            run(["tee", "-a", str(FSTAB)], root=True, input=line)
            run(["systemctl", "daemon-reload"], root=True)  # systemd's mount units follow fstab
        if exists and created:
            run(["rm", "-rf", old], root=True)
        elif exists:
            ctx.note(f"btrfs: {name} already existed, so {path} now shows it; the old data is in {old}")
    finally:
        if stopped:
            run(["systemctl", "start", *reversed(stopped)], root=True)
    if restart:
        run(["systemctl", "restart", *restart], root=True)


def _create(uuid: str, name: str, source: str | None) -> bool:
    """Create top-level subvolume ``name`` (unless it exists) holding a reflink copy of
    ``source``. Returns whether it was created."""
    with _top_level(uuid) as top:
        target = top / name
        if target.exists():
            return False
        run(["btrfs", "subvolume", "create", str(target)], root=True)
        if source:
            try:
                # Clones where btrfs can; files marked no-copy-on-write (journald's) can't be
                # cloned, so those are copied.
                run(["cp", "-a", "--reflink=auto", f"{source}/.", str(target)], root=True)
            except Exception:
                run(["btrfs", "subvolume", "delete", str(target)], root=True, check=False)
                raise
        return True


def _delete(uuid: str, name: str) -> None:
    with _top_level(uuid) as top:
        run(["btrfs", "subvolume", "delete", str(top / name)], root=True, check=False)


class _top_level:
    """The filesystem's top level (subvolid 5), mounted at a temporary folder."""

    def __init__(self, uuid: str) -> None:
        self.uuid = uuid

    def __enter__(self) -> Path:
        self.dir = Path(tempfile.mkdtemp(prefix="dotkit-btrfs-"))
        run(["mount", "-o", "subvolid=5", f"UUID={self.uuid}", str(self.dir)], root=True)
        return self.dir

    def __exit__(self, *exc: object) -> None:
        run(["umount", str(self.dir)], root=True, check=False)
        with contextlib.suppress(OSError):
            self.dir.rmdir()


def _install(ctx: Context) -> None:
    for unit in UNITS:
        src, dest = ctx.repo / REPO_UNITS / unit, UNIT_DIR / unit
        run(["install", "-D", "-m", "0644", str(src), str(dest)], root=True)
    run(["systemctl", "daemon-reload"], root=True)
    run(["systemctl", "enable", "--now", TIMER], root=True)


def _uninstall() -> None:
    run(["systemctl", "disable", "--now", TIMER], root=True, check=False)
    run(["rm", "-f", *(str(UNIT_DIR / u) for u in UNITS)], root=True)
    run(["systemctl", "daemon-reload"], root=True)


def _installed(ctx: Context) -> bool:
    for unit in UNITS:
        dest, src = UNIT_DIR / unit, ctx.repo / REPO_UNITS / unit
        if not dest.is_file() or dest.read_text() != src.read_text():
            return False
    return True


def _enabled(unit: str) -> bool:
    return output(["systemctl", "is-enabled", unit], any_exit=True).strip() == "enabled"


def _active(unit: str) -> bool:
    return output(["systemctl", "is-active", unit], any_exit=True).strip() == "active"


def _separate(path: str) -> bool:
    """Already its own mount or subvolume (a subvolume has its own device number)."""
    return os.path.ismount(path)


def _blockers(path: str) -> list[str]:
    """Mounts and subvolumes inside ``path``, which a copy would flatten or miss."""
    found = [m for m in _mounts() if m.startswith(path.rstrip("/") + "/")]
    # Every subvolume's root folder is inode 256; nothing else in a subvolume is.
    result = run(["find", path, "-mindepth", "1", "-type", "d", "-inum", "256"], root=True, check=False)
    return found + (result.stdout or "").split()


def _mounts() -> list[str]:
    lines = Path("/proc/self/mountinfo").read_text().splitlines()
    return [line.split()[4].replace("\\040", " ") for line in lines]


def _root() -> tuple[str, str]:
    """The root filesystem's UUID and its /etc/fstab mount options."""
    uuid = output(["findmnt", "-n", "-o", "UUID", "/"]).strip()
    options = output(["findmnt", "--fstab", "-n", "-o", "OPTIONS", "/"], any_exit=True).strip()
    return uuid, options


def _data_space() -> tuple[int, int]:
    """Bytes in the root filesystem's data chunks: (allocated, used)."""
    uuid = output(["findmnt", "-n", "-o", "UUID", "/"]).strip()
    data = Path("/sys/fs/btrfs") / uuid / "allocation/data"
    try:
        return int((data / "total_bytes").read_text()), int((data / "bytes_used").read_text())
    except (OSError, ValueError):
        return 0, 0
