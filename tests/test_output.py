"""Terraform-style plan and apply output (spec 0011)."""

from __future__ import annotations

import io
import json

import pytest

from dotkit.output import Output, action_of
from dotkit.tasks.base import Change

GREEN, YELLOW, RED, DIM, RESET = "\033[32m", "\033[33m", "\033[31m", "\033[2m", "\033[0m"


def _noop() -> None:
    pass


def change(summary: str, action: str = "") -> Change:
    return Change(summary, _noop, action)


@pytest.mark.parametrize(
    ("summary", "action"),
    [
        ("install Docker Engine (includes buildx)", "add"),
        ("add apt repo tailscale", "add"),
        ("create a 4G swap file at /swapfile", "add"),
        ("link ~/.config/gh/config.yml", "add"),
        ("use wrangler@latest", "add"),
        ("remove the monthly btrfs balance timer", "remove"),
        ("uninstall hugo", "remove"),
        ("replace podman-docker (Podman's docker command) with Docker Engine", "replace"),
        ("move /var/log into its own btrfs subvolume", "replace"),
        ("set up Timeshift: keep 2 weekly", "change"),
        ("switch PRIME to on-demand", "change"),
        ("balance btrfs now: give back ~105 GiB", "change"),
    ],
)
def test_action_is_read_from_the_summary_verb(summary, action):
    assert action_of(change(summary)) == action


def test_an_explicit_action_wins():
    assert action_of(change("link ~/.bashrc", "replace")) == "replace"


def render(**kw):
    stream = io.StringIO()
    clock = iter([0.0, 42.4, 50.0, 51.0])
    return Output(stream=stream, color=kw.pop("color", False), clock=lambda: next(clock), **kw), stream


def test_plan_indents_changes_under_their_task_and_counts_them():
    out, stream = render()
    out.plan_task("docker", [change("install Docker Engine")])
    out.plan_task("links", [change("link ~/.zshrc"), change("remove stale link ~/.old")])
    out.skipped(["skipped bitwarden: Needs a 64-bit Intel/AMD CPU (x86-64) (this machine: an ARM64 CPU)"])
    out.finish(applying=False)
    assert stream.getvalue() == (
        "\n"
        "  + docker\n"
        "      + install Docker Engine\n"
        "  ~ links\n"
        "      + link ~/.zshrc\n"
        "      - remove stale link ~/.old\n"
        "\n"
        "  # skipped bitwarden: Needs a 64-bit Intel/AMD CPU (x86-64) (this machine: an ARM64 CPU)\n"
        "\n"
        "Plan: 2 to add, 0 to change, 1 to remove (2 tasks).\n"
    )


def test_nothing_to_do_says_so():
    out, stream = render()
    out.finish(applying=False)
    assert stream.getvalue().strip() == "No changes. This machine matches the configuration."


def test_apply_prints_each_change_as_it_starts_and_finishes_with_its_time():
    out, stream = render()
    c = change("install Docker Engine")
    out.start("docker", c)
    out.done("docker", c)
    out.finish(applying=True)
    assert stream.getvalue() == (
        "  + docker: install Docker Engine…\n"
        "  + docker: install Docker Engine (done after 42s)\n"
        "\n"
        "Apply complete! 1 added, 0 changed, 0 removed (1 task).\n"
    )


def test_a_failure_says_how_long_it_ran():
    out, stream = render()
    c = change("add apt repo tailscale")
    out.start("repos", c)
    out.failed("repos", c, "apt-get update exited with 100\nE: some error")
    assert "  ! repos: add apt repo tailscale (failed after 42s)\n" in stream.getvalue()
    assert "      E: some error\n" in stream.getvalue()


def test_colours_follow_terraform():
    out, stream = render(color=True)
    out.plan_task("x", [change("install a"), change("update b"), change("remove c"), change("replace d")])
    text = stream.getvalue()
    assert f"{GREEN}+{RESET} install a" in text
    assert f"{YELLOW}~{RESET} update b" in text
    assert f"{RED}-{RESET} remove c" in text
    assert f"{RED}-{RESET}/{GREEN}+{RESET} replace d" in text


def test_skipped_lines_are_grey():
    out, stream = render(color=True)
    out.skipped(["skipped x: because"])
    assert f"{DIM}# skipped x: because{RESET}" in stream.getvalue()


def test_no_color_and_pipes_get_plain_text(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    stream = io.StringIO()
    stream.isatty = lambda: True  # a terminal, but NO_COLOR wins
    out = Output(stream=stream)
    out.plan_task("x", [change("install a")])
    assert "\033[" not in stream.getvalue()
    monkeypatch.delenv("NO_COLOR")
    assert Output(stream=io.StringIO()).color is False  # not a terminal


def test_json_carries_the_same_actions_and_nothing_else_on_stdout():
    out, stream = render(json_mode=True)
    out.plan_task("docker", [change("install Docker Engine")])
    out.skipped(["skipped x: because"])
    out.note("reboot to load the driver")
    out.finish(applying=False)
    data = json.loads(stream.getvalue())
    assert data == {
        "changes": [
            {"task": "docker", "action": "add", "summary": "install Docker Engine", "status": "planned"}
        ],
        "skipped": ["skipped x: because"],
        "notes": ["reboot to load the driver"],
        "summary": {"add": 1, "change": 0, "remove": 0, "tasks": 1},
    }
