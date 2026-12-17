"""Hardware facts, detected from a recorded system for each kind of machine (spec 0010)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dotkit.hardware import Hardware, classify_nvidia, detect_hardware, link_query

EFI_GUID = "8be4df61-93ca-11d2-aa0d-00e098032b8c"
# PCI vendor and class of each display controller: (vendor, device, class, boot_vga)
INTEL_IGPU = ("0x8086", "0xa780", "0x030000", "1")
AMD_GPU = ("0x1002", "0x73df", "0x030000", "1")
RTX_3060 = ("0x10de", "0x2487", "0x030000", "1")
GTX_1080 = ("0x10de", "0x1b80", "0x030000", "1")
GTX_680 = ("0x10de", "0x1180", "0x030000", "1")
RTX_4060_LAPTOP = ("0x10de", "0x28e0", "0x030200", "0")
VIRTIO_GPU = ("0x1af4", "0x1050", "0x030000", "1")


def machine(
    tmp: Path,
    gpus=(),
    chassis="3",
    secure_boot: bool | None = False,
    ram_kb=16 * 1024 * 1024,
    osrelease="6.8.0-generic",
    wsl_smi=False,
    container=False,
) -> Path:
    """A fake root filesystem with what detect_hardware reads."""
    for i, (vendor, device, cls, boot) in enumerate(gpus):
        dev = tmp / f"sys/bus/pci/devices/0000:0{i}:00.0"
        dev.mkdir(parents=True)
        (dev / "vendor").write_text(vendor + "\n")
        (dev / "device").write_text(device + "\n")
        (dev / "class").write_text(cls + "\n")
        (dev / "boot_vga").write_text(boot + "\n")
    (tmp / "sys/bus/pci/devices").mkdir(parents=True, exist_ok=True)
    dmi = tmp / "sys/class/dmi/id"
    dmi.mkdir(parents=True)
    (dmi / "chassis_type").write_text(chassis + "\n")
    if secure_boot is not None:
        efivars = tmp / "sys/firmware/efi/efivars"
        efivars.mkdir(parents=True)
        (efivars / f"SecureBoot-{EFI_GUID}").write_bytes(b"\x06\x00\x00\x00" + bytes([secure_boot]))
    (tmp / "proc/sys/kernel").mkdir(parents=True)
    (tmp / "proc/meminfo").write_text(f"MemTotal:       {ram_kb} kB\n")
    (tmp / "proc/sys/kernel/osrelease").write_text(osrelease + "\n")
    if wsl_smi:
        (tmp / "usr/lib/wsl/lib").mkdir(parents=True)
        (tmp / "usr/lib/wsl/lib/nvidia-smi").write_text("")
    if container:
        (tmp / ".dockerenv").write_text("")
    return tmp


def detect(root: Path, virt="none", machine_arch="x86_64", root_fs="btrfs") -> Hardware:
    return detect_hardware(root, virt=lambda: virt, machine=lambda: machine_arch, root_fs=lambda: root_fs)


def test_desktop_with_a_current_nvidia_gpu(tmp_path):
    hw = detect(machine(tmp_path, [RTX_3060], secure_boot=True))
    assert (hw.gpu, hw.hybrid, hw.laptop, hw.virt, hw.arch) == ("nvidia", False, False, "none", "amd64")
    assert hw.secure_boot and hw.ram_gb == 16 and hw.nvidia_device == "0x2487"


def test_pascal_needs_the_580_legacy_driver(tmp_path):
    assert detect(machine(tmp_path, [GTX_1080])).gpu == "nvidia-legacy"


def test_kepler_has_no_current_driver(tmp_path):
    assert detect(machine(tmp_path, [GTX_680])).gpu == "nvidia-unsupported"


def test_amd_and_intel(tmp_path):
    assert detect(machine(tmp_path / "a", [AMD_GPU])).gpu == "amd"
    assert detect(machine(tmp_path / "i", [INTEL_IGPU])).gpu == "intel"


def test_hybrid_laptop_keeps_the_integrated_gpu_driving_the_display(tmp_path):
    hw = detect(machine(tmp_path, [INTEL_IGPU, RTX_4060_LAPTOP], chassis="10"))
    assert (hw.gpu, hw.hybrid, hw.laptop) == ("nvidia", True, True)


def test_a_desktop_with_an_igpu_enabled_but_nvidia_driving_the_display_is_not_hybrid(tmp_path):
    nvidia_boots = (*RTX_3060[:3], "1")
    intel_idle = (*INTEL_IGPU[:3], "0")
    assert not detect(machine(tmp_path, [intel_idle, nvidia_boots])).hybrid


def test_virtual_machine_has_no_real_gpu(tmp_path):
    hw = detect(machine(tmp_path, [VIRTIO_GPU], chassis="1"), virt="kvm")
    assert (hw.virt, hw.gpu) == ("vm", "none")


def test_vm_with_a_passed_through_nvidia_gpu_keeps_it(tmp_path):
    assert detect(machine(tmp_path, [VIRTIO_GPU, (*RTX_3060[:3], "0")]), virt="kvm").gpu == "nvidia"


def test_wsl_sees_the_windows_nvidia_driver(tmp_path):
    root = machine(tmp_path, [], osrelease="6.6.87-microsoft-standard-WSL2", wsl_smi=True, secure_boot=None)
    hw = detect(root, virt="wsl")
    assert (hw.virt, hw.gpu, hw.secure_boot) == ("wsl", "nvidia", False)


def test_container(tmp_path):
    assert detect(machine(tmp_path, [RTX_3060], container=True), virt="docker").virt == "container"


def test_arm64_and_bios_without_secure_boot(tmp_path):
    hw = detect(machine(tmp_path, [], secure_boot=None), machine_arch="aarch64")
    assert (hw.arch, hw.secure_boot, hw.gpu) == ("arm64", False, "none")


@pytest.mark.parametrize(
    ("device", "expected"),
    [
        ("0x2487", "nvidia"),
        ("0x1b80", "nvidia-legacy"),
        ("0x1180", "nvidia-unsupported"),
        ("0xffff", "nvidia"),
    ],
)
def test_classify_nvidia_from_the_shipped_table(device, expected):
    # Unknown IDs are newer than the table, so they get the current driver.
    assert classify_nvidia(device) == expected


def test_the_shipped_table_is_generated_from_nvidia_data():
    table = json.loads(Path("data/nvidia-gpus.json").read_text())
    assert table["source"].startswith("NVIDIA supported-gpus.json")
    assert "0x1B80" in table["legacy"] and "0x1180" in table["unsupported"]
    assert not set(table["legacy"]) & set(table["unsupported"])


def test_link_query_describes_the_hardware_for_the_website(tmp_path):
    hw = detect(machine(tmp_path, [INTEL_IGPU, RTX_4060_LAPTOP], chassis="10"))
    assert link_query(hw, os="fedora") == "os=fedora&gpu=nvidia&hybrid=1&arch=amd64&machine=laptop"


def test_facts_give_rules_the_hardware_plus_distro_and_family():
    from dataclasses import replace

    from conftest import FACTS

    facts = replace(FACTS, distro_id="linuxmint", hardware=Hardware(arch="arm64", gpu="amd", ram_gb=8))
    assert facts.rule_facts() == {
        "arch": "arm64",
        "virt": "none",
        "gpu": "amd",
        "hybrid": "0",
        "laptop": "0",
        "secure_boot": "0",
        "family": "debian",
        "distro": "linuxmint",
        "ram_gb": "8",
    }


def test_ram_is_the_installed_size_not_the_usable_total(tmp_path):
    # A 16 GB machine reports ~15.4 GiB in MemTotal (firmware and kernel reserve some).
    assert detect(machine(tmp_path, [], ram_kb=16_140_000)).ram_gb == 16
