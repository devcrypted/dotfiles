# 0009: A more practical configurator page

Status: done

## Why

On dot.kamal.sh the app list renders broken: a hidden helper element takes the first grid
column, so every app name is pushed to the right. The command wraps in the middle of flags on
phones. The Windows tab tells people to run as a normal user, not with sudo, which is wrong
for Windows. Fedora-only and Debian-only apps (Snapper and Timeshift) appear side by side as if
a machine gets both. And nothing on the page says what to do after copying the command.

## Decisions

- Scope: fix the bugs and make it practical; same look and structure, no redesign. (Asked; chosen.)
- Distro-specific apps: a distro picker on the Linux tab that filters the app list. (Asked; chosen.)
- Run help: three short, OS-specific steps next to the command. (Asked; chosen.)

## Behaviour

- **App rows**: the checkbox drawing no longer takes a grid column; each name and description sits
  next to its checkbox. Cards in one row of toolsets or apps have equal height.
- **Command**: wraps only between words; a flag or value is never split. The copied text is
  unchanged.
- **Distro picker** in the Apps step: `Debian · Ubuntu · Mint` (default) or `Fedora`. It filters
  the list and the "N of M" count using each app's `families` from the catalog. It never changes
  the command: the installer detects the distro itself, and an app you unticked stays skipped on
  every distro.
- **How to run it**, below the command, for the selected OS:
  - Linux: 1. Preview: tick *Preview only*; it lists every change and makes none. 2. Run it in a
    terminal as your normal user, not with sudo; it asks for your password when needed, then
    your git name and email. 3. Rerun anytime: choices stay in `profile.yaml`, and a second run
    changes only what differs.
  - Windows: 1. Preview: tick *Preview only* to list the packages without installing anything.
    2. Open **PowerShell as Administrator**, paste the command and press Enter. 3. Answer the
    questions, restart when it asks, and rerun anytime to add or update.
  - On phones the steps follow the options in the page; the command bar stays pinned.
- Nothing else changes: presets, toggles, commands, colours, fonts, motion.

## Acceptance

- [x] `visibleApps(catalog, c, "fedora")` lists `snapper`, not `timeshift`; `"debian"` the reverse; no family lists both (`web/public/logic.test.mjs`).
- [x] The command is identical whichever distro is picked, and a skipped Debian-only app stays in `--skip-apps` while Fedora is picked.
- [x] Rendered in a headless browser at 1440 px and 390 px (light and dark): app names sit next to their checkboxes, cards in a row are equal height, the command doesn't break inside a token, and the Windows tab shows the Administrator step.
- [x] Existing web tests and `pytest` pass.

## Out of scope

New visual style, new presets or options, analytics, the Cloudflare preview-build check.

## Docs to update

`web/README.md` if it describes the page sections.
