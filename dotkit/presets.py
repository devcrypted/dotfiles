"""Presets: shareable base profiles in presets/<name>.yaml.

A preset sits between config.yaml and this machine's own answers (see `config.load`),
so improving a preset reaches every machine that uses it while their customizations
stay. It holds no personal data: the git identity is asked on each machine.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

import yaml

from .config import ConfigError, Profile, _convert

OSES = ("linux", "windows")
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
# Same shapes as the keys of config.yaml; anything else is an error.
CONFIG_KEYS = frozenset(
    [
        *("packages", "tools", "apps", "personas", "modules", "aliases", "env", "path", "fonts"),
        *("shells", "prompt", "docker", "nvidia", "apt_repos", "dnf_repos", "seeds", "cinnamon", "harden"),
    ]
)
META_KEYS = frozenset({"about", "os", "profile", "windows"})
# Personal or security-sensitive: each machine decides these itself.
REFUSED = frozenset(["user", "sudo_nopasswd", "blocked_words", "upgrade", "swap", "ssh", "pre_commit"])


@dataclass(frozen=True)
class Preset:
    name: str
    about: str
    os: tuple[str, ...] = ("linux",)
    profile: dict[str, Any] | None = None  # answers to the machine profile questions
    windows_personas: tuple[str, ...] = ()
    overlay: dict[str, Any] | None = None  # config.yaml keys layered over the base
    path: Path | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "profile", self.profile or {})
        object.__setattr__(self, "overlay", self.overlay or {})


def read(path: Path) -> Preset:
    """Read and check one preset file."""
    name = path.stem
    if not NAME.fullmatch(name):
        raise ConfigError(f"{path}: the name {name!r} must be lowercase letters, digits and dashes")
    try:
        data = yaml.safe_load(path.read_text())
    except OSError as exc:
        raise ConfigError(f"{path}: {exc.strerror or exc}") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML: {exc}") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: a preset must be a mapping")
    where = f"preset {name}"
    for key in data:
        if key in REFUSED:
            raise ConfigError(
                f"{where}: {key!r} is not allowed in a preset (it is personal or security-sensitive)"
            )
        if key not in META_KEYS | CONFIG_KEYS:
            raise ConfigError(f"{where}: unknown key {key!r}")
    about = data.get("about")
    if not isinstance(about, str) or not about.strip():
        raise ConfigError(f"{where}: about is required (one line shown in the picker)")
    oses = data.get("os", ["linux"])
    if not isinstance(oses, list) or not oses or any(o not in OSES for o in oses):
        raise ConfigError(f"{where}: os must be a list from {', '.join(OSES)}")
    profile = data.get("profile") or {}
    _convert(Profile, profile, f"{where}: profile")  # unknown keys and wrong types
    windows = data.get("windows") or {}
    if not isinstance(windows, dict) or set(windows) - {"personas"}:
        raise ConfigError(f"{where}: windows may only hold `personas`")
    personas = windows.get("personas", [])
    if not isinstance(personas, list) or not all(isinstance(p, str) for p in personas):
        raise ConfigError(f"{where}: windows.personas must be a list of names")
    overlay = {k: v for k, v in data.items() if k in CONFIG_KEYS}
    return Preset(
        name=name,
        about=about.strip(),
        os=tuple(oses),
        profile=dict(profile),
        windows_personas=tuple(personas),
        overlay=overlay,
        path=path,
    )


def available(folders: list[Path], os: str | None = None) -> dict[str, Preset]:
    """Every preset by name; a later folder replaces an earlier one of the same name.
    Files starting with `_` (the template) are skipped. ``os`` keeps only presets for it."""
    found: dict[str, Preset] = {}
    for folder in folders:
        if folder.is_dir():
            for path in sorted(folder.glob("*.yaml")):
                if not path.name.startswith("_"):
                    found[path.stem] = read(path)
    return {n: p for n, p in found.items() if os is None or os in p.os}


def find(ref: str, folders: list[Path]) -> Preset:
    """A preset by name (in ``folders``) or by path to a file."""
    if "/" in ref or ref.endswith((".yaml", ".yml")):
        path = Path(ref).expanduser()
        if not path.is_file():
            raise ConfigError(f"preset file {ref} not found")
        return read(path)
    known = available(folders)
    if ref not in known:
        raise ConfigError(f"no preset {ref!r} (available: {', '.join(known) or 'none'})")
    return known[ref]


def saved(profile_path: Path) -> str:
    """The preset this machine chose, as kept in profile.yaml ("" when none)."""
    try:
        data = yaml.safe_load(profile_path.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return ""
    value = data.get("preset") if isinstance(data, dict) else ""
    return value if isinstance(value, str) else ""


def profile_keys() -> frozenset[str]:
    return frozenset(f.name for f in fields(Profile))
