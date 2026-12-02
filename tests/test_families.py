"""One config for Debian-family and Fedora machines: per-family names and app sources."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from dotkit.config import (
    App,
    AptRepo,
    Config,
    ConfigError,
    DnfRepo,
    Named,
    Persona,
    Profile,
    Rpm,
    Script,
    gaps,
    load,
    resolve,
)


def _load(tmp_path: Path, text: str) -> Config:
    path = tmp_path / "config.yaml"
    path.write_text(text)
    return load(path)


def _resolve(config: Config, family: str, **profile) -> Config:
    return resolve(replace(config, profile=Profile(**profile)), nvidia_gpu=False, family=family)


# -- names that differ per family ---------------------------------------------------------


def test_a_package_is_a_plain_name_or_a_name_per_family(tmp_path):
    cfg = _load(tmp_path, "packages: [git, {apt: fd-find, dnf: fd}]")
    assert cfg.packages == ("git", Named(apt="fd-find", dnf="fd"))


def test_a_named_package_needs_at_least_one_name(tmp_path):
    with pytest.raises(ConfigError, match=r"packages\[0\]: give an apt and/or a dnf name"):
        _load(tmp_path, "packages: [{}]")


@pytest.mark.parametrize(
    ("family", "expected"),
    [("debian", ("git", "fd-find", "build-essential")), ("fedora", ("git", "fd", "gcc"))],
)
def test_resolve_picks_each_packages_name_for_the_family(family, expected):
    config = Config(
        packages=(
            "git",
            Named(apt="fd-find", dnf="fd"),
            Named(apt="build-essential", dnf="gcc"),
        )
    )
    assert _resolve(config, family).packages == expected


def test_a_package_without_a_name_for_the_family_is_left_out_and_reported():
    config = Config(packages=("git", Named(apt="software-properties-common")), profile=Profile())
    assert _resolve(config, "fedora").packages == ("git",)
    assert gaps(config, "fedora", nvidia_gpu=False) == [
        "package software-properties-common: no dnf name (use an empty string to leave it out on purpose)"
    ]
    assert gaps(config, "debian", nvidia_gpu=False) == []


def test_an_empty_name_means_deliberately_not_on_that_family_and_is_not_reported():
    config = Config(
        packages=(Named(apt="build-essential", dnf=""), Named(apt="", dnf="make")), profile=Profile()
    )
    assert _resolve(config, "fedora").packages == ("make",)
    assert _resolve(config, "debian").packages == ("build-essential",)
    assert gaps(config, "fedora", nvidia_gpu=False) == []
    assert gaps(config, "debian", nvidia_gpu=False) == []


def test_personas_may_use_per_family_names_too():
    config = Config(personas={"dev": Persona(packages=(Named(apt="libssl-dev", dnf="openssl-devel"),))})
    assert _resolve(config, "fedora", personas=("dev",)).packages == ("openssl-devel",)
    assert _resolve(config, "debian", personas=("dev",)).packages == ("libssl-dev",)


# -- app sources per family -----------------------------------------------------------------

BOTH = App(
    apt=("tool",),
    dnf=("tool-fedora",),
    apt_repo=AptRepo(key="k", url="u", packages=("brave",)),
    dnf_repo=DnfRepo(key="k", url="u", packages=("brave-rpm",)),
)


def test_only_the_running_familys_packages_and_repos_are_used():
    config = Config(apps={"x": BOTH})
    deb, rpm = _resolve(config, "debian"), _resolve(config, "fedora")
    assert (deb.packages, list(deb.apt_repos), deb.dnf_repos) == (("tool",), ["x"], {})
    assert (rpm.packages, rpm.apt_repos, list(rpm.dnf_repos)) == (("tool-fedora",), {}, ["x"])


def test_an_app_with_no_source_for_the_family_is_dropped_and_reported():
    config = Config(apps={"deb-only": App(apt=("x",)), "everywhere": App(flatpak="org.example.App")})
    cfg = _resolve(config, "fedora")
    assert list(cfg.apps) == ["everywhere"]
    assert gaps(replace(config, profile=Profile()), "fedora", nvidia_gpu=False) == [
        "app deb-only: no source for fedora (add dnf, dnf_repo, rpm, script, flatpak or mise)"
    ]


def test_sources_that_work_on_every_family_count_for_both():
    for app in (App(flatpak="a.b.C"), App(mise={"t": "latest"}), App(script=Script(command="c", url="u"))):
        assert list(_resolve(Config(apps={"x": app}), "fedora").apps) == ["x"]
        assert list(_resolve(Config(apps={"x": app}), "debian").apps) == ["x"]


def test_an_app_can_be_limited_to_some_families():
    config = Config(apps={"mint-tool": App(only=("debian",), apt=("x",), flatpak="a.b.C")})
    assert list(_resolve(config, "fedora").apps) == []
    assert list(_resolve(config, "debian").apps) == ["mint-tool"]
    # Skipping an app on purpose is not a gap to report.
    assert gaps(replace(config, profile=Profile()), "fedora", nvidia_gpu=False) == []


def test_a_script_can_name_the_native_package_for_each_family():
    script = Script(command="ghostty", url="u", apt="ghostty", dnf="ghostty-fedora")
    assert (script.apt, script.dnf) == ("ghostty", "ghostty-fedora")


# -- validation ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("apps: {x: {when: [desktop]}}", "give at least one of"),
        ("apps: {x: {dnf_repo: {key: k, url: u}}}", "apps.x.dnf_repo.packages: list at least one"),
        ("apps: {x: {rpm: {package: p}}}", "apps.x.rpm.url: map at least one architecture"),
        ("apps: {x: {only: [arch], apt: [a]}}", r"apps.x.only\[0\]: expected debian | fedora"),
        ("dnf_repos: {x: {key: k, url: u}}", "dnf_repos.x.packages: list at least one"),
        ("dnf_repos: {X: {key: k, url: u, packages: [p]}}", "dnf_repos: invalid name 'X'"),
        (
            "dnf_repos: {x: {key: k, url: u, packages: [p]}}\n"
            "apps: {x: {dnf_repo: {key: k, url: u, packages: [p]}}}",
            "dnf_repos.x already exists",
        ),
    ],
)
def test_bad_family_settings_are_rejected_up_front(tmp_path, text, message):
    with pytest.raises(ConfigError, match=message):
        _load(tmp_path, text)


def test_an_rpm_download_is_declared_like_a_deb(tmp_path):
    cfg = _load(tmp_path, "apps: {x: {rpm: {package: p, url: {amd64: 'https://e/x.rpm'}}}}")
    assert cfg.apps["x"].rpm == Rpm(package="p", url={"amd64": "https://e/x.rpm"})


# -- packages the built-in tasks ask for -----------------------------------------------------


def test_tasks_name_the_packages_each_family_calls_them(make_ctx):
    from dotkit.config import names_for
    from dotkit.tasks.ssh import Ssh

    wanted = Ssh().packages(make_ctx())
    assert names_for(wanted, "debian") == ["openssh-client"]
    assert names_for(wanted, "fedora") == ["openssh-clients"]


def test_the_packages_task_installs_each_tasks_names_for_this_family(make_ctx, monkeypatch):
    from dotkit.dnf import Dnf
    from dotkit.system import Facts
    from dotkit.tasks.packages import Packages

    fedora = replace(
        make_ctx().facts, distro="fedora", distro_id="fedora", codename="", version="43", family="fedora"
    )
    asked = []
    monkeypatch.setattr(Dnf, "installed", lambda self, names: asked.append(list(names)) or set())
    ctx = replace(make_ctx(Config(packages=("git",))), facts=fedora, pm=Dnf(fedora))
    assert isinstance(ctx.facts, Facts)
    Packages().plan(ctx)
    assert "openssh-clients" in asked[0] and "openssh-client" not in asked[0]


# -- scripts that only suit one family ---------------------------------------------------------


def test_a_script_limited_to_one_family_does_not_count_as_a_source_for_the_other():
    app = App(script=Script(command="g", url="u", only=("debian",)))
    assert app.installable_on("debian") and not app.installable_on("fedora")
    both = App(script=Script(command="g", url="u"))
    assert both.installable_on("debian") and both.installable_on("fedora")


def test_the_other_familys_own_source_is_used_when_the_script_is_not_for_it():
    app = App(
        script=Script(command="g", url="u", only=("debian",)),
        dnf_repo=DnfRepo(key="k", url="u", packages=("g",)),
    )
    assert app.installable_on("fedora")


# -- the real config.yaml ------------------------------------------------------------------------


@pytest.mark.parametrize("family", ["debian", "fedora"])
def test_every_app_in_config_yaml_installs_on_each_family_or_says_it_does_not(family):
    config = load(Path("config.yaml"))
    stuck = [
        name
        for name, app in config.apps.items()
        if (not app.only or family in app.only) and not app.installable_on(family)
    ]
    assert not stuck, f"no {family} source (and no `only` limit) for: {', '.join(stuck)}"


@pytest.mark.parametrize("family", ["debian", "fedora"])
def test_every_package_in_config_yaml_is_named_or_left_out_on_purpose_for_each_family(family):
    config = load(Path("config.yaml"))
    undecided = gaps(
        replace(config, profile=Profile(role="desktop", personas=tuple(config.personas))),
        family,
        nvidia_gpu=True,
    )
    assert not [g for g in undecided if g.startswith("package")], undecided
