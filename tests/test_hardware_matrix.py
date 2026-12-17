"""Every hardware type x every distro the e2e tests use (spec 0010): with the shipped
config and a profile that asks for everything, nothing the rules forbid survives, and
everything dropped is explained."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from conftest import FACTS

from dotkit import rules
from dotkit.config import apply_rules, load, resolve
from dotkit.hardware import Hardware

FED = "fedora"
HARDWARE = {
    "nvidia-desktop": Hardware(gpu="nvidia", ram_gb=32),
    "pascal-desktop": Hardware(gpu="nvidia-legacy", ram_gb=16),
    "kepler-desktop": Hardware(gpu="nvidia-unsupported", ram_gb=8),
    "amd-desktop": Hardware(gpu="amd", ram_gb=16),
    "intel-laptop": Hardware(gpu="intel", laptop=True, ram_gb=8),
    "hybrid-laptop": Hardware(gpu="nvidia", hybrid=True, laptop=True, secure_boot=True, ram_gb=16),
    "vm": Hardware(virt="vm", ram_gb=4),
    "wsl": Hardware(virt="wsl", gpu="nvidia", ram_gb=16),
    "container": Hardware(virt="container", gpu="nvidia", ram_gb=8),
    "arm64": Hardware(arch="arm64", gpu="none", ram_gb=8),
}
DISTROS = {
    "ubuntu-24.04": replace(FACTS, distro="ubuntu", distro_id="ubuntu", codename="noble"),
    "ubuntu-26.04": replace(FACTS, distro="ubuntu", distro_id="ubuntu", codename="resolute"),
    "mint-22": replace(FACTS, distro="ubuntu", distro_id="linuxmint", codename="noble"),
    "debian-12": replace(FACTS, distro="debian", distro_id="debian", codename="bookworm", version="12"),
    "debian-13": replace(FACTS, distro="debian", distro_id="debian", codename="trixie", version="13"),
    "fedora-42": replace(FACTS, distro="fedora", distro_id="fedora", codename="", version="42", family=FED),
    "fedora-43": replace(FACTS, distro="fedora", distro_id="fedora", codename="", version="43", family=FED),
}
EVERYTHING = (
    "profile: {role: desktop, gpu: true, docker: true, heavy: true, harden: standard, cinnamon: true,"
    " personas: [node, python, k8s, ai, azure]}\n"
)


@pytest.fixture(scope="module")
def wants_everything(tmp_path_factory):
    local = tmp_path_factory.mktemp("m") / "config.local.yaml"
    local.write_text(EVERYTHING)
    return load(Path("config.yaml"), local, home_dir=Path("home"))


@pytest.mark.parametrize("distro", DISTROS)
@pytest.mark.parametrize("kind", HARDWARE)
def test_nothing_forbidden_survives_and_every_drop_is_explained(wants_everything, kind, distro):
    hw = HARDWARE[kind]
    facts = replace(DISTROS[distro], hardware=hw, nvidia_gpu=hw.gpu.startswith("nvidia"))
    seen = facts.rule_facts()
    kept, notes = apply_rules(wants_everything, seen)
    final = resolve(kept, nvidia_gpu=facts.nvidia_gpu, family=facts.family)  # must not raise
    on = set(kept.apps) | ({"docker"} if kept.docker.enabled else set())

    for name, app in kept.apps.items():
        assert rules.check(app.rule, {**seen, "role": "desktop"}, on) == [], f"{name} kept on {kind}/{distro}"
    for name in set(wants_everything.apps) - set(kept.apps):
        assert any(n.startswith(f"skipped {name}:") for n in notes) or name not in _selected(wants_everything)
    nvidia_ok = seen["gpu"] in ("nvidia", "nvidia-legacy") and seen["virt"] in ("none", "vm")
    assert (final.nvidia.enabled is not False) == nvidia_ok
    assert not final.nvidia.cuda or nvidia_ok
    assert final.docker.enabled == (seen["virt"] != "container")
    # Hardening changes the firewall and kernel: only on Mint, on a real or virtual machine.
    harden_ok = seen["distro"] == "linuxmint" and seen["virt"] in ("none", "vm")
    assert final.profile.harden == ("standard" if harden_ok else "none")
    assert all(": " in n for n in notes), notes  # every note names the option and the reason


def _selected(config):
    from dotkit.config import _selected

    return _selected(config, True)[5]
