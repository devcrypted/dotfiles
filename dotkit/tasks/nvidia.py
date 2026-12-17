"""NVIDIA driver and, optionally, the container toolkit for Docker GPU access."""

from __future__ import annotations

import os
import re
import shutil
import sys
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
# Module-signing keys that Secure Boot must trust (spec 0010): akmods on Fedora, DKMS elsewhere.
AKMODS_KEY = Path("/etc/pki/akmods/certs/public_key.der")
DKMS_KEY = Path("/var/lib/shim-signed/mok/MOK.der")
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
        # Hybrid laptops: the integrated GPU drives the display, apps use NVIDIA on request.
        hybrid = list(ctx.config.nvidia.hybrid_packages) if ctx.facts.hardware.hybrid else []
        if ctx.facts.family == "fedora":
            return hybrid
        if ctx.facts.distro == "ubuntu":
            return ["ubuntu-drivers-common", *hybrid]
        return ["software-properties-common", f"linux-headers-{os.uname().release}", *hybrid]

    def fingerprint(self, ctx: Context) -> object:
        return {k: v for k, v in asdict(ctx.config.nvidia).items() if k != "cuda"}  # cuda has its own task

    def plan(self, ctx: Context) -> list[Change]:
        cfg, changes = ctx.config.nvidia, []
        flavor = _flavor(ctx)
        if not _driver_installed(ctx, flavor):
            install = _installer(ctx)
            summary = f"install NVIDIA {flavor} driver"
            if _legacy(ctx):
                summary += " (580, the last branch for this GPU generation)"
            if ctx.facts.hardware.secure_boot:
                summary += "; Secure Boot: its signing key is enrolled at the next reboot"
            changes.append(Change(summary, partial(_install_driver, ctx, install)))
        if _prime_on_nvidia(ctx):
            summary = (
                "switch PRIME to on-demand (built-in GPU drives the display; apps use NVIDIA on request)"
            )
            changes.append(Change(summary, partial(run, ["prime-select", "on-demand"], root=True)))

        if cfg.container_toolkit:
            if not ctx.pm.installed(["nvidia-container-toolkit"]):
                changes.append(Change("install nvidia-container-toolkit", partial(_install_toolkit, ctx)))
            if shutil.which("docker") and "nvidia" not in _read("/etc/docker/daemon.json"):
                changes.append(Change("register the nvidia runtime with Docker", _configure_docker))
        return changes


def _prime_on_nvidia(ctx: Context) -> bool:
    """A hybrid laptop whose PRIME profile makes NVIDIA drive the display (Debian family)."""
    if not (ctx.facts.hardware.hybrid and shutil.which("prime-select")):
        return False
    return output(["prime-select", "query"]).strip() == "nvidia"


def _legacy(ctx: Context) -> bool:
    return ctx.facts.hardware.gpu == "nvidia-legacy"


def _flavor(ctx: Context) -> str:
    """open or proprietary: what this GPU can load (spec 0010). The open kernel module needs
    Turing (GTX 16/RTX) or newer, so older GPUs always get the proprietary driver."""
    wanted = ctx.config.nvidia.flavor
    if _legacy(ctx):
        if wanted == "open":
            ctx.note("nvidia: the open driver doesn't support this GPU generation; using the proprietary 580")
        return "proprietary"
    return "open" if wanted == "auto" else wanted


def _tty() -> bool:
    return sys.stdin.isatty()


def _enrolled(key: Path) -> bool:
    return "is already enrolled" in output(["mokutil", "--test-key", str(key)], any_exit=True)


def _enroll(ctx: Context, key: Path) -> None:
    """Queue ``key`` for Secure Boot, so the driver's module is allowed to load."""
    if not ctx.facts.hardware.secure_boot or not key.exists() or _enrolled(key):
        return
    if not _tty():
        ctx.note(
            f"Secure Boot: before rebooting, run `sudo mokutil --import {key}` and set a one-time "
            "password; at the next boot choose Enroll MOK and type it, or the NVIDIA driver won't load."
        )
        return
    print("Secure Boot needs the driver's signing key. Choose a one-time password for the next boot:")
    run(["mokutil", "--import", str(key)], root=True, interactive=True)
    ctx.note(
        "Secure Boot: at the next reboot a blue MOK manager screen appears. Choose Enroll MOK, Continue, "
        "Yes, type the password you just set, then reboot."
    )


def _install_driver(ctx: Context, install) -> None:
    if ctx.facts.hardware.secure_boot and ctx.facts.family == "fedora" and not AKMODS_KEY.exists():
        run(["kmodgenca", "-a"], root=True)  # akmods signs each module it builds with this key
    install(ctx)
    _enroll(ctx, AKMODS_KEY if ctx.facts.family == "fedora" else DKMS_KEY)


def _driver_installed(ctx: Context, flavor: str, loaded: Path = Path("/proc/driver/nvidia/version")) -> bool:
    # A running driver counts too, however it was installed (e.g. NVIDIA's .run file).
    running = _read(str(loaded))
    if running:
        return ("Open Kernel Module" in running) == (flavor == "open")
    if ctx.facts.family == "fedora":
        return bool(ctx.pm.installed(["akmod-nvidia", *ctx.config.nvidia.legacy.get("dnf", ())]))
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
    if _flavor(ctx) == "open":
        install_file(OPEN_MODULE_MACRO, b"%_with_kmod_nvidia_open 1\n")
    driver = FEDORA_DRIVER
    if _legacy(ctx):
        names = ctx.config.nvidia.legacy.get("dnf", ())
        driver = [next((n for n in names if ctx.pm.available(n)), FEDORA_DRIVER[0]), *FEDORA_DRIVER[1:]]
    ctx.pm.install(driver)
    run(["akmods", "--force"], root=True)
    ctx.note("NVIDIA driver installed: wait until `modinfo -F version nvidia` prints a version, then reboot.")


def _install_ubuntu(ctx: Context) -> None:
    devices = output(["ubuntu-drivers", "devices"])
    match = re.search(r"nvidia-driver-(\d+)(?:-open)?\b.*\brecommended\b", devices)
    if match is None:
        raise CommandError(["ubuntu-drivers", "devices"], 1, "no recommended NVIDIA driver found")
    suffix = "-open" if _flavor(ctx) == "open" else ""
    run(["ubuntu-drivers", "install", f"nvidia:{match.group(1)}{suffix}"], root=True)
    ctx.note("NVIDIA driver installed: reboot to load it.")


def _install_debian(ctx: Context) -> None:
    cuda.add_repo(ctx)
    run(["add-apt-repository", "-y", "contrib"], root=True)
    ctx.pm.update()
    if _legacy(ctx):
        ctx.pm.install(list(ctx.config.nvidia.legacy.get("apt", ("cuda-drivers",))))
    else:
        ctx.pm.install(["nvidia-open" if _flavor(ctx) == "open" else "cuda-drivers"])
    ctx.note("NVIDIA driver installed: reboot to load it.")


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
