# 0005: Windows ready to work

Status: approved

## Why

A fresh Windows install still needs hours of clicking before it is a dev machine: store
and inbox apps, background services, a cluttered Start menu and taskbar, Edge, and none
of the apps, tools or configs the Linux setup has. `windows/install.ps1` should get it
there in one run, and a second run should change nothing.

## Decisions

- Switch: a harden level `none | standard | aggressive`; today's harden.ps1 is `standard`.
- Store/inbox apps (aggressive): allowlist; everything else is removed, the Store too.
- Kept on aggressive: Bluetooth, Windows Hello/camera/mic, Remote Desktop/sharing, all
  device drivers (audio, touchpad, keyboard, HID). Printing/scanning/fax off unless kept.
- Windows Update: automatic, no restarts while signed in, no driver updates through WU.
- Brave: policy debloat, made the default browser; Firefox dropped; Edge removed (WebView2 kept).
- Pins: taskbar Explorer, Terminal, Brave, VS Code; Start adds Bitwarden and Settings.
- Linux parity: winget equivalents of `config.yaml` apps/tools, the same configs, herdr.
- Everything Windows-specific lives in `windows/`; `home/` and `config.yaml` are only read.
- Power, both levels: never sleep, never hibernate, closing the lid does nothing
  (plugged in or not); standard never turns the screen off.
- Power, aggressive, on battery only (plugged in stays full speed): screen off after
  15 min; no turbo, CPU capped at 80%, energy preference max efficiency; battery saver
  on whenever unplugged; max power saving for Wi-Fi, PCIe links and USB; adaptive
  brightness on. (The "best power efficiency" power mode is not set: where Windows keeps
  the battery-only mode couldn't be confirmed, and turbo/energy preference cover it.)

## Behaviour

- `harden.ps1 -Level standard|aggressive` (default `standard`, unchanged behaviour).
  `-Keep printing,bluetooth,hello,remote` keeps those services on aggressive. Aggressive
  adds sections `storeapps`, `services`, `background`, `pins`, `brave` and extends `edge`
  (uninstall) and `updates` (no WU drivers); all work with `-Only`, `-Skip`, `-DryRun`.
  The lists they act on are data in `windows/harden.json`.
- `storeapps` can't be undone by `-Restore`; the dry run and the summary say so.
- Services are set to Manual (start on demand) or Disabled from the data list; audio,
  camera, HID/touch, networking, firewall, Defender, Windows Update, account sign-in and
  notifications are never listed, nor is `wisvc` (Insider builds need it).
- Default browser via a default-associations policy, effective at next sign-in.
- New `power` section on both levels: the per-level settings in `harden.json` `power`
  (aggressive entries override standard ones) are written to the active power plan with
  `powercfg`; old values go in the undo file, so `-Restore` puts them back.
- `install.ps1` profile key `hardenLevel` replaces `harden` (`true` reads as `standard`);
  choosing aggressive asks the four Keep questions. `-Yes` never picks aggressive.
- New `configs` step: links nvim, starship, lazygit and git configs from `home/`, and
  Windows-only files from `windows/home/` (PowerShell profile with the `config.yaml`
  aliases, a Windows Terminal fragment). Existing files go to `.bak`.
  Off per machine with `-SkipConfigs` or `config.json` `"skipConfigs": true`.
- `packages.json`: no Firefox, no msstore source; adds Zed, Todoist, lazygit, yq, delta,
  ImageGlass. Personas add lazydocker (node, k8s), Doppler (node), Jan and herdr (ai).
  Every ID is checked with `winget show --exact` first; herdr only from its upstream publisher.

## Acceptance

- [x] The allowlist filter never selects a keep-list, NonRemovable or framework package.
- [x] `harden.json` keeps App Installer (winget) and Windows Security.
- [x] The services plan never contains audio, camera, HID, WLAN, firewall, Defender or wuauserv services.
- [x] `-Keep bluetooth` leaves the Bluetooth services out of the plan.
- [x] `-Level standard` selects exactly today's sections; aggressive adds the new ones.
- [x] Taskbar layout XML and Start pins JSON are built from `harden.json`.
- [x] A saved `harden: true` profile becomes `hardenLevel: standard`; `-Yes` on a first run gives `standard`.
- [x] Aggressive Keep answers reach harden.ps1 as `-Keep`.
- [x] `packages.json` has no msstore source and no Firefox.
- [x] The PowerShell profile defines every alias in `config.yaml` `aliases`.
- [x] Standard power plan: screen, sleep, hibernate never and lid does nothing, on AC and battery; no CPU limits.
- [x] Aggressive power plan: screen off at 15 min on battery only; CPU cap, no turbo, battery saver set for battery only.
- [x] Every power setting in `harden.json` resolves to a known powercfg setting.

## Out of scope

Linux changes (Brave policies on Linux, `config.yaml` winget keys), Windows Server,
migrating today's standard lists into `harden.json`, Office.

## Docs to update

`windows/install.ps1` and `windows/harden.ps1` help blocks; the Windows section of `USAGE.md`, if any.
