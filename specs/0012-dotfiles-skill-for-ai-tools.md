# 0012: One dotsmith skill for every AI tool on the machine

Status: done

## Why

People ask their AI assistant to "show line numbers in vim" or "change the Ghostty theme". The
assistant edits a file in place, the change isn't in their repo, and the next install undoes
it. Each assistant should know that this machine is managed by `~/.dotfiles` and `dotsmith`, and
do every install, update, fix or settings change through it. Fixes that would help everyone
should find their way back to the project.

## Decisions

- One skill in the open Agent Skills format (`SKILL.md`), linked natively, without Node.
  (Asked; chosen.)
- The assistant commits after checks, and asks before pushing. (Asked; chosen.)
- It suggests the private copy and adopting stray dotfiles when it finds many, but never
  moves them without a yes. (Owner.)
- The skill calls `dotsmith`, not `dots`: assistants run commands in non-interactive shells,
  where aliases don't exist. (Build.)
- Contributing back: only for a real bug, a real missing feature, or something that helps the
  project's users. It drafts a GitHub **issue** first and opens it only on a yes; a pull request
  only when the fix is small and generic and the user asks. (Asked; chosen.)
- The first run asks once, yes by default, when an AI tool is found; a task keeps the links in
  place. (Asked; chosen.)

## Behaviour

- **Where**: `skills/dotsmith/SKILL.md` (upstream-owned) plus `user/skills/<name>/` for the
  user's own. The `skill` task, and `dotsmith skill install|remove|status`, link each skill folder
  into every AI tool found. The tools are data in `config.yaml` (`ai_tools`: how to spot each one
  and the folder it reads):
  - `~/.agents/skills/`: Codex, Cursor, OpenCode, GitHub Copilot, Gemini CLI, Windsurf, Cline,
    Kilo, Roo, Amp (the shared location these tools read);
  - `~/.claude/skills/`: Claude Code;
  - `~/.gemini/config/skills/`: Antigravity.
  A tool counts as found when its command or config folder exists. Links follow the repo, so the
  skill updates with `dotsmith update`. Only our own links are ever touched.
- **Setup**: the first run asks "Give your AI assistants the dotsmith skill?" (yes) when a tool is
  found; the answer is `ai_skill` in `profile.yaml` (`--no-ai-skill` / `--ai-skill`). Per machine,
  `skill: {skip: [cursor]}` in config.local.yaml leaves a tool out.
- **When the skill applies**: installing, removing or updating software; changing settings of the
  shell, editor, terminal, desktop or any app with a config file; fixing an OS or dotfile
  problem; backing up or moving configs.
- **What it tells the assistant to do**:
  1. Find what manages it: `dotsmith which <path> --json`.
  2. Change it in the repo, never in place: `dotsmith edit <path> --json` (shared files become
     your own copies in `user/`), `dotsmith add|remove <name>` for software. Never raw `apt`/`dnf`
     for what dotsmith covers.
  3. Preview and apply: `dotsmith plan`, then `dotsmith apply -y`; verify the result.
  4. `dotsmith check`, then `dotsmith save -m "<what and why>"`; ask before `--push`.
  5. No secrets or personal data in the repo: point to env files or a secret manager instead.
  6. When `dotsmith scan` finds many unmanaged dotfiles, or `dotsmith doctor` shows no private copy,
     suggest `dotsmith adopt` and `dotsmith init --private` (private, and updates still arrive).
  7. **Contribute back** only when the change fixes a real bug or adds something many users would
     want: search the project's issues first (`gh issue list -R <upstream> --search …`), draft a
     generic issue (no personal paths, names or settings), show it, and open it with
     `gh issue create` only on a yes.

## Acceptance

- [x] `SKILL.md` passes the Agent Skills format checks (name, description, size limits) and names only commands dotsmith has.
- [x] `dotsmith skill install` links only into found tools' folders, is idempotent, and `remove` deletes only its own links (tested with fake homes).
- [x] The skill's three workflows run as written against a fake home: "show line numbers in vim" (adopt or edit, apply, check, save), "use a different Ghostty theme" (edit a shared file into `user/`), "install a tool" (add, plan): each ends with a clean check and a local commit, and pushes nothing.
- [x] The installer asks only when a tool exists, and skipping changes nothing.

## Out of scope

MCP server for dotsmith, tools without skill support, opening pull requests automatically.

## Docs to update

`USAGE.md` (AI assistants), `README.md` (one line), `AGENTS.md`, `FEATURES.md` (skill task).
