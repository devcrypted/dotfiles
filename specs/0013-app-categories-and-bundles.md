# 0013: App categories, app bundles and a bigger catalogue

Status: approved

## Why

Apps are one flat list where everything that fits the machine is switched on. That works for
26 apps, not for the 40-60 popular ones people expect, and it gives the website nothing to group
by. People need two ways in: a ready-made set ("bundle"), and categories to browse.

## Decisions

- Categories: Browsers · Development · Terminals & editors · Containers & cloud · Communication ·
  Productivity & notes · Media & graphics · System & security · AI. (Asked; chosen.)
- Bundles: Essentials, Developer, Creator, Gaming. (Asked; chosen.)
- Catalogue size: about 40-60 popular apps. (Asked; chosen.)
- Machine presets stay; they now name bundles too. (Asked: presets become a quick-start row.)
- Every new app passes the `add-app` source checks for the Debian family and Fedora, or carries
  `only:`, and declares its compatibility rules (spec 0010: `arch`, `role`, `gpu`, conflicts).
  The list of new apps is approved before it goes into `config.yaml`. (As spec 0006.)

## Behaviour

`config.yaml`:

```yaml
categories: {browsers: Browsers, dev: Development, ...}   # id: label, in display order
bundles:
  essentials: {about: "Browser, passwords, chat, media", apps: [brave, bitwarden, ...]}
  developer:  {about: "Editors, terminal, git, API and DB tools", apps: [vscode, zed, ...]}
  creator:    {about: "Image, video and audio editing, recording", apps: [obs-studio, gimp, ...]}
  gaming:     {about: "Steam, launchers, Discord", apps: [steam, lutris, discord, ...]}
apps:
  brave: {category: browsers, ...}   # `category` is required
```

- What a machine gets: apps whose `when` holds and whose source suits its family, from
  **(its bundles ∪ its personas' apps ∪ `add_apps`) − `skip_apps`**.
- `profile.yaml` gains `bundles` (default `[essentials, developer]`) and `add_apps`.
  The default bundles hold every app that installs today, so **an existing machine gets
  exactly what it gets now** (a test checks every shipped preset and the default profile).
- Flags: `--bundles essentials,creator|none`, `--add-apps obs-studio,...`; `--skip-apps` as today.
  Onboarding asks one multi-select question for bundles (defaults pre-ticked).
- Presets may set `bundles` and `add_apps`; the catalogue (`web/public/catalog.json`) carries
  categories, bundles and each app's category.
- Windows is unchanged in this phase (winget bundles come later).

## Acceptance

- [ ] Every app has a known `category`; every bundle app exists; unknown names are config errors.
- [ ] Selection = (bundles ∪ persona apps ∪ add_apps) − skip_apps, filtered by `when` and family.
- [ ] The default profile and every shipped preset resolve to the same app set as before.
- [ ] `--bundles`, `--add-apps` and the onboarding question set the profile; flags win.
- [ ] Each new app has a verified source per family (or `only:`) and its rules; a bundle never contains an app its own rules forbid on every machine.
- [ ] Full e2e runs pass on all six images.

## Out of scope

Winget bundles, browser policies, the website (spec 0015), links (spec 0014).

## Docs to update

`config.yaml` comments, `USAGE.md` (bundles), `FEATURES.md#machine-profile`, `MANAGING.md#adding-an-application`, `.claude/skills/add-app` (category).
