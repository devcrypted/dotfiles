"""Where things live (spec 0011): the repo is shared, the machine dir is this machine's own."""

from __future__ import annotations

import os
from pathlib import Path


def machine_dir() -> Path:
    """This machine's own files, never in git: profile.yaml, config.local.yaml, presets/."""
    if os.environ.get("DOTFILES_MACHINE_DIR"):
        return Path(os.environ["DOTFILES_MACHINE_DIR"])
    xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(xdg) / "dotfiles"
