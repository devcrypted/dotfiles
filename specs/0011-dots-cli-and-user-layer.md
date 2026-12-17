# 0011: The `dots` command and a ~/.dotfiles that is yours

Status: approved

## Why

Today the dotfiles are a clone in `~/dotfiles` driven by `./install.sh`. Personal additions get
mixed into files we ship, so pulling our fixes later causes merge conflicts. People keep many
dotfiles outside the repo. An AI assistant has no safe, scripted way to change any of it. Every
action, by a person or an AI, should go through one command, on one repo the user owns, laid out
so our updates and their changes never collide.

## Decisions

- The user's dotfiles folder is `user/modules/` (not `user/home/`): a `/home/<name>` path is what
  the PII scanner guards against, and it can't exempt one folder without hiding real paths. (Build.)
- The command is `dots` (Graphviz owns `dot`). (Asked; chosen.)
- The repo lives in `~/.dotfiles`. The user's own GitHub copy is **private**, with ours as the
  `upstream` remote; a public fork can't be made private. (Asked; chosen.)
- The installer installs `dots`, and asks whether to set up the private copy and the AI skill
  (spec 0012). (Owner.)
- Python, on today's tested `dotkit` core; Rust is revisited later. (Asked; chosen.)
- Plan and apply output in Terraform's style. (Owner.)

## Behaviour

**Two layers in one repo.** Upstream ships everything except `user/`, and never ships a file
there. The user changes only `user/`, so merging our updates can't conflict.

| Path | Owner | Holds |
| --- | --- | --- |
| `dotkit/`, `config.yaml`, `presets/`, `home/`, `seed/`, `skills/`, … | upstream | engine, catalogue, generic configs |
| `user/config.yaml` | user | shared across their machines: apps, packages, aliases, settings |
| `user/modules/<module>/` | user | their own dotfiles, and file-by-file overrides of `home/<module>/` |
| `user/presets/` | user | their presets |
| `~/.config/dotfiles/` | machine | `profile.yaml`, `config.local.yaml`, state; never in git |

Merge order: `config.yaml` < preset < `user/config.yaml` < `profile.yaml` < `config.local.yaml`.
A link points at `user/modules/…` when that file exists, else at `home/…`.

**Commands.** Each one is scriptable: `--json` output, `-y` for no prompts, a dry run first for
anything that changes the system, exit 0 on success, 1 on error, 2 when confirmation is needed.

| Area | Commands |
| --- | --- |
| Machine | `plan`, `apply`, `upgrade`, `status`, `hardware`, `doctor` (broken links, repo health, upstream behind) |
| Software | `search <term>` (catalogue, then apt/dnf/Flathub/mise), `add <name>`, `remove <name>`; both write `user/config.yaml` |
| Files | `which <path or name>` (what manages it), `edit <path>` (copies an upstream file into `user/` first, prints or opens it), `adopt <path>` (into `user/modules`, linked back), `release <path>` (back out: real file again), `scan` (unmanaged dotfiles worth adopting) |
| Repo | `init` (create `~/.dotfiles`, move an old `~/dotfiles` and relink), `init --private` (private GitHub copy via `gh`, `upstream` remote), `update` (merge upstream, then `plan`), `check` (secrets and PII in `user/`), `save [-m] [--push]` (check, commit, push only with `--push`) |
| AI | `skill install|remove|status` (spec 0012) |

- **Output** (plan and apply, every command that changes something), in Terraform's style.
  Each change has an action: `+` add (green), `~` change (yellow), `-` remove (red), `-/+`
  replace (red/green). Changes are indented under their task, with details one level deeper.
  Skipped items are grey `#` lines with their reason. Plan ends with `Plan: 3 to add, 1 to
  change, 1 to remove.`; apply prints each change as it starts and finishes (`+ docker: Installing… done
  after 42s`) and ends with `Apply complete! 3 added, 1 changed, 1 removed.` Colour follows
  `NO_COLOR` and is off when not a terminal; `--json` carries the same actions.
- **Safety**: `adopt`, `save` and `edit` refuse files with secrets or personal data (the
  repo's gitleaks and PII rules) and name the line; secrets belong in env files or a secret
  manager. `update` stops on any conflict outside `user/`, and offers to move such local edits
  into `user/` overrides.
- **Installer**: clones to `~/.dotfiles` (moving `~/dotfiles` if present), installs
  `~/.local/bin/dots`, then on first run asks: a private GitHub copy now? (needs `gh` login;
  skippable) and which detected AI tools get the skill. `./install.sh` keeps working as
  `dots apply`.

## Acceptance

- [ ] Every command above with `--json`, `-y` and the exit codes; `plan`-style dry run before system changes.
- [ ] Plan and apply output: every change carries an action; symbols, colours, indentation and the summary line match the rules above; `NO_COLOR` and non-terminals get no colour (snapshot tests).
- [ ] A user override in `user/modules` wins over `home/`; removing it falls back; tests cover links both ways.
- [ ] `adopt` → `release` round-trips a file byte-for-byte; both refuse secrets/PII with the reason.
- [ ] `update` on a private copy with `user/` changes merges upstream cleanly (test with two local repos); an edit outside `user/` is detected, not lost.
- [ ] Moving `~/dotfiles` to `~/.dotfiles` relinks everything; a second run changes nothing.
- [ ] Upstream CI fails if any file under `user/` is tracked upstream.

## Out of scope

Rust, Windows `dots` (Windows keeps `install.ps1`), opening PRs upstream from `dots`, template
split of owner-specific files (later spec).

## Docs to update

`README.md`, `USAGE.md` (dots), `MANAGING.md` (user layer), `AGENTS.md` (layout), `FEATURES.md`.
