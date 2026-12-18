"""Software by name (spec 0011): search, add, remove. Only data changes: the user's
user/config.yaml (shared by their machines) or this machine's profile.yaml skip list."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import yaml

from .paths import machine_dir
from .repo import USER_CONFIG
from .tasks.base import Context

LIMIT = 10  # results per source
HELD_BACK = {
    "desktop": "needs a desktop machine (role: desktop)",
    "server": "is for servers (role: server)",
    "heavy": "needs heavy apps on this machine (`dots setup` or --heavy)",
    "docker": "needs docker on this machine (`dots setup` or --docker)",
    "gpu": "needs the NVIDIA GPU on (`dots setup` or --gpu)",
}


class SoftwareError(Exception):
    pass


# -- where data is written ---------------------------------------------------------------


def _read(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text()) if path.exists() else None
    return data if isinstance(data, dict) else {}


def _write_user(ctx: Context, data: dict[str, Any]) -> None:
    """user/config.yaml, keeping its leading comment block."""
    path = ctx.repo / "user" / "config.yaml"
    lines = path.read_text().splitlines(keepends=True) if path.exists() else USER_CONFIG.splitlines(True)
    header = "".join(line for line in _leading_comments(lines))
    path.parent.mkdir(parents=True, exist_ok=True)
    body = yaml.safe_dump(data, sort_keys=False) if data else ""
    path.write_text(header + body)


def _leading_comments(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        if not line.startswith("#"):
            break
        out.append(line)
    return out


def _profile_path() -> Path:
    return machine_dir() / "profile.yaml"


def _skip(name: str, *, add: bool) -> None:
    path = _profile_path()
    data = _read(path)
    profile = data.setdefault("profile", {})
    skips = [s for s in profile.get("skip_apps", []) if s != name]
    profile["skip_apps"] = [*skips, name] if add else skips
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False))


# -- lookups (replaced in tests) ---------------------------------------------------------


def _lines(argv: list[str]) -> list[str]:
    if not shutil.which(argv[0]):
        return []
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    return [line for line in result.stdout.splitlines() if line.strip()]


def _mise_has(name: str) -> bool:
    return any(line.split()[0] == name for line in _lines(["mise", "registry"]) if line.split())


def _external(ctx: Context, term: str) -> dict[str, list[str]]:
    if ctx.facts.family == "fedora":
        packages = [line.split(".")[0] for line in _lines(["dnf", "-q", "search", term]) if " : " in line]
    else:
        packages = [line.split(" - ")[0] for line in _lines(["apt-cache", "search", "--names-only", term])]
    flatpak = [line.split("\t")[2] for line in _lines(["flatpak", "search", term]) if line.count("\t") >= 2]
    mise = [line.split()[0] for line in _lines(["mise", "registry"]) if term in line.split()[0]]
    return {"packages": packages[:LIMIT], "flatpak": flatpak[:LIMIT], "mise": mise[:LIMIT]}


# -- commands ----------------------------------------------------------------------------


def search(ctx: Context, term: str) -> dict[str, Any]:
    """The catalogue first (installed the tested way), then the distro, Flathub and mise."""
    word = term.lower()
    catalogue = [
        {"name": name, "about": app.about}
        for name, app in ctx.config.apps.items()
        if word in name.lower() or word in app.about.lower()
    ]
    return {"catalogue": catalogue[:LIMIT], **_external(ctx, term)}


def _held_back(ctx: Context, name: str) -> str | None:
    """Why a catalogue app isn't selected on this machine, or None when it is."""
    from .config import Profile, _selected

    if name in _selected(ctx.config, ctx.facts.nvidia_gpu)[5]:
        return None
    profile = ctx.config.profile or Profile()
    app = ctx.config.apps[name]
    holds = {
        "desktop": profile.role == "desktop",
        "server": profile.role == "server",
        "heavy": profile.heavy,
        "docker": profile.docker,
        "gpu": profile.gpu,
    }
    for condition in app.when:
        if condition == "persona":
            owners = [p for p, persona in ctx.config.personas.items() if name in persona.apps]
            return f"comes with the {' or '.join(owners) or 'a'} toolset (`dots setup`)"
        if not holds.get(condition, True):
            return HELD_BACK[condition]
    return None


def add(ctx: Context, name: str) -> dict[str, Any]:
    if name in ctx.config.apps:
        skipped = name in _read(_profile_path()).get("profile", {}).get("skip_apps", [])
        if skipped:
            _skip(name, add=False)
            return {"name": name, "how": "catalogue: removed from this machine's skip list"}
        reason = _held_back(ctx, name)
        return {
            "name": name,
            "how": f"catalogue: {reason}" if reason else "catalogue: already on this machine",
        }
    data = _read(ctx.repo / "user" / "config.yaml")
    if _mise_has(name):
        data.setdefault("tools", {})[name] = "latest"
        how = "tool: added to user/config.yaml (mise)"
    elif ctx.pm.available(name):
        family, manager = ctx.facts.family, ctx.facts.pm_name
        entry = {"about": f"{name} (added with dots add)", "only": [family], manager: [name]}
        data.setdefault("apps", {})[name] = entry
        how = f"package: added to user/config.yaml ({manager}; other distros: add their name there)"
    else:
        raise SoftwareError(
            f"{name!r} isn't in the catalogue, mise or {ctx.facts.pm_name}; try `dots search {name}`"
        )
    _write_user(ctx, data)
    return {"name": name, "how": how}


def remove(ctx: Context, name: str) -> dict[str, Any]:
    data = _read(ctx.repo / "user" / "config.yaml")
    for section in ("tools", "apps"):
        if name in data.get(section, {}):
            del data[section][name]
            if not data[section]:
                del data[section]
            _write_user(ctx, data)
            return {"name": name, "how": f"removed from user/config.yaml ({section})"}
    if name in ctx.config.apps:
        _skip(name, add=True)
        return {
            "name": name,
            "how": "catalogue: added to this machine's skip list (already-installed software stays)",
        }
    raise SoftwareError(f"{name!r} isn't something the dotfiles install")
