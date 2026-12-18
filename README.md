# dotfiles

Sets up a fresh machine in one command. Safe to run again: it only changes what differs.

## Linux

Debian-based systems (Debian 12+, Ubuntu 24.04+, Linux Mint 22+, WSL) and Fedora 42+. The same `config.yaml` drives both: [what differs](MANAGING.md#debian-family-and-fedora).

1. Open a terminal as your normal user (not `sudo`).

2. Run:

   ```bash
   curl -fsSL https://dot.kamal.sh | bash
   ```

3. Pick a preset (or customize) and answer the few questions left. The repo is cloned to `~/.dotfiles`,
   and the `dots` command (`dotsmith`) is installed: [USAGE.md](USAGE.md#the-dots-command).

Presets are shared starting points, such as `fullstack-developer` or `minimal-server`:
`curl -fsSL https://dot.kamal.sh | bash -s -- --preset fullstack-developer`. Choose and tweak one
on [dot.kamal.sh](https://dot.kamal.sh); [USAGE.md](USAGE.md#presets) has the rest.

AI assistants on the machine get a skill that makes their changes through it too:
[USAGE.md](USAGE.md#ai-assistants).

To run it again later:

```bash
dots apply        # or ~/.dotfiles/install.sh
```

## Windows

Windows 11 only.

1. Open **Windows PowerShell** as Administrator.

2. Run:

   ```powershell
   irm https://dot.kamal.sh | iex
   ```

3. Answer the questions, then restart Windows.

4. Open **Ubuntu** from the Start menu and follow the [Linux](#linux) steps.

To run it again later:

```powershell
~\dotfiles\windows\install.ps1
```

All options: [USAGE.md](USAGE.md). Licensed under the [MIT License](LICENSE).
