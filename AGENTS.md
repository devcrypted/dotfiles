# AGENTS.md

Instructions for AI agents (Claude Code, opencode, Cline, …) working in this repo.
`CLAUDE.md` imports this file; edit here only.

Dotfiles for Debian-family (Mint, Ubuntu, Debian, WSL) and Fedora machines plus a Windows installer.
`./install.sh` bootstraps Python and runs `dotkit/`, which makes the machine match
`config.yaml`. Every run is idempotent: it plans, applies only what differs, and a second
run changes nothing.

## Rules (in priority order)

1. **Public repo: no personal data, no secrets.** Never write a name, email, phone,
   hostname, public IP, account/tenant ID, token, key or password into any tracked file,
   commit message or test. Personal values are asked by the installer and live only in
   `~/.config/dotfiles/` (`profile.yaml`, `config.local.yaml`; Windows: `%ProgramData%\dotfiles\`),
   never in the repo.
   Use `example.com` and `Ada Lovelace` style placeholders in tests and docs. Don't read
   or print `profile.yaml` or `config.local.yaml`. Never bypass the commit checks
   (`--no-verify`); fix the finding or allowlist a real false positive in `.gitleaks.toml`.
2. **Spec first.** For anything beyond a data edit (rule 5 lists those), use the `spec`
   skill: ask the owner multiple-choice questions, write `specs/NNNN-<slug>.md`, get it
   approved, then build. No code before approval.
3. **Test first (TDD).** Write the failing test in `tests/`, run it and see it fail,
   then write the code that passes it. Every behaviour change has a test. Never weaken
   or delete a test to get green.
4. **Data apart from logic; each fact once (DRY).** What to install or configure is data
   in the single `config.yaml`. `dotkit/` holds logic only: no package names, URLs or
   versions for user software in Python. Before adding a helper, search for one
   (`rg -n "def " dotkit/`). Docs link to the one place a fact lives instead of repeating it.
5. **Data edits need no spec:** adding or changing an app, tool, package, persona, alias,
   module, preset or config file. Add software with the `add-app` skill.
6. **Nothing is forced on a machine.** Every behaviour must be switchable per machine in
   the profile or `config.local.yaml`.

## Layout

| Path | What |
| --- | --- |
| `config.yaml` | All data: packages, tools, personas, apps, aliases, settings. Every key is commented there. |
| `~/.config/dotfiles/` | Per machine, never in git: `profile.yaml` (onboarding answers, git identity) and `config.local.yaml` (overrides, merged last). |
| `user/` | The user's own layer in their fork (spec 0011): `config.yaml`, `modules/<module>/`, `presets/`. Upstream never ships a file there (CI checks). |
| `cloud.yaml` | Overrides for Claude Code cloud VMs (`./install.sh cloud`; see `CLOUD.md`). |
| `dotkit/config.py` | Typed schema, validation, `resolve()` (applies profile and personas). |
| `dotkit/onboard.py` | First-run questions; writes `profile.yaml`. |
| `dotkit/cli.py` | The `dotsmith` command (alias `dots`; `install.sh` runs the same): every command in [USAGE.md](USAGE.md#the-dots-command). `output.py` (plan/apply output), `repo.py` (init/update/check/save/doctor), `files.py` (which/edit/adopt/release/scan), `software.py` (search/add/remove), `completion.py`. |
| `dotkit/tasks/` | One file per task; run order in `tasks/__init__.py`. `plan()` must not change anything. |
| `presets/<name>.yaml` | Shareable base profiles layered between `config.yaml` and `profile.yaml`; no personal data (a test enforces it). `windows/presets.json` and `web/public/catalog.json` are generated from them. `dotkit/presets.py` is the loader. |
| `home/<module>/` | Config files symlinked into `$HOME`. |
| `seed/<name>/` | Files copied into `$HOME` only where absent (apps that rewrite their config, e.g. Brave). |
| `dotkit/pm.py`, `apt.py`, `dnf.py` | The package-manager interface and its two backends; tasks use `ctx.pm`, never apt or dnf directly. |
| `data/` | Generated reference data, e.g. `nvidia-gpus.json` (regenerate with its script in `scripts/`). |
| `etc/` | System files installed under `/etc` by a task (e.g. the btrfs balance timer units). |
| `desktop/cinnamon/`, `scripts/mint/` | Mint desktop look and hardening. Never commit location or device IDs from dconf. `harden.sh` preview lines start with `~`; keep that. |
| `windows/` | `install.ps1` (winget apps: `packages.json` is the base, `personas.json` the toolsets; WSL; `harden.ps1`). Persona names match `config.yaml`, plus Windows-only `devops` (tests enforce it). |
| `web/` | Cloudflare Worker for the short install URL. `install.sh` must work piped (`curl \| bash`): everything stays inside `main()`. |
| `skills/` | Agent Skills linked into the user's AI tools by the `skill` task (spec 0012): `dotsmith/SKILL.md`. Tools and their folders: `ai_tools` in config.yaml. |
| `specs/` | One spec per feature (`specs/README.md` has the template). |
| `.claude/skills/` | `spec` (spec-driven workflow), `add-app` (package source order and checks). |

Docs: `README.md` (quick start only, keep minimal), `USAGE.md` (commands, personas),
`FEATURES.md` (one row per task; a test checks it), `MANAGING.md` (where each change
goes), `CLOUD.md`.

## Where a change goes

- **Install software:** `config.yaml` only. Source order: `apt`/`dnf` → `apt_repo`/`dnf_repo` → `deb`/`rpm` →
  `mise` → `script` → `flatpak` (last resort). Details and checks: the `add-app` skill.
  Every machine: `packages` (apt/dnf; `{apt: x, dnf: y}` when the names differ) or `tools` (mise). One kind of work: a `personas` entry.
  Some machines: `apps` with `when`. GUI apps always `when: [desktop]`.
- **New profile question:** field in `Profile` (`dotkit/config.py`), `resolve()`, the
  question in `dotkit/onboard.py`, a flag in `dotkit/cli.py`, the table in
  `FEATURES.md#machine-profile`.
- **New task:** `MANAGING.md#adding-a-task`, plus its `FEATURES.md` row.
- Apps the owner doesn't want: kitty (Ghostty is the terminal), Firefox, Thunderbird and Chrome (Brave is the browser).

## Checks (all must pass before a commit)

```bash
uv run --with pytest --with pyyaml --with argcomplete python -m pytest -q   # or python3 -m pytest -q
ruff check . && ruff format --check .
pre-commit run --all-files             # everything CI runs, incl. secrets/PII scans and,
                                       # with pwsh installed, PSScriptAnalyzer and Pester
```

## Working cheaply

- Search (`rg -n`, a path or glob) before reading; read only the lines needed. Skip
  `desktop/cinnamon/spices/` and `windows/harden.ps1` unless the task is about them.
- Run one test file while iterating (`python3 -m pytest -q tests/test_x.py`), the full
  suite once at the end. Pipe long output through `tail`.
- Keep replies short: what changed, what was checked, what's left.
