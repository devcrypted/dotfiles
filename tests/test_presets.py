"""Presets: shareable base profiles layered between config.yaml and this machine's answers."""

from __future__ import annotations

from pathlib import Path

import pytest

from dotkit import presets
from dotkit.config import ConfigError, load, merge

BASE = """\
packages: [git]
aliases: {ll: ls -l}
personas:
  node: {about: Node.js, packages: [nodejs]}
  python: {about: Python, packages: [python3]}
apps:
  jan: {about: AI app, when: [desktop], apt: [jan]}
"""
PRESET = """\
about: A Node.js developer machine
os: [linux, windows]
profile: {role: desktop, personas: [node], docker: true, skip_apps: [jan]}
windows: {personas: [node]}
packages: [ripgrep]
aliases: {gs: git status}
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "config.yaml").write_text(BASE)
    (tmp_path / "presets").mkdir()
    (tmp_path / "presets" / "node-dev.yaml").write_text(PRESET)
    return tmp_path


def _write(repo: Path, name: str, text: str) -> Path:
    path = repo / "presets" / f"{name}.yaml"
    path.write_text(text)
    return path


# --- reading and validating one file --------------------------------------------------------


def test_a_preset_is_read_into_its_parts(repo):
    p = presets.read(repo / "presets" / "node-dev.yaml")
    assert p.name == "node-dev"
    assert p.about == "A Node.js developer machine"
    assert p.os == ("linux", "windows")
    assert p.profile == {"role": "desktop", "personas": ["node"], "docker": True, "skip_apps": ["jan"]}
    assert p.windows_personas == ("node",)
    assert p.overlay == {"packages": ["ripgrep"], "aliases": {"gs": "git status"}}


def test_os_defaults_to_linux(repo):
    p = presets.read(_write(repo, "plain", "about: Plain\n"))
    assert p.os == ("linux",) and p.profile == {} and p.overlay == {}


@pytest.mark.parametrize(
    "key", ["user", "sudo_nopasswd", "blocked_words", "upgrade", "swap", "ssh", "pre_commit"]
)
def test_personal_and_security_settings_are_refused(repo, key):
    path = _write(repo, "bad", f"about: Bad\n{key}: x\n")
    with pytest.raises(ConfigError, match=rf"bad.*{key}.*not allowed in a preset"):
        presets.read(path)


def test_unknown_keys_are_errors(repo):
    with pytest.raises(ConfigError, match="unknown key 'colour'"):
        presets.read(_write(repo, "bad", "about: Bad\ncolour: red\n"))


def test_about_is_required(repo):
    with pytest.raises(ConfigError, match="about"):
        presets.read(_write(repo, "bad", "packages: [git]\n"))


def test_the_name_is_lowercase_letters_digits_and_dashes(repo):
    with pytest.raises(ConfigError, match="name"):
        presets.read(_write(repo, "Bad_Name", "about: Bad\n"))


def test_os_must_be_known(repo):
    with pytest.raises(ConfigError, match="os"):
        presets.read(_write(repo, "bad", "about: Bad\nos: [beos]\n"))


def test_profile_keys_must_be_profile_answers(repo):
    with pytest.raises(ConfigError, match=r"profile.*colour"):
        presets.read(_write(repo, "bad", "about: Bad\nprofile: {colour: red}\n"))


def test_profile_values_must_have_the_right_type(repo):
    with pytest.raises(ConfigError, match="docker"):
        presets.read(_write(repo, "bad", "about: Bad\nprofile: {docker: maybe}\n"))


def test_windows_section_only_lists_personas(repo):
    with pytest.raises(ConfigError, match="windows"):
        presets.read(_write(repo, "bad", "about: Bad\nwindows: {docker: true}\n"))


# --- finding presets ------------------------------------------------------------------------


def test_available_lists_by_name_and_skips_the_template(repo):
    _write(repo, "_template", "about: Copy me\n")
    found = presets.available([repo / "presets"])
    assert list(found) == ["node-dev"]


def test_available_filters_by_os(repo):
    _write(repo, "server-only", "about: Server\n")
    assert list(presets.available([repo / "presets"], os="windows")) == ["node-dev"]
    assert sorted(presets.available([repo / "presets"], os="linux")) == ["node-dev", "server-only"]


def test_a_preset_in_a_later_folder_replaces_the_shipped_one(repo, tmp_path):
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "node-dev.yaml").write_text("about: Mine\n")
    assert presets.available([repo / "presets", mine])["node-dev"].about == "Mine"


def test_find_by_name_by_path_and_unknown_lists_what_exists(repo, tmp_path):
    folders = [repo / "presets"]
    assert presets.find("node-dev", folders).name == "node-dev"
    own = tmp_path / "own.yaml"
    own.write_text("about: Own\n")
    assert presets.find(str(own), folders).about == "Own"
    with pytest.raises(ConfigError, match=r"no preset 'nope'.*available: node-dev"):
        presets.find("nope", folders)


# --- layering -------------------------------------------------------------------------------


def test_layers_apply_in_order_config_preset_profile_local(repo):
    (repo / "profile.yaml").write_text(
        "profile: {role: server, personas: [python]}\naliases: {gs: from-profile}\n"
    )
    (repo / "local.yaml").write_text("aliases: {ll: from-local}\n")
    p = presets.read(repo / "presets" / "node-dev.yaml")
    cfg = load(repo / "config.yaml", repo / "local.yaml", profile=repo / "profile.yaml", preset=p)
    assert cfg.packages == ("ripgrep",)  # preset replaces the list from config.yaml
    assert cfg.aliases == {"ll": "from-local", "gs": "from-profile"}  # profile beats preset, local beats base
    assert cfg.profile.role == "server"  # profile answers beat the preset's
    assert cfg.profile.personas == ("python",)
    assert cfg.profile.docker is True  # kept from the preset
    assert cfg.preset == "node-dev"


def test_without_a_preset_nothing_changes(repo):
    cfg = load(repo / "config.yaml")
    assert cfg.preset == "" and cfg.profile is None and cfg.packages == ("git",)


def test_a_preset_naming_a_missing_persona_or_app_is_an_error(repo):
    _write(repo, "bad", "about: Bad\nprofile: {personas: [cobol]}\n")
    with pytest.raises(ConfigError, match=r"preset bad.*no such persona 'cobol'"):
        load(repo / "config.yaml", preset=presets.read(repo / "presets" / "bad.yaml"))
    _write(repo, "bad2", "about: Bad\nprofile: {skip_apps: [nope]}\n")
    with pytest.raises(ConfigError, match=r"preset bad2.*no such app 'nope'"):
        load(repo / "config.yaml", preset=presets.read(repo / "presets" / "bad2.yaml"))


def test_a_preset_overlay_is_validated_like_config(repo):
    _write(repo, "bad", "about: Bad\nmodules: [nonexistent]\n")
    (repo / "home").mkdir()
    with pytest.raises(ConfigError, match="bad"):
        load(repo / "config.yaml", home_dir=repo / "home", preset=presets.read(repo / "presets" / "bad.yaml"))


def test_merge_is_unchanged_by_presets():
    assert merge({"a": {"b": 1}}, {"a": {"c": 2}}) == {"a": {"b": 1, "c": 2}}


# --- what the machine remembers -------------------------------------------------------------


def test_saved_reads_the_preset_name_from_profile_yaml(tmp_path):
    path = tmp_path / "profile.yaml"
    assert presets.saved(path) == ""
    path.write_text("preset: node-dev\nprofile: {}\n")
    assert presets.saved(path) == "node-dev"
    path.write_text("profile: {role: server}\n")
    assert presets.saved(path) == ""
