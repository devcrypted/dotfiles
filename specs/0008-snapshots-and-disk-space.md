# 0008: Snapshots that stay small, and btrfs space that comes back

Status: done

## Why

On a btrfs root, Timeshift snapshots the whole `@` subvolume byte for byte; its exclude
list only applies in rsync mode. Docker/containerd images, Flatpak runtimes, package
caches and logs churn inside `@`, so every snapshot pins gigabytes of old data. Separately,
btrfs keeps space allocated in half-empty chunks until a balance returns it, so a disk can
report "full" with half its space unused. And on Fedora's stock layout (`root`/`home`)
Timeshift's btrfs mode does not work at all. The dotfiles install Timeshift but configure
nothing.

## Decisions

- Fedora uses Snapper (+ Btrfs Assistant on desktops); the Debian family keeps Timeshift. (Asked; chosen.)
- Left out of snapshots: containers, caches/logs/tmp, Flatpak, VM images. (Asked; all chosen.)
- Existing data is moved into its new subvolume during `apply`, after `plan` lists each move. (Asked; chosen.)
- Space: a monthly `btrfs balance -dusage=50` systemd timer, plus one balance when a lot is stuck. (Asked; chosen.)
- Retention default: weekly 2, monthly 1, nothing hourly, daily or at boot. (Owner.)

## Behaviour

New `config.yaml` section (every key overridable in `config.local.yaml`):

```yaml
snapshots:
  keep: {hourly: 0, daily: 0, weekly: 2, monthly: 1, boot: 0}  # 0 = off
  exclude:                       # path: services stopped while its data moves
    /var/lib/docker: {stop: [docker.socket, docker.service]}
    /var/lib/containerd: {stop: [docker.socket, docker.service, containerd.service]}
    /var/lib/containers: {}
    /var/lib/libvirt/images: {stop: [libvirtd.service]}
    /var/lib/flatpak: {}
    /var/cache: {stop: [packagekit.service]}
    /var/log: {restart: [systemd-journald.service, systemd-journal-flush.service, rsyslog.service]}
    /var/tmp: {}
btrfs:
  balance: true                  # monthly timer + one balance when much space is stuck
```

- New task **`btrfs`** (always; runs right after `swap`, before anything is installed).
  Only when `/` is btrfs, not in a container and not on WSL. For each `exclude` path that is
  not yet its own mount: create a top-level subvolume `@<path-with-dashes>` (e.g.
  `@var-lib-docker`), copy existing data in with `cp -a --reflink=auto` (instant and free
  where btrfs can clone; no-copy-on-write files such as journald's are copied), add an fstab line (root's fstab options with `subvol=` swapped), mount it, delete
  the old copy. Listed services are stopped first and started again after (only those that
  were running). If anything fails, that path is restored as it was. A path holding a
  nested subvolume or a mount is skipped with a note. Paths that don't exist yet get an
  empty subvolume, so Docker or libvirt installed later lands there.
  With `balance: true` it installs `dotfiles-btrfs-balance.{service,timer}` (unit files in
  the repo, monthly, `Persistent=true`) and starts it once when more than half of the
  data chunk space, and at least 10 GiB, is empty. After `-dusage=50` every chunk is
  over half full, so it never asks again for a balance that can't help.
- New task **`snapshots`** (one-time; runs again when `snapshots` changes or a tool gets
  installed). Timeshift: sets `schedule_*`/`count_*` from `keep` in
  `/etc/timeshift/timeshift.json` and adds each `exclude` path to its exclude list (used in
  rsync mode, i.e. ext4). With no config yet, it writes one from Timeshift's
  `default.json` for the root device, in btrfs mode when root is `@`. Snapper: creates the
  `root` config if missing, sets `TIMELINE_LIMIT_*` from `keep`, enables
  `snapper-timeline.timer` and `snapper-cleanup.timer`. Neither installed: nothing.
- `apps`: `timeshift` becomes Debian-family only; `snapper` (Fedora) and `btrfs-assistant`
  (Fedora desktops) are added.
- Off per machine: `snapshots: {exclude: {/var/log: null}}` (one folder),
  `snapshots: {exclude: null}` (all), `btrfs: {balance: false}`, or skip the
  snapshot app (`apps: {timeshift: null}`), as `cloud.yaml` already does.

## Acceptance

- [x] `btrfs` is disabled unless `/` is btrfs, and in containers and on WSL.
- [x] `plan` lists one change per exclude path that is not its own mount, and none once mounted; `plan` runs no root command.
- [x] A move stops then restarts only running listed services, uses a reflink copy, writes one fstab line with `subvol=/@…` and root's other options, and never duplicates it.
- [x] A failed copy or mount puts the original folder back and leaves fstab untouched.
- [x] A path containing a nested subvolume or mount is skipped with a note.
- [x] The balance timer is installed and enabled once; the one-off balance is planned only above the stuck-space threshold.
- [x] Timeshift: `keep` maps to schedule/count keys, excludes are merged without duplicates, unrelated keys are kept; a fresh config uses the root UUID and btrfs mode only for an `@` root.
- [x] Snapper: `keep` maps to `TIMELINE_LIMIT_*`; the config is created only when missing.
- [x] `timeshift` has no Fedora source; `snapper` and `btrfs-assistant` are Fedora-only.

## Out of scope

Converting an existing Fedora layout to `@`/`@home`; snapshotting `/home`; apt/dnf cache
cleaning; removing old CUDA toolkits; Windows.

## Docs to update

`FEATURES.md` (two rows), `config.yaml` comments, `USAGE.md` (snapshot note), `MANAGING.md` if it lists tasks.
