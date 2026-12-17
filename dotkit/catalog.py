"""The choices the web configurator offers, read from config.yaml and windows/personas.json.

Output only: nothing here changes a machine. It is committed as web/public/catalog.json
and a test keeps the two in step.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import get_args

from . import presets, rules
from .config import App, ConfigError, HardenLevel, load, names_for

FAMILIES = ("debian", "fedora")


def _families(app: App) -> list[str]:
    """The package-manager families this app can be installed on."""
    return [f for f in FAMILIES if (not app.only or f in app.only) and app.installable_on(f)]


def build(repo: Path) -> dict[str, object]:
    config = load(repo / "config.yaml", home_dir=repo / "home")
    windows = json.loads((repo / "windows" / "personas.json").read_text())
    return {
        "linux": {
            "harden": list(get_args(HardenLevel)),
            "personas": {
                name: {"about": p.about, "docker": p.docker, "apps": list(p.apps)}
                for name, p in config.personas.items()
            },
            "apps": {
                name: {"about": a.about, "when": list(a.when), "families": _families(a), **_rule(a)}
                for name, a in config.apps.items()
            },
            "base": {
                "packages": {f: names_for(config.packages, f) for f in FAMILIES},
                "tools": list(config.tools),
            },
        },
        "rules": {**rules.labels(), "options": {name: _rule(r) for name, r in config.rules.items()}},
        "windows": {"personas": {name: {"about": p["about"]} for name, p in windows.items()}},
        "presets": {
            name: {
                "about": p.about,
                "os": list(p.os),
                "profile": p.profile,
                "windows": list(p.windows_personas),
            }
            for name, p in presets.available([repo / "presets"]).items()
        },
    }


def _rule(item: object) -> dict[str, object]:
    """An option's compatibility rules (spec 0010), only the keys it sets."""
    found = {
        "requires": {k: list(v) for k, v in item.requires.items()},
        "needs": list(item.needs),
        "conflicts": list(item.conflicts),
        "warns": dict(item.warns),
    }
    return {k: v for k, v in found.items() if v}


def windows_presets(repo: Path) -> dict[str, object]:
    """What windows/install.ps1 -Preset reads: the presets that support Windows, with their personas."""
    return {
        name: {"about": p.about, "personas": list(p.windows_personas)}
        for name, p in presets.available([repo / "presets"], "windows").items()
    }


def dump(repo: Path, what: str = "web") -> str:
    if what not in ("web", "windows-presets"):
        raise ConfigError(f"catalog: unknown output {what!r} (web, windows-presets)")
    data = windows_presets(repo) if what == "windows-presets" else build(repo)
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
