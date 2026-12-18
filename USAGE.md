# Usage

Everything beyond the quick start in the [README](README.md).

## Linux / WSL

`curl -fsSL https://dot.kamal.sh | bash` clones the repo to `~/.dotfiles` and applies it.
To preview first, or to pass flags, clone yourself or pass them through:

```bash
git clone https://github.com/devcrypted/dotsmith.git ~/.dotfiles && cd ~/.dotfiles
./install.sh plan                                   # preview, then ./install.sh
curl -fsSL https://dot.kamal.sh | bash -s -- plan   # same, straight from the URL
./install.sh hardware                               # what this machine is, and a pre-filled website link
```

The first run checks the hardware and asks a few questions: desktop or server, which
personas (toolsets such as `node` or `k8s`), NVIDIA driver and CUDA (only if there's an
NVIDIA GPU), Docker, heavy apps, on Linux Mint how hard to debloat and harden it, and
your git name and email. The answers are saved in `~/.config/dotfiles/profile.yaml` and pick
what this machine gets: a server gets CLI tools only. For an unattended install, answer
with flags:

```bash
./install.sh --role server --no-docker --no-heavy    # or -y for the detected defaults
./install.sh --role server --persona node -y         # a Node.js development server
curl -fsSL https://dot.kamal.sh | bash -s -- --role server --persona node,ai -y
```

### Presets

A preset is a ready-made starting profile in `presets/<name>.yaml`: the shipped ones are `kamal`
(the owner's own), `minimal-server`, `fullstack-developer`, `ai-engineer` and `devops-engineer`. On
a first run with a terminal the installer lists them next to *Customize*; after you pick one it asks
only what the preset leaves open, then your git name and email, then "Change anything?".

```bash
./install.sh --preset fullstack-developer            # pick one by name
./install.sh --preset ./my-preset.yaml               # or from a file
./install.sh --preset fullstack-developer -y         # no questions at all
./install.sh --preset fullstack-developer --persona node,k8s   # flags win over the preset
./install.sh --preset none                           # leave the preset behind
```

A preset sits between `config.yaml` and your own answers: `config.yaml` < preset < `profile.yaml`
< `config.local.yaml`. `profile.yaml` keeps the preset's name and only the answers that differ
from it, so improving a preset (`git pull`) reaches your machine and your own choices are never
overwritten. Private presets go in `~/.config/dotfiles/presets/`. On Windows:
`windows\install.ps1 -Preset fullstack-developer` (its personas; `-Persona` still wins). To write
or share one, see [MANAGING.md](MANAGING.md#adding-a-preset).

### Personas

A persona is a named toolset in `config.yaml`. Every machine gets the base (shell, git,
editor, terminal tools); personas add what the machine is for, and they combine.

| Persona | Adds |
| --- | --- |
| `node` | Node.js LTS, pnpm, Wrangler, Supabase CLI, Doppler CLI, Claude Code, Docker |
| `python` | Latest Python, uv |
| `k8s` | kubectl, kind, Helm, Terraform, their aliases, Docker |
| `ai` | Claude Code, opencode, Cline, herdr, rtk |
| `azure` | Azure CLI, PowerShell |

Change them later with `./install.sh setup` or `--persona a,b` (`--persona none` for the
base only). Dropping a persona uninstalls its mise tools. To add or edit one, see
[MANAGING.md](MANAGING.md#adding-a-persona).

Run it as your normal user, not with `sudo`. It asks for your password when it
needs root, and a run with nothing to change never asks.

| Command | Effect |
| --- | --- |
| `./install.sh` | Apply everything, including pending one-time tasks |
| `./install.sh plan` | Show every change it would make |
| `./install.sh status` | One line per task: ok, pending, or done (one-time) |
| `./install.sh upgrade` | Pull this repo, apply it, then upgrade everything: `apt full-upgrade` or `dnf upgrade`, mise tools, flatpaks and .debs/.rpms no repo tracks |
| `./install.sh reinstall ghostty node` | Install the named apps, mise tools or system packages again from scratch |
| `./install.sh setup` | Answer the machine profile questions again |
| `./install.sh --role server --persona node` | Set profile answers without asking (saved) |
| `./install.sh --skip-apps jan,zed` | Leave those apps out on this machine (`none` clears) |
| `./install.sh catalog` | Print the choices the web configurator offers, as JSON |
| `./install.sh --no-once` | Routine sync: skip one-time tasks |
| `./install.sh --once-only` | Only the one-time tasks |
| `./install.sh --rerun nvidia,upgrade` | Run one-time tasks again |
| `./install.sh --only links,mise` / `--skip docker` | Pick tasks |
| `./install.sh cloud` | Set up a Claude Code cloud VM ([CLOUD.md](CLOUD.md)) |
| `./install.sh adopt ~/.config/<tool>` | Move a tool's config into the repo and link it back |
| `./install.sh -v` | Print each command and its output |

## The dots command

The installer installs **`dotsmith`** (with `uv tool install`, from your `~/.dotfiles`) and a
**`dots`** alias, both with tab completion in bash, zsh and fish. Every command takes `--json`
(for scripts and AI assistants) and `-y`; exit codes are 0 ok, 1 error, 2 needs confirmation.
Plan and apply print Terraform-style changes: `+` add, `~` change, `-` remove.

| | |
| --- | --- |
| Machine | `dots plan`, `dots apply`, `dots upgrade`, `dots status`, `dots hardware`, `dots doctor` |
| Software | `dots search <term>`, `dots add <name>`, `dots remove <name>` |
| Your files | `dots which <path>`, `dots edit <path>`, `dots adopt <path>`, `dots release <path>`, `dots scan` |
| Your repo | `dots init [--private]`, `dots update`, `dots check`, `dots save [-m MSG] [--push]` |

**Your layer.** You change only `user/`: `user/config.yaml` (your settings for all your
machines), `user/modules/<module>/` (your dotfiles; a file there replaces the shared one at the
same path) and `user/presets/`. Upstream never ships anything in `user/`, so `dots update` merges
its fixes without conflicts. `dots edit ~/.config/ghostty/config.ghostty` copies a shared file into
your layer before you change it. `dots save` checks `user/` for secrets and personal data, then
commits it. `dots init --private` puts your `~/.dotfiles` in your own private GitHub repo (a fork
of a public repo can't be private) with this project as `upstream`. This machine's own answers stay
in `~/.config/dotfiles/` and never go to git.

**Windows.** `dots` in PowerShell runs `install.ps1`: `plan`/`status` (preview), `apply`, `upgrade`,
`setup`; everything else runs inside WSL (`wsl dots …`). `install.ps1 -NoDotsAlias` leaves it out.
On Linux, `aliases: {dots: null}` does the same.

## AI assistants

Claude Code, Codex, Cursor, OpenCode, GitHub Copilot, Gemini CLI and other assistants that read
[Agent Skills](https://agentskills.io) get the **dotsmith skill** (`skills/dotsmith/SKILL.md`): when
you ask one to install something, change a setting ("show line numbers in vim") or fix a dotfile,
it makes the change through `dotsmith` in `~/.dotfiles`, checks it for secrets, commits it, and
asks before pushing. When a change fixes a real bug or adds something many users would want, it
offers to open a GitHub issue upstream, only on your yes. The first run asks once whether to set
it up; `dotsmith skill status|install|remove` manage it, `--no-ai-skill` turns it off, and
`skill: {skip: [cursor]}` in config.local.yaml leaves one tool out. Your own skills go in
`user/skills/<name>/SKILL.md` and are linked the same way. Which tools are known, and where their
skills live: `ai_tools` in config.yaml.

## Making it yours

Fork, edit `config.yaml` (every key is commented) and rerun. The full workflow for
adding tools and config files is in [MANAGING.md](MANAGING.md).

`profile.yaml` holds this machine's answers to the setup questions. Everything else in
`config.yaml` applies to every machine, but nothing is forced: any key can be changed
for one machine in `config.local.yaml` (gitignored, merged last; `null` removes a key):

```yaml
# config.local.yaml
shells: {default: bash}          # keep bash as the login shell
tools: {atuin: null}             # don't install atuin here
upgrade: false                   # no full upgrade (apt or dnf) on the first run
swap: {enabled: false}           # don't create a swap file (or: {size: 8G})
ssh: {generate_key: false}
harden: {skip: [firewall]}       # Mint: leave ufw alone
```

## Snapshots and disk space

Timeshift (Debian family) or Snapper (Fedora) keeps 2 weekly and 1 monthly snapshot by
default (`snapshots.keep`). On a btrfs root, the folders that churn the most (Docker
images, Flatpak, package caches, logs, VM disks) live in their own subvolumes, so
snapshots stay small. A monthly balance gives back space btrfs keeps allocated in
half-empty chunks. `./install.sh plan` lists each folder it will move; take a snapshot
afterwards, because older snapshots still hold the old data until they expire or are
deleted. Settings and per-machine switches: `snapshots` and `btrfs` in `config.yaml`.

## Linux Mint (Cinnamon)

On a desktop running Linux Mint with Cinnamon, the setup asks whether to apply the
saved desktop look. If yes, the `cinnamon` task brings over the desktop itself: panel layout and applets, themes, icons, cursor, shortcuts,
gestures and Nemo settings (see `cinnamon:` in `config.yaml`). Other distros and
desktops, and servers, skip it. After changing the desktop through System Settings:

```bash
scripts/mint/cinnamon-capture.sh   # saves it into desktop/cinnamon/; review with git diff
```

On Mint, `./install.sh` also debloats and hardens the machine (the `harden` task) at
the level its profile chose: `standard`, `aggressive` or `none`. It removes
preinstalled apps you don't use (never anything that would take Mint or Cinnamon with
it), purges crash reporters, turns on the firewall, applies kernel and network sysctl
hardening, hardens sshd, and cleans caches, old configs and logs. `./install.sh plan`
lists every change first; take a Timeshift snapshot before the first run. Change the
level with `./install.sh setup`, or skip sections everywhere with `harden.skip` in
`config.yaml`. The script also works on its own: `scripts/mint/harden.sh --help`.

## Claude Code cloud environments

`./install.sh cloud` sets up a Claude Code cloud VM from [`cloud.yaml`](cloud.yaml).
**[CLOUD.md](CLOUD.md)** walks through each field of the environment dialog: network
access, network secrets, environment variables and the two-line setup script.

## Windows

`windows/install.ps1` installs the apps in [`windows/packages.json`](windows/packages.json),
sets up WSL with Ubuntu 24.04, and debloats and hardens Windows with
[`windows/harden.ps1`](windows/harden.ps1).

The first run asks how hard to debloat and harden (`none`, `standard` or `aggressive`),
whether to keep OneDrive, keep Xbox and move the taskbar left, and on `aggressive` which
device services to keep (printing, Bluetooth, Windows Hello, Remote Desktop/sharing).
The answers are saved in `%ProgramData%\dotfiles\profile.json`, so reruns don't ask
(`-Setup` asks again; `-ListHarden` shows what hardening would be run with).

- `standard` covers preinstalled apps and ads, telemetry, Copilot and Recall, Start menu,
  taskbar, Explorer, Edge settings, OneDrive, Xbox, and Defender and network security.
  Power: never sleep or hibernate, the lid does nothing, the screen never turns off.
- On battery, `aggressive` also saves power hard (plugged in stays full speed): screen
  off after 15 minutes, no turbo, CPU capped at 80% with maximum efficiency, battery saver
  always on, power saving for Wi-Fi, PCIe and USB, adaptive brightness. The values are
  in `harden.json` `power`.
- `aggressive` also removes every store and inbox app outside the allowlist in
  [`windows/harden.json`](windows/harden.json) (the Store too; this can't be undone with
  `-Restore`), uninstalls Edge (WebView2 stays), sets unused services to manual or
  disabled, turns off startup apps and background store apps, pins Explorer, Terminal,
  Brave and VS Code, applies Brave's debloat policies and makes Brave the default browser.

Hardening runs once, then again only when `harden.ps1`, `harden.json` or your answers
change (`-RerunHarden` forces it). Run it as the user whose desktop you want changed:
per-user settings go to the account that runs it.

The installer also links the same configs as on Linux (nvim, starship, lazygit, git) and
the Windows ones in `windows/home/` (a PowerShell profile with the shell aliases and
starship/zoxide, the Nerd Font in Windows Terminal); files it replaces are kept as `.bak`.
`-SkipApps`, `-SkipConfigs`, `-SkipWsl` and `-SkipHarden` leave a part out. Then open
Ubuntu and follow the Linux steps above.

Pick what the machine is for with personas (the same names as on Linux, plus the
Windows-only `devops`: Go, Ruby, Vagrant, Pulumi, Podman). `packages.json` is the base
every machine gets; each persona in [`personas.json`](windows/personas.json) adds its own
packages. The answer is asked once and saved in `profile.json`:

```powershell
.\windows\install.ps1 -Persona node,k8s    # or -Persona none for the base only
.\windows\install.ps1 -ListPackages        # preview the apps; changes nothing, needs no admin
```

Nothing is ever uninstalled: dropping a persona only stops new installs. The Supabase CLI
and Wrangler have no confirmed winget package, so the Windows `node` persona leaves them
out (inside WSL the Linux `node` persona installs them). Store apps are never installed.

Per-machine overrides go in `%ProgramData%\dotfiles\config.json` (optional, never
committed), the Windows counterpart of `config.local.yaml`:

```json
{
  "skipApps": ["Docker.DockerDesktop", "VideoLAN.VLC"],
  "extraApps": ["Spotify.Spotify"],
  "hardenSkip": ["security", "edge"],
  "skipConfigs": true
}
```

`skipApps` leaves out IDs from `packages.json` or a persona, `extraApps` adds winget IDs
for this machine only, `hardenSkip` leaves `harden.ps1` sections alone (see
`Get-Help .\windows\harden.ps1` for the names), and `skipConfigs` stops the config links.
Changing `hardenSkip` makes the next run apply hardening again.

`harden.ps1` also works on its own from a clone:

```powershell
.\windows\harden.ps1 -DryRun                    # list every change; changes nothing
.\windows\harden.ps1 -Level aggressive -Keep bluetooth,hello -DryRun
.\windows\harden.ps1 -Restore <undo file>       # put back the settings it changed
```

`Get-Help .\windows\harden.ps1 -Full` lists every section.
