"""The snapshots task and its config (spec 0008)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dotkit.config import Config, ConfigError, Exclude, Keep, Snapshots, load
from dotkit.tasks import TASKS, snapshots
from dotkit.tasks.snapshots import Snapshots as SnapshotsTask
from dotkit.tasks.snapshots import snapper_settings, timeshift_config

KEEP = Keep(weekly=2, monthly=1)
EXCLUDE = {"/var/lib/docker": Exclude(), "/var/log": Exclude()}


def _config(tmp_path: Path, text: str) -> Config:
    local = tmp_path / "config.local.yaml"
    local.write_text(text)
    return load(Path("config.yaml"), local, home_dir=Path("home"))


def test_shipped_defaults(tmp_path):
    config = load(Path("config.yaml"), home_dir=Path("home"))
    assert config.snapshots.keep == Keep(hourly=0, daily=0, weekly=2, monthly=1, boot=0)
    assert "/var/lib/docker" in config.snapshots.exclude
    assert "docker.service" in config.snapshots.exclude["/var/lib/containerd"].stop
    assert config.btrfs.balance is True
    # A restarted journald writes to RAM until the flush service moves it back to disk.
    restart = config.snapshots.exclude["/var/log"].restart
    assert restart.index("systemd-journal-flush.service") > restart.index("systemd-journald.service")


def test_a_machine_can_turn_each_part_off(tmp_path):
    config = _config(tmp_path, "snapshots: {exclude: {/var/log: null}}\nbtrfs: {balance: false}\n")
    assert "/var/log" not in config.snapshots.exclude and "/var/cache" in config.snapshots.exclude
    assert config.btrfs.balance is False
    assert _config(tmp_path, "snapshots: {exclude: null}\n").snapshots.exclude == {}


@pytest.mark.parametrize("bad", ["snapshots: {exclude: {var/log: {}}}", "snapshots: {exclude: {/: {}}}"])
def test_exclude_paths_must_be_absolute_and_not_root(tmp_path, bad):
    with pytest.raises(ConfigError, match=r"snapshots\.exclude"):
        _config(tmp_path, bad)


def test_keep_counts_cannot_be_negative(tmp_path):
    with pytest.raises(ConfigError, match=r"snapshots\.keep"):
        _config(tmp_path, "snapshots: {keep: {weekly: -1}}")


def test_snapshot_tools_per_family():
    apps = load(Path("config.yaml"), home_dir=Path("home")).apps
    assert apps["timeshift"].only == ("debian",) and not apps["timeshift"].dnf
    assert apps["snapper"].only == ("fedora",) and apps["snapper"].dnf == ("snapper",)
    assert apps["btrfs-assistant"].only == ("fedora",) and "desktop" in apps["btrfs-assistant"].when


def test_runs_after_apps_and_once():
    names = [t.name for t in TASKS]
    assert names.index("snapshots") > names.index("apps")
    assert SnapshotsTask.once


def test_timeshift_keep_maps_to_schedule_and_count_and_other_keys_stay():
    current = {
        "btrfs_mode": "true",
        "count_weekly": "5",
        "schedule_daily": "true",
        "exclude": ["/root/**"],
        "x": "y",
    }
    out = timeshift_config(current, KEEP, EXCLUDE, uuid="abc", btrfs_root=True)
    assert out["schedule_weekly"] == "true" and out["count_weekly"] == "2"
    assert out["schedule_monthly"] == "true" and out["count_monthly"] == "1"
    assert all(out[f"schedule_{k}"] == "false" for k in ("hourly", "daily", "boot"))
    assert out["exclude"] == ["/root/**", "/var/lib/docker/**", "/var/log/**"]
    assert out["x"] == "y" and out["btrfs_mode"] == "true"
    assert "backup_device_uuid" not in out  # an existing config keeps its device
    again = timeshift_config(out, KEEP, EXCLUDE, uuid="abc", btrfs_root=True)
    assert again == out  # excludes are never duplicated


@pytest.mark.parametrize(("btrfs_root", "mode"), [(True, "true"), (False, "false")])
def test_a_fresh_timeshift_config_uses_the_root_device(btrfs_root, mode):
    out = timeshift_config({}, KEEP, EXCLUDE, uuid="abc", btrfs_root=btrfs_root, fresh=True)
    assert out["backup_device_uuid"] == "abc"
    assert out["btrfs_mode"] == mode
    assert out["do_first_run"] == "false"


def test_snapper_keep_maps_to_timeline_limits():
    assert snapper_settings(KEEP) == [
        "TIMELINE_CREATE=yes",
        "TIMELINE_CLEANUP=yes",
        "TIMELINE_LIMIT_HOURLY=0",
        "TIMELINE_LIMIT_DAILY=0",
        "TIMELINE_LIMIT_WEEKLY=2",
        "TIMELINE_LIMIT_MONTHLY=1",
        "TIMELINE_LIMIT_YEARLY=0",
    ]
    assert snapper_settings(Keep())[0] == "TIMELINE_CREATE=no"


@pytest.fixture
def env(make_ctx, monkeypatch, tmp_path):
    calls: list[list[str]] = []
    written: dict[Path, bytes] = {}
    tools: set[str] = set()
    monkeypatch.setattr(snapshots, "run", lambda argv, **kw: calls.append([str(a) for a in argv]))
    monkeypatch.setattr(snapshots, "install_file", lambda dest, content: written.__setitem__(dest, content))
    monkeypatch.setattr(snapshots.shutil, "which", lambda name: f"/usr/bin/{name}" if name in tools else None)
    monkeypatch.setattr(snapshots, "TIMESHIFT_DIR", tmp_path / "timeshift")
    monkeypatch.setattr(snapshots, "SNAPPER_CONFIGS", tmp_path / "snapper")
    monkeypatch.setattr(snapshots, "_root", lambda: ("abc", True))
    ctx = make_ctx(Config(snapshots=Snapshots(keep=KEEP, exclude=EXCLUDE)))
    return ctx, calls, written, tools


def test_no_tool_installed_means_nothing_to_do(env):
    ctx = env[0]
    assert SnapshotsTask().plan(ctx) == []


def test_timeshift_config_is_written_from_its_default_when_missing(env):
    ctx, _, written, tools = env
    tools.add("timeshift")
    snapshots.TIMESHIFT_DIR.mkdir()
    (snapshots.TIMESHIFT_DIR / "default.json").write_text(json.dumps({"count_boot": "5", "exclude": []}))
    changes = SnapshotsTask().plan(ctx)
    assert [c.summary for c in changes] == ["set up Timeshift: keep 2 weekly, 1 monthly; exclude 2 folders"]
    changes[0].apply()
    out = json.loads(written[snapshots.TIMESHIFT_DIR / "timeshift.json"])
    assert out["backup_device_uuid"] == "abc" and out["count_weekly"] == "2" and out["count_boot"] == "5"


def test_a_timeshift_config_already_matching_is_left_alone(env):
    ctx, _, _, tools = env
    tools.add("timeshift")
    snapshots.TIMESHIFT_DIR.mkdir()
    current = timeshift_config({}, KEEP, EXCLUDE, uuid="abc", btrfs_root=True, fresh=True)
    (snapshots.TIMESHIFT_DIR / "timeshift.json").write_text(json.dumps(current))
    assert SnapshotsTask().plan(ctx) == []


def test_snapper_creates_its_root_config_only_when_missing(env):
    ctx, calls, _, tools = env
    tools.add("snapper")
    SnapshotsTask().plan(ctx)[0].apply()
    assert ["snapper", "-c", "root", "create-config", "/"] in calls
    assert ["snapper", "-c", "root", "set-config", *snapper_settings(KEEP)] in calls
    assert ["systemctl", "enable", "--now", "snapper-timeline.timer", "snapper-cleanup.timer"] in calls
    calls.clear()
    snapshots.SNAPPER_CONFIGS.mkdir()
    (snapshots.SNAPPER_CONFIGS / "root").write_text("")
    SnapshotsTask().plan(ctx)[0].apply()
    assert ["snapper", "-c", "root", "create-config", "/"] not in calls


def test_fingerprint_changes_when_a_tool_gets_installed(env):
    ctx, _, _, tools = env
    before = SnapshotsTask().fingerprint(ctx)
    tools.add("timeshift")
    assert SnapshotsTask().fingerprint(ctx) != before
