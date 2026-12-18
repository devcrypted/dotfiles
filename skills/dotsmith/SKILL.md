---
name: dotsmith
description: >-
  This machine is managed by dotsmith from ~/.dotfiles. Use this skill for any request to
  install, remove or update software; change settings of the shell, editor, terminal, desktop
  or any app with a config file (e.g. "show line numbers in vim", "change the Ghostty theme");
  fix an OS or dotfile problem; or back up and move configs. Make every change through
  dotsmith so it lands in the user's repo instead of being lost on the next install.
---

# dotsmith

This machine's software and dotfiles come from `~/.dotfiles`, applied by the `dotsmith` command.
A change made straight in `$HOME` or with `apt`/`dnf` is undone or forgotten by the next install.
So every change goes into the repo, then gets applied.

Always run `dotsmith`, never the `dots` alias: aliases don't exist in the non-interactive shell
you run commands in. Add `--json` when you need to read the result; `-y` never asks.

## The user's layer

The user changes only `user/` in `~/.dotfiles`: `user/config.yaml` (settings for all their
machines), `user/modules/<module>/` (their dotfiles) and `user/presets/`. Everything else comes
from the shared project and is updated with `dotsmith update`. Never edit shared files in place:
`dotsmith edit` first copies a shared file into `user/`, and the copy wins from then on.

## Workflow

1. **Find what manages it.** `dotsmith which <path> --json` (e.g. `~/.vimrc`). `module: null`
   means nothing manages it yet.
2. **Change it in the repo.**
   - A managed file: `dotsmith edit <path> --print` prints the file to change (in `user/`).
     Edit that file.
   - An unmanaged file: `dotsmith adopt <path>` moves it into `user/modules/` and links it back;
     then edit it.
   - Software: `dotsmith search <term>`, then `dotsmith add <name>` or `dotsmith remove <name>`.
     Never install with `apt`, `dnf`, `flatpak` or `mise` directly for what dotsmith covers.
3. **Preview, then apply.** `dotsmith plan`, then `dotsmith apply -y`. Check the result the way
   the user would: run the app or command, or show the changed setting.
4. **Save.** `dotsmith check` (secrets and personal data), then
   `dotsmith save -m "<what changed and why>"`. Ask before pushing (`dotsmith save --push`);
   never push without a yes.

## Rules

- No secrets or personal data in the repo: tokens, passwords, keys, emails, hostnames. Point to an
  env file outside the repo or a secret manager instead. `adopt` and `save` refuse them; don't
  work around that.
- Show what you will change before `apply`, and keep changes to what the user asked for.
- When something fails, read the plan output and `dotsmith doctor`; don't force it.

## Keeping the user's setup safe

- If `dotsmith doctor` shows no private copy, suggest `dotsmith init --private`: their repo becomes
  private on their GitHub account (a fork of a public repo can't be), and updates still arrive
  with `dotsmith update`. Do it only on a yes.
- If `dotsmith scan` lists many settings worth keeping, suggest adopting them with
  `dotsmith adopt <path>`. Move nothing without a yes, and leave anything marked risky alone.

## Contributing back

Suggest this only when the change fixes a real bug in dotsmith or the shared files, or adds
something many users would want (a missing app, a broken default, a wrong driver choice). Not
for personal taste, one machine's setup, or anything in `user/`.

1. Search first: `gh issue list -R <upstream> --search "<words>" --state all`, where `<upstream>`
   is the `upstream` remote of `~/.dotfiles` (e.g. `devcrypted/dotsmith`). If it's already
   reported, point the user to it.
2. Draft a generic issue: what happens, what should happen, how to reproduce, the distro and
   version. No personal paths, names, settings or config contents.
3. Show the draft and open it with `gh issue create -R <upstream>` only on a yes.
4. Offer a pull request only when the fix is small and generic and the user asks for one.
