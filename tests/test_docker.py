from __future__ import annotations

import pytest

from dotkit.apt import Apt
from dotkit.config import Config, Docker
from dotkit.tasks import docker
from dotkit.tasks.docker import Docker as DockerTask


@pytest.fixture
def ctx(make_ctx, monkeypatch):
    monkeypatch.setattr(docker, "_in_docker_group", lambda user: True)
    return make_ctx(Config(docker=Docker(enabled=True)))


def _setup(monkeypatch, *, cli=True, buildx=True, ce=False, distro_buildx=True):
    monkeypatch.setattr(docker.shutil, "which", lambda name: "/usr/bin/docker" if cli else None)
    monkeypatch.setattr(docker, "_has_buildx", lambda: buildx)
    monkeypatch.setattr(Apt, "installed", staticmethod(lambda names: {"docker-ce-cli"} if ce else set()))
    monkeypatch.setattr(Apt, "available", staticmethod(lambda name: distro_buildx))


def test_nothing_to_do_when_buildx_present(ctx, monkeypatch):
    _setup(monkeypatch)
    assert DockerTask().plan(ctx) == []


def test_distro_docker_without_buildx_gets_distro_package(ctx, monkeypatch):
    _setup(monkeypatch, buildx=False)
    assert [c.summary for c in DockerTask().plan(ctx)] == ["install docker-buildx (docker buildx)"]


def test_docker_com_engine_gets_plugin_package(ctx, monkeypatch):
    _setup(monkeypatch, buildx=False, ce=True)
    assert "docker-buildx-plugin" in DockerTask().plan(ctx)[0].summary


def test_no_package_available_notes_instead_of_failing(ctx, monkeypatch):
    _setup(monkeypatch, buildx=False, distro_buildx=False)
    assert DockerTask().plan(ctx) == []
    assert any("buildx is missing" in n for n in ctx.notes)


def test_fresh_machine_installs_engine_only(ctx, monkeypatch):
    _setup(monkeypatch, cli=False, buildx=False)
    assert [c.summary for c in DockerTask().plan(ctx)] == ["install Docker Engine (includes buildx)"]


# -- Fedora ------------------------------------------------------------------------------


def _fedora(make_ctx, monkeypatch, *, systemd=True):
    from dataclasses import replace

    from conftest import FACTS

    from dotkit.dnf import Dnf

    facts = replace(FACTS, distro="fedora", distro_id="fedora", codename="", version="43", family="fedora")
    log = []
    monkeypatch.setattr(Dnf, "ensure", lambda self, name, repo: log.append(("repo", name, repo)))
    monkeypatch.setattr(
        Dnf, "install", lambda self, packages, reinstall=False: log.append(("install", packages))
    )
    monkeypatch.setattr(docker, "run", lambda argv, **kw: log.append(("run", argv)))
    monkeypatch.setattr(docker.Path, "is_dir", lambda self: systemd)
    ctx = replace(make_ctx(Config(docker=Docker(enabled=True))), facts=facts, pm=Dnf(facts))
    return ctx, log


def test_fedora_installs_docker_from_docker_coms_rpm_repo_and_starts_it(make_ctx, monkeypatch):
    ctx, log = _fedora(make_ctx, monkeypatch)
    docker._install(ctx)
    assert log == [
        ("repo", "docker", docker.REPOS["fedora"]),
        ("install", docker.PACKAGES),
        ("run", ["systemctl", "enable", "--now", "docker"]),
    ]


def test_fedora_without_systemd_does_not_try_to_start_the_engine(make_ctx, monkeypatch):
    ctx, log = _fedora(make_ctx, monkeypatch, systemd=False)
    docker._install(ctx)
    assert not any(entry[0] == "run" for entry in log)


def test_debian_family_never_runs_systemctl_for_docker(make_ctx, monkeypatch):
    log = []
    monkeypatch.setattr(Apt, "ensure", lambda self, name, repo: log.append(("repo", repo)))
    monkeypatch.setattr(
        Apt, "install", lambda self, packages, reinstall=False: log.append(("install", packages))
    )
    monkeypatch.setattr(docker, "run", lambda argv, **kw: log.append(("run", argv)))
    docker._install(make_ctx(Config(docker=Docker(enabled=True))))
    assert log == [("repo", docker.REPOS["debian"]), ("install", docker.PACKAGES)]


def test_podmans_docker_shim_is_replaced_by_docker_engine(ctx, monkeypatch):
    # `docker` exists, but it is podman-docker's wrapper: Docker CE conflicts with it (spec 0010).
    _setup(monkeypatch)
    monkeypatch.setattr(Apt, "installed", staticmethod(lambda names: {"podman-docker"} & set(names)))
    calls = []
    monkeypatch.setattr(Apt, "remove", staticmethod(lambda names: calls.append(("remove", list(names)))))
    monkeypatch.setattr(Apt, "ensure", staticmethod(lambda name, repo: calls.append(("ensure", name))))
    monkeypatch.setattr(
        Apt, "install", staticmethod(lambda names, reinstall=False: calls.append(("install",)))
    )
    [change] = DockerTask().plan(ctx)
    assert change.summary == "replace podman-docker (Podman's docker command) with Docker Engine"
    change.apply()
    assert calls[0] == ("remove", ["podman-docker"]) and ("install",) in calls
