"""Load ``config.yaml`` (plus an optional local overlay) into typed, immutable objects.

Validation happens entirely up front: an unknown key, a wrong type or an inconsistent
value stops the run with a precise message before anything on the system changes.
"""

from __future__ import annotations

import re
import types
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, fields, is_dataclass, replace
from pathlib import Path
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

import yaml

from . import rules
from .system import PACKAGE_MANAGERS

Shell = Literal["fish", "zsh", "bash"]

# Modules under home/ that are enabled implicitly by `shells.install`.
SHELL_MODULES = frozenset({"fish", "zsh", "bash", "shell"})

_ALIAS_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_REPO_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")

# Conditions an app's `when` may list; each one is a profile answer (see Profile).
# `persona` holds for an app that one of the machine's selected personas lists.
Condition = Literal["desktop", "server", "heavy", "docker", "gpu", "persona"]
Family = Literal["debian", "fedora"]  # package-manager families: apt and dnf
HardenLevel = Literal["none", "standard", "aggressive"]  # not "off": YAML reads that as false
HardenSection = Literal[
    "debloat", "telemetry", "services", "firewall", "kernel", "updates", "desktop", "cleanup"
]
CUDA_PATH = "/usr/local/cuda/bin"
_SWAP_SIZE = re.compile(r"^(auto|[1-9][0-9]*G)$")


class ConfigError(Exception):
    """A problem in the user's configuration."""


@dataclass(frozen=True)
class User:
    """Git identity. Personal, so it is never in config.yaml: onboarding asks for it and
    saves it in this machine's profile.yaml."""

    name: str = ""
    email: str = ""


@dataclass(frozen=True)
class Shells:
    default: Shell = "bash"
    install: tuple[Shell, ...] = ("bash",)


@dataclass(frozen=True)
class AptRepo:
    key: str
    url: str
    suite: str = "{codename}"
    components: str = "main"
    packages: tuple[str, ...] = ()


@dataclass(frozen=True)
class DnfRepo:
    """A vendor's dnf repository, written to /etc/yum.repos.d/<name>.repo."""

    key: str  # URL of the repository's GPG key
    url: str  # baseurl; may use {version}, {arch} and {rpm_arch}
    packages: tuple[str, ...] = ()
    gpgcheck: bool = True  # packages are signed
    repo_gpgcheck: bool = False  # the repository metadata is signed


@dataclass(frozen=True)
class Named:
    """A package whose name differs between families. Leaving a family out is reported as a
    gap; an empty name says the package is deliberately not wanted there."""

    apt: str | None = None
    dnf: str | None = None


Package = str | Named  # a plain name is the same on every family


@dataclass(frozen=True)
class MaskRule:
    pattern: str
    replace: str = "****"


@dataclass(frozen=True)
class Docker:
    enabled: bool = False


@dataclass(frozen=True)
class Nvidia:
    enabled: bool | Literal["auto"] = "auto"
    # auto: open for GPUs that support it, the proprietary legacy branch for older ones (spec 0010)
    flavor: Literal["auto", "open", "proprietary"] = "auto"
    container_toolkit: bool = False
    cuda: bool = False
    legacy: dict[str, tuple[str, ...]] = field(default_factory=dict)  # apt/dnf: the first available is used
    hybrid_packages: tuple[str, ...] = ()  # laptops whose display runs on the integrated GPU


@dataclass(frozen=True)
class Profile:
    """Per-machine answers from onboarding, saved in profile.yaml (gitignored)."""

    role: Literal["desktop", "server"] = "desktop"
    gpu: bool = True  # NVIDIA driver + CUDA, only when such a GPU is present
    docker: bool = True
    heavy: bool = True  # apps marked `when: [heavy]`
    harden: HardenLevel = "none"  # scripts/mint/harden.sh; only asked on Linux Mint
    cinnamon: bool = False  # apply desktop/cinnamon/; only asked on a Mint Cinnamon desktop
    personas: tuple[str, ...] = ()  # names from `personas`: what this machine is used for
    skip_apps: tuple[str, ...] = ()  # names from `apps` this machine doesn't want (not asked)
    ai_skill: bool = True  # link the dotsmith skill into the AI tools found (spec 0012)


@dataclass(frozen=True)
class Deb:
    package: str  # installed package name, used to check whether it is there
    url: dict[str, str] = field(default_factory=dict)  # dpkg arch -> download URL


@dataclass(frozen=True)
class Rpm:
    package: str  # installed package name, used to check whether it is there
    url: dict[str, str] = field(default_factory=dict)  # architecture (amd64, arm64) -> download URL


@dataclass(frozen=True)
class Script:
    command: str  # skip the script when this command is already on PATH
    url: str
    apt: str = ""  # distro package to install instead on releases whose archive has it
    dnf: str = ""  # the same on Fedora
    only: tuple[Family, ...] = ()  # families the script suits; empty means all

    def suits(self, family: str) -> bool:
        return not self.only or family in self.only


@dataclass(frozen=True)
class Rule:
    """When an option fits a machine (spec 0010). Apps and personas carry the same fields."""

    # Compatibility rules (spec 0010; dotkit/rules.py): facts it requires, options it needs
    # switched on, options it can't run with, and soft minimums such as RAM.
    requires: dict[str, tuple[str, ...]] = field(default_factory=dict)
    needs: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    warns: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Persona:
    """A named toolset for one kind of work (e.g. Node.js development). A machine's
    profile selects any number of them; `resolve` adds their parts to the base config."""

    about: str = ""  # one line, shown in the onboarding question
    docker: bool = False  # needs Docker: selecting the persona installs it
    packages: tuple[Package, ...] = ()  # packages from the distro archive
    tools: dict[str, str] = field(default_factory=dict)  # mise tools
    apps: tuple[str, ...] = ()  # names from `apps` whose `when` lists `persona`
    modules: tuple[str, ...] = ()  # home/<module>/ to link
    aliases: dict[str, str] = field(default_factory=dict)
    # Compatibility rules (spec 0010; dotkit/rules.py): facts it requires, options it needs
    # switched on, options it can't run with, and soft minimums such as RAM.
    requires: dict[str, tuple[str, ...]] = field(default_factory=dict)
    needs: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    warns: dict[str, int] = field(default_factory=dict)

    @property
    def rule(self) -> Rule:
        return Rule(self.requires, self.needs, self.conflicts, self.warns)


@dataclass(frozen=True)
class App:
    """One installable application. Every source given is used, so an app can pair
    an apt package with a flatpak (e.g. podman + Podman Desktop). The apt, dnf and
    download sources belong to one family each; flatpak, script and mise work on both."""

    about: str = ""  # one line, shown by the web configurator
    when: tuple[Condition, ...] = ()
    only: tuple[Family, ...] = ()  # families that get it on purpose; empty means all
    apt: tuple[str, ...] = ()
    apt_repo: AptRepo | None = None
    dnf: tuple[str, ...] = ()
    dnf_repo: DnfRepo | None = None
    flatpak: str = ""
    deb: Deb | None = None
    rpm: Rpm | None = None
    script: Script | None = None
    mise: dict[str, str] = field(default_factory=dict)
    seed: str = ""  # a folder under seed/ copied into $HOME when this app is installed
    # Compatibility rules (spec 0010; dotkit/rules.py): facts it requires, options it needs
    # switched on, options it can't run with, and soft minimums such as RAM.
    requires: dict[str, tuple[str, ...]] = field(default_factory=dict)
    needs: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()
    warns: dict[str, int] = field(default_factory=dict)

    @property
    def rule(self) -> Rule:
        return Rule(self.requires, self.needs, self.conflicts, self.warns)

    def installable_on(self, family: str) -> bool:
        """True when some source of this app works on ``family``."""
        shared = bool(self.flatpak or self.mise or (self.script and self.script.suits(family)))
        native = (
            self.dnf or self.dnf_repo or self.rpm
            if family == "fedora"
            else self.apt or self.apt_repo or self.deb
        )
        return shared or bool(native)


@dataclass(frozen=True)
class Cinnamon:
    """Linux Mint Cinnamon look and feel; only used on a desktop running Mint + Cinnamon."""

    enabled: bool = False
    applets: tuple[str, ...] = ()  # Spices applet UUIDs
    themes: tuple[str, ...] = ()  # Spices theme names
    packages: tuple[str, ...] = ()  # icon/cursor themes and applet dependencies


@dataclass(frozen=True)
class Harden:
    """Linux Mint debloat and hardening; the profile's `harden` answer turns it on."""

    skip: tuple[HardenSection, ...] = ()


@dataclass(frozen=True)
class Ssh:
    generate_key: bool = True


@dataclass(frozen=True)
class Swap:
    """A swap file for machines that have no swap at all (small cloud VMs)."""

    enabled: bool = False
    size: str = "auto"  # auto (from RAM) or e.g. "4G"


@dataclass(frozen=True)
class Keep:
    """How many snapshots of each kind to keep; 0 turns that kind off."""

    hourly: int = 0
    daily: int = 0
    weekly: int = 0
    monthly: int = 0
    boot: int = 0  # Timeshift only


@dataclass(frozen=True)
class Exclude:
    """Services to handle while a folder's existing data moves into its own subvolume."""

    stop: tuple[str, ...] = ()  # stopped before the move, started after (if they were running)
    restart: tuple[str, ...] = ()  # restarted after the move (if they were running)


@dataclass(frozen=True)
class Snapshots:
    """System snapshots (Timeshift or Snapper) and the folders they leave out."""

    keep: Keep = field(default_factory=Keep)
    exclude: dict[str, Exclude] = field(default_factory=dict)


@dataclass(frozen=True)
class Btrfs:
    balance: bool = False  # monthly balance timer, plus one balance when much space is stuck


@dataclass(frozen=True)
class AiTool:
    """An AI assistant that reads Agent Skills (spec 0012): how to spot it, where its skills go."""

    about: str = ""
    commands: tuple[str, ...] = ()  # found when one is on PATH...
    dirs: tuple[str, ...] = ()  # ...or one of these exists (~ is $HOME)
    skills: str = ""  # the folder it reads skills from


@dataclass(frozen=True)
class SkillSettings:
    skip: tuple[str, ...] = ()  # tools from `ai_tools` that get no skill on this machine


@dataclass(frozen=True)
class Config:
    user: User = field(default_factory=User)
    shells: Shells = field(default_factory=Shells)
    prompt: Literal["starship", "builtin"] = "starship"
    modules: tuple[str, ...] = ()
    seeds: tuple[str, ...] = ()  # folders under seed/: copied into $HOME where the file is absent
    packages: tuple[Package, ...] = ()
    apt_repos: dict[str, AptRepo] = field(default_factory=dict)
    dnf_repos: dict[str, DnfRepo] = field(default_factory=dict)
    tools: dict[str, str] = field(default_factory=dict)
    fonts: tuple[str, ...] = ()
    aliases: dict[str, str] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)
    path: tuple[str, ...] = ()
    mask: tuple[MaskRule, ...] = ()
    upgrade: bool = True
    docker: Docker = field(default_factory=Docker)
    nvidia: Nvidia = field(default_factory=Nvidia)
    ssh: Ssh = field(default_factory=Ssh)
    swap: Swap = field(default_factory=Swap)
    snapshots: Snapshots = field(default_factory=Snapshots)
    btrfs: Btrfs = field(default_factory=Btrfs)
    cinnamon: Cinnamon = field(default_factory=Cinnamon)
    harden: Harden = field(default_factory=Harden)
    sudo_nopasswd: bool = False
    pre_commit: bool = True
    blocked_words: tuple[str, ...] = ()
    apps: dict[str, App] = field(default_factory=dict)
    personas: dict[str, Persona] = field(default_factory=dict)
    rules: dict[str, Rule] = field(default_factory=dict)  # built-in options (rules.BUILTIN_OPTIONS)
    upstream: str = ""  # the shared repo a user's ~/.dotfiles merges updates from (`dots update`)
    dots_command: bool = False  # install `dots` from this repo with uv (spec 0011)
    ai_tools: dict[str, AiTool] = field(default_factory=dict)  # spec 0012
    skill: SkillSettings = field(default_factory=SkillSettings)
    site: str = ""  # the configurator website, for links such as `./install.sh hardware`
    profile: Profile | None = None
    preset: str = ""  # name of the preset layered in (set by load(), never in a file)

    @property
    def enabled_modules(self) -> tuple[str, ...]:
        """Every home/ module to link: the shells, the shared `shell` module, then `modules`."""
        return (*self.shells.install, "shell", *self.modules)


def load(
    base: Path,
    overlay: Path | None = None,
    *,
    home_dir: Path | None = None,
    profile: Path | None = None,
    preset: Any = None,
    user: Path | None = None,
) -> Config:
    """Read ``base``, deep-merge ``preset``, ``profile`` and then ``overlay``, and validate
    the result. Later layers win: config.yaml < preset < ``user`` (user/config.yaml) <
    profile.yaml < the overlay.

    ``preset`` is a ``presets.Preset`` (its ``overlay`` and ``profile`` are merged in).
    ``home_dir`` is the repo's ``home/`` directory; when given, module names are
    checked against it.
    """
    data = _read(base)
    sources = [base.name]
    if preset is not None:
        layer = dict(preset.overlay)
        if preset.profile:
            layer["profile"] = dict(preset.profile)
        data = merge(data, layer)
        sources.append(f"preset {preset.name}")
    if user is not None and user.exists():  # the user's own layer (spec 0011): user/config.yaml
        data = merge(data, _read(user))
        sources.append("user/config.yaml")
    for extra in (profile, overlay):
        if extra is not None and extra.exists():
            layer = _read(extra)
            if extra is profile:
                layer.pop("preset", None)  # which preset: the CLI reads it, it isn't config
            data = merge(data, layer)
            sources.append(extra.name)
    try:
        config = _convert(Config, data, "")
        _check(config, home_dir)
        if preset is not None:
            _check_preset_answers(preset, config)
    except ConfigError as exc:
        raise ConfigError(f"{' + '.join(sources)}: {exc}") from None
    return replace(config, preset=preset.name) if preset is not None else config


def _check_preset_answers(preset: Any, config: Config) -> None:
    """The personas and apps a preset's profile names must exist (the preset's own values)."""
    for name in preset.profile.get("personas", ()):
        if name not in config.personas:
            raise ConfigError(
                f"preset {preset.name}: no such persona {name!r} (available: {', '.join(config.personas)})"
            )
    for name in preset.profile.get("skip_apps", ()):
        if name not in config.apps:
            raise ConfigError(
                f"preset {preset.name}: no such app {name!r} (available: {', '.join(config.apps)})"
            )


def names_for(packages: Iterable[Package], family: str) -> list[str]:
    """The package names ``family`` uses; a package it has no name for is left out."""
    attr = PACKAGE_MANAGERS[family]
    return [name for p in packages if (name := p if isinstance(p, str) else getattr(p, attr))]


def _selected(config: Config, nvidia_gpu: bool):
    """What the profile allows, before the family is considered: (profile, gpu, personas,
    docker, holds, apps)."""
    profile = config.profile or Profile()
    gpu = profile.gpu and nvidia_gpu and config.nvidia.enabled is not False
    personas = [config.personas[name] for name in profile.personas]
    docker = config.docker.enabled and (profile.docker or any(p.docker for p in personas))
    listed = {name for p in personas for name in p.apps}
    holds = {
        "desktop": profile.role == "desktop",
        "server": profile.role == "server",
        "heavy": profile.heavy,
        "docker": docker,
        "gpu": gpu,
    }
    apps = {
        name: app
        for name, app in config.apps.items()
        if name not in profile.skip_apps
        and all(name in listed if c == "persona" else holds[c] for c in app.when)
    }
    return profile, gpu, personas, docker, holds, apps


def apply_rules(config: Config, facts: Mapping[str, str]) -> tuple[Config, list[str]]:
    """Fit the config to this machine (spec 0010): drop the apps, personas and built-in
    options whose rules its facts rule out, switch on what a kept app needs, and return one
    note per change. Only options the machine asked for get a note."""
    profile = config.profile or Profile()
    ctx = {**facts, "role": profile.role}
    _, _, _, docker_on, _, selected = _selected(config, facts.get("gpu", "").startswith("nvidia"))
    nvidia_on = profile.gpu and config.nvidia.enabled is not False
    wanted = {
        "docker": docker_on,
        "nvidia": nvidia_on,
        "cuda": nvidia_on and config.nvidia.cuda,
        "container_toolkit": nvidia_on and config.nvidia.container_toolkit and docker_on,
        "harden": profile.harden != "none",
        "cinnamon": profile.cinnamon and config.cinnamon.enabled,
    }
    on = {name for name, want in wanted.items() if want} | set(selected) | set(profile.personas)
    notes: list[str] = []
    blocked = set()
    for name in rules.BUILTIN_OPTIONS:
        reasons = rules.check(config.rules[name], ctx, on) if name in config.rules else []
        if reasons:
            blocked.add(name)
            if wanted[name]:
                notes.append(f"skipped {name}: {'; '.join(reasons)}")
    if not config.docker.enabled:
        blocked.add("docker")  # vetoed in config: nothing may switch it on
    on -= blocked
    switched: set[str] = set()
    apps = {}
    for name, app in config.apps.items():
        reasons = rules.check(app.rule, ctx, on)
        for need in rules.switch_on(app.rule, on | switched):
            if need in blocked or need not in ("docker",):
                reasons.append(f"needs {need}, which this machine can't run")
            elif name in selected:
                switched.add(need)
                notes.append(f"switched on {need}: {name} needs it")
        if reasons:
            if name in selected:
                notes.append(f"skipped {name}: {'; '.join(reasons)}")
            continue
        apps[name] = app
        if name in selected:
            notes += [f"{name}: {w}" for w in rules.warnings(app.rule, ctx)]
    personas = []
    for name in profile.personas:
        reasons = rules.check(config.personas[name].rule, ctx, on) if name in config.personas else []
        if reasons:
            notes.append(f"skipped persona {name}: {'; '.join(reasons)}")
        else:
            personas.append(name)
    docker_blocked = "docker" in blocked and config.docker.enabled
    kept_profile = replace(
        profile,
        personas=tuple(personas),
        docker=(profile.docker or "docker" in switched) and not docker_blocked,
        harden="none" if "harden" in blocked else profile.harden,
    )
    nvidia_off = "nvidia" in blocked
    nvidia = replace(
        config.nvidia,
        enabled=False if nvidia_off else config.nvidia.enabled,
        cuda=config.nvidia.cuda and not nvidia_off and "cuda" not in blocked,
        container_toolkit=config.nvidia.container_toolkit and not nvidia_off and "docker" not in blocked,
    )
    return (
        replace(
            config,
            apps=apps,
            profile=kept_profile,
            docker=replace(config.docker, enabled=config.docker.enabled and not docker_blocked),
            nvidia=nvidia,
            cinnamon=replace(config.cinnamon, enabled=config.cinnamon.enabled and "cinnamon" not in blocked),
        ),
        notes,
    )


def gaps(config: Config, family: str, *, nvidia_gpu: bool) -> list[str]:
    """What the profile asks for that ``family`` has no way to install, for the run summary."""
    _, _, personas, _, _, apps = _selected(config, nvidia_gpu)
    attr, found = PACKAGE_MANAGERS[family], []
    for package in (*config.packages, *(p for persona in personas for p in persona.packages)):
        if isinstance(package, Named) and getattr(package, attr) is None:
            found.append(
                f"package {package.apt or package.dnf}: no {attr} name "
                "(use an empty string to leave it out on purpose)"
            )
    options = "dnf, dnf_repo, rpm" if family == "fedora" else "apt, apt_repo, deb"
    for name, app in apps.items():
        if (not app.only or family in app.only) and not app.installable_on(family):
            found.append(f"app {name}: no source for {family} (add {options}, script, flatpak or mise)")
    return found


def resolve(config: Config, *, nvidia_gpu: bool, family: str = "debian") -> Config:
    """Apply the machine profile: add the selected personas, keep only the apps whose
    `when` holds and that ``family`` can install, and fold their packages, repos and mise
    tools into the matching top-level sections.

    config.yaml says what is allowed on any machine; the profile narrows it, so
    `docker.enabled: false` there still wins over a profile that wants Docker.
    """
    profile, gpu, personas, docker, holds, selected = _selected(config, nvidia_gpu)
    apps = {
        name: app
        for name, app in selected.items()
        if (not app.only or family in app.only) and app.installable_on(family)
    }
    fedora = family == "fedora"
    packages = list(names_for(config.packages, family))
    repos, dnf_repos, tools = dict(config.apt_repos), dict(config.dnf_repos), dict(config.tools)
    modules, aliases, seeds = list(config.modules), {}, list(config.seeds)
    for persona in personas:
        packages += names_for(persona.packages, family)
        tools.update(persona.tools)
        modules += persona.modules
        aliases.update(persona.aliases)
    for name, app in apps.items():
        packages += app.dnf if fedora else app.apt
        if fedora and app.dnf_repo:
            dnf_repos[name] = app.dnf_repo
        elif not fedora and app.apt_repo:
            repos[name] = app.apt_repo
        tools.update(app.mise)
        if app.seed:
            seeds.append(app.seed)
    cuda = gpu and config.nvidia.cuda
    return replace(
        config,
        apps=apps,
        packages=tuple(dict.fromkeys(packages)),
        apt_repos=repos,
        dnf_repos=dnf_repos,
        tools=tools,
        modules=tuple(dict.fromkeys(modules)),
        seeds=tuple(dict.fromkeys(seeds)),
        aliases={**aliases, **config.aliases},
        # Servers are reached over SSH: fonts belong on the client's terminal.
        fonts=config.fonts if holds["desktop"] else (),
        docker=replace(config.docker, enabled=docker),
        cinnamon=replace(
            config.cinnamon, enabled=config.cinnamon.enabled and holds["desktop"] and profile.cinnamon
        ),
        nvidia=replace(
            config.nvidia,
            enabled=config.nvidia.enabled if profile.gpu else False,
            container_toolkit=config.nvidia.container_toolkit and docker,
            cuda=cuda,
        ),
        path=(*config.path, CUDA_PATH) if cuda and CUDA_PATH not in config.path else config.path,
    )


def merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge mappings. Lists and scalars replace; ``null`` deletes a key."""
    out = dict(base)
    for key, value in overlay.items():
        if value is None:
            out.pop(key, None)
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge(out[key], value)
        else:
            out[key] = value
    return out


def _read(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text())
    except OSError as exc:
        raise ConfigError(f"{path}: {exc.strerror or exc}") from None
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML: {exc}") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be a mapping")
    return data


def _convert(tp: Any, value: Any, where: str) -> Any:
    """Convert parsed YAML ``value`` into type ``tp``, raising ConfigError on mismatch."""
    origin = get_origin(tp)

    if is_dataclass(tp):
        if not isinstance(value, dict):
            raise _type_error(where, "a mapping", value)
        hints = get_type_hints(tp)
        known = [f.name for f in fields(tp)]
        unknown = sorted(set(value) - set(known))
        if unknown:
            raise ConfigError(
                f"{where or 'top level'}: unknown key {', '.join(map(repr, unknown))} "
                f"(expected: {', '.join(known)})"
            )
        kwargs = {k: _convert(hints[k], v, _join(where, k)) for k, v in value.items()}
        try:
            return tp(**kwargs)
        except TypeError:
            required = [f.name for f in fields(tp) if f.name not in kwargs]
            raise ConfigError(f"{where}: missing required key(s): {', '.join(required)}") from None

    if origin is Literal:
        allowed = get_args(tp)
        # `True in ("auto",)` is False, but guard against bool/int aliasing anyway.
        if any(value == a and type(value) is type(a) for a in allowed):
            return value
        raise _type_error(where, " | ".join(map(str, allowed)), value)

    if origin in (Union, types.UnionType):
        others = [a for a in get_args(tp) if a is not type(None)]
        if value is not None and len(others) == 1:  # `X | None`: report X's own error
            return _convert(others[0], value, where)
        for arg in get_args(tp):
            try:
                return _convert(arg, value, where)
            except ConfigError:
                continue
        raise _type_error(where, " or ".join(_describe(a) for a in get_args(tp)), value)

    if origin is tuple:
        if not isinstance(value, list):
            raise _type_error(where, "a list", value)
        item = get_args(tp)[0]
        return tuple(_convert(item, v, f"{where}[{i}]") for i, v in enumerate(value))

    if origin is dict:
        if not isinstance(value, dict):
            raise _type_error(where, "a mapping", value)
        key_type, value_type = get_args(tp)
        return {
            _convert(key_type, k, where): _convert(value_type, v, _join(where, str(k)))
            for k, v in value.items()
        }

    if tp is type(None):
        if value is None:
            return None
        raise _type_error(where, "null", value)

    if tp is bool:
        if isinstance(value, bool):
            return value
        raise _type_error(where, "true or false", value)

    if tp is int:
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        raise _type_error(where, "a whole number", value)

    if tp is str:
        if isinstance(value, str):
            return value
        hint = ' (quote it, e.g. "3.12")' if isinstance(value, (int, float)) else ""
        raise _type_error(where, "a string" + hint, value)

    raise TypeError(f"unsupported config type {tp!r}")  # programming error, not user error


def _check_rule(where: str, rule: Any, options: set[str]) -> None:
    for key, values in rule.requires.items():
        if key not in rules.LABELS:
            raise ConfigError(f"{where}.requires: unknown fact {key!r} (known: {', '.join(rules.LABELS)})")
        for value in values:
            if value not in rules.LABELS[key]:
                known = ", ".join(rules.LABELS[key])
                raise ConfigError(f"{where}.requires.{key}: unknown value {value!r} (known: {known})")
    for kind in ("needs", "conflicts"):
        for name in getattr(rule, kind):
            if name not in options:
                raise ConfigError(f"{where}.{kind}: unknown option {name!r}")
    for key in rule.warns:
        if key not in rules.WARNS:
            raise ConfigError(f"{where}.warns: unknown key {key!r} (known: {', '.join(rules.WARNS)})")


def _check_rules(config: Config) -> None:
    options = set(config.apps) | set(config.personas) | set(rules.BUILTIN_OPTIONS)
    for name in config.rules:
        if name not in rules.BUILTIN_OPTIONS:
            raise ConfigError(
                f"rules: {name!r} is not a built-in option ({', '.join(rules.BUILTIN_OPTIONS)})"
            )
    for kind, items in (("apps", config.apps), ("personas", config.personas), ("rules", config.rules)):
        for name, item in items.items():
            _check_rule(f"{kind}.{name}", item, options)


def _check_snapshots(snapshots: Snapshots) -> None:
    for kind, count in vars(snapshots.keep).items():
        if count < 0:
            raise ConfigError(f"snapshots.keep.{kind}: expected 0 or more, got {count}")
    for path in snapshots.exclude:
        if not path.startswith("/") or path.rstrip("/") == "":
            raise ConfigError(f"snapshots.exclude: {path!r} must be an absolute folder other than /")


def _check(config: Config, home_dir: Path | None) -> None:
    """Cross-field rules that the type system can't express."""
    shells = config.shells
    if not shells.install:
        raise ConfigError("shells.install: list at least one shell")
    if shells.default not in shells.install:
        raise ConfigError(f"shells.default: {shells.default!r} must also be in shells.install")

    _check_modules("modules", config.modules, home_dir)
    seed_dir = home_dir.parent / "seed" if home_dir is not None else None
    _check_seeds("seeds", config.seeds, seed_dir)
    for name, app in config.apps.items():
        _check_seeds(f"apps.{name}.seed", (app.seed,) if app.seed else (), seed_dir)
    _check_aliases("aliases", config.aliases)
    if not _SWAP_SIZE.match(config.swap.size):
        raise ConfigError(f"swap.size: expected auto or a size such as 4G, got {config.swap.size!r}")
    _check_snapshots(config.snapshots)
    _check_rules(config)
    for name in config.env:
        if not _ENV_NAME.match(name):
            raise ConfigError(f"env: invalid variable name {name!r}")
    _check_packages("packages", config.packages)
    for kind, repos in (("apt_repos", config.apt_repos), ("dnf_repos", config.dnf_repos)):
        for name, repo in repos.items():
            if not _REPO_NAME.match(name):
                raise ConfigError(f"{kind}: invalid name {name!r} (use a-z, 0-9 and -)")
            if not repo.packages:
                raise ConfigError(f"{kind}.{name}.packages: list at least one package")

    for name, app in config.apps.items():
        where = f"apps.{name}"
        if not _REPO_NAME.match(name):
            raise ConfigError(f"apps: invalid name {name!r} (use a-z, 0-9 and -)")
        if not (app.installable_on("debian") or app.installable_on("fedora")):
            raise ConfigError(
                f"{where}: give at least one of apt, apt_repo, dnf, dnf_repo, flatpak, deb, rpm, script, mise"
            )
        for kind, repo, repos in (
            ("apt_repo", app.apt_repo, config.apt_repos),
            ("dnf_repo", app.dnf_repo, config.dnf_repos),
        ):
            if repo and not repo.packages:
                raise ConfigError(f"{where}.{kind}.packages: list at least one package")
            if repo and name in repos:
                raise ConfigError(
                    f"{where}: {kind.replace('_repo', '_repos')}.{name} already exists; rename one of them"
                )
        for kind, download in (("deb", app.deb), ("rpm", app.rpm)):
            if download and not download.url:
                raise ConfigError(f"{where}.{kind}.url: map at least one architecture to a URL")
        clash = sorted(app.mise.keys() & config.tools.keys())
        if clash:
            raise ConfigError(f"{where}.mise: {', '.join(clash)} is also in tools; keep one")

    _check_personas(config, home_dir)


def _check_packages(where: str, packages: tuple[Package, ...]) -> None:
    for i, package in enumerate(packages):
        if isinstance(package, Named) and not (package.apt or package.dnf):
            raise ConfigError(f"{where}[{i}]: give an apt and/or a dnf name")


def _check_seeds(where: str, seeds: tuple[str, ...], seed_dir: Path | None) -> None:
    for seed in seeds:
        if seed_dir is not None and not (seed_dir / seed).is_dir():
            raise ConfigError(f"{where}: no such seed {seed!r} (expected a folder seed/{seed}/)")


def _check_modules(where: str, modules: tuple[str, ...], home_dir: Path | None) -> None:
    for module in modules:
        if module in SHELL_MODULES:
            raise ConfigError(f"{where}: {module!r} is enabled automatically by shells.install; remove it")
        roots = [home_dir, home_dir.parent / "user" / "modules"] if home_dir is not None else []
        if roots and not any((root / module).is_dir() for root in roots):
            available = sorted(
                {p.name for root in roots if root.is_dir() for p in root.iterdir() if p.is_dir()}
                - set(SHELL_MODULES)
            )
            raise ConfigError(f"{where}: no such module {module!r} (available: {', '.join(available)})")


def _check_aliases(where: str, aliases: dict[str, str]) -> None:
    for name in aliases:
        if not _ALIAS_NAME.match(name):
            raise ConfigError(f"{where}: invalid alias name {name!r}")


def _check_personas(config: Config, home_dir: Path | None) -> None:
    versions = {tool: ("tools", version) for tool, version in config.tools.items()}
    for name, persona in config.personas.items():
        where = f"personas.{name}"
        if not _REPO_NAME.match(name):
            raise ConfigError(f"personas: invalid name {name!r} (use a-z, 0-9 and -)")
        if name in get_args(Condition):
            raise ConfigError(f"personas: {name!r} is a `when` condition; pick another name")
        for app in persona.apps:
            if app not in config.apps:
                raise ConfigError(f"{where}.apps: no such app {app!r}")
            if "persona" not in config.apps[app].when:
                raise ConfigError(f"apps.{app}.when: add `persona` ({where} lists this app)")
        _check_packages(f"{where}.packages", persona.packages)
        _check_modules(f"{where}.modules", persona.modules, home_dir)
        _check_aliases(f"{where}.aliases", persona.aliases)
        # Personas combine, so a tool must have one version wherever it is named.
        for tool, version in persona.tools.items():
            origin, other = versions.setdefault(tool, (where, version))
            if other != version:
                raise ConfigError(f"{tool}: {where} wants {version!r} but {origin} has {other!r}")
    if config.profile:
        for name in config.profile.personas:
            if name not in config.personas:
                available = ", ".join(config.personas) or "none defined"
                raise ConfigError(f"profile.personas: no such persona {name!r} (available: {available})")
        for name in config.profile.skip_apps:
            if name not in config.apps:
                available = ", ".join(config.apps) or "none defined"
                raise ConfigError(f"profile.skip_apps: no such app {name!r} (available: {available})")


def _join(where: str, key: str) -> str:
    return f"{where}.{key}" if where else key


def _describe(tp: Any) -> str:
    if get_origin(tp) is Literal:
        return " | ".join(map(str, get_args(tp)))
    return {bool: "true or false", str: "a string"}.get(tp, getattr(tp, "__name__", str(tp)))


def _type_error(where: str, expected: str, value: Any) -> ConfigError:
    return ConfigError(f"{where or 'top level'}: expected {expected}, got {value!r}")
