"""dnf/rpm helpers: query installed packages, install, and manage third-party repos."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from .config import Config, DnfRepo
from .system import Facts, install_file, output, run

REPOS = Path("/etc/yum.repos.d")
# `from_repo` values that mean "no repository will update this package".
_UNMANAGED = {"", "@commandline", "<unknown>", "@System"}


class Dnf:
    state_key = "dnf_repos"  # where the repos task remembers which repos it added

    def __init__(self, facts: Facts) -> None:
        self.facts = facts

    # -- packages ---------------------------------------------------------------------

    @staticmethod
    def installed(packages: Iterable[str]) -> set[str]:
        names = list(packages)
        found: set[str] = set()
        plain = [n for n in names if "*" not in n]
        if plain:
            # rpm -q prints "package X is not installed" for unknown names, one per line.
            lines = output(["rpm", "-q", "--qf", "%{NAME}\n", *plain], any_exit=True).splitlines()
            found |= {line for line in lines if line and " " not in line}
        for pattern in (n for n in names if "*" in n):
            found |= set(output(["rpm", "-qa", "--qf", "%{NAME}\n", pattern]).split())
        return found

    def missing(self, packages: Iterable[str]) -> list[str]:
        wanted = list(dict.fromkeys(packages))  # dedupe, keep order
        have = self.installed(wanted)
        return [p for p in wanted if p not in have]

    @staticmethod
    def available(package: str) -> bool:
        """True when some enabled repo offers ``package``."""
        found = output(["dnf", "-q", "repoquery", "--available", "--latest-limit=1", package])
        return bool(found.strip())

    @staticmethod
    def repo_managed(package: str) -> bool:
        """True when the installed package came from a repo, so dnf upgrades keep it current."""
        origin = output(["dnf", "-q", "repoquery", "--installed", "--queryformat", "%{from_repo}", package])
        return origin.strip() not in _UNMANAGED

    @staticmethod
    def update() -> None:
        run(["dnf", "-y", "makecache"], root=True)

    @staticmethod
    def install(packages: Iterable[str], reinstall: bool = False) -> None:
        run(["dnf", "reinstall" if reinstall else "install", "-y", *packages], root=True)

    @staticmethod
    def remove(packages: Iterable[str]) -> None:
        run(["dnf", "remove", "-y", *packages], root=True)

    @staticmethod
    def upgrade() -> None:
        run(["dnf", "upgrade", "-y", "--refresh"], root=True)

    # -- third-party repositories -----------------------------------------------------

    @staticmethod
    def declared(config: Config) -> dict[str, DnfRepo]:
        return config.dnf_repos

    def render(self, name: str, repo: DnfRepo) -> str:
        f = self.facts
        return (
            f"[{name}]\n"
            f"name={name}\n"
            f"baseurl={f.template(repo.url)}\n"
            "enabled=1\n"
            f"gpgcheck={int(repo.gpgcheck)}\n"
            + ("repo_gpgcheck=1\n" if repo.repo_gpgcheck else "")
            + f"gpgkey={f.template(repo.key)}\n"
        )

    def current(self, name: str, repo: DnfRepo) -> bool:
        path = REPOS / f"{name}.repo"
        return path.exists() and path.read_text() == self.render(name, repo)

    def add(self, name: str, repo: DnfRepo) -> None:
        install_file(REPOS / f"{name}.repo", self.render(name, repo).encode())

    def ensure(self, name: str, repo: DnfRepo) -> None:
        if not self.current(name, repo):
            self.add(name, repo)

    @staticmethod
    def remove_repo(name: str) -> None:
        run(["rm", "-f", str(REPOS / f"{name}.repo")], root=True)

    @staticmethod
    def duplicates() -> dict[str, Path]:
        """dnf tolerates two repo files for one URL, so nothing needs to give way."""
        return {}
