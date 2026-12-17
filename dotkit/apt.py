"""apt/dpkg helpers: query installed packages, install, and manage third-party repos."""

from __future__ import annotations

import base64
import re
from collections.abc import Iterable
from pathlib import Path

from .config import AptRepo, Config
from .system import Facts, fetch, install_file, output, run

KEYRINGS = Path("/etc/apt/keyrings")
SOURCES = Path("/etc/apt/sources.list.d")
SOURCES_LIST = Path("/etc/apt/sources.list")
_NONINTERACTIVE = {"DEBIAN_FRONTEND": "noninteractive"}
# apt writes machine-readable progress ("dlstatus:…", "pmstatus:…") to this descriptor.
STATUS_FD = ["-o", "APT::Status-Fd=1"]


def apt_status(line: str) -> tuple[float | None, str] | None:
    """Progress parser for apt-get: real percentages for downloading and installing."""
    kind, _, rest = line.partition(":")
    if kind in ("dlstatus", "pmstatus"):
        _, _, rest = rest.partition(":")  # item number / package name
        percent, _, text = rest.partition(":")
        try:
            fraction = float(percent) / 100
        except ValueError:
            return None
        return fraction, ("Downloading: " if kind == "dlstatus" else "") + text
    return None, line


def has_remote_source(policy: str) -> bool:
    """True when `apt-cache policy` output lists a repository (not just the local dpkg
    status) for the package, i.e. apt upgrades will keep it current."""
    return re.search(r"^\s+-?\d+ https?://", policy, re.M) is not None


class Apt:
    state_key = "apt_repos"  # where the repos task remembers which repos it added

    def __init__(self, facts: Facts) -> None:
        self.facts = facts
        self._fresh = False  # package index updated during this run?

    # -- packages ---------------------------------------------------------------------

    @staticmethod
    def installed(packages: Iterable[str]) -> set[str]:
        names = list(packages)
        if not names:
            return set()
        # dpkg-query exits 1 if any name is unknown but still reports the known ones.
        query = ["dpkg-query", "-W", "-f=${Package} ${db:Status-Abbrev}\n", *names]
        lines = output(query, any_exit=True)
        return {
            name
            for name, _, status in (line.partition(" ") for line in lines.splitlines())
            if status.startswith("ii")
        }

    def missing(self, packages: Iterable[str]) -> list[str]:
        wanted = list(dict.fromkeys(packages))  # dedupe, keep order
        have = self.installed(wanted)
        return [p for p in wanted if p not in have]

    @staticmethod
    def available(package: str) -> bool:
        """True when some configured repo offers ``package``."""
        policy = output(["apt-cache", "policy", package])
        return "Candidate:" in policy and "Candidate: (none)" not in policy

    @staticmethod
    def repo_managed(package: str) -> bool:
        return has_remote_source(output(["apt-cache", "policy", package]))

    def update(self) -> None:
        self.drop_duplicates()
        run(["apt-get", "update"], root=True)
        self._fresh = True

    def install(self, packages: Iterable[str], reinstall: bool = False) -> None:
        if not self._fresh:
            self.update()
        run(
            ["apt-get", *STATUS_FD, "install", "-y", *(["--reinstall"] if reinstall else []), *packages],
            root=True,
            env=_NONINTERACTIVE,
            progress=apt_status,
        )
        # Some vendor packages (Brave, VS Code, Chrome) add their own source on install.
        self.drop_duplicates()

    def remove(self, packages: Iterable[str]) -> None:
        run(["apt-get", "remove", "-y", *packages], root=True, env=_NONINTERACTIVE)

    def upgrade(self) -> None:
        self.update()
        run(
            ["apt-get", *STATUS_FD, "full-upgrade", "-y"], root=True, env=_NONINTERACTIVE, progress=apt_status
        )

    # -- third-party repositories -----------------------------------------------------

    @staticmethod
    def declared(config: Config) -> dict[str, AptRepo]:
        return config.apt_repos

    def render(self, name: str, repo: AptRepo) -> str:
        return self.source_line(name, repo.url, repo.suite, repo.components)

    def current(self, name: str, repo: AptRepo) -> bool:
        return self.repo_current(name, self.render(name, repo))

    def add(self, name: str, repo: AptRepo) -> None:
        self.add_repo(name, repo.key, self.render(name, repo))

    def ensure(self, name: str, repo: AptRepo) -> None:
        self.ensure_repo(name, repo.key, self.render(name, repo))

    def source_line(self, name: str, url: str, suite: str, components: str = "") -> str:
        f = self.facts
        parts = [
            f"deb [arch={f.arch} signed-by={KEYRINGS / name}.gpg]",
            f.template(url),
            f.template(suite),
            f.template(components),
        ]
        return " ".join(p for p in parts if p) + "\n"

    def repo_current(self, name: str, line: str) -> bool:
        """True when our source is in place, or another one already serves the same URL."""
        if self.other_source(name, line):
            return True
        source = SOURCES / f"{name}.list"
        return (KEYRINGS / f"{name}.gpg").exists() and source.exists() and source.read_text() == line

    def ensure_repo(self, name: str, key_url: str, line: str) -> None:
        if not self.repo_current(name, line):
            self.add_repo(name, key_url, line)

    @staticmethod
    def other_source(name: str, line: str) -> Path | None:
        """A source file we didn't write that points at the same repo URL as ``line``.

        apt refuses to run when two entries for one URL name different keyrings
        ("Conflicting values set for option Signed-By"), so ours must give way.
        """
        url = _repo_url(line)
        ours = SOURCES / f"{name}.list"
        files = [SOURCES_LIST, *sorted(SOURCES.glob("*.list")), *sorted(SOURCES.glob("*.sources"))]
        for path in files:
            if path == ours:
                continue
            try:
                text = path.read_text(errors="ignore")
            except OSError:
                continue
            for entry in text.splitlines():
                if entry.lstrip().startswith("#"):
                    continue
                if any(token.rstrip("/") == url for token in entry.replace("]", " ").split()):
                    return path
        return None

    def duplicates(self) -> dict[str, Path]:
        """Our sources that another source file now also provides: name -> that file."""
        found = {}
        for path in sorted(SOURCES.glob("*.list")):
            try:
                line = path.read_text()
            except OSError:
                continue
            if f"signed-by={KEYRINGS / path.stem}.gpg" in line:  # written by add_repo
                other = self.other_source(path.stem, line)
                if other:
                    found[path.stem] = other
        return found

    def drop_duplicates(self) -> None:
        for name in self.duplicates():
            self.remove_repo(name)

    def add_repo(self, name: str, key_url: str, line: str) -> None:
        key = dearmor(fetch(self.facts.template(key_url)))
        install_file(KEYRINGS / f"{name}.gpg", key)
        install_file(SOURCES / f"{name}.list", line.encode())
        self._fresh = False

    def remove_repo(self, name: str) -> None:
        run(["rm", "-f", str(SOURCES / f"{name}.list"), str(KEYRINGS / f"{name}.gpg")], root=True)
        self._fresh = False


def _repo_url(line: str) -> str:
    """The URL in a one-line ``deb [options] URL suite components`` entry."""
    rest = line.split("]", 1)[-1].split()
    return rest[0].rstrip("/") if rest else ""


def dearmor(data: bytes) -> bytes:
    """Convert an ASCII-armored OpenPGP key to binary (what ``gpg --dearmor`` does)."""
    if not data.lstrip().startswith(b"-----BEGIN PGP"):
        return data
    lines = data.decode("ascii").strip().splitlines()[1:]
    body, in_body = [], False
    for line in lines:
        if line.startswith("-----END"):
            break
        if not in_body:
            in_body = not line.strip()  # armor headers end at the first blank line
            continue
        if not line.startswith("="):  # "=XXXX" is the CRC24 checksum line
            body.append(line.strip())
    return base64.b64decode("".join(body))
