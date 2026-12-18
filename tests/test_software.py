"""`dots search`, `add`, `remove` (spec 0011): they write data, never code."""

from __future__ import annotations

import pytest
import yaml

from dotkit import software
from dotkit.config import App, Config, Profile, Shells
from dotkit.paths import machine_dir


@pytest.fixture
def ctx(make_ctx, monkeypatch):
    apps = {
        "zed": App(about="Fast editor", when=("desktop",), apt=("zed",)),
        "lazydocker": App(about="Terminal UI for Docker", when=("docker",), mise={"lazydocker": "latest"}),
    }
    config = Config(
        shells=Shells(default="bash", install=("bash",)), apps=apps, profile=Profile(docker=False)
    )
    monkeypatch.setattr(software, "_mise_has", lambda name: name == "ripgrep")
    monkeypatch.setattr(
        software, "_external", lambda ctx, term: {"packages": [term], "flatpak": [], "mise": []}
    )
    c = make_ctx(config)
    monkeypatch.setattr(type(c.pm), "available", lambda self, name: name in ("htop", "zed"))
    (c.repo / "user").mkdir(exist_ok=True)
    return c


def _user(ctx) -> dict:
    return yaml.safe_load((ctx.repo / "user" / "config.yaml").read_text()) or {}


def _profile() -> dict:
    path = machine_dir() / "profile.yaml"
    return (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}


def test_search_looks_in_the_catalogue_first(ctx):
    result = software.search(ctx, "docker")
    assert result["catalogue"] == [{"name": "lazydocker", "about": "Terminal UI for Docker"}]
    assert result["packages"] == ["docker"]


def test_add_a_skipped_catalogue_app_turns_it_back_on_for_this_machine(ctx):
    profile = machine_dir() / "profile.yaml"
    profile.parent.mkdir(parents=True, exist_ok=True)
    profile.write_text("profile: {role: desktop, skip_apps: [zed]}\n")
    result = software.add(ctx, "zed")
    assert result["how"] == "catalogue: removed from this machine's skip list"
    assert _profile()["profile"]["skip_apps"] == [] and _profile()["profile"]["role"] == "desktop"


def test_add_a_catalogue_app_held_back_by_a_condition_says_which(ctx):
    result = software.add(ctx, "lazydocker")
    assert result["how"] == "catalogue: needs docker on this machine (`dots setup` or --docker)"


def test_add_a_mise_tool_goes_into_the_users_tools(ctx):
    software.add(ctx, "ripgrep")
    assert _user(ctx)["tools"] == {"ripgrep": "latest"}


def test_add_a_distro_package_becomes_a_user_app_for_this_family(ctx):
    software.add(ctx, "htop")
    assert _user(ctx)["apps"]["htop"] == {
        "about": "htop (added with dots add)",
        "only": ["debian"],
        "apt": ["htop"],
    }


def test_add_keeps_the_users_comments_header(ctx):
    software.add(ctx, "ripgrep")
    assert (ctx.repo / "user" / "config.yaml").read_text().startswith("# Your own settings")


def test_add_something_unknown_suggests_search(ctx):
    with pytest.raises(software.SoftwareError, match="dots search nothing-here"):
        software.add(ctx, "nothing-here")


def test_remove_takes_out_what_the_user_added_and_skips_catalogue_apps(ctx):
    software.add(ctx, "ripgrep")
    software.add(ctx, "htop")
    software.remove(ctx, "ripgrep")
    software.remove(ctx, "htop")
    assert "ripgrep" not in _user(ctx).get("tools", {}) and "htop" not in _user(ctx).get("apps", {})
    result = software.remove(ctx, "zed")
    assert result["how"] == "catalogue: added to this machine's skip list (already-installed software stays)"
    assert _profile()["profile"]["skip_apps"] == ["zed"]
