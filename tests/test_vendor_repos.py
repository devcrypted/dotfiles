"""Vendor repositories the built-in tasks add: the same on Debian-family as before, plus Fedora."""

from __future__ import annotations

from dataclasses import replace

import pytest
from conftest import FACTS

from dotkit.apt import Apt
from dotkit.dnf import Dnf
from dotkit.tasks import docker, mise, nvidia

FEDORA = replace(FACTS, distro="fedora", distro_id="fedora", codename="", version="43", family="fedora")
KEYRING = "/etc/apt/keyrings"


@pytest.mark.parametrize(
    ("repo", "name", "line"),
    [
        (
            mise.REPOS["debian"],
            "mise",
            f"deb [arch=amd64 signed-by={KEYRING}/mise.gpg] https://mise.jdx.dev/deb stable main\n",
        ),
        (
            docker.REPOS["debian"],
            "docker",
            f"deb [arch=amd64 signed-by={KEYRING}/docker.gpg] "
            "https://download.docker.com/linux/ubuntu noble stable\n",
        ),
        (
            nvidia.TOOLKIT_REPOS["debian"],
            "nvidia-container-toolkit",
            f"deb [arch=amd64 signed-by={KEYRING}/nvidia-container-toolkit.gpg] "
            "https://nvidia.github.io/libnvidia-container/stable/deb/amd64 /\n",
        ),
    ],
)
def test_debian_family_repo_lines_are_unchanged(repo, name, line):
    assert Apt(FACTS).render(name, repo) == line


@pytest.mark.parametrize(
    ("repo", "name", "baseurl", "key"),
    [
        (mise.REPOS["fedora"], "mise", "https://mise.jdx.dev/rpm", "https://mise.jdx.dev/gpg-key.pub"),
        (
            docker.REPOS["fedora"],
            "docker",
            "https://download.docker.com/linux/fedora/43/x86_64/stable",
            "https://download.docker.com/linux/fedora/gpg",
        ),
        (
            nvidia.TOOLKIT_REPOS["fedora"],
            "nvidia-container-toolkit",
            "https://nvidia.github.io/libnvidia-container/stable/rpm/x86_64",
            "https://nvidia.github.io/libnvidia-container/gpgkey",
        ),
    ],
)
def test_fedora_repo_files_point_at_the_vendors_rpm_repo(repo, name, baseurl, key):
    text = Dnf(FEDORA).render(name, repo)
    assert f"baseurl={baseurl}\n" in text and f"gpgkey={key}\n" in text and "gpgcheck=1\n" in text


def test_the_container_toolkit_repo_signs_its_metadata_not_its_packages():
    text = Dnf(FEDORA).render("nvidia-container-toolkit", nvidia.TOOLKIT_REPOS["fedora"])
    assert "\ngpgcheck=0\n" in text and "\nrepo_gpgcheck=1\n" in text
