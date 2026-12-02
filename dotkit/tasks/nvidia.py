"""NVIDIA driver and, optionally, the container toolkit for Docker GPU access."""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import asdict
from functools import partial
from pathlib import Path

from ..config import AptRepo, DnfRepo
from ..system import CommandError, install_file, output, run
from . import cuda
from .base import Change, Context, Task

TOOLKIT_REPO = "nvidia-container-toolkit"
TOOLKIT_URL = "https://nvidia.github.io/libnvidia-container"
# Fedora ships no NVIDIA driver: RPM Fusion builds it for each kernel with akmods.
RPM_FUSION = {  # release package -> its download
    "rpmfusion-free-release": "https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-{version}.noarch.rpm",
    "rpmfusion-nonfree-release": (
        "https://mirrors.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-{version}.noarch.rpm"
    ),
}
OPEN_MODULE_MACRO = Path("/etc/rpm/macros.nvidia-kmod")
FEDORA_DRIVER = ["akmod-nvidia", "xorg-x11-drv-nvidia-cuda"]
TOOLKIT_REPOS = {
    "debian": AptRepo(
        key=f"{TOOLKIT_URL}/gpgkey",
        url=f"{TOOLKIT_URL}/stable/deb/{{arch}}",
        suite="/",
        components="",
        packages=("nvidia-container-toolkit",),
    ),
    "fedora": DnfRepo(
        key=f"{TOOLKIT_URL}/gpgkey",
        url=f"{TOOLKIT_URL}/stable/rpm/{{rpm_arch}}",
        packages=("nvidia-container-toolkit",),
        gpgcheck=False,  # NVIDIA signs the repository, not each package
        repo_gpgcheck=True,
    ),
}


class Nvidia(Task):
    name = "nvidia"
    summary = "Install the NVIDIA driver (open or proprietary) and the container toolkit"
    once = True

    def enabled(self, ctx: Context) -> bool:
        setting = ctx.config.nvidia.enabled
        if setting == "auto":
            # WSL uses the Windows host driver; installing a Linux one there breaks CUDA.
            return ctx.facts.nvidia_gpu and not ctx.facts.wsl
        return setting

    def packages(self, ctx: Context) -> list[str]:
        if ctx.facts.family == "fedora":
            return []
        if ctx.facts.distro == "ubuntu":
            return ["ubuntu-drivers-common"]
        return ["software-properties-common", f"linux-headers-{os.uname().release}"]

    def fingerprint(self, ctx: Context) -> object:
        return {k: v for k, v in asdict(ctx.config.nvidia).items() if k != "cuda"}  # cuda has its own task

    def plan(self, ctx: Context) -> list[Change]:
        cfg, changes = ctx.config.nvidia, []
        if not _driver_installed(ctx, cfg.flavor):
            install = _installer(ctx)
            changes.append(Change(f"install NVIDIA {cfg.flavor} driver", partial(install, ctx)))

        if cfg.container_toolkit:
            if not ctx.pm.installed(["nvidia-container-toolkit"]):
                changes.append(Change("install nvidia-container-toolkit", partial(_install_toolkit, ctx)))
            if shutil.which("docker") and "nvidia" not in _read("/etc/docker/daemon.json"):
                changes.append(Change("register the nvidia runtime with Docker", _configure_docker))
        return changes


def _driver_installed(ctx: Context, flavor: str, loaded: Path = Path("/proc/driver/nvidia/version")) -> bool:
    # A running driver counts too, however it was installed (e.g. NVIDIA's .run file).
    running = _read(str(loaded))
    if running:
        return ("Open Kernel Module" in running) == (flavor == "open")
    if ctx.facts.family == "fedora":
        return bool(ctx.pm.installed(["akmod-nvidia"]))
    installed = ctx.pm.installed(["nvidia-driver-*", "nvidia-open", "cuda-drivers"])
    is_open = [name.endswith("-open") for name in installed]
    return any(is_open) if flavor == "open" else bool(installed) and not all(is_open)


def _installer(ctx: Context):
    if ctx.facts.family == "fedora":
        return _install_fedora
    return _install_ubuntu if ctx.facts.distro == "ubuntu" else _install_debian


def _install_fedora(ctx: Context) -> None:
    missing = ctx.pm.missing(RPM_FUSION)
    if missing:
        ctx.pm.install([ctx.facts.template(RPM_FUSION[name]) for name in missing])
    if ctx.config.nvidia.flavor == "open":
        install_file(OPEN_MODULE_MACRO, b"%_with_kmod_nvidia_open 1\n")
    ctx.pm.install(FEDORA_DRIVER)
    run(["akmods", "--force"], root=True)
    ctx.note(
        "NVIDIA driver installed: wait until `modinfo -F version nvidia` prints a version, then reboot. "
        "With Secure Boot, first run `sudo kmodgenca -a` and enroll its key (`sudo mokutil --import "
        "/etc/pki/akmods/certs/public_key.der`) or the module will not load."
    )


def _install_ubuntu(ctx: Context) -> None:
    devices = output(["ubuntu-drivers", "devices"])
    match = re.search(r"nvidia-driver-(\d+)(?:-open)?\b.*\brecommended\b", devices)
    if match is None:
        raise CommandError(["ubuntu-drivers", "devices"], 1, "no recommended NVIDIA driver found")
    suffix = "-open" if ctx.config.nvidia.flavor == "open" else ""
    run(["ubuntu-drivers", "install", f"nvidia:{match.group(1)}{suffix}"], root=True)
    ctx.note("NVIDIA driver installed: reboot to load it.")


def _install_debian(ctx: Context) -> None:
    cuda.add_repo(ctx)
    run(["add-apt-repository", "-y", "contrib"], root=True)
    ctx.pm.update()
    ctx.pm.install(["nvidia-open" if ctx.config.nvidia.flavor == "open" else "cuda-drivers"])
    ctx.note("NVIDIA driver installed: reboot to load it (with Secure Boot, enroll the DKMS MOK key).")


def _install_toolkit(ctx: Context) -> None:
    ctx.pm.ensure(TOOLKIT_REPO, TOOLKIT_REPOS[ctx.facts.family])
    ctx.pm.install(["nvidia-container-toolkit"])


def _configure_docker() -> None:
    run(["nvidia-ctk", "runtime", "configure", "--runtime=docker"], root=True)
    if Path("/run/systemd/system").is_dir():
        run(["systemctl", "restart", "docker"], root=True)


def _read(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError:
        return ""
