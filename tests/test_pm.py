"""Choosing the package manager for the machine."""

from __future__ import annotations

from dataclasses import replace

from conftest import FACTS

from dotkit.apt import Apt
from dotkit.dnf import Dnf
from dotkit.pm import package_manager

FEDORA = replace(FACTS, distro="fedora", distro_id="fedora", codename="", version="43", family="fedora")


def test_debian_family_machines_get_apt():
    assert isinstance(package_manager(FACTS), Apt)


def test_fedora_machines_get_dnf():
    assert isinstance(package_manager(FEDORA), Dnf)


def test_both_backends_name_the_state_key_that_tracks_their_repos():
    assert (Apt(FACTS).state_key, Dnf(FEDORA).state_key) == ("apt_repos", "dnf_repos")
