# Testing

`python3 -m pytest -q` and `pre-commit run --all-files` run everything automatically (see
[AGENTS.md](AGENTS.md#checks-all-must-pass-before-a-commit)). They cover:

- **Hardware detection** against recorded systems (`tests/test_hardware.py`): NVIDIA
  current, Pascal and Kepler, AMD, Intel, a hybrid laptop, a VM with and without a passed-through
  GPU, WSL, a container and ARM64.
- **Compatibility rules**: every case in `tests/rules_cases.json` runs in pytest and in the
  website's `node --test`, so the installer and the page always agree.
- **Every hardware type × every distro** (`tests/test_hardware_matrix.py`): with a profile that
  asks for everything, nothing the rules forbid is kept, and every drop is explained.
- **Full installs** in containers for Ubuntu 24.04/26.04, Debian 12/13 and Fedora 42/43 (CI e2e).

## On real hardware

Containers can't load drivers or reboot. Before a release that touches drivers, hardware
detection or rules, run this on any real machine you have, and note the machine in the PR:

1. `./install.sh hardware`: the CPU, GPU (and its generation), laptop/desktop, Secure Boot and RAM
   are right, and the link opens the website with them filled in.
2. `./install.sh plan`: nothing is planned that the machine can't run; skipped items say why.
3. `./install.sh`, reboot, then:
   - NVIDIA: `nvidia-smi` works and `cat /proc/driver/nvidia/version` shows the expected flavor
     (open for GTX 16/RTX and newer, proprietary 580 for older).
   - With Secure Boot on: the next boot showed the MOK enrollment screen, and `mokutil --list-enrolled`
     includes the key.
   - Hybrid laptop: the desktop runs on the built-in GPU, and `switcherooctl launch glxinfo -B`
     shows the NVIDIA GPU.
   - `docker run --rm hello-world` works (and `--gpus all nvidia/cuda:… nvidia-smi` with NVIDIA).
4. `./install.sh plan` again: `0 to change`.
