---
name: add-app
description: Add or change an application, CLI tool, package or persona in this dotfiles repo. Use whenever asked to install something, add a tool or app, or move one to a better source. Picks the most native package source, verifies it exists, and edits config.yaml only.
---

# Adding software

Edit `config.yaml` only. Never write a new task or put a package name in Python.

## 1. Who gets it

| Who | Where |
| --- | --- |
| Every machine | `packages` (apt/dnf) or `tools` (mise) |
| Machines doing one kind of work | a `personas` entry: `packages`, `tools`, or `apps` naming an app with `when: [persona]` |
| Some machines, by profile | `apps` with `when`: GUI apps always `desktop`; big or RAM-hungry `heavy`; needs Docker `docker`; needs NVIDIA `gpu` |

## 2. Source: the first of these that exists

Verify before adding. Say in your reply which sources you checked and why the earlier
ones were ruled out.

1. **`apt` and `dnf`**: in the archive of Ubuntu 24.04 *and* Debian 12 (apt), and in Fedora's
   (dnf: `dnf repoquery <pkg>` in a `fedora:43` container), in a usable version. Give both.
   `curl -sI https://packages.ubuntu.com/noble/<pkg>` and
   `https://packages.debian.org/bookworm/<pkg>` return 200. Watch for renamed binaries
   (`batcat`, `fdfind`) and versions too old for how the dotfiles use the tool.
2. **`apt_repo` / `dnf_repo`**: the vendor's own repo, from the vendor's install docs. Check that
   the key URL and `<url>/dists/<suite>/Release` (apt) or `<url>/repodata/repomd.xml` (dnf) return 200,
   and copy the vendor's own `gpgcheck`/`repo_gpgcheck` flags from its `.repo` file.
3. **`deb` / `rpm`**: a stable "latest" URL that redirects to a `.deb`/`.rpm` (`curl -sIL`).
   `package` is the dpkg/rpm name.
4. **`mise`**: the tool is in <https://mise.jdx.dev/registry.html>.
5. **`script`**: the vendor's official installer only. Read the whole script first. Set
   `apt: <pkg>`/`dnf: <pkg>` when newer distro releases package it, and `only: [debian]` when
   the script suits one family (a `.deb` installer must not run on Fedora).
6. **`flatpak`**: last resort, when nothing above exists.
   `https://flathub.org/api/v2/appstream/<id>` returns 200. Say that it is a last resort.

## 3. Write and verify

- Compatibility rules ([MANAGING.md](../../../MANAGING.md#compatibility-rules)): check which
  CPU architectures each source publishes (Flathub: `curl -s https://flathub.org/api/v2/summary/<id>`
  lists `arches`; a vendor repo: its `Release` file; a download: its arm64 URL). x86-64 only
  means `requires: {arch: [amd64]}`. Add `needs`, `conflicts` or `warns: {ram_gb: N}` when
  they apply.
- Short trailing comment when the name doesn't say what it is.
- `python3 -m pytest -q` (tests load the real `config.yaml`), then `./install.sh plan`
  if a machine is available.
- New persona: also add its row to the table in `USAGE.md#personas`.
- Windows: a winget ID goes in `windows/packages.json` (every machine) or
  `windows/personas.json` (one persona), never both. Confirm the ID exists first
  (`winget search --id <id> --exact` on Windows, or the vendor's install docs); an
  unconfirmed ID is left out and noted in `USAGE.md`. Preview with
  `pwsh windows/install.ps1 -ListPackages -Persona <name>`.
- Not wanted: kitty.
