"""`dotsmith` with a `dots` alias and tab completion (spec 0011)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from dotkit.completion import script

REPO = Path(__file__).resolve().parent.parent


def test_the_package_and_command_are_dotsmith_with_completion_support():
    project = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]
    assert project["name"] == "dotsmith"
    assert project["scripts"] == {"dotsmith": "dotkit.cli:main"}
    assert "argcomplete>=3.9.1" in project["dependencies"]


def test_dots_is_an_alias_in_config():
    from dotkit.config import load

    assert load(REPO / "config.yaml", home_dir=REPO / "home").aliases["dots"] == "dotsmith"


@pytest.mark.parametrize(
    ("shell", "marker"),
    [
        ("bash", "complete -o nospace -o default -o bashdefault -F _python_argcomplete dotsmith"),
        ("zsh", "#compdef dotsmith"),
        ("fish", "complete --command dotsmith"),
    ],
)
def test_each_shell_gets_completion_for_dotsmith(shell, marker):
    assert marker in script(shell)


def test_bash_completes_the_dots_alias_too():
    # bash looks completion up by the word typed, not by what an alias expands to.
    assert "complete -o nospace -o default -o bashdefault -F _dotsmith_dots dots" in script("bash")


def test_unknown_shell_is_refused():
    with pytest.raises(ValueError, match="bash, zsh or fish"):
        script("tcsh")


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_real_bash_completes_dots_pl_to_plan(tmp_path):
    """The whole path: bash, the generated script, the alias, argcomplete, our parser."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    exe = bindir / "dotsmith"
    exe.write_text(f'#!/bin/sh\nPYTHONPATH="{REPO}" exec "{sys.executable}" -m dotkit "$@"\n')
    exe.chmod(0o755)
    completion = tmp_path / "completion.bash"
    completion.write_text(script("bash"))
    probe = (
        f'source "{completion}"; alias dots=dotsmith; '
        'COMP_WORDS=(dots pl); COMP_CWORD=1; COMP_LINE="dots pl"; COMP_POINT=${#COMP_LINE}; '
        '_dotsmith_dots dots pl dots; printf "%s\\n" "${COMPREPLY[@]}"'
    )
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"}
    out = subprocess.run(["bash", "-c", probe], capture_output=True, text=True, env=env, timeout=60)
    assert "plan" in out.stdout.split(), out.stderr


def test_each_shell_loads_its_completion_file():
    bash = (REPO / "home/bash/.config/bash/init.bash").read_text()
    zsh = (REPO / "home/zsh/.config/zsh/init.zsh").read_text()
    fish = (REPO / "home/fish/.config/fish/conf.d/00-dotfiles.fish").read_text()
    assert "completion.bash" in bash and "completion.fish" in fish
    # zsh registers completion with compdef, which exists only after compinit.
    assert zsh.index("completion.zsh") > zsh.rindex("compinit")
