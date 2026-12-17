"""Compatibility rules (spec 0010): the shared cases, the config schema, and the installer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dotkit.config import ConfigError, Rule, load
from dotkit.rules import check, switch_on, warnings

CASES = json.loads(Path("tests/rules_cases.json").read_text())["cases"]


def _rule(data: dict) -> Rule:
    return Rule(
        requires={k: tuple(v) for k, v in data.get("requires", {}).items()},
        needs=tuple(data.get("needs", ())),
        conflicts=tuple(data.get("conflicts", ())),
        warns=dict(data.get("warns", {})),
    )


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shared_case(case):
    rule, facts, on = _rule(case["rule"]), case["facts"], set(case["on"])
    assert check(rule, facts, on) == case["reasons"]
    assert warnings(rule, facts) == case.get("warnings", [])
    assert switch_on(rule, on) == case.get("switch_on", [])


def _config(tmp_path: Path, text: str):
    local = tmp_path / "config.local.yaml"
    local.write_text(text)
    return load(Path("config.yaml"), local, home_dir=Path("home"))


def test_unknown_fact_or_value_in_a_rule_is_a_config_error(tmp_path):
    with pytest.raises(ConfigError, match=r"apps\.zed\.requires: unknown fact 'colour'"):
        _config(tmp_path, "apps: {zed: {requires: {colour: [red]}}}")
    with pytest.raises(ConfigError, match=r"apps\.zed\.requires\.arch: unknown value 'sparc'"):
        _config(tmp_path, "apps: {zed: {requires: {arch: [sparc]}}}")


def test_needs_and_conflicts_must_name_known_options(tmp_path):
    with pytest.raises(ConfigError, match=r"apps\.zed\.needs: unknown option 'nope'"):
        _config(tmp_path, "apps: {zed: {needs: [nope]}}")


def test_shipped_rules_for_built_in_options():
    rules = load(Path("config.yaml"), home_dir=Path("home")).rules
    assert set(rules["nvidia"].requires["gpu"]) == {"nvidia", "nvidia-legacy"}
    assert "container" not in rules["nvidia"].requires["virt"]
    assert rules["harden"].requires["distro"] == ("linuxmint",)
    assert set(rules["container_toolkit"].needs) == {"docker", "nvidia"}


# The installer side: apply_rules drops what the machine can't run and says why.
from dotkit.config import apply_rules  # noqa: E402

DESKTOP = "profile: {role: desktop, gpu: true, docker: true, heavy: true, harden: standard, personas: []}\n"


def _facts(**over: str) -> dict[str, str]:
    base = {
        "arch": "amd64",
        "virt": "none",
        "gpu": "nvidia",
        "hybrid": "0",
        "laptop": "0",
        "secure_boot": "0",
        "family": "debian",
        "distro": "linuxmint",
        "ram_gb": "16",
    }
    return {**base, **over}


def test_an_x86_only_app_is_skipped_on_arm_with_its_reason(tmp_path):
    config = _config(tmp_path, DESKTOP + "apps: {zed: {requires: {arch: [amd64]}}}")
    kept, notes = apply_rules(config, _facts(arch="arm64"))
    assert "zed" not in kept.apps and "zed" in config.apps
    assert "skipped zed: Needs a 64-bit Intel/AMD CPU (x86-64) (this machine: an ARM64 CPU)" in notes


def test_in_a_container_nvidia_and_docker_are_off_with_reasons(tmp_path):
    kept, notes = apply_rules(_config(tmp_path, DESKTOP), _facts(virt="container"))
    assert kept.nvidia.enabled is False and not kept.nvidia.cuda and not kept.nvidia.container_toolkit
    assert kept.docker.enabled is False
    assert any(n.startswith("skipped nvidia: Needs a physical machine or a virtual machine") for n in notes)
    assert any(n.startswith("skipped docker:") for n in notes)


def test_an_older_nvidia_gpu_keeps_its_driver_but_a_too_old_one_does_not(tmp_path):
    config = _config(tmp_path, DESKTOP)
    assert apply_rules(config, _facts(gpu="nvidia-legacy"))[0].nvidia.enabled is not False
    kept, notes = apply_rules(config, _facts(gpu="nvidia-unsupported"))
    assert kept.nvidia.enabled is False
    assert any("too old for current drivers" in n for n in notes)


def test_no_note_for_options_the_machine_never_asked_for(tmp_path):
    config = _config(tmp_path, DESKTOP.replace("gpu: true", "gpu: false").replace("standard", "none"))
    _, notes = apply_rules(config, _facts(gpu="none", distro="fedora", family="fedora"))
    assert not any("nvidia" in n or "harden" in n for n in notes)


def test_hardening_is_mint_only(tmp_path):
    kept, notes = apply_rules(_config(tmp_path, DESKTOP), _facts(distro="fedora", family="fedora"))
    assert kept.profile.harden == "none"
    assert "skipped harden: Needs Linux Mint (this machine: Fedora)" in notes


def test_needs_switches_docker_on_and_says_so(tmp_path):
    config = _config(
        tmp_path, DESKTOP.replace("docker: true", "docker: false") + "apps: {zed: {needs: [docker]}}"
    )
    kept, notes = apply_rules(config, _facts())
    assert kept.profile.docker is True
    assert "switched on docker: zed needs it" in notes


def test_a_need_that_cant_be_met_skips_the_app(tmp_path):
    config = _config(tmp_path, DESKTOP + "apps: {zed: {needs: [docker]}}")
    kept, notes = apply_rules(config, _facts(virt="container"))
    assert "zed" not in kept.apps
    assert "skipped zed: needs docker, which this machine can't run" in notes


def test_low_ram_warns_but_keeps_the_app(tmp_path):
    config = _config(tmp_path, DESKTOP + "apps: {zed: {warns: {ram_gb: 8}}}")
    kept, notes = apply_rules(config, _facts(ram_gb="4"))
    assert "zed" in kept.apps
    assert "zed: Works best with 8 GB of RAM or more (this machine: 4 GB)" in notes


def test_every_app_runs_on_arm64_or_says_it_needs_x86():
    """A .deb/.rpm download without an arm64 build must declare `requires: {arch: [amd64]}`.
    Flathub and vendor-repo architectures are checked when an app is added (add-app skill)."""
    apps = load(Path("config.yaml"), home_dir=Path("home")).apps
    for name, app in apps.items():
        downloads = [d for d in (app.deb, app.rpm) if d]
        if downloads and not all("arm64" in d.url for d in downloads):
            assert app.requires.get("arch") == ("amd64",), f"{name}: no arm64 download, declare arch"
    # Audited (spec 0010): these publish x86-64 builds only.
    for name in ("bitwarden", "todoist", "jan"):
        assert apps[name].requires.get("arch") == ("amd64",), name
