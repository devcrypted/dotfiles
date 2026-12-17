"""The btrfs task: heavy folders in their own subvolumes, stuck space given back (spec 0008)."""

from __future__ import annotations

import pytest

from dotkit.config import Btrfs, Config, Exclude, Snapshots
from dotkit.system import CommandError
from dotkit.tasks import TASKS, btrfs
from dotkit.tasks.btrfs import Btrfs as BtrfsTask
from dotkit.tasks.btrfs import fstab_line, stuck_bytes, subvolume_name

GIB = 1024**3


class Recorder:
    """Stands in for system.run: records each command, fails the one matching `fail`."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.fail = ""

    def __call__(self, argv, **kw):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        if self.fail and self.fail in " ".join(argv):
            raise CommandError(argv, 1, "boom")
        if argv[:2] == ["tee", "-a"]:
            with open(argv[2], "a") as f:
                f.write(kw["input"])

    def ran(self, *words: str) -> list[list[str]]:
        return [c for c in self.calls if all(w in c for w in words)]


@pytest.fixture
def env(make_ctx, monkeypatch, tmp_path):
    fstab = tmp_path / "fstab"
    fstab.write_text("UUID=abc / btrfs defaults,subvol=@,compress=zstd 0 0\n")
    docker = tmp_path / "var/lib/docker"
    docker.mkdir(parents=True)
    cache = tmp_path / "var/cache"  # does not exist yet
    rec = Recorder()
    active = {"docker.socket", "docker.service"}
    monkeypatch.setattr(btrfs, "FSTAB", fstab)
    monkeypatch.setattr(btrfs, "UNIT_DIR", tmp_path / "systemd")
    monkeypatch.setattr(btrfs, "run", rec)
    monkeypatch.setattr(btrfs, "_root", lambda: ("abc", "defaults,subvol=@,compress=zstd"))
    monkeypatch.setattr(btrfs, "_separate", lambda path: False)
    monkeypatch.setattr(btrfs, "_blockers", lambda path: [])
    monkeypatch.setattr(btrfs, "_active", lambda unit: unit in active)
    monkeypatch.setattr(btrfs, "_enabled", lambda unit: False)
    monkeypatch.setattr(btrfs, "_data_space", lambda: (100 * GIB, 90 * GIB))
    monkeypatch.setattr(btrfs.system, "root_fs", lambda: "btrfs")
    monkeypatch.setattr(btrfs.system, "in_container", lambda: False)
    exclude = {
        str(docker): Exclude(stop=("docker.socket", "docker.service", "containerd.service")),
        str(cache): Exclude(restart=("rsyslog.service",)),
    }
    config = Config(snapshots=Snapshots(exclude=exclude), btrfs=Btrfs(balance=False))
    ctx = make_ctx(config)
    return ctx, rec, fstab, docker, cache


def test_runs_right_after_swap():
    names = [t.name for t in TASKS]
    assert names.index("btrfs") == names.index("swap") + 1


@pytest.mark.parametrize(
    ("fs", "container", "wsl", "expected"),
    [
        ("btrfs", False, False, True),
        ("ext4", False, False, False),
        ("btrfs", True, False, False),
        ("btrfs", False, True, False),
    ],
)
def test_only_on_a_btrfs_root_outside_containers_and_wsl(env, monkeypatch, fs, container, wsl, expected):
    ctx = env[0]
    monkeypatch.setattr(btrfs.system, "root_fs", lambda: fs)
    monkeypatch.setattr(btrfs.system, "in_container", lambda: container)
    ctx.facts = type(ctx.facts)(**{**ctx.facts.__dict__, "wsl": wsl})
    assert BtrfsTask().enabled(ctx) is expected


def test_subvolume_names_flatten_the_path():
    assert subvolume_name("/var/lib/libvirt/images") == "@var-lib-libvirt-images"
    assert subvolume_name("/var/cache/") == "@var-cache"


def test_fstab_line_keeps_root_options_but_its_own_subvolume():
    line = fstab_line("", "/var/log", "abc", "defaults,subvol=@,subvolid=256,compress=zstd")
    assert line == "UUID=abc /var/log btrfs defaults,compress=zstd,subvol=/@var-log 0 0\n"


def test_fstab_line_is_not_repeated():
    assert fstab_line("UUID=abc /var/log btrfs subvol=/@var-log 0 0\n", "/var/log", "abc", "") is None


def test_plan_lists_one_move_per_folder_and_runs_nothing_as_root(env):
    ctx, rec, *_ = env
    summaries = [c.summary for c in BtrfsTask().plan(ctx)]
    assert len(summaries) == 2
    assert "docker.socket, docker.service, containerd.service" in summaries[0]
    assert "new, empty" in summaries[1]
    assert rec.calls == []


def test_folders_that_are_already_their_own_subvolume_are_done(env, monkeypatch):
    ctx = env[0]
    monkeypatch.setattr(btrfs, "_separate", lambda path: True)
    assert BtrfsTask().plan(ctx) == []


def test_a_move_stops_running_services_copies_mounts_and_restarts(env):
    ctx, rec, fstab, docker, _ = env
    BtrfsTask().plan(ctx)[0].apply()
    flat = [" ".join(c) for c in rec.calls]
    stops = [c for c in flat if c.startswith("systemctl stop")]
    assert stops == ["systemctl stop docker.socket docker.service"]  # containerd wasn't running
    assert any("btrfs subvolume create" in c and c.endswith("-var-lib-docker") for c in flat)
    # auto: files marked no-copy-on-write (journald's) cannot be cloned, so they are copied
    assert any(c.startswith("cp -a --reflink=auto") for c in flat)
    name = btrfs.subvolume_name(str(docker))
    assert rec.ran("mount", "-o", f"defaults,compress=zstd,subvol=/{name}", "UUID=abc", str(docker))
    assert flat[-1] == "systemctl start docker.service docker.socket"
    assert fstab.read_text().count(f"subvol=/{name} ") == 1
    reload = rec.calls.index(["systemctl", "daemon-reload"])  # systemd rereads fstab
    assert reload > next(i for i, c in enumerate(rec.calls) if c[:2] == ["tee", "-a"])
    assert rec.ran("rm", "-rf", f"{docker}.dotkit-old")


def test_a_new_folder_gets_an_empty_subvolume_and_restart_runs_after(env, monkeypatch):
    ctx, rec, fstab, _, cache = env
    monkeypatch.setattr(btrfs, "_active", lambda unit: unit == "rsyslog.service")
    BtrfsTask().plan(ctx)[1].apply()
    assert not rec.ran("cp")
    assert rec.ran("mkdir", "-p", str(cache))
    assert " ".join(rec.calls[-1]) == "systemctl restart rsyslog.service"
    assert "-var-cache 0 0" in fstab.read_text()


def test_a_failed_copy_restores_the_folder_and_leaves_fstab_alone(env):
    ctx, rec, fstab, *_ = env
    before = fstab.read_text()
    rec.fail = "cp -a"
    with pytest.raises(CommandError):
        BtrfsTask().plan(ctx)[0].apply()
    assert fstab.read_text() == before
    assert not rec.ran("mv")  # the folder was never moved aside
    assert " ".join(rec.calls[-1]) == "systemctl start docker.service docker.socket"


def test_a_failed_mount_puts_the_original_folder_back(env):
    ctx, rec, fstab, docker, _ = env
    before = fstab.read_text()
    rec.fail = f"UUID=abc {docker}"
    with pytest.raises(CommandError):
        BtrfsTask().plan(ctx)[0].apply()
    assert fstab.read_text() == before
    assert rec.ran("mv", f"{docker}.dotkit-old", str(docker))
    assert not rec.ran("rm")


def test_a_folder_holding_a_subvolume_or_mount_is_skipped_with_a_note(env, monkeypatch):
    ctx, rec, *_ = env
    monkeypatch.setattr(btrfs, "_blockers", lambda path: [f"{path}/btrfs/subvolumes/x"])
    BtrfsTask().plan(ctx)[0].apply()
    assert not rec.ran("systemctl", "stop")
    assert any("skipped" in n for n in ctx.notes)


@pytest.mark.parametrize(
    ("total", "used", "stuck"),
    [(176, 71, 105), (100, 60, 0), (8, 1, 0), (100, 49, 51)],
)
def test_balance_only_when_over_half_the_chunk_space_and_10_gib_is_empty(total, used, stuck):
    assert stuck_bytes(total * GIB, used * GIB) == stuck * GIB


def test_balance_timer_is_installed_once_and_a_balance_planned_when_stuck(env, monkeypatch):
    ctx, rec, *_ = env
    ctx.config = Config(btrfs=Btrfs(balance=True))
    monkeypatch.setattr(btrfs, "_data_space", lambda: (176 * GIB, 71 * GIB))
    changes = BtrfsTask().plan(ctx)
    assert [c.summary.split(":")[0] for c in changes] == [
        "install a monthly btrfs balance timer (dotfiles-btrfs-balance.timer)",
        "balance btrfs now",
    ]
    for change in changes:
        change.apply()
    assert rec.ran("systemctl", "enable", "--now", "dotfiles-btrfs-balance.timer")
    assert rec.calls[-1] == ["systemctl", "start", "dotfiles-btrfs-balance.service"]
    monkeypatch.setattr(btrfs, "_enabled", lambda unit: True)
    monkeypatch.setattr(btrfs, "_data_space", lambda: (80 * GIB, 71 * GIB))
    monkeypatch.setattr(btrfs, "_installed", lambda ctx: True)
    assert BtrfsTask().plan(ctx) == []


def test_turning_balance_off_removes_the_timer(env, monkeypatch):
    ctx, rec, *_ = env
    ctx.config = Config(btrfs=Btrfs(balance=False))
    (btrfs.UNIT_DIR).mkdir()
    (btrfs.UNIT_DIR / "dotfiles-btrfs-balance.timer").write_text("x")
    changes = BtrfsTask().plan(ctx)
    assert [c.summary for c in changes] == ["remove the monthly btrfs balance timer"]
    changes[0].apply()
    assert rec.ran("systemctl", "disable", "--now", "dotfiles-btrfs-balance.timer")


def test_unit_files_live_in_the_repo():
    from pathlib import Path

    for unit in btrfs.UNITS:
        assert (Path("etc/systemd/system") / unit).is_file()
    assert "-dusage=50" in Path("etc/systemd/system/dotfiles-btrfs-balance.service").read_text()
