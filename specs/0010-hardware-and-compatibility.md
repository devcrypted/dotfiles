# 0010: Hardware facts and one set of compatibility rules

Status: done

## Why

An install must work on the machine it runs on, or nothing else matters. Today dotkit knows only
"is there an NVIDIA card". It installs NVIDIA's open driver on every card, although only
Turing (GTX 16/RTX 20) and newer can load it; Maxwell to Volta need the proprietary 580 branch,
and Kepler and older have no current driver. Secure Boot is a note printed after the fact,
though an unenrolled key leaves the driver unloadable. Hybrid laptops, VMs, ARM CPUs and the
Docker/`podman-docker` conflict on Fedora are not considered. The website can offer
combinations the installer can't deliver.

## Decisions

- Hardware is detected on the machine; the website asks for it and the installer re-checks.
  Detected hardware wins, and every dropped choice is listed with its reason. (Asked; chosen.)
- The website asks for the GPU by generation, not only vendor. (Asked; chosen.)
- One rule set, written as data, drives the installer and the website. (Owner: no vague or
  conflicting options in either.)
- Foundation first: this spec ships before the catalogue, link and website specs. (Asked; chosen.)

## Behaviour

**Facts** (detected without root; each one injectable in tests): `distro`, `family`, `version`,
`arch` (amd64, arm64), `virt` (none, vm, container, wsl), `gpu` (none, nvidia, nvidia-legacy,
nvidia-unsupported, amd, intel), `hybrid` (an integrated and a dedicated GPU), `laptop`,
`secure_boot`, `ram_gb`, `root_fs`. The NVIDIA class comes from the PCI device ID, looked up in
a table generated from NVIDIA's `supported-gpus.json` (`kernelopen`, `legacybranch`).

**Rules** in `config.yaml`, on any app, persona, toolset or setting:

```yaml
requires: {arch: [amd64], gpu: [nvidia, nvidia-legacy], role: [desktop], family: [fedora]}
needs: [docker]          # other options switched on with it (and said so)
conflicts: [podman-docker]
warns: {ram_gb: 8}       # allowed, with a warning
```

Each rule produces a plain reason, e.g. "Needs a 64-bit Intel/AMD CPU; this machine is ARM64".
`dotkit/rules.py` evaluates them; `catalog.json` carries them for the website.

### Installer behaviour

- `plan` and every run check the rules first. What doesn't fit is skipped with its reason in the
  summary, never attempted. A run never fails halfway on a combination the rules know.
- `nvidia.flavor` gets `auto` (new default): open for `kernelopen` GPUs, otherwise the
  proprietary legacy branch for this family; `nvidia-unsupported` gets no driver and a note.
- Secure Boot on and a driver to build: Fedora creates and queues the akmods key before
  installing; Debian family prefers Ubuntu's signed modules. Plan says a reboot will ask to
  enroll the key, and after the run the module's signature is checked.
- Hybrid laptops keep the integrated GPU driving the display and get PRIME offload tooling;
  VMs and containers get no GPU driver unless a real GPU is passed through.
- Docker: `podman-docker` (Podman's `docker` wrapper, which conflicts with Docker's packages)
  is shown in the plan as replaced and removed first, not a dnf error. A real engine already
  installed (`moby-engine`, `docker.io`) is kept, as before.
- `./install.sh hardware` prints the detected facts and a website link pre-filled with them.

## Acceptance

- [x] Fact detection is tested against recorded sysfs, lspci and mokutil output for: NVIDIA Turing+, Pascal, Kepler, AMD, Intel, hybrid laptop, VM, WSL, container, arm64.
- [x] One shared file of rule test cases passes in pytest and in `node --test` (website and installer always agree).
- [x] `plan` per hardware profile × each e2e distro: no change that its rules forbid; skipped items carry reasons.
- [x] Flavor `auto` picks open, legacy or none correctly for each NVIDIA class; Secure Boot paths covered.
- [x] Every app either works on arm64 or declares `arch`; every conflict found in research is a rule.
- [x] Full e2e passes on all six images; `TESTING.md` lists a short real-hardware checklist.

## Out of scope

VM guest tools, AMD ROCm and Intel compute stacks, laptop power tuning, Windows hardware.

## Docs to update

`FEATURES.md`, `MANAGING.md` (writing rules), `config.yaml` comments, `TESTING.md` (new), `.claude/skills/add-app` (rules for new apps).
