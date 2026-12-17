"""Docker Engine from download.docker.com, plus docker group membership."""

from __future__ import annotations

import grp
import pwd
import shutil
from functools import partial
from pathlib import Path

from ..config import AptRepo, DnfRepo
from ..system import output, run
from .base import Change, Context, Task

REPO = "docker"
PODMAN_SHIM = "podman-docker"
PACKAGES = ["docker-ce", "docker-ce-cli", "containerd.io", "docker-buildx-plugin", "docker-compose-plugin"]
REPOS = {
    "debian": AptRepo(
        key="https://download.docker.com/linux/{distro}/gpg",
        url="https://download.docker.com/linux/{distro}",
        suite="{codename}",
        components="stable",
        packages=tuple(PACKAGES),
    ),
    "fedora": DnfRepo(
        key="https://download.docker.com/linux/fedora/gpg",
        url="https://download.docker.com/linux/fedora/{version}/{rpm_arch}/stable",
        packages=tuple(PACKAGES),
    ),
}


class Docker(Task):
    name = "docker"
    summary = "Install Docker Engine unless a docker CLI exists, ensure buildx, add you to `docker`"

    def enabled(self, ctx: Context) -> bool:
        return ctx.config.docker.enabled

    def plan(self, ctx: Context) -> list[Change]:
        changes = []
        # An existing docker (distro docker.io, or Docker Desktop on WSL) is respected:
        # swapping engines would remove packages and disrupt running containers.
        # podman-docker's `docker` is a wrapper around Podman, not an engine, and Docker's
        # packages conflict with it (spec 0010): it is replaced, never mistaken for Docker.
        shim = PODMAN_SHIM in ctx.pm.installed([PODMAN_SHIM])
        if shim:
            summary = f"replace {PODMAN_SHIM} (Podman's docker command) with Docker Engine"
            changes.append(Change(summary, partial(_install, ctx, remove=[PODMAN_SHIM])))
        elif shutil.which("docker") is None:
            changes.append(Change("install Docker Engine (includes buildx)", partial(_install, ctx)))
        elif not _has_buildx():
            package = _buildx_package(ctx)
            if package:
                changes.append(
                    Change(f"install {package} (docker buildx)", partial(ctx.pm.install, [package]))
                )
            else:
                ctx.note(
                    f"docker buildx is missing; no {ctx.facts.pm_name} package offers it "
                    "(see docs.docker.com/build)"
                )
        if not _in_docker_group(ctx.facts.user):
            changes.append(Change(f"add {ctx.facts.user} to the docker group", partial(_join_group, ctx)))
        return changes


def _has_buildx() -> bool:
    return bool(output(["docker", "buildx", "version"]).strip())


def _buildx_package(ctx: Context) -> str | None:
    """The buildx package that matches how Docker itself was installed.

    Ubuntu's `docker-buildx` depends on docker.io and Debian 12 doesn't have it, so it
    is only used when no docker.com engine is present. Never list it in `packages`.
    Fedora's own packages are `moby-engine`/`docker-buildx` and need the same care.
    """
    if ctx.pm.installed(["docker-ce-cli"]):
        return "docker-buildx-plugin"
    return "docker-buildx" if ctx.pm.available("docker-buildx") else None


def _install(ctx: Context, remove: list[str] | None = None) -> None:
    if remove:
        ctx.pm.remove(remove)
    ctx.pm.ensure(REPO, REPOS[ctx.facts.family])
    ctx.pm.install(PACKAGES)
    # Debian's package starts the engine itself; Fedora's leaves the service off.
    if ctx.facts.family == "fedora" and Path("/run/systemd/system").is_dir():
        run(["systemctl", "enable", "--now", "docker"], root=True)


def _in_docker_group(user: str) -> bool:
    try:
        group = grp.getgrnam("docker")
    except KeyError:
        return False
    return user in group.gr_mem or pwd.getpwnam(user).pw_gid == group.gr_gid


def _join_group(ctx: Context) -> None:
    run(["groupadd", "--force", "docker"], root=True)
    run(["usermod", "--append", "--groups", "docker", ctx.facts.user], root=True)
    ctx.note("You were added to the docker group: log out and back in for it to apply.")
