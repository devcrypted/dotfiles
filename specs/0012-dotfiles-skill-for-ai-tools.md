# 0012: One dotfiles skill for every AI tool on the machine

Status: approved

## Why

People ask their AI assistant to "show line numbers in vim" or "change the Ghostty theme". The
assistant edits a file in place, the change isn't in their repo, and the next install undoes
it. Each assistant should know that this machine is managed by `~/.dotfiles` and `dots`, and do
every install, update, fix or settings change through them.

## Decisions

- One skill in the open Agent Skills format (`SKILL.md`), linked natively, without Node.
  (Asked; chosen.)
- The assistant commits after checks, and asks before pushing. (Asked; chosen.)
- It suggests the private copy and adopting stray dotfiles when it finds many, but never
  moves them without a yes. (Owner.)

## Behaviour

- **Where**: `skills/dotfiles/SKILL.md` (upstream-owned) plus `user/skills/` for the user's own.
  `dots skill install` links the folder into each tool found:
  - `~/.agents/skills/`: Codex, Cursor, OpenCode, GitHub Copilot, Gemini CLI, Windsurf, Cline,
    Kilo, Roo, Amp (the shared location these tools read);
  - `~/.claude/skills/`: Claude Code;
  - `~/.gemini/config/skills/`: Antigravity.
  A tool counts as found when its command or config folder exists. The installer offers the
  ones found (all ticked) and the ones it is installing itself. Links update with the repo;
  `dots skill remove` takes them away, and nothing else in those folders is touched.
- **When the skill applies**: installing, removing or updating software; changing settings of the
  shell, editor, terminal, desktop or any app with a config file; fixing an OS or dotfile
  problem; backing up or moving configs.
- **What it tells the assistant to do**:
  1. Find what manages it: `dots which <file or app>`.
  2. Change it in the repo, never in place: `dots edit <path>` (upstream files become `user/`
     overrides), `dots add/remove <app>` for software. Never raw `apt`/`dnf` for what `dots` covers.
  3. Preview and apply: `dots plan`, then `dots apply`; verify the result (run the app or
     command, show the setting).
  4. `dots check`, then `dots save -m "<what and why>"`; ask before `--push`.
  5. No secrets or personal data in the repo: point to env files or a secret manager instead.
  6. When `dots scan` finds many unmanaged dotfiles, or there is no private copy yet, suggest
     `dots adopt` and `dots init --private`, explaining that the copy is private and our updates
     still arrive with `dots update`.
- The skill is short and scriptable: it relies on `dots --json` output, not on reading the repo.

## Acceptance

- [ ] `SKILL.md` passes the Agent Skills format checks (name, description, size limits).
- [ ] `dots skill install` links only into found tools' folders, is idempotent, and `remove` deletes only its own links (tested with fake homes).
- [ ] Scripted scenarios run against a fake home: "show line numbers in vim", "use a different Ghostty theme", "install Zed": each uses `dots`, ends with a clean `dots check` and a local commit, and pushes nothing.
- [ ] The installer offers the skill only for tools that exist, and skipping it changes nothing.

## Out of scope

MCP server for `dots`, tools without skill support, upstream PRs from the skill (later).

## Docs to update

`USAGE.md` (AI assistants), `README.md` (one line), `AGENTS.md`.
