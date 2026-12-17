"""The NVIDIA driver follows the hardware (spec 0010): flavor by GPU generation, the 580
legacy branch, Secure Boot keys, and hybrid laptops."""

from __future__ import annotations

from dataclasses import replace

import pytest
from conftest import FACTS

from dotkit.apt import Apt
from dotkit.config import Config, Nvidia
from dotkit.dnf import Dnf
from dotkit.hardware import Hardware
from dotkit.tasks import nvidia
from dotkit.tasks.nvidia import Nvidia as NvidiaTask

LEGACY_NOTE = "580, the last branch for this GPU generation"
LEGACY = {"apt": ("cuda-drivers-580",), "dnf": ("akmod-nvidia-580xx", "akmod-nvidia")}
FEDORA = replace(FACTS, distro="fedora", distro_id="fedora", codename="", version="43", family="fedora")
DEBIAN = replace(FACTS, distro="debian", distro_id="debian", codename="bookworm", version="12")


class Machine:
    """Records installs and commands; nothing is installed, no driver is loaded."""

    def __init__(self, make_ctx, monkeypatch, tmp_path):
        self.log: list = []
        self.available: set[str] = set()
        self.tty = True
        self.enrolled = False
        self.prime = ""
        self._make_ctx, self.tmp = make_ctx, tmp_path
        for pm in (Dnf, Apt):
            monkeypatch.setattr(pm, "installed", lambda _s, names: set())
            monkeypatch.setattr(
                pm, "install", lambda _s, pkgs, reinstall=False: self._log("install", list(pkgs))
            )
            monkeypatch.setattr(pm, "available", lambda _s, name: name in self.available)
            monkeypatch.setattr(pm, "update", lambda _s: None)
        monkeypatch.setattr(
            nvidia,
            "run",
            lambda argv, **kw: self._log("run", list(argv), kw.get("interactive", False)),
        )
        monkeypatch.setattr(nvidia, "install_file", lambda dest, content: self._log("file", str(dest)))
        monkeypatch.setattr(nvidia, "_read", lambda path: "")
        monkeypatch.setattr(nvidia, "_tty", lambda: self.tty)
        monkeypatch.setattr(nvidia, "_enrolled", lambda key: self.enrolled)
        monkeypatch.setattr(nvidia.cuda, "add_repo", lambda ctx: None)
        monkeypatch.setattr(nvidia, "AKMODS_KEY", tmp_path / "akmods.der")
        monkeypatch.setattr(nvidia, "DKMS_KEY", tmp_path / "MOK.der")
        monkeypatch.setattr(
            nvidia.shutil,
            "which",
            lambda cmd: f"/usr/bin/{cmd}" if cmd == "prime-select" and self.prime else None,
        )
        monkeypatch.setattr(nvidia, "output", self._output)

    def _log(self, *entry):
        self.log.append(entry)

    def _which(self, cmd):
        return f"/usr/bin/{cmd}" if cmd == "prime-select" and self.prime else None

    def _output(self, argv, **kw):
        if argv[:2] == ["prime-select", "query"]:
            return self.prime + "\n"
        if argv[:2] == ["ubuntu-drivers", "devices"]:
            return "driver   : nvidia-driver-580 - distro non-free recommended\n"
        return ""

    def ctx(self, facts=FEDORA, gpu="nvidia", flavor="auto", secure_boot=False, hybrid=False):
        hw = Hardware(gpu=gpu, secure_boot=secure_boot, hybrid=hybrid, laptop=hybrid)
        hybrid = ("switcheroo-control",)
        config = Config(nvidia=Nvidia(enabled=True, flavor=flavor, legacy=LEGACY, hybrid_packages=hybrid))
        facts = replace(facts, nvidia_gpu=True, hardware=hw)
        pm = Dnf(facts) if facts.family == "fedora" else Apt(facts)
        return replace(self._make_ctx(config), facts=facts, pm=pm)

    def installs(self):
        return [entry[1] for entry in self.log if entry[0] == "install"]


@pytest.fixture
def m(make_ctx, monkeypatch, tmp_path):
    return Machine(make_ctx, monkeypatch, tmp_path)


def test_auto_picks_the_open_driver_for_current_gpus(m):
    [change] = NvidiaTask().plan(m.ctx())
    assert change.summary == "install NVIDIA open driver"


def test_auto_picks_the_580_driver_for_older_gpus(m):
    [change] = NvidiaTask().plan(m.ctx(gpu="nvidia-legacy"))
    assert change.summary == f"install NVIDIA proprietary driver ({LEGACY_NOTE})"


def test_asking_for_open_on_an_older_gpu_uses_proprietary_and_says_why(m):
    ctx = m.ctx(gpu="nvidia-legacy", flavor="open")
    [change] = NvidiaTask().plan(ctx)
    assert "proprietary" in change.summary
    assert any("open driver doesn't support" in n for n in ctx.notes)


def test_fedora_legacy_takes_the_first_available_package_without_the_open_macro(m):
    m.available = {"akmod-nvidia"}  # RPM Fusion's main branch is still 580
    NvidiaTask().plan(m.ctx(gpu="nvidia-legacy"))[0].apply()
    assert ["akmod-nvidia", "xorg-x11-drv-nvidia-cuda"] in m.installs()
    assert not any(e[0] == "file" for e in m.log)
    m.log.clear()
    m.available = {"akmod-nvidia-580xx", "akmod-nvidia"}  # after RPM Fusion moves past 580
    NvidiaTask().plan(m.ctx(gpu="nvidia-legacy"))[0].apply()
    assert ["akmod-nvidia-580xx", "xorg-x11-drv-nvidia-cuda"] in m.installs()


def test_debian_legacy_installs_the_580_metapackage(m):
    NvidiaTask().plan(m.ctx(facts=DEBIAN, gpu="nvidia-legacy"))[0].apply()
    assert ["cuda-drivers-580"] in m.installs()


def test_ubuntu_legacy_takes_the_recommended_proprietary_driver(m):
    NvidiaTask().plan(m.ctx(facts=FACTS, gpu="nvidia-legacy"))[0].apply()
    assert ("run", ["ubuntu-drivers", "install", "nvidia:580"], False) in m.log


def test_fedora_with_secure_boot_makes_the_key_first_then_asks_to_enroll_it(m):
    ctx = m.ctx(secure_boot=True)
    [change] = NvidiaTask().plan(ctx)
    assert "Secure Boot" in change.summary
    change.apply()
    runs = [e[1] for e in m.log if e[0] == "run"]
    assert runs.index(["kmodgenca", "-a"]) < [e[0] for e in m.log].index("install")
    m.tmp.joinpath("akmods.der").write_bytes(b"key")  # what kmodgenca would have written
    m.log.clear()
    NvidiaTask().plan(ctx)[0].apply()
    assert ("run", ["mokutil", "--import", str(m.tmp / "akmods.der")], True) in m.log
    assert any("Enroll MOK" in n for n in ctx.notes)


def test_without_a_terminal_the_enrollment_is_a_clear_instruction(m):
    m.tty = False
    m.tmp.joinpath("akmods.der").write_bytes(b"key")
    ctx = m.ctx(secure_boot=True)
    NvidiaTask().plan(ctx)[0].apply()
    assert not any(e[0] == "run" and e[1][0] == "mokutil" for e in m.log)
    assert any(f"sudo mokutil --import {m.tmp / 'akmods.der'}" in n for n in ctx.notes)


def test_an_enrolled_key_is_not_imported_again(m):
    m.enrolled = True
    m.tmp.joinpath("akmods.der").write_bytes(b"key")
    NvidiaTask().plan(m.ctx(secure_boot=True))[0].apply()
    assert not any(e[0] == "run" and e[1][0] == "mokutil" for e in m.log)


def test_debian_family_with_secure_boot_enrolls_the_dkms_key_after_installing(m):
    m.tmp.joinpath("MOK.der").write_bytes(b"key")
    NvidiaTask().plan(m.ctx(facts=FACTS, secure_boot=True))[0].apply()
    assert ("run", ["mokutil", "--import", str(m.tmp / "MOK.der")], True) in m.log


def test_hybrid_laptops_get_offload_tools_and_on_demand_prime(m):
    ctx = m.ctx(facts=FACTS, hybrid=True)
    assert "switcheroo-control" in NvidiaTask().packages(ctx)
    m.prime = "nvidia"
    changes = NvidiaTask().plan(ctx)
    assert any(c.summary.startswith("switch PRIME to on-demand") for c in changes)
    m.prime = "on-demand"
    assert not any("PRIME" in c.summary for c in NvidiaTask().plan(ctx))
    assert "switcheroo-control" not in NvidiaTask().packages(m.ctx(facts=FACTS))
