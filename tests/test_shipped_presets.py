"""The presets that ship in presets/ must load and resolve on every kind of machine."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import FACTS

from dotkit import presets
from dotkit.config import load, resolve

REPO = Path(__file__).resolve().parent.parent
FEDORA = replace(FACTS, distro="fedora", distro_id="fedora", family="fedora", codename="", version="43")
SHIPPED = presets.available([REPO / "presets"])
STARTERS = {"kamal", "minimal-server", "fullstack-developer", "ai-engineer", "devops-engineer"}


def test_the_starter_presets_are_there():
    assert set(SHIPPED) >= STARTERS


@pytest.mark.parametrize("name", sorted(SHIPPED))
@pytest.mark.parametrize("facts", [FACTS, FEDORA], ids=["debian", "fedora"])
def test_every_preset_resolves_on_both_families(name, facts):
    config = load(REPO / "config.yaml", home_dir=REPO / "home", preset=SHIPPED[name])
    assert config.profile is not None  # every preset says at least the role
    resolved = resolve(config, nvidia_gpu=False, family=facts.family)
    assert resolved.preset == name


@pytest.mark.parametrize("name", sorted(SHIPPED))
def test_every_preset_describes_itself_in_one_line(name):
    about = SHIPPED[name].about
    assert 10 <= len(about) <= 120 and "\n" not in about


@pytest.mark.parametrize("name", sorted(SHIPPED))
def test_windows_personas_exist_for_presets_that_support_windows(name):
    known = json.loads((REPO / "windows" / "personas.json").read_text())
    p = SHIPPED[name]
    assert set(p.windows_personas) <= set(known), name
    if "windows" in p.os:
        assert p.windows_personas or not p.profile.get("personas"), f"{name}: windows needs personas"


def test_the_template_is_a_valid_preset(tmp_path):
    copy = tmp_path / "template-copy.yaml"
    shutil.copy(REPO / "presets" / "_template.yaml", copy)
    assert presets.read(copy).about
