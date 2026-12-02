"""`./install.sh reinstall NAME...`: install an app, tool or package again from scratch."""

from __future__ import annotations

from collections.abc import Iterable
from functools import partial

from .config import ConfigError
from .system import run
from .tasks import Change, Context
from .tasks.apps import download_for, install_flatpak, run_script


def plan(ctx: Context, names: Iterable[str]) -> list[Change]:
    """Changes that reinstall each name: an entry in `apps`, a mise tool or a
    system package, as resolved for this machine."""
    config = ctx.config
    changes: list[Change] = []
    for name in names:
        app = config.apps.get(name)
        if app:
            fedora = ctx.facts.family == "fedora"
            repo = app.dnf_repo if fedora else app.apt_repo
            packages = [*(app.dnf if fedora else app.apt), *(repo.packages if repo else ())]
            changes += [_native(ctx, package) for package in packages]
            changes += [_mise(tool) for tool in app.mise]
            if app.flatpak:
                summary = f"reinstall {name} (flatpak {app.flatpak})"
                changes.append(Change(summary, partial(install_flatpak, app.flatpak, reinstall=True)))
            download = download_for(ctx, app)
            url = download.url.get(ctx.facts.arch) if download else None
            if download and url:
                install = partial(download.install, ctx, download.source, url)
                changes.append(Change(f"reinstall {name} (.{download.ext})", install))
            if app.script and app.script.suits(ctx.facts.family):
                summary = f"reinstall {name} (script {app.script.url})"
                changes.append(Change(summary, partial(run_script, app.script)))
        elif name in config.tools:
            changes.append(_mise(name))
        elif name in config.packages:
            changes.append(_native(ctx, name))
        else:
            raise ConfigError(
                f"reinstall: {name!r} is not an app, tool or package in this machine's config "
                "(see apps, tools, personas and packages in config.yaml)"
            )
    return changes


def _native(ctx: Context, package: str) -> Change:
    summary = f"reinstall {package} ({ctx.facts.pm_name})"
    return Change(summary, partial(ctx.pm.install, [package], reinstall=True))


def _mise(tool: str) -> Change:
    argv = ["mise", "install", "--force", "--yes", tool]
    return Change(f"reinstall {tool} (mise)", partial(run, argv))
