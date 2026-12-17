"""The dnf backend: what it asks rpm/dnf, the commands it runs, and its .repo files."""

from __future__ import annotations

from dataclasses import replace

import pytest
from conftest import FACTS

from dotkit import dnf
from dotkit.config import DnfRepo
from dotkit.dnf import Dnf

FEDORA = replace(FACTS, distro="fedora", distro_id="fedora", codename="", version="43", family="fedora")


class Calls(list):
    """Commands dnf.run would have executed; `answers` maps a query to its output."""

    def __init__(self) -> None:
        super().__init__()
        self.answers: dict[tuple[str, ...], str] = {}


@pytest.fixture
def calls(monkeypatch):
    log = Calls()

    def fake_run(argv, **kwargs):
        log.append((list(argv), kwargs))

    def fake_output(argv, **kwargs):
        return log.answers.get(tuple(argv), "")

    monkeypatch.setattr(dnf, "run", fake_run)
    monkeypatch.setattr(dnf, "output", fake_output)
    return log


def test_installed_reads_names_rpm_knows(calls):
    calls.answers[("rpm", "-q", "--qf", "%{NAME}\n", "git", "nope")] = "git\npackage nope is not installed\n"
    assert Dnf(FEDORA).installed(["git", "nope"]) == {"git"}


def test_installed_expands_globs_with_rpm_qa(calls):
    calls.answers[("rpm", "-qa", "--qf", "%{NAME}\n", "nvidia-driver*")] = (
        "nvidia-driver\nnvidia-driver-libs\n"
    )
    assert Dnf(FEDORA).installed(["nvidia-driver*"]) == {"nvidia-driver", "nvidia-driver-libs"}


def test_installed_with_no_names_asks_nothing(calls):
    assert Dnf(FEDORA).installed([]) == set()


def test_missing_keeps_order_and_drops_duplicates(calls):
    calls.answers[("rpm", "-q", "--qf", "%{NAME}\n", "b", "a", "c")] = "a\n"
    assert Dnf(FEDORA).missing(["b", "a", "b", "c"]) == ["b", "c"]


def test_install_runs_dnf_as_root_without_prompts(calls):
    Dnf(FEDORA).install(["git", "jq"])
    argv, kwargs = calls[-1]
    assert argv == ["dnf", "install", "-y", "git", "jq"]
    assert kwargs["root"] is True


def test_reinstall_uses_dnf_reinstall(calls):
    Dnf(FEDORA).install(["git"], reinstall=True)
    assert calls[-1][0] == ["dnf", "reinstall", "-y", "git"]


def test_install_accepts_a_local_rpm_path(calls):
    Dnf(FEDORA).install(["/tmp/x/app.rpm"])
    assert calls[-1][0] == ["dnf", "install", "-y", "/tmp/x/app.rpm"]


def test_upgrade_refreshes_metadata_first(calls):
    Dnf(FEDORA).upgrade()
    assert calls[-1][0] == ["dnf", "upgrade", "-y", "--refresh"]


def test_update_makes_the_cache(calls):
    Dnf(FEDORA).update()
    assert calls[-1][0] == ["dnf", "-y", "makecache"]


def test_available_means_a_repo_offers_the_package(calls):
    key = ("dnf", "-q", "repoquery", "--available", "--latest-limit=1", "fd")
    calls.answers[key] = "fd-0:10.2.0-1.fc43.x86_64\n"
    assert Dnf(FEDORA).available("fd") is True
    assert Dnf(FEDORA).available("ghost") is False


@pytest.mark.parametrize(
    ("origin", "managed"),
    [("fedora", True), ("brave-browser", True), ("@commandline", False), ("<unknown>", False), ("", False)],
)
def test_repo_managed_ignores_packages_installed_from_a_file(calls, origin, managed):
    key = ("dnf", "-q", "repoquery", "--installed", "--queryformat", "%{from_repo}", "app")
    calls.answers[key] = origin
    assert Dnf(FEDORA).repo_managed("app") is managed


# -- repositories ---------------------------------------------------------------------

REPO = DnfRepo(
    key="https://vendor.example/{version}/key.asc",
    url="https://vendor.example/{version}/{rpm_arch}",
    packages=("tool",),
)


@pytest.fixture
def repo_dir(tmp_path, monkeypatch):
    path = tmp_path / "yum.repos.d"
    path.mkdir()
    monkeypatch.setattr(dnf, "REPOS", path)
    return path


def test_render_writes_a_signed_repo_file(repo_dir):
    assert Dnf(FEDORA).render("vendor", REPO) == (
        "[vendor]\n"
        "name=vendor\n"
        "baseurl=https://vendor.example/43/x86_64\n"
        "enabled=1\n"
        "gpgcheck=1\n"
        "gpgkey=https://vendor.example/43/key.asc\n"
    )


def test_a_repo_that_signs_only_its_metadata_is_written_that_way(repo_dir):
    repo = DnfRepo(key="https://k", url="https://u", gpgcheck=False, repo_gpgcheck=True)
    text = Dnf(FEDORA).render("meta", repo)
    assert "gpgcheck=0\n" in text and "repo_gpgcheck=1\n" in text


def test_add_installs_the_file_and_current_notices(repo_dir, calls, monkeypatch):
    d = Dnf(FEDORA)
    written = {}
    monkeypatch.setattr(dnf, "install_file", lambda dest, content: written.update({dest: content}))
    d.add("vendor", REPO)
    assert written == {repo_dir / "vendor.repo": d.render("vendor", REPO).encode()}
    assert not d.current("vendor", REPO)  # nothing was really written (the call was faked)
    (repo_dir / "vendor.repo").write_text(d.render("vendor", REPO))
    assert d.current("vendor", REPO)
    (repo_dir / "vendor.repo").write_text("[vendor]\nbaseurl=https://old\n")
    assert not d.current("vendor", REPO)


def test_remove_deletes_only_our_file(repo_dir, calls):
    Dnf(FEDORA).remove_repo("vendor")
    assert calls[-1][0] == ["rm", "-f", str(repo_dir / "vendor.repo")]
    assert calls[-1][1]["root"] is True


def test_there_are_no_duplicate_sources_to_drop(repo_dir):
    assert Dnf(FEDORA).duplicates() == {}


def test_remove_uninstalls_packages(calls):
    Dnf(FEDORA).remove(["podman-docker"])
    assert ["dnf", "remove", "-y", "podman-docker"] in [argv for argv, _ in calls]
