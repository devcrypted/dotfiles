"""Command line entry point: ``apply`` (default), ``plan``, ``status``, ``upgrade``, ``reinstall``,
``setup``, ``cloud`` and ``adopt``."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from dataclasses import fields, replace
from datetime import datetime
from pathlib import Path

import yaml

from . import catalog, completion, files, onboard, presets, reinstall, repo, rules, skills, software, system
from .adopt import AdoptError, adopt
from .config import Config, ConfigError, Profile, apply_rules, gaps, load, resolve
from .hardware import link_query
from .output import Output
from .paths import machine_dir
from .pm import package_manager
from .state import State, fingerprint
from .system import CommandError, Facts, UnsupportedSystem, detect, sudo
from .tasks import TASKS, Change, Context, Task

REPO = Path(__file__).resolve().parent.parent
COMMANDS = (
    *("apply", "plan", "status", "upgrade", "reinstall", "setup", "cloud", "adopt", "catalog", "hardware"),
    *("init", "update", "check", "save", "doctor"),
    *("which", "edit", "release", "scan", "search", "add", "remove", "completion", "skill"),
)
FILE_COMMANDS = ("adopt", "which", "edit", "release", "scan", "search", "add", "remove")
REPO_COMMANDS = ("init", "update", "check", "save", "doctor")
# Commands that ask the profile questions when this machine hasn't answered them yet.
_ONBOARDING = ("apply", "plan", "upgrade")


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    system.verbose = args.verbose
    if os.geteuid() == 0 and os.environ.get("SUDO_USER"):
        _error("run as your normal user, not with sudo; it asks for a password when needed")
        return 2
    if args.command == "adopt" and args.upstream:
        return _adopt(args)  # maintainers: into home/ and config.yaml
    if args.command in FILE_COMMANDS:
        return _file_command(args)
    if args.command == "skill":
        return _skill_command(args)
    if args.command == "completion":
        try:
            print(completion.script(args.names[0] if args.names else ""), end="")
        except ValueError as exc:
            _error(f"{exc}: dotsmith completion bash|zsh|fish")
            return 2
        return 0
    if args.command == "hardware":
        return _hardware(args)
    if args.command in REPO_COMMANDS:
        return _repo_command(args)
    if args.command == "catalog":
        try:
            print(catalog.dump(REPO, args.names[0] if args.names else "web"), end="")
        except ConfigError as exc:
            _error(str(exc))
            return 2
        return 0
    if args.names and args.command not in ("reinstall", *FILE_COMMANDS):
        _error(f"unexpected arguments: {' '.join(args.names)} (only `adopt` and `reinstall` take any)")
        return 2
    if args.command == "cloud":
        try:
            _use_cloud_overlay(_config_path(args))
        except ConfigError as exc:
            _error(str(exc))
            return 2
        args.command = "apply"
    try:
        ctx = _context(args)
        tasks = _select(args)
    except (ConfigError, UnsupportedSystem, ValueError) as exc:
        _error(str(exc))
        return 2
    if args.command == "setup":
        print("Saved profile.yaml. Preview with ./install.sh plan, apply with ./install.sh")
        return 0
    try:
        if args.command == "reinstall":
            return _reinstall(ctx, args.names)
        return Runner(ctx, args).run(tasks)
    except KeyboardInterrupt:
        print("\ninterrupted")
        return 130
    except BrokenPipeError:  # output piped into `head` or a pager that quit
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 141
    finally:
        sudo.stop()


def _parse(argv: list[str] | None) -> argparse.Namespace:
    names = ", ".join(t.name for t in TASKS)
    p = argparse.ArgumentParser(
        prog="install.sh",
        description="Bring this machine in line with config.yaml. Safe to rerun at any time.",
        epilog=f"tasks, in run order: {names}",
    )
    p.add_argument(
        "command",
        nargs="?",
        default="apply",
        choices=COMMANDS,
        help="what to do (default: apply); every command is described in USAGE.md#the-dots-command",
    )
    p.add_argument(
        "names",
        nargs="*",
        help="adopt: files or directories under $HOME; reinstall: apps, tools or packages",
    )
    p.add_argument("--module", help="adopt: module name (default: guessed from the path)")
    p.add_argument("--upstream", action="store_true", help="adopt: into the shared home/ (maintainers)")
    p.add_argument("--print", action="store_true", help="edit: print the file's path instead of opening it")
    p.add_argument("--config", type=Path, help="config file (default: config.yaml)")
    p.add_argument("--json", action="store_true", help="print one JSON document and nothing else")
    p.add_argument("--private", action="store_true", help="init: create your own private GitHub copy (gh)")
    p.add_argument(
        "--name", default="dotfiles", help="init --private: the repository name (default: dotfiles)"
    )
    p.add_argument("-m", "--message", default="Update my dotfiles", help="save: the commit message")
    p.add_argument(
        "--push", action="store_true", help="save: push to your own repo (origin) after committing"
    )
    p.add_argument("--only", type=_csv, default=[], metavar="TASK,..", help="run only these tasks")
    p.add_argument("--skip", type=_csv, default=[], metavar="TASK,..", help="skip these tasks")
    once = p.add_mutually_exclusive_group()
    once.add_argument("--no-once", action="store_true", help="skip one-time tasks")
    once.add_argument("--once-only", action="store_true", help="run only one-time tasks")
    p.add_argument("--rerun", type=_csv, default=[], metavar="TASK,..", help="run one-time tasks again")
    p.add_argument("-v", "--verbose", action="store_true", help="show every command and its output")
    prof = p.add_argument_group("machine profile (saved to profile.yaml; asked on the first run)")
    prof.add_argument("--role", choices=("desktop", "server"), help="server: CLI only, no GUI apps or fonts")
    prof.add_argument(
        "--persona",
        "--personas",
        dest="personas",
        type=_personas,
        metavar="NAME,..",
        help="toolsets from `personas` in config.yaml, e.g. node,k8s (`none` for the base only)",
    )
    for name, what in (("gpu", "NVIDIA driver + CUDA"), ("docker", "Docker Engine"), ("heavy", "heavy apps")):
        prof.add_argument(f"--{name}", action=argparse.BooleanOptionalAction, help=what)
    prof.add_argument(
        "--ai-skill",
        dest="ai_skill",
        action=argparse.BooleanOptionalAction,
        help="the dotsmith skill for the AI assistants found (spec 0012)",
    )
    prof.add_argument(
        "--skip-apps",
        dest="skip_apps",
        type=_personas,
        metavar="NAME,..",
        help="apps from `apps` in config.yaml to leave out of this machine (`none` to skip nothing)",
    )
    prof.add_argument(
        "--harden",
        choices=("none", "standard", "aggressive"),
        help="Linux Mint: debloat and harden with scripts/mint/harden.sh",
    )
    prof.add_argument(
        "--cinnamon",
        action=argparse.BooleanOptionalAction,
        help="Linux Mint Cinnamon: apply the saved desktop look (desktop/cinnamon/)",
    )
    prof.add_argument(
        "--preset",
        metavar="NAME|FILE",
        help="start from a preset in presets/ (or ~/.config/dotfiles/presets/, or a file); `none` clears it",
    )
    prof.add_argument("-y", "--yes", action="store_true", help="don't ask: use detected defaults")
    if "_ARGCOMPLETE" in os.environ:  # a shell asking for completions (argcomplete); exits
        import argcomplete

        argcomplete.autocomplete(p)
    # Options may come between the command and its arguments (`dots adopt --json PATH`), on every Python.
    return p.parse_intermixed_args(argv)


def _adopt(args: argparse.Namespace) -> int:
    if not args.names:
        _error("adopt needs at least one path, e.g. ./install.sh adopt ~/.config/htop")
        return 2
    config = _config_path(args)
    try:
        paths = [Path(name) for name in args.names]
        messages = adopt(paths, repo=REPO, home=Path.home(), config=config, module=args.module)
    except AdoptError as exc:
        _error(str(exc))
        return 2
    print("\n".join(messages))
    return 0


def _reinstall(ctx: Context, names: list[str]) -> int:
    if not names:
        _error("reinstall needs at least one name, e.g. ./install.sh reinstall ghostty node")
        return 2
    try:
        changes = reinstall.plan(ctx, names)
        for change in changes:
            print(f"  {change.summary}", flush=True)
            change.apply()
    except ConfigError as exc:
        _error(str(exc))
        return 2
    except (CommandError, OSError) as exc:
        _error(f"{exc}\n{getattr(exc, 'output', '').strip()}".strip())
        return 1
    print(f"Done: {len(changes)} reinstalled.")
    return 0


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def _personas(value: str) -> list[str]:
    return [] if value.strip() in ("none", "") else _csv(value)


def _config_path(args: argparse.Namespace) -> Path:
    return (args.config or REPO / "config.yaml").resolve()


MACHINE_FILES = ("profile.yaml", "config.local.yaml")


_machine_dir = machine_dir


def _overlay_path(config_path: Path) -> Path:
    return _machine_dir() / "config.local.yaml"


def _migrate_machine_files(config_path: Path) -> list[str]:
    """Move profile.yaml and config.local.yaml from beside the config (where they lived before
    spec 0011) into the machine dir, once. A symlink stays a symlink to the same file."""
    moved = []
    machine = _machine_dir()
    for name in MACHINE_FILES:
        old, new = config_path.with_name(name), machine / name
        if not (old.exists() or old.is_symlink()) or new.exists() or new.is_symlink():
            continue
        machine.mkdir(parents=True, exist_ok=True)
        if old.is_symlink():
            new.symlink_to(old.resolve())
            old.unlink()
        else:
            old.replace(new)
        moved.append(name)
    return moved


def _use_cloud_overlay(config_path: Path) -> None:
    """Link the local overlay to the committed cloud.yaml, so later runs keep using it."""
    overlay = _overlay_path(config_path)
    cloud = REPO / "cloud.yaml"
    if overlay.is_symlink() and overlay.resolve() == cloud.resolve():
        return
    if overlay.exists() or overlay.is_symlink():
        raise ConfigError(f"{overlay} already exists; move its settings into cloud.yaml or delete it")
    overlay.parent.mkdir(parents=True, exist_ok=True)
    overlay.symlink_to(cloud.resolve())


def _preset_folders() -> list[Path]:
    """Shipped presets first; the user's own (user/presets in their repo, then this machine's)
    replace a shipped one of the same name."""
    return [REPO / "presets", REPO / "user" / "presets", _machine_dir() / "presets"]


def _tty(args: argparse.Namespace):
    """The terminal to ask on, opened once; None with -y or when there is none."""
    if not hasattr(args, "_tty"):
        args._tty = None if args.yes else onboard.terminal()
    return args._tty


def _on_disk(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _preset_ref(args: argparse.Namespace, path: Path) -> str:
    """Which preset applies: --preset, else the picker on a first run or `setup`, else the saved one."""
    saved = presets.saved(path)
    if args.preset is not None:
        return "" if args.preset == "none" else args.preset
    first = args.command == "setup" or (
        args.command in _ONBOARDING and not ({"profile", "preset"} & set(_on_disk(path)))
    )
    if first and (tty := _tty(args)):
        options = {n: p.about for n, p in presets.available(_preset_folders(), "linux").items()}
        if options:
            print("\nThis machine has no profile yet." if not saved else "\nUpdating this machine's profile.")
            return onboard.choose_preset(tty, options, saved)
    return saved


def _context(args: argparse.Namespace) -> Context:
    config_path = _config_path(args)
    for name in _migrate_machine_files(config_path):
        print(f"note: moved {name} to {_machine_dir()}/ (this machine's files now live outside the repo)")
    overlay = _overlay_path(config_path)
    profile_path = _machine_dir() / "profile.yaml"
    ref = _preset_ref(args, profile_path)
    preset = presets.find(ref, _preset_folders()) if ref else None
    user = REPO / "user" / "config.yaml"
    config = load(
        config_path, overlay, home_dir=REPO / "home", profile=profile_path, preset=preset, user=user
    )
    facts = detect()
    config = _profile(args, config, facts, profile_path, preset, ref)
    config, rule_notes = apply_rules(config, facts.rule_facts())
    home = Path.home()
    ctx = Context(
        config=resolve(config, nvidia_gpu=facts.nvidia_gpu, family=facts.family),
        facts=facts,
        repo=REPO,
        home=home,
        state=State(home / ".local" / "state" / "dotfiles" / "state.json"),
        run_id=datetime.now().strftime("%Y%m%d-%H%M%S"),
        pm=package_manager(facts),
    )
    for gap in gaps(config, facts.family, nvidia_gpu=facts.nvidia_gpu):
        ctx.note(f"skipped {gap}")
    for note in rule_notes:
        ctx.note(note)
    return ctx


LINK_OS = {"linuxmint": "mint", "ubuntu": "ubuntu", "debian": "debian", "fedora": "fedora"}


NEEDS = {"which": 1, "edit": 1, "release": 1, "search": 1, "add": 1, "remove": 1, "scan": 0}


def _file_command(args: argparse.Namespace) -> int:
    """which, edit, adopt, release, scan, search, add, remove (spec 0011)."""
    wanted = NEEDS.get(args.command)
    if (wanted is not None and len(args.names) != wanted) or (args.command == "adopt" and not args.names):
        _error(
            f"usage: dots {args.command} "
            + ("PATH..." if args.command == "adopt" else "NAME" if wanted else "")
        )
        return 2
    try:
        ctx = _context(args)
        name = args.names[0] if args.names else ""
        handlers = {
            "which": lambda: files.which(ctx, name),
            "edit": lambda: files.edit(ctx, name),
            "adopt": lambda: files.adopt(ctx, args.names, module=args.module),
            "release": lambda: files.release(ctx, name),
            "scan": lambda: files.scan(ctx),
            "search": lambda: software.search(ctx, name),
            "add": lambda: software.add(ctx, name),
            "remove": lambda: software.remove(ctx, name),
        }
        result = handlers[args.command]()
    except (files.FilesError, software.SoftwareError, ConfigError) as exc:
        _error(str(exc))
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    _print_file_result(args.command, result)
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if args.command == "edit" and not args.print and editor and sys.stdout.isatty():
        return subprocess.call([*shlex.split(editor), str(REPO / result["source"])])
    if args.command in ("adopt", "release", "add", "remove", "edit"):
        print("next: `dots plan` to preview, `dots apply`, then `dots save`")
    return 0


def _print_file_result(command: str, result: dict) -> None:
    if command == "which":
        where = (
            f"{result['source']} ({result['layer']}, module {result['module']})"
            if result["module"]
            else "not managed"
        )
        print(f"{result['path']}: {where}")
    elif command == "edit":
        print(("copied into your layer: " if result["copied"] else "") + result["source"])
    elif command == "adopt":
        print(f"adopted into user/modules/{result['module']}/: " + ", ".join(result["adopted"]))
    elif command == "release":
        print(f"released {result['released']} (a real file again)")
    elif command == "scan":
        for c in result["candidates"]:
            print(f"  {c['path']}" + ("  (may hold secrets: check before adopting)" if c["risky"] else ""))
        print(
            f"{len(result['candidates'])} unmanaged; adopt with `dots adopt PATH`"
            if result["candidates"]
            else "Nothing to adopt."
        )
    elif command == "search":
        for source in ("catalogue", "packages", "flatpak", "mise"):
            items = result.get(source) or []
            if items:
                names = [i["name"] if isinstance(i, dict) else i for i in items]
                print(f"{source}: {', '.join(names)}")
    else:
        print(f"{result['name']}: {result['how']}")


def _skill_command(args: argparse.Namespace) -> int:
    """dotsmith skill [status|install|remove] (spec 0012)."""
    action = args.names[0] if args.names else "status"
    if action not in ("status", "install", "remove") or len(args.names) > 1:
        _error("usage: dotsmith skill [status|install|remove]")
        return 2
    try:
        ctx = _context(args)
    except ConfigError as exc:
        _error(str(exc))
        return 1
    result = {"status": skills.status, "install": skills.install, "remove": skills.remove}[action](ctx)
    if args.json:
        print(json.dumps(result, indent=2))
    elif action == "remove":
        print(f"removed {len(result['removed'])} skill link(s)")
    else:
        print(
            f"AI tools found: {', '.join(result['tools']) or 'none'}; skills: {', '.join(result['skills'])}"
        )
        if result["missing"] or result["stale"]:
            print(
                "not linked yet: `dotsmith skill install`"
                if result["missing"]
                else "stale links: `dotsmith skill install`"
            )
    for note in ctx.notes:
        print(f"note: {note}")
    return 0


def _repo_command(args: argparse.Namespace) -> int:
    """init, update, check, save, doctor (spec 0011): the user's repo, not the machine."""
    if args.command == "init" and args.private and not args.yes:
        tty = onboard.terminal()
        if tty is None:
            _error("init --private creates a private GitHub repo and pushes to it; rerun with -y to confirm")
            return 2
        if not onboard.confirm(tty, f"Create a private GitHub repo `{args.name}` and push your dotfiles?"):
            return 2
    try:
        upstream = load(_config_path(args)).upstream  # only the URL: no module checks needed
        if args.command == "init":
            result = repo.init(REPO, upstream=upstream, private=args.private, name=args.name)
        elif args.command == "update":
            result = repo.update(REPO)
        elif args.command == "check":
            result = repo.check(REPO)
        elif args.command == "save":
            result = repo.save(REPO, message=args.message, push=args.push)
        else:
            result = repo.doctor(REPO)
    except (repo.RepoError, ConfigError) as exc:
        _error(str(exc))
        return 1
    ok = result.get("ok", True) and all(c["ok"] for c in result.get("checks", []))
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        _print_repo_result(args.command, result)
    if args.command == "update" and result["merged"] and not args.json:
        print("\nWhat the update changes on this machine:")
        return main(["plan"])
    return 0 if ok else 1


def _print_repo_result(command: str, result: dict) -> None:
    if command == "init":
        for path in result["created"]:
            print(f"  + {path}")
        print(f"upstream: {result['upstream']}")
        if result["private_copy"]:
            print(f"your copy: {result['origin']}")
        else:
            print("Your changes aren't backed up yet: `dots init --private` makes your own private copy.")
    elif command == "update":
        merged = result["merged"]
        print(f"Merged {merged} new commit(s) from {result['from']}." if merged else "Up to date.")
    elif command == "check":
        print("No secrets or personal data in user/." if result["ok"] else result["findings"])
    elif command == "save":
        print(
            f"Saved {len(result['committed'])} file(s)."
            if result["committed"]
            else "Nothing to save in user/."
        )
        if result["outside_user"]:
            print("Not saved (outside user/): " + ", ".join(result["outside_user"]) + ". Use `dots edit`.")
    else:
        for c in result["checks"]:
            mark = "ok" if c["ok"] else "!!"
            print(f"  {mark} {c['name']}" + (f": {c['fix']}" if c["fix"] else ""))


def _hardware(args: argparse.Namespace) -> int:
    """Print what this machine is (spec 0010) and a website link pre-filled with it."""
    facts = detect()
    hw = facts.hardware
    words = rules.LABELS
    gpu = words["gpu"][hw.gpu] + (", hybrid laptop" if hw.hybrid else "")
    rows = [
        ("System", facts.pretty),
        ("CPU", words["arch"][hw.arch]),
        (
            "Machine",
            words["virt"][hw.virt] if hw.virt != "none" else ("a laptop" if hw.laptop else "a desktop"),
        ),
        ("GPU", gpu + (f" [{hw.nvidia_device}]" if hw.nvidia_device else "")),
        ("Secure Boot", "on" if hw.secure_boot else "off"),
        ("RAM", f"{hw.ram_gb} GB"),
        ("Root disk", hw.root_fs or "unknown"),
    ]
    for name, value in rows:
        print(f"{name:<12} {value}")
    try:
        site = load(_config_path(args), home_dir=REPO / "home").site
    except ConfigError:
        site = ""
    if site:
        query = link_query(hw, os=LINK_OS.get(facts.distro_id, facts.distro))
        print(f"\nOpen the configurator with this hardware:\n  {site.rstrip('/')}/?{query}")
    return 0


def _profile(
    args: argparse.Namespace,
    config: Config,
    facts: Facts,
    path: Path,
    preset: presets.Preset | None = None,
    ref: str = "",
) -> Config:
    """Make sure the config has a machine profile, asking for one on the first run."""
    keys = _profile_keys()
    given = {k: getattr(args, k) for k in (*keys, "skip_apps") if getattr(args, k) is not None}
    disk = _on_disk(path)
    fresh = config.profile is None or (preset is not None and not ({"profile", "preset"} & set(disk)))
    switched = ref != presets.saved(path)
    from_preset = frozenset(preset.profile) if preset else frozenset()
    own = disk.get("profile")
    answered = from_preset | (frozenset(own) if isinstance(own, dict) else frozenset())
    # Nothing of this machine's own on disk (a profile that comes from config.local.yaml, e.g.
    # cloud.yaml): there is no older profile.yaml to complete.
    has_own = isinstance(own, dict) or preset is not None
    missing = frozenset(keys) - answered if has_own and not fresh else frozenset()
    if missing and args.command in _ONBOARDING and not given and not switched:
        # profile.yaml predates a question: ask just that one, keep the other answers.
        tty = _tty(args)
        profile = onboard.onboard(config, facts, given={}, tty=tty, only=missing, answered=answered)
        if tty is None:
            # Nobody to ask (CI, no terminal, -y): use the defaults for this run only, so
            # the question is still asked the next time a terminal is attached.
            answers = ", ".join(f"{k}: {getattr(profile, k)}" for k in sorted(missing))
            print(f"note: {path.name} has no answer for {answers} (default, not saved); ./install.sh setup")
        else:
            onboard.save(path, profile, config.user, preset, ref)
        return replace(config, profile=profile)
    if not (fresh or given or switched or args.command == "setup"):
        return config
    if fresh and args.command == "status":
        print(f"note: no {path.name} yet; showing detected defaults (./install.sh setup to choose)")
        return replace(
            config, profile=onboard.onboard(config, facts, given=given, tty=None, answered=answered)
        )
    asking = args.command == "setup" or (fresh and args.command in _ONBOARDING)
    tty = _tty(args) if asking else None
    if tty and preset:
        print(f"Preset {preset.name}: {preset.about}\nIts answers are not asked again.\n")
    profile = onboard.onboard(config, facts, given=given, tty=tty, answered=answered, skip=from_preset)
    # Identity is asked with the other questions; a flags-only change keeps what is saved.
    user = onboard.identity(config, tty, onboard.git_identity()) if asking else config.user
    if tty and preset and not given and onboard.confirm_changes(tty):
        again = replace(config, profile=profile)
        profile = onboard.onboard(again, facts, given={}, tty=tty, answered=frozenset(keys))
    onboard.save(path, profile, user, preset, ref)
    if tty is None and fresh and not preset:
        print(f"note: wrote {path.name} from detected defaults; edit it or run ./install.sh setup")
    return replace(config, profile=profile, user=user)


def _profile_keys() -> list[str]:
    """The profile answers that are questions (skip_apps is only ever set by a flag)."""
    return [f.name for f in fields(Profile) if f.name != "skip_apps"]


def _unanswered(path: Path, keys: list[str]) -> frozenset[str]:
    """Profile answers that ``path`` doesn't contain yet."""
    try:
        saved = (yaml.safe_load(path.read_text()) or {}).get("profile") or {}
    except (OSError, yaml.YAMLError, AttributeError):
        return frozenset()
    return frozenset(k for k in keys if k not in saved)


def _select(args: argparse.Namespace) -> list[Task]:
    known = [t.name for t in TASKS]
    for name in (*args.only, *args.skip, *args.rerun):
        if name not in known:
            raise ConfigError(f"unknown task {name!r} (tasks: {', '.join(known)})")
    tasks = [t for t in TASKS if (not args.only or t.name in args.only) and t.name not in args.skip]
    if args.no_once:
        tasks = [t for t in tasks if not t.once or t.name in args.rerun]
    if args.once_only:
        tasks = [t for t in tasks if t.once]
    return tasks


class Runner:
    def __init__(self, ctx: Context, args: argparse.Namespace) -> None:
        self.ctx = ctx
        self.command = args.command
        self.rerun = set(args.rerun)
        self.applying = self.command in ("apply", "upgrade")
        self._current: Change | None = None
        if self.command == "upgrade":
            self.rerun.add("upgrade")  # the one-time system full-upgrade task
        self.out = Output(json_mode=getattr(args, "json", False))
        self.color = self.out.color

    def run(self, tasks: list[Task]) -> int:
        ctx = self.ctx
        shells = ", ".join(
            f"{s} (default)" if s == ctx.config.shells.default else s for s in ctx.config.shells.install
        )
        self._say(self._paint("1", f"dotfiles {self.command}") + f"  {ctx.facts.pretty} · {shells}")
        if ctx.config.profile:
            p = ctx.config.profile
            extras = [*p.personas, *(name for name in ("gpu", "docker", "heavy") if getattr(p, name))]
            if p.harden != "none":
                extras.append("harden" if p.harden == "standard" else "harden:aggressive")
            if p.cinnamon and ctx.facts.distro_id == "linuxmint":
                extras.append("cinnamon")
            self._say(
                self._paint("2", f"  profile: {p.role}{''.join(f' +{e}' for e in extras)} (profile.yaml)")
            )

        changed = unchanged = 0
        for task in tasks:
            if not task.enabled(ctx):
                if self.command == "status":
                    self._line("-", task.name, "disabled")
                continue
            try:
                did_change = self._run_task(task)
            except BrokenPipeError:
                raise  # nobody is reading the output: not a task failure
            except (CommandError, OSError) as exc:  # OSError covers network failures too
                detail = f"{exc}\n{getattr(exc, 'output', '')}"
                self.out.failed(task.name, self._current or Change("plan", lambda: None), detail)
                ctx.state.save()
                self._finish_notes()
                self.out.finish(applying=self.applying)
                self._say(
                    self._paint("31", "Failed.") + " Fix the error above and rerun; finished work is kept."
                )
                return 1
            changed += did_change
            unchanged += not did_change

        if self.applying:
            ctx.state.save()
        if self.command == "status":
            print(f"Status: {changed} with pending changes, {unchanged} up to date.")
            return 0
        self._finish_notes()
        self.out.finish(applying=self.applying)
        return 0

    def _finish_notes(self) -> None:
        notes = self.ctx.notes
        self.out.skipped([n for n in notes if n.startswith("skipped ")])
        for note in notes:
            if not note.startswith("skipped "):
                self.out.note(note)

    def _say(self, text: str) -> None:
        if not self.out.json:
            print(text, flush=True)

    def _run_task(self, task: Task) -> bool:
        """Plan (and when applying, execute) one task. Returns True if it had changes."""
        ctx = self.ctx
        print_id = fingerprint(task.fingerprint(ctx))
        record = ctx.state.once_record(task.name) if task.once else None
        if record and record["fingerprint"] == print_id and task.name not in self.rerun:
            if self.command == "status":
                self._line("=", task.name, f"done {record['at'][:10]} (one-time; --rerun {task.name})")
            return False

        changes = task.plan(ctx)
        if self.command == "upgrade":
            changes = [*changes, *task.upgrade(ctx)]
        if self.command == "status":
            self._line("+" if changes else "=", task.name, f"{len(changes)} pending" if changes else "ok")
        elif changes and not self.applying:
            self.out.plan_task(task.name, changes)
        elif changes:
            for change in changes:
                self._current = change
                self.out.start(task.name, change)
                change.apply()
                self.out.done(task.name, change)
            self._current = None

        if self.applying:
            task.commit(ctx)
            if task.once:
                ctx.state.mark_once(task.name, print_id)
            ctx.state.save()
        return bool(changes)

    def _line(self, mark: str, name: str, detail: str) -> None:
        color = {"=": "2", "+": "32", "!": "31", "-": "2"}[mark]
        print(f"  {self._paint(color, mark)} {name:<9} {self._paint('2', detail)}".rstrip(), flush=True)

    def _paint(self, code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.color and text else text


def _error(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
