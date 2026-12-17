# 0015: A step-by-step website that remembers your choices

Status: approved

## Why

The page shows every option at once. With hardware, categories, bundles, advanced settings and
more apps (specs 0010-0014) that becomes a wall. People should see one decision at a time, only the
options that fit what they already chose, and never lose their choices.

## Decisions

- Steps: 1 OS → 2 Hardware → 3 Use → 4 Toolsets → 5 Apps → 6 Advanced; earlier steps filter later
  ones. (Asked: OS first; hardware step added by the owner.)
- Options that the spec 0010 rules forbid stay visible but disabled, with the reason on hover and
  focus. (Owner.)
- Machine presets: a quick-start row above step 1. (Asked; chosen.)
- State lives in the URL (the same link the command uses, spec 0014) and in `localStorage`. (Owner.)
- Keep it simple: one open step by default, short text, no new visual style. (Owner.)

## Behaviour

- **Quick start**: preset buttons above the steps. One click fills every step; steps stay
  editable and the badge says "customized" once changed.
- **Steps** are collapsible sections. *Next* closes the current one and opens the next; a closed
  step shows a one-line summary ("Fedora · desktop · NVIDIA") and reopens on click. Several can be
  open if the user opens them. Opening and closing: 200 ms ease-out, none with reduced motion.
  1. **OS**: Linux Mint, Ubuntu, Debian, Fedora, Windows 11.
  2. **Hardware**: GPU (no dedicated GPU · NVIDIA RTX/GTX 16 or newer · NVIDIA GTX 10 or older ·
     AMD · Intel Arc), "laptop with two GPUs", desktop/laptop/VM, CPU (x86-64/ARM64), RAM. A hint
     says the installer checks the real hardware, and `./install.sh hardware` prints a link
     that fills this step in.
  3. **Use**: desktop/server, Docker, heavy apps; hardening only for Mint.
  4. **Toolsets**: as today.
  5. **Apps**: bundle cards on top (tick one or more), then category tabs with "n selected" counts.
  6. **Advanced** (closed by default): the spec 0014 settings with their `config.yaml` defaults.
  Windows shows steps 1, 4 and 5 (winget toolsets) only.
- **Disabled, never hidden without a word**: an option the rules forbid is greyed out with a
  tooltip naming the earlier choice ("Needs an NVIDIA GPU: you chose *No dedicated GPU* in step 2").
  Choosing an option that `needs` another switches that one on and says so in a short note.
  Changing an earlier step unticks what no longer fits and lists it once ("Unticked: Steam,
  needs x86-64").
- **Command panel** (pinned at the side on desktop, at the bottom on phones): the command, Copy,
  Preview only, the three run steps (spec 0009), and *Share link* (copies the page URL).
- **Persistence**: every change updates the URL (`history.replaceState`, only non-default keys)
  and `localStorage` (`dot.v1`). Opening a link restores it; otherwise the last saved state
  loads. A *Start over* link clears both.

## Acceptance

- [ ] URL ⇄ state round-trips for every option (unit tests in `logic.test.mjs`), and the URL equals the command's link.
- [ ] Reloading restores the state; a link wins over `localStorage`; *Start over* clears both.
- [ ] Rules from `catalog.json` disable options with the right reason (shared test cases with spec 0010); Fedora disables Debian-only apps and hardening; Server disables desktop apps; Windows shows its 3 steps.
- [ ] Changing an earlier step unticks what no longer fits and says what was unticked.
- [ ] *Next* closes the current step and opens the next; manual opening keeps others open; keyboard works; reduced motion has no movement.
- [ ] Headless Chrome at 1440 px and 390 px, light and dark: one step open on load, no layout overflow.

## Out of scope

Opening a PR or issue with the profile (later phase), user accounts, server-side storage.

## Docs to update

`web/README.md`.
