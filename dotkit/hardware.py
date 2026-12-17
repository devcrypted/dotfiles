"""What the machine is, detected without root (spec 0010).

Every reader takes the filesystem root and the few commands it needs as arguments, so the
tests run against recorded systems: a desktop with each NVIDIA generation, AMD, Intel, a
hybrid laptop, a VM, WSL, a container and an ARM machine.
"""

from __future__ import annotations

import json
import math
import platform
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

TABLE = Path(__file__).resolve().parent.parent / "data/nvidia-gpus.json"
EFI_SECURE_BOOT = "sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"
VENDORS = {"0x10de": "nvidia", "0x1002": "amd", "0x8086": "intel"}
# DMI chassis types that are portable: laptop, notebook, sub-notebook, convertible, detachable...
LAPTOP_CHASSIS = {"8", "9", "10", "11", "14", "30", "31", "32"}
ARCHES = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
CONTAINER_VIRT = {
    "docker",
    "podman",
    "lxc",
    "lxc-libvirt",
    "systemd-nspawn",
    "openvz",
    "container-other",
    "wsl",
}


@dataclass(frozen=True)
class Hardware:
    arch: str = "amd64"  # amd64 | arm64
    virt: str = "none"  # none | vm | container | wsl
    gpu: str = "none"  # none | nvidia | nvidia-legacy | nvidia-unsupported | amd | intel
    hybrid: bool = False  # an integrated GPU drives the display, a dedicated one renders on request
    laptop: bool = False
    secure_boot: bool = False
    ram_gb: int = 0
    root_fs: str = ""
    nvidia_device: str = ""  # PCI device ID, e.g. "0x2487"

    def facts(self) -> dict[str, str]:
        """The values rules compare against (spec 0010), as strings."""
        return {
            "arch": self.arch,
            "virt": self.virt,
            "gpu": self.gpu,
            "hybrid": "1" if self.hybrid else "0",
            "laptop": "1" if self.laptop else "0",
            "secure_boot": "1" if self.secure_boot else "0",
        }


@cache
def _table() -> dict[str, set[str]]:
    data = json.loads(TABLE.read_text())
    return {kind: {d.lower() for d in data[kind]} for kind in ("legacy", "unsupported")}


def classify_nvidia(device: str) -> str:
    """nvidia (current driver, open kernel module), nvidia-legacy (580 branch) or
    nvidia-unsupported (no current driver). IDs newer than the table are current."""
    device = device.lower()
    table = _table()
    if device in table["unsupported"]:
        return "nvidia-unsupported"
    if device in table["legacy"]:
        return "nvidia-legacy"
    return "nvidia"


def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def _display_controllers(root: Path) -> list[tuple[str, str, bool]]:
    """(vendor, device, drives the display) for each PCI display controller."""
    found = []
    pci = root / "sys/bus/pci/devices"
    for dev in sorted(pci.iterdir()) if pci.is_dir() else []:
        if _read(dev / "class").startswith("0x03"):
            vendor = VENDORS.get(_read(dev / "vendor").lower(), "other")
            found.append((vendor, _read(dev / "device").lower(), _read(dev / "boot_vga") == "1"))
    return found


def _virt(root: Path, detected: str) -> str:
    if "microsoft" in _read(root / "proc/sys/kernel/osrelease").lower():
        return "wsl"
    if (root / ".dockerenv").exists() or (root / "run/.containerenv").exists() or detected in CONTAINER_VIRT:
        return "container"
    return "none" if detected in ("", "none") else "vm"


def detect_hardware(
    root: Path = Path("/"),
    *,
    virt: Callable[[], str],
    machine: Callable[[], str] = platform.machine,
    root_fs: Callable[[], str] = lambda: "",
) -> Hardware:
    gpus = _display_controllers(root)
    vendors = [v for v, _, _ in gpus]
    nvidia = next((d for v, d, _ in gpus if v == "nvidia"), "")
    kind = _virt(root, virt().strip())
    if nvidia:
        gpu = classify_nvidia(nvidia)
    elif kind == "wsl" and (root / "usr/lib/wsl/lib/nvidia-smi").exists():
        gpu = "nvidia"  # WSL exposes no PCI devices; the Windows driver is the proof
    elif "amd" in vendors:
        gpu = "amd"
    elif "intel" in vendors:
        gpu = "intel"
    else:
        gpu = "none"
    # Hybrid: NVIDIA renders, but another GPU drives the display (Optimus laptops).
    hybrid = bool(nvidia) and any(v != "nvidia" and boots for v, _, boots in gpus)
    efi = root / EFI_SECURE_BOOT
    secure_boot = efi.exists() and efi.read_bytes()[-1:] == b"\x01"
    meminfo = _read(root / "proc/meminfo").split()
    ram_kb = int(meminfo[1]) if len(meminfo) > 1 and meminfo[1].isdigit() else 0
    return Hardware(
        arch=ARCHES.get(machine(), machine()),
        virt=kind,
        gpu=gpu,
        hybrid=hybrid,
        laptop=_read(root / "sys/class/dmi/id/chassis_type") in LAPTOP_CHASSIS,
        secure_boot=secure_boot,
        ram_gb=math.ceil(ram_kb / 1024 / 1024),  # MemTotal is a little below the installed RAM
        root_fs=root_fs(),
        nvidia_device=nvidia,
    )


def link_query(hw: Hardware, *, os: str) -> str:
    """The website's hardware step as a link query (spec 0014)."""
    kind = {"vm": "vm", "container": "vm", "wsl": "vm"}.get(hw.virt, "laptop" if hw.laptop else "desktop")
    gpu = "nvidia-legacy" if hw.gpu == "nvidia-unsupported" else hw.gpu
    return f"os={os}&gpu={gpu}&hybrid={int(hw.hybrid)}&arch={hw.arch}&machine={kind}"
