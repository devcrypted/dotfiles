"""The data behind the web configurator (spec 0004)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from dotkit.catalog import build
from dotkit.config import load

CATALOG = Path("web/public/catalog.json")
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def _config():
    return load(Path("config.yaml"), home_dir=Path("home"))


def test_every_app_has_a_description():
    missing = [n for n, a in _config().apps.items() if not a.about.strip()]
    assert not missing, f"add `about:` to {missing} in config.yaml"


def test_catalog_lists_personas_apps_and_windows_personas():
    data = build(Path())
    config = _config()
    assert set(data["linux"]["personas"]) == set(config.personas)
    assert set(data["linux"]["apps"]) == set(config.apps)
    assert data["linux"]["apps"]["jan"]["when"] == ["desktop", "heavy"]
    assert data["linux"]["harden"] == ["none", "standard", "aggressive"]
    assert set(data["windows"]["personas"]) >= set(config.personas)
    for name in [*data["linux"]["personas"], *data["linux"]["apps"], *data["windows"]["personas"]]:
        assert NAME.match(name), name


def test_catalog_lists_base_packages_by_family_and_where_each_app_can_be_installed():
    data = build(Path())["linux"]
    assert "fd-find" in data["base"]["packages"]["debian"] and "fd" in data["base"]["packages"]["fedora"]
    assert "fd-find" not in data["base"]["packages"]["fedora"]
    assert data["apps"]["brave"]["families"] == ["debian", "fedora"]
    assert data["apps"]["whatsie"]["families"] == ["debian", "fedora"]  # a flatpak works on both
    assert data["apps"]["claude-desktop"]["families"] == ["debian"]  # Anthropic publishes an apt repo only


def test_committed_catalog_is_current():
    assert json.loads(CATALOG.read_text()) == build(Path()), (
        "run: ./install.sh catalog > web/public/catalog.json"
    )


def test_catalog_command_prints_the_same_json():
    out = subprocess.run(
        ["python3", "-m", "dotkit", "catalog"], capture_output=True, text=True, check=True
    ).stdout
    assert json.loads(out) == build(Path())


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_page_logic():
    subprocess.run(
        ["node", "--test", "web/public/logic.test.mjs", "web/public/rules.test.mjs", "web/worker.test.mjs"],
        check=True,
    )


def test_catalog_lists_the_presets_with_their_answers():
    data = build(Path())["presets"]
    assert {"kamal", "minimal-server", "fullstack-developer", "ai-engineer", "devops-engineer"} <= set(data)
    fullstack = data["fullstack-developer"]
    assert fullstack["about"] and fullstack["os"] == ["linux", "windows"]
    assert fullstack["profile"]["personas"] == ["node", "python"]
    assert fullstack["windows"] == ["node", "python"]
    assert data["minimal-server"]["os"] == ["linux"] and data["minimal-server"]["windows"] == []
    for name in data:
        assert NAME.match(name), name


def test_the_catalog_presets_hold_only_the_profile_answers_the_page_needs():
    for name, p in build(Path())["presets"].items():
        assert set(p) == {"about", "os", "profile", "windows"}, name
        assert set(p["profile"]) <= {
            "role",
            "personas",
            "docker",
            "gpu",
            "heavy",
            "skip_apps",
            "harden",
            "cinnamon",
        }


WINDOWS_PRESETS = Path("windows/presets.json")


def test_windows_presets_json_is_current_and_lists_only_windows_presets():
    from dotkit.catalog import windows_presets

    data = windows_presets(Path())
    assert "minimal-server" not in data and data["fullstack-developer"]["personas"] == ["node", "python"]
    assert json.loads(WINDOWS_PRESETS.read_text()) == data, (
        "run: ./install.sh catalog windows-presets > windows/presets.json"
    )


def test_catalog_windows_presets_command_prints_the_same_json():
    from dotkit.catalog import windows_presets

    out = subprocess.run(
        ["python3", "-m", "dotkit", "catalog", "windows-presets"], capture_output=True, text=True, check=True
    ).stdout
    assert json.loads(out) == windows_presets(Path())


def test_catalog_carries_the_compatibility_rules_for_the_website():
    data = build(Path())
    rules = data["rules"]
    assert rules["labels"]["arch"]["arm64"] == "an ARM64 CPU"
    assert rules["options"]["nvidia"]["requires"]["gpu"] == ["nvidia", "nvidia-legacy"]
    assert rules["options"]["container_toolkit"] == {"needs": ["docker", "nvidia"]}
    # An app's rules travel with it, and only the keys it sets (never an empty one).
    keys = {"requires", "needs", "conflicts", "warns"}
    assert all(a[k] for a in data["linux"]["apps"].values() for k in keys & set(a))
