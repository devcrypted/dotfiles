"""Compatibility rules (spec 0010): what an option requires, needs, conflicts with or warns about.

A rule is data in config.yaml, on an app or persona, or under `rules:` for a built-in option.
The same evaluation runs in the website (web/public/rules.js, from the labels exported in
catalog.json); tests/rules_cases.json keeps the two identical.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# Built-in options that rules can name and that `rules:` in config.yaml can describe.
BUILTIN_OPTIONS = ("docker", "nvidia", "cuda", "container_toolkit", "harden", "cinnamon")

# Every fact a rule may require, each value with the words used in reasons.
LABELS: dict[str, dict[str, str]] = {
    "arch": {"amd64": "a 64-bit Intel/AMD CPU (x86-64)", "arm64": "an ARM64 CPU"},
    "virt": {
        "none": "a physical machine",
        "vm": "a virtual machine",
        "container": "a container",
        "wsl": "WSL",
    },
    "gpu": {
        "none": "no dedicated GPU",
        "nvidia": "an NVIDIA GPU (GTX 16/RTX or newer)",
        "nvidia-legacy": "an older NVIDIA GPU (GTX 10 or older)",
        "nvidia-unsupported": "an NVIDIA GPU too old for current drivers (GTX 600/700 and older)",
        "amd": "an AMD GPU",
        "intel": "an Intel GPU",
    },
    "hybrid": {"1": "two GPUs (hybrid laptop)", "0": "one GPU"},
    "laptop": {"1": "a laptop", "0": "a desktop or server machine"},
    "secure_boot": {"1": "Secure Boot on", "0": "Secure Boot off"},
    "family": {"debian": "Debian, Ubuntu or Mint", "fedora": "Fedora"},
    "distro": {"linuxmint": "Linux Mint", "ubuntu": "Ubuntu", "debian": "Debian", "fedora": "Fedora"},
    "role": {"desktop": "a desktop", "server": "a server"},
}
WARNS = {"ram_gb": "{n} GB of RAM"}


def _label(key: str, value: str | None) -> str:
    return LABELS.get(key, {}).get(value or "", "unknown") if value else "unknown"


def check(rule: Any, facts: Mapping[str, str], on: set[str]) -> list[str]:
    """Why ``rule`` doesn't fit, one reason per unmet requirement; empty when it fits."""
    reasons = []
    for key, allowed in rule.requires.items():
        value = facts.get(key)
        if value not in allowed:
            wanted = " or ".join(_label(key, a) for a in allowed)
            reasons.append(f"Needs {wanted} (this machine: {_label(key, value)})")
    reasons += [f"Can't be used together with {other}" for other in rule.conflicts if other in on]
    return reasons


def warnings(rule: Any, facts: Mapping[str, str]) -> list[str]:
    """Allowed, but worth saying: e.g. less RAM than an app works well with."""
    found = []
    for key, minimum in rule.warns.items():
        value = int(facts.get(key) or 0)
        if value < minimum:
            found.append(f"Works best with {WARNS[key].format(n=minimum)} or more (this machine: {value} GB)")
    return found


def switch_on(rule: Any, on: set[str]) -> list[str]:
    """Options ``rule`` needs that aren't on yet, in rule order."""
    return [name for name in rule.needs if name not in on]


def labels() -> dict[str, Any]:
    """What the website needs to word reasons the same way (exported in catalog.json)."""
    return {"labels": LABELS, "warns": WARNS}
