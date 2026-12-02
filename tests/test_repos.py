"""The repos task: vendor repositories for whichever package manager the machine has."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from conftest import FACTS, apply

from dotkit.config import AptRepo, Config, DnfRepo, Shells
from dotkit.tasks.repos import Repos


class FakePM:
    """Records what the task asks for; repos in `present` are already configured."""

    def __init__(self, declared, state_key="apt_repos", present=(), have=(), dupes=None):
        self._declared, self.state_key = declared, state_key
        self.present, self.have, self.dupes = set(present), set(have), dupes or {}
        self.log: list[tuple] = []
        self.facts = FACTS

    def declared(self, config):
        return self._declared

    def current(self, name, repo):
        return name in self.present

    def add(self, name, repo):
        self.log.append(("add", name))

    def remove_repo(self, name):
        self.log.append(("remove", name))

    def duplicates(self):
        return self.dupes

    def missing(self, packages):
        return [p for p in packages if p not in self.have]

    def install(self, packages, reinstall=False):
        self.log.append(("install", tuple(packages)))


def _ctx(make_ctx, pm, config=None):
    ctx = make_ctx(config or Config(shells=Shells(default="bash", install=("bash",))))
    return replace(ctx, pm=pm)


APT = {"brave": AptRepo(key="https://k", url="https://u", packages=("brave-browser",))}


def test_is_off_when_no_repo_is_declared_or_remembered(make_ctx):
    assert not Repos().enabled(_ctx(make_ctx, FakePM({})))


def test_is_on_for_a_repo_remembered_from_an_earlier_run(make_ctx):
    ctx = _ctx(make_ctx, FakePM({}))
    ctx.state.put("apt_repos", ["old"])
    assert Repos().enabled(ctx)


def test_adds_the_repo_then_installs_its_packages(make_ctx):
    pm = FakePM(APT)
    apply(Repos().plan(_ctx(make_ctx, pm)))
    assert pm.log == [("add", "brave"), ("install", ("brave-browser",))]


def test_a_current_repo_with_its_packages_installed_needs_nothing(make_ctx):
    pm = FakePM(APT, present={"brave"}, have={"brave-browser"})
    assert Repos().plan(_ctx(make_ctx, pm)) == []


def test_removes_repos_dropped_from_the_config_but_keeps_their_packages(make_ctx):
    pm = FakePM({})
    ctx = _ctx(make_ctx, pm)
    ctx.state.put("apt_repos", ["gone"])
    apply(Repos().plan(ctx))
    assert pm.log == [("remove", "gone")]


def test_removes_our_repo_when_the_vendor_package_now_provides_it(make_ctx):
    pm = FakePM(APT, present={"brave"}, have={"brave-browser"}, dupes={"brave": Path("/etc/x.sources")})
    changes = Repos().plan(_ctx(make_ctx, pm))
    assert changes[0].summary.startswith("remove apt repo brave: /etc/x.sources")


def test_works_the_same_for_dnf_repos_and_tracks_them_under_their_own_key(make_ctx):
    repos = {"brave": DnfRepo(key="https://k", url="https://u", packages=("brave-browser",))}
    pm = FakePM(repos, state_key="dnf_repos")
    ctx = _ctx(make_ctx, pm)
    apply(Repos().plan(ctx))
    Repos().commit(ctx)
    assert pm.log == [("add", "brave"), ("install", ("brave-browser",))]
    assert ctx.state.get("dnf_repos") == ["brave"] and ctx.state.get("apt_repos") is None
