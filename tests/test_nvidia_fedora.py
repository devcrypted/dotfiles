"""NVIDIA on Fedora: the driver comes from RPM Fusion and is built per kernel by akmods."""

from __future__ import annotations

from dataclasses import replace

import pytest
from conftest import FACTS

from dotkit.config import Config, Nvidia
from dotkit.dnf import Dnf
from dotkit.tasks import nvidia
from dotkit.tasks.nvidia import Nvidia as NvidiaTask

FEDORA = replace(
    FACTS, distro="fedora", distro_id="fedora", codename="", version="43", family="fedora", nvidia_gpu=True
)
FREE = "https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-43.noarch.rpm"
NONFREE = "https://mirrors.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-43.noarch.rpm"


class Box:
    """A Fedora machine whose installs and commands are recorded, with nothing installed."""

    def __init__(self, make_ctx, monkeypatch):
        self.log: list = []
        self.installed: set[str] = set()
        self._make_ctx = make_ctx
        monkeypatch.setattr(Dnf, "installed", lambda _self, names: self.installed & set(names))
        monkeypatch.setattr(
            Dnf,
            "install",
            lambda _self, packages, reinstall=False: self.log.append(("install", list(packages))),
        )
        monkeypatch.setattr(nvidia, "run", lambda argv, **kw: self.log.append(("run", list(argv))))
        monkeypatch.setattr(
            nvidia, "install_file", lambda dest, content: self.log.append(("file", str(dest), content))
        )
        monkeypatch.setattr(nvidia, "_read", lambda path: "")  # no driver loaded

    def ctx(self, flavor="open"):
        config = Config(nvidia=Nvidia(enabled=True, flavor=flavor))
        return replace(self._make_ctx(config), facts=FEDORA, pm=Dnf(FEDORA))


@pytest.fixture
def box(make_ctx, monkeypatch):
    return Box(make_ctx, monkeypatch)


def test_the_open_driver_is_installed_through_rpm_fusion(box):
    ctx = box.ctx()
    [change] = NvidiaTask().plan(ctx)
    assert change.summary == "install NVIDIA open driver"
    change.apply()
    assert box.log == [
        ("install", [FREE, NONFREE]),
        ("file", "/etc/rpm/macros.nvidia-kmod", b"%_with_kmod_nvidia_open 1\n"),
        ("install", ["akmod-nvidia", "xorg-x11-drv-nvidia-cuda"]),
        ("run", ["akmods", "--force"]),
    ]
    assert any("modinfo -F version nvidia" in n and "reboot" in n for n in ctx.notes)
    # Secure Boot is off on this machine: no key work (spec 0010; see test_nvidia_hardware.py).
    assert not any(entry[1][0] in ("kmodgenca", "mokutil") for entry in box.log if entry[0] == "run")


def test_the_proprietary_flavor_skips_the_open_kernel_module_macro(box):
    NvidiaTask().plan(box.ctx("proprietary"))[0].apply()
    assert not any(entry[0] == "file" for entry in box.log)


def test_rpm_fusion_is_not_added_twice(box):
    box.installed |= {"rpmfusion-free-release", "rpmfusion-nonfree-release"}
    NvidiaTask().plan(box.ctx())[0].apply()
    assert box.log == [
        ("file", "/etc/rpm/macros.nvidia-kmod", b"%_with_kmod_nvidia_open 1\n"),
        ("install", ["akmod-nvidia", "xorg-x11-drv-nvidia-cuda"]),
        ("run", ["akmods", "--force"]),
    ]


def test_an_installed_akmod_driver_needs_nothing(box):
    box.installed.add("akmod-nvidia")
    assert NvidiaTask().plan(box.ctx()) == []


def test_fedora_needs_no_extra_distro_packages_for_the_driver(box):
    assert NvidiaTask().packages(box.ctx()) == []
