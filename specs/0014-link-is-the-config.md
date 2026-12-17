# 0014: The link is the config

Status: approved

## Why

The website can only express what has a command-line flag, so settings such as snapshot counts,
swap or the NVIDIA driver flavor can't be chosen there. A shared setup should be one link that
opens the same choices in a browser and installs them from a terminal.

## Decisions

- One readable URL for both: the page and `curl -fsSL "<url>" | bash`. (Asked; chosen.)
- Nothing is stored on a server; the Worker only passes the validated query on. (Follows.)

## Behaviour

**Query** (every key optional; order free; lists comma-separated):

| Key | Values | Becomes |
| --- | --- | --- |
| `preset` | a preset name | `--preset` |
| `role`, `harden` | `desktop`/`server`, `none`/`standard`/`aggressive` | profile answers |
| `gpu`, `docker`, `heavy` | `0` / `1` | profile answers |
| `personas`, `bundles`, `apps` | names; `apps=+obs-studio,-zed` adds/removes | personas, bundles, `add_apps`/`skip_apps` |
| `os` | `mint`, `ubuntu`, `debian`, `fedora`, `windows` | declared; the installer notes a mismatch |
| `gpu`, `hybrid`, `arch`, `machine` | `none`/`nvidia`/`nvidia-legacy`/`amd`/`intel`, `0`/`1`, `amd64`/`arm64`, `desktop`/`laptop`/`vm` | declared hardware (spec 0010); detected hardware wins and the summary says what changed |
| `set.<key>` | typed value | an advanced setting, from a fixed list |

Advanced list (anything else is refused): `snapshots.keep.{hourly,daily,weekly,monthly,boot}`,
`btrfs.balance`, `swap.enabled`, `swap.size`, `nvidia.flavor`, `nvidia.container_toolkit`,
`nvidia.cuda`, `shells.default`, `prompt`. Never settable from a link: `user`, `sudo_nopasswd`,
`blocked_words`, `ssh`, `pre_commit`, repos, scripts, URLs, paths or free text.

- **Worker**: for curl/PowerShell requests with a query, checks it (≤ 2 KB, characters
  `A-Za-z0-9 . , = & + - _`) and injects one line, `DOT_LINK='<query>'` (PowerShell:
  `$DotLink`), into the served script. A query failing the check gets an `echo …; exit 1`
  script, never a partial install.
- **install.sh / install.ps1** pass `--link "$DOT_LINK"` before the user's own arguments, so
  flags typed after `bash -s --` still win.
- **dotkit `--link QUERY`**: parses it with the same validation as presets (unknown names and bad
  values are errors), applies the spec 0010 rules against the detected hardware, then saves answers and advanced settings to `profile.yaml`, so reruns
  keep them. Windows uses `preset`, `personas` and `bundles` only.

## Acceptance

- [ ] Query → profile and overlay round-trips for every key; unknown keys, names and values are rejected with a clear message.
- [ ] Refused keys and any character outside the set are rejected by the Worker and by dotkit (hostile-query tests: quotes, `$()`, `;`, newlines, very long).
- [ ] The served script has exactly one injected line; without a query it is byte-for-byte today's script.
- [ ] Flags after `--` win over the link; a second run with no link keeps the saved choices.
- [ ] e2e: `curl "<link>" | bash` in the Ubuntu and Fedora images applies the link's choices.

## Out of scope

Link shortening, storing links server-side, opening a PR from a link (later phase).

## Docs to update

`USAGE.md`, `web/README.md`, `FEATURES.md#machine-profile`.
