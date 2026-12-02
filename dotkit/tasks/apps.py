"""Apps from `apps` that apt, dnf and mise can't install: flatpaks, .deb/.rpm downloads, scripts.

Their `apt`/`dnf`, repo and `mise` sources were already folded into `packages`, the repo
sections and `tools` by `config.resolve`, so those tasks install them.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from ..config import App, Deb, Rpm, Script
from ..system import CommandError, fetch, output, run
from .base import Change, Context, Task

FLATHUB = "https://dl.flathub.org/repo/flathub.flatpakrepo"


class Apps(Task):
    name = "apps"
    summary = "Install `apps` that come as a flatpak, a .deb/.rpm download or an install script"

    def enabled(self, ctx: Context) -> bool:
        return any(a.flatpak or a.deb or a.rpm or a.script for a in ctx.config.apps.values())

    def packages(self, ctx: Context) -> list[str]:
        return ["flatpak"] if _flatpaks(ctx) else []

    def plan(self, ctx: Context) -> list[Change]:
        changes = []
        flatpaks = _flatpaks(ctx)
        if flatpaks and "flathub" not in output(["flatpak", "remotes", "--columns=name"]).split():
            argv = ["flatpak", "remote-add", "--system", "--if-not-exists", "flathub", FLATHUB]
            changes.append(Change("add the Flathub remote", partial(run, argv, root=True)))
        installed = set(output(["flatpak", "list", "--app", "--columns=application"]).split())
        missing = {name: app_id for name, app_id in flatpaks.items() if app_id not in installed}
        for name, app_id in missing.items():
            install = partial(install_flatpak, app_id)
            changes.append(_guarded(ctx, name, f"install {name} (flatpak {app_id})", install))
        if missing:
            ctx.note("New flatpak apps show up in the app menu after you log out and back in.")

        for name, app in ctx.config.apps.items():
            download = download_for(ctx, app)
            if download and not ctx.pm.installed([download.package]):
                url = download.url.get(ctx.facts.arch)
                if url is None:
                    where = f"apps.{name}.{download.ext}.url"
                    ctx.note(f"{name}: no .{download.ext} for {ctx.facts.arch} in {where}; skipped")
                else:
                    install = partial(download.install, ctx, download.source, url)
                    changes.append(_guarded(ctx, name, f"install {name} (.{download.ext})", install))
            if app.script and app.script.suits(ctx.facts.family) and not _on_path(ctx, app.script.command):
                package = app.script.dnf if ctx.facts.family == "fedora" else app.script.apt
                if package and ctx.pm.available(package):  # native beats the script
                    install = partial(ctx.pm.install, [package])
                    changes.append(
                        _guarded(ctx, name, f"install {name} ({ctx.facts.pm_name} {package})", install)
                    )
                else:
                    install = partial(run_script, app.script)
                    changes.append(_guarded(ctx, name, f"install {name} (script {app.script.url})", install))
        return changes

    def upgrade(self, ctx: Context) -> list[Change]:
        """Flatpaks, and .debs that didn't bring an apt repo along (apt upgrades the rest;
        script-installed apps update themselves or through the package they installed)."""
        changes = []
        if _flatpaks(ctx):
            argv = ["flatpak", "update", "--system", "-y", "--noninteractive"]
            changes.append(Change("update flatpak apps", partial(run, argv, root=True)))
        for name, app in ctx.config.apps.items():
            download = download_for(ctx, app)
            url = download.url.get(ctx.facts.arch) if download else None
            if not (download and url and ctx.pm.installed([download.package])):
                continue
            if not ctx.pm.repo_managed(download.package):
                summary = (
                    f"reinstall {name} from its latest .{download.ext} "
                    f"(no {ctx.facts.pm_name} repo tracks it)"
                )
                changes.append(
                    _guarded(ctx, name, summary, partial(download.install, ctx, download.source, url))
                )
        return changes


@dataclass(frozen=True)
class _Download:
    """The package file an app offers for this machine's family (.deb or .rpm)."""

    source: Deb | Rpm
    ext: str
    install: Callable[..., None]

    @property
    def package(self) -> str:
        return self.source.package

    @property
    def url(self) -> dict[str, str]:
        return self.source.url


def download_for(ctx: Context, app: App) -> _Download | None:
    if ctx.facts.family == "fedora":
        return _Download(app.rpm, "rpm", install_rpm) if app.rpm else None
    return _Download(app.deb, "deb", install_deb) if app.deb else None


def _flatpaks(ctx: Context) -> dict[str, str]:
    return {name: app.flatpak for name, app in ctx.config.apps.items() if app.flatpak}


def _on_path(ctx: Context, command: str) -> bool:
    # ~/.local/bin may not be on this process's PATH yet (vendor scripts install there).
    return shutil.which(command) is not None or (ctx.home / ".local" / "bin" / command).exists()


def install_flatpak(app_id: str, reinstall: bool = False) -> None:
    extra = ["--reinstall"] if reinstall else []
    argv = ["flatpak", "install", "--system", "-y", "--noninteractive", *extra, "flathub", app_id]
    run(argv, root=True)


def _guarded(ctx: Context, name: str, summary: str, install: Callable[[], object]) -> Change:
    """One app failing (a vendor site down, an unsupported release) shouldn't stop the
    rest of the run; report it at the end instead."""

    def apply() -> None:
        try:
            install()
        except (CommandError, OSError) as exc:
            print(f"        failed: {exc}")
            ctx.note(f"{name} was not installed ({exc}); rerun with -v for details.")

    return Change(summary, apply)


def _install_download(ctx: Context, package: str, url: str, suffix: str) -> None:
    # The package manager drops privileges to read local files, so keep them world-readable.
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp).chmod(0o755)
        path = Path(tmp) / f"{package}.{suffix}"
        path.write_bytes(fetch(url, timeout=600))
        path.chmod(0o644)
        ctx.pm.install([str(path)])


def install_deb(ctx: Context, deb: Deb, url: str) -> None:
    _install_download(ctx, deb.package, url, "deb")


def install_rpm(ctx: Context, rpm: Rpm, url: str) -> None:
    _install_download(ctx, rpm.package, url, "rpm")


def run_script(script: Script) -> None:
    run(["bash", "-s"], input=fetch(script.url).decode(), calls_sudo=True)
