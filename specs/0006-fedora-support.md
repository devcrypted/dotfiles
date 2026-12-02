# 0006: Fedora support, full software inventory, app configs in the repo

Status: done

## Why

The owner will move from Linux Mint to Fedora at some point and wants one command to get
the same machine: the same software, configured from files kept in this repo, not by
hand. `dotkit/` is tied to apt (about 110 apt/dpkg/Debian references, and
`Facts.distro` only knows `ubuntu` and `debian`), and many apps in daily use are not in
`config.yaml` or have no saved config.

## Decisions

- Package-manager layer: one interface with an `apt` and a `dnf` backend; one
  `config.yaml`, with optional per-family package names. (Asked; chosen.)
- Inventory: audit this machine thoroughly (packages, GUI apps, configs) and move what
  is kept into the repo. Anything not in the repo is not managed. (Asked; chosen.)
- Config scope: every app whose settings live in files. Secrets and logins are never
  stored; those stay manual. (Asked; chosen.)
- Build now, test-first, proven in a Fedora container; desktop, NVIDIA and Secure Boot
  parts are checked on real hardware at migration time. (Asked; chosen.)
- VS Code is only installed; its settings and extensions stay with the owner's Settings Sync, so none are stored here. (Owner.)
- Not wanted, never installed: Thunderbird, Firefox, Kitty. Chrome is not managed either; Brave is the browser. (Owner.)
- Brave is configured as it is now through managed policy files, not by copying its profile. (Owner.)
- The repo is public: everything must work for any user, with personal choices only in `config.local.yaml` / `profile.yaml`. (Owner.)
- Fedora desktop is not decided here. A `desktop/<name>/` folder per desktop, applied
  only when that desktop is installed (the `cinnamon` task already works this way).

## Behaviour

- `Facts` gains `family` (`debian` | `fedora`) and `pm` (`apt` | `dnf`). Debian, Ubuntu
  and Mint behave exactly as today; WSL stays Debian-family only.
- `config.yaml` package entries accept a plain name (same on both) or
  `{apt: name, dnf: name}`; `apt_repos` gains a `dnf_repos` counterpart (`.repo` files
  with GPG keys). `deb:` apps get an `rpm:` source, in the same order of preference:
  `apt|dnf` → vendor repo → `deb|rpm` → `mise` → `script` → `flatpak`.
- Fedora tasks: RPM Fusion and codecs; NVIDIA via `akmod-nvidia` (open/proprietary as
  today), with a note when Secure Boot needs a key enrolled; Docker/Podman, CUDA from
  NVIDIA's rpm repo; `harden` stays Mint-only; a Fedora `upgrade` uses `dnf upgrade`.
- Apps and configs found by the audit are added to `config.yaml` (software) and
  `home/<module>/` (config files linked into `$HOME`). Each module is optional per
  machine, like today.
- Config modules: Zed, btop, htop, Brave and Chrome policies (not profiles), mise,
  opencode, gh `config.yml` (not `hosts.yml`), git, containers, mimeapps, xed/nemo
  dconf. Excluded: browser profiles, Bitwarden data, `hosts.yml`, tokens, `mcp.json`
  files with credentials, Claude profile folders, Thunderbird and gcloud state, SSH keys.
- Off per machine: `--no-<module>` / `modules:` in `config.local.yaml`, as today.

## Acceptance

- [x] `detect()` returns the right family for fedora, rhel-like, debian, ubuntu, mint (`tests/test_system.py`).
- [x] The apt backend produces exactly the commands it does today (existing tests unchanged; apt repo lines pinned in `tests/test_vendor_repos.py`).
- [x] The dnf backend plans install/remove/upgrade and repo setup; `plan()` changes nothing; a second run changes nothing (`tests/test_dnf.py`, and the e2e run on Fedora 42 and 43).
- [x] A package entry with per-family names resolves correctly on each family; a name missing for a family is reported, not guessed (`tests/test_families.py`).
- [x] Every `apps` entry has a source usable on each family or an explicit `only` limit (test against the real `config.yaml`).
- [x] A test fails if a shipped config file (`home/`, `seed/`, `desktop/`) contains an email, a user's home path or a token (`tests/test_no_personal_data.py`), on top of the existing gitleaks scans.
- [x] `./install.sh plan` and the full end-to-end run complete inside Fedora 42/43 containers, and on Ubuntu 24.04.
- [x] The inventory was approved before anything went into `config.yaml` (owner: VS Code stays on Settings Sync; Thunderbird, Firefox, Chrome and Kitty are not wanted; Brave is configured).

## Built

- Package-manager layer: `dotkit/pm.py` (interface), `apt.py`, `dnf.py`; `ctx.pm` replaces `ctx.apt`.
- Config: `Named` packages, `dnf`/`dnf_repo`/`rpm` and `only` on apps, `dnf_repos`, `Script.dnf`/`only`, `seed`.
- Tasks ported: packages, repos, apps, upgrade, docker, nvidia (RPM Fusion `akmod-nvidia`), cuda, mise; new `seeds` task.
- Brave: `seed/brave/` gives a fresh profile the owner's non-personal choices. A symlink can't work for it (Brave rewrites its file); real Brave was run to confirm the seeded values survive.
- Inventory added to `config.yaml`: Tailscale, OpenVPN, Ansible, Google Cloud CLI, Claude Desktop (Debian family only), OpenRGB, Hugo, Deno, Bun. Config module: `gh`.
- Left out on purpose: Thunderbird, Firefox, Chrome, Kitty (not wanted); VS Code settings (Settings Sync); OpenWhispr/Spokenly (no vendor repo found); the opencode MCP entry, OpenRGB and touchegg state (personal or device-specific); btop/htop files (defaults).
- Not done (needs real hardware): NVIDIA/akmods and Secure Boot on a real Fedora machine, and a Fedora desktop's settings.

## Out of scope

Choosing the Fedora desktop; user data and documents; browser sync and logins;
secrets managers; Windows; Arch/openSUSE (the layer allows them later).

## Docs to update

`README.md` (supported systems), `USAGE.md`, `FEATURES.md` (per-task Fedora notes, new
profile/family rows), `MANAGING.md`, `AGENTS.md` (layout and rules), `config.yaml` comments.
