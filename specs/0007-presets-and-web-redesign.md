# 0007: Presets (shareable base profiles) and a redesigned dot.kamal.sh

Status: done

## Why

Today every machine starts from the one `config.yaml` and a list of questions. The owner
wants ready-made starting points ("fullstack-developer", "ai-engineer", his own "kamal")
that anyone can pick, share and tweak, with nothing personal in them, and a web page that
makes that pick feel good. The current page is hard to love and only knows toolsets.

## Decisions

- A preset is a small **layered overlay**, not a copy of `config.yaml`. Layers, later wins:
  `config.yaml` < `presets/<name>.yaml` < this machine's answers (`profile.yaml`) < `config.local.yaml`.
  A preset can change after an update without overwriting what someone customized. (Owner.)
- First run: **pick a preset, then optionally tweak**. `Customize` asks every question as
  today. Flags work too. (Owner.)
- Starter presets: `kamal` (the owner's, no personal data), `minimal-server`,
  `fullstack-developer`, `ai-engineer`, `devops-engineer`. (Owner.)
- The page keeps no build step and no outside requests; look is **terminal-native, dark**,
  with a light theme for `prefers-color-scheme: light`. (Owner.)
- Personal values (git name and email) are never in a preset: they are asked on the machine
  and kept only in `profile.yaml`.

## Behaviour

**File**: `presets/<name>.yaml`, name `[a-z0-9-]`, equal to the file name:

```yaml
about: One line shown in the picker and on the web page
os: [linux, windows]            # installers that can use it (default: linux)
profile: {role: desktop, personas: [node, python], docker: true, gpu: true, heavy: true, skip_apps: [jan]}
windows: {personas: [node, python]}   # what the Windows installer uses
# any of: packages, tools, apps, personas, modules, aliases, env, path, fonts, shells, prompt,
# docker, nvidia, apt_repos, dnf_repos, seeds, cinnamon, harden  (same shapes as config.yaml)
```

Refused in a preset (personal or security-sensitive): `user`, `sudo_nopasswd`, `blocked_words`,
`upgrade`, `swap`, `ssh`, `pre_commit`. Unknown keys, apps, personas or modules are errors.

**Choosing** (`./install.sh`, `plan`, `setup`):

- `--preset NAME` (a name in `presets/`, in `~/.config/dotfiles/presets/`, or a path to your own
  file), saved as `preset:` in `profile.yaml`. `--preset none` clears it.
- On a first run with a terminal and no `--preset`: list the presets for this OS plus
  `Customize`, defaulting to the saved one. A preset's answers are not asked again; the questions
  that remain are the ones it doesn't set, hardware-dependent ones that don't apply (no GPU: no
  question), and the git identity. A final "change anything?" opens the full questions with the
  preset's values as defaults.
- `profile.yaml` stores `preset:` and only the answers that **differ** from the preset, so a
  preset update reaches the machine on the next run and a customization is never overwritten.
- Flags (`--persona`, `--skip-apps`, `--role`, …) still win over the preset. `-y` with `--preset`
  asks nothing. No terminal and no `--preset`: today's detected defaults.
- Windows: `-Preset NAME` reads `windows/presets.json`, generated from `presets/` together with
  the catalog; `-Persona` still wins.

**Web page** (`dot.kamal.sh`): step 1 "Start from" shows the presets as cards (plus "Start empty");
picking one fills the options below, which the visitor can change (the card shows "customized").
The command shown is `curl -fsSL https://dot.kamal.sh | bash -s -- --preset NAME` plus only the
flags that differ from the preset. Page and tests: no outside requests, CSP unchanged, works with
keyboard only, respects `prefers-reduced-motion`, contrast ≥ 4.5:1 in both themes, a `<noscript>`
shows the plain install command. Names reach a command only if they exist in `catalog.json`.

## Acceptance

- [ ] A preset file is validated: allowed keys only, names match the file, apps/personas/modules exist, no refused key.
- [ ] Layering order is exactly `config.yaml` < preset < profile answers < `config.local.yaml` (tests per layer pair).
- [ ] `--preset NAME`, a path, and a user-folder preset resolve; an unknown name lists what is available.
- [ ] Onboarding with a preset asks only what the preset leaves open, plus the git identity; `-y` asks nothing.
- [ ] `profile.yaml` keeps `preset:` and only differing answers; changing the preset's file changes the next plan; a customized answer survives.
- [ ] Every preset in `presets/` resolves on both Debian-family and Fedora facts (test on the real files), and none holds personal data (`tests/test_no_personal_data.py` covers `presets/`).
- [ ] `windows/presets.json` and `web/public/catalog.json` are generated and a test fails when stale; `install.ps1 -Preset` selects the same personas.
- [ ] `logic.js` builds `--preset` commands with only the differing flags (`node --test`).
- [ ] The page passes the checks above, and the end-to-end run works with `--preset` on Ubuntu and Fedora.

## Out of scope

Accounts, saving or uploading presets on the web, a preset marketplace, per-preset dotfile
folders (`home/` modules stay shared), choosing a Fedora desktop, translating a preset to Windows
beyond personas.

## Docs to update

`README.md` (one line), `USAGE.md` (presets section), `MANAGING.md` (adding and sharing a preset),
`FEATURES.md` (profile table, flag), `AGENTS.md` (layout row, rule 5: a preset is a data edit),
`web/README.md`, and a short "share your preset" note: copy `presets/_template.yaml`, open a pull request.
