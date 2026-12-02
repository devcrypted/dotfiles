"""Distro detection: every Debian or Ubuntu derivative maps to an upstream release."""

from __future__ import annotations

import pytest

from dotkit import system
from dotkit.system import UnsupportedSystem, detect


def _detect(tmp_path, text: str):
    path = tmp_path / "os-release"
    path.write_text(text)
    return detect(path)


@pytest.mark.parametrize(
    ("os_release", "distro", "distro_id", "codename", "version"),
    [
        ("ID=ubuntu\nVERSION_CODENAME=noble\n", "ubuntu", "ubuntu", "noble", ""),
        ("ID=debian\nVERSION_ID=12\nVERSION_CODENAME=bookworm\n", "debian", "debian", "bookworm", "12"),
        ("ID=debian\nVERSION_ID=13\nVERSION_CODENAME=trixie\n", "debian", "debian", "trixie", "13"),
        # Derivatives name their upstream release.
        (
            'ID=linuxmint\nID_LIKE="ubuntu debian"\nVERSION_CODENAME=zara\nUBUNTU_CODENAME=noble\n',
            "ubuntu",
            "linuxmint",
            "noble",
            "",
        ),
        ('ID=pop\nID_LIKE="ubuntu debian"\nUBUNTU_CODENAME=noble\n', "ubuntu", "pop", "noble", ""),
        (
            "ID=linuxmint\nID_LIKE=debian\nVERSION_CODENAME=gigi\nDEBIAN_CODENAME=trixie\n",
            "debian",
            "linuxmint",
            "trixie",
            "13",
        ),
        ("ID=raspbian\nID_LIKE=debian\nVERSION_CODENAME=bookworm\n", "debian", "raspbian", "bookworm", "12"),
        # A release newer than this table still reports its own version.
        ("ID=debian\nVERSION_ID=15\nVERSION_CODENAME=duke\n", "debian", "debian", "duke", "15"),
        # Rolling derivatives have no upstream codename: vendor repos get the newest stable.
        (
            "ID=kali\nID_LIKE=debian\nVERSION_ID=2026.3\nVERSION_CODENAME=kali-rolling\n",
            "debian",
            "kali",
            system.DEBIAN_STABLE,
            system.DEBIAN_RELEASES[system.DEBIAN_STABLE],
        ),
        (
            "ID=debian\nPRETTY_NAME=x\n",  # no codename at all (some minimal images)
            "debian",
            "debian",
            system.DEBIAN_STABLE,
            system.DEBIAN_RELEASES[system.DEBIAN_STABLE],
        ),
    ],
)
def test_derivatives_map_to_their_upstream_release(
    tmp_path, os_release, distro, distro_id, codename, version
):
    facts = _detect(tmp_path, os_release)
    assert (facts.distro, facts.distro_id, facts.codename, facts.version) == (
        distro,
        distro_id,
        codename,
        version,
    )


def test_unsupported_distro_families_are_refused_with_a_clear_message(tmp_path):
    with pytest.raises(UnsupportedSystem, match="unsupported distro 'arch'"):
        _detect(tmp_path, "ID=arch\n")


@pytest.mark.parametrize(
    ("os_release", "distro_id", "version"),
    [
        ("ID=fedora\nVERSION_ID=43\n", "fedora", "43"),
        ("ID=nobara\nID_LIKE=fedora\nVERSION_ID=43\n", "nobara", "43"),
        ('ID=rocky\nID_LIKE="rhel centos fedora"\nVERSION_ID=9.5\n', "rocky", "9"),
    ],
)
def test_fedora_and_its_derivatives_are_detected(tmp_path, os_release, distro_id, version):
    facts = _detect(tmp_path, os_release)
    assert (facts.family, facts.distro, facts.distro_id, facts.version) == (
        "fedora",
        "fedora",
        distro_id,
        version,
    )
    assert facts.codename == ""  # Fedora has no codenames; repo URLs use {version}


def test_debian_family_machines_report_the_debian_family(tmp_path):
    assert _detect(tmp_path, "ID=ubuntu\nVERSION_CODENAME=noble\n").family == "debian"
    assert _detect(tmp_path, "ID=debian\nVERSION_CODENAME=bookworm\nVERSION_ID=12\n").family == "debian"


def test_architecture_does_not_need_dpkg(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "output", lambda *a, **k: "")  # no dpkg on Fedora
    monkeypatch.setattr(system.platform, "machine", lambda: "aarch64")
    facts = _detect(tmp_path, "ID=fedora\nVERSION_ID=43\n")
    assert (facts.arch, facts.rpm_arch) == ("arm64", "aarch64")


def test_template_fills_rpm_arch_and_version_for_fedora(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "output", lambda *a, **k: "")
    monkeypatch.setattr(system.platform, "machine", lambda: "x86_64")
    facts = _detect(tmp_path, "ID=fedora\nVERSION_ID=43\n")
    assert facts.template("https://x/fedora/{version}/{rpm_arch}") == "https://x/fedora/43/x86_64"


def test_package_manager_name_follows_the_family(tmp_path):
    assert _detect(tmp_path, "ID=ubuntu\nVERSION_CODENAME=noble\n").pm_name == "apt"
    assert _detect(tmp_path, "ID=fedora\nVERSION_ID=43\n").pm_name == "dnf"


def test_pretty_names_the_release_even_without_a_codename(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "output", lambda *a, **k: "")
    monkeypatch.setattr(system.platform, "machine", lambda: "x86_64")
    assert _detect(tmp_path, "ID=fedora\nVERSION_ID=43\n").pretty.startswith("fedora 43 amd64")
    assert _detect(tmp_path, "ID=ubuntu\nVERSION_CODENAME=noble\n").pretty.startswith("ubuntu noble")
