"""Task registry. Order matters: tasks run top to bottom."""

from __future__ import annotations

from .apps import Apps
from .base import Change, Context, Task
from .btrfs import Btrfs
from .cinnamon import Cinnamon
from .cuda import Cuda
from .docker import Docker
from .dots import Dots
from .fonts import Fonts
from .git import Git
from .harden import Harden
from .hooks import Hooks
from .links import Links
from .mise import Mise
from .nvidia import Nvidia
from .packages import Packages
from .repos import Repos
from .seeds import Seeds
from .shellenv import ShellEnv
from .shells import Shells
from .skill import Skill
from .snapshots import Snapshots
from .ssh import Ssh
from .sudo import Sudo
from .swap import Swap
from .upgrade import Upgrade

TASKS: tuple[Task, ...] = (
    Swap(),  # first: small machines need it for the installs below
    Btrfs(),  # before installs: Docker, Flatpak and caches land outside snapshots
    Upgrade(),
    Packages(),
    Repos(),
    Links(),  # before shells: prunes stale rc symlinks so shells can write real files
    ShellEnv(),
    Shells(),
    Git(),
    Mise(),
    Dots(),  # after mise: uv comes from `tools`
    Hooks(),  # after git (commits need an identity) and mise (pre-commit comes from uv)
    Skill(),  # after dots: the skill tells AI assistants to use dotsmith
    Fonts(),
    Apps(),
    Snapshots(),  # after apps: configures the snapshot tool they installed
    Seeds(),  # after apps: a seed describes an installed app's first run
    Cinnamon(),  # after apps: the panel's favorites and shortcuts point at them
    Docker(),
    Nvidia(),  # after docker: the container toolkit registers itself with Docker
    Cuda(),  # after nvidia: on Debian both use NVIDIA's CUDA repo
    Ssh(),
    Sudo(),
    Harden(),  # last: removes preinstalled apps, then locks down the firewall and kernel
)

__all__ = ["TASKS", "Change", "Context", "Task"]
