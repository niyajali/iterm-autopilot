# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/) and versions use
[SemVer](https://semver.org/).

## [0.2.0] - Unreleased

Adds a second, semantic layer alongside the keystroke daemon: an optional Claude Code
hook that approves or denies tool calls by name and arguments. Both layers are gated by
the same per-tab arming and share one state file.

### Added

Claude Code hook layer:

- PreToolUse hook (`hooks/cc_autopilot.py`) that returns allow, deny, or ask for a tool
  call based on its real name and arguments. It reads the shared `state.json`, so it only
  acts in armed tabs and respects dry-run.
- PostToolUse hook (`hooks/cc_learn.py`) that records each approval as a candidate in
  `learn.json` for promotion into the allow list from the panel.
- Allowlist-first policy (`match_policy`, deny always wins). The allow list combines a
  curated base, tools auto-detected on PATH (pnpm, yarn, npm, bun, cargo, gradle, mvn, go,
  git, docker; safe subcommands only, never publish, deploy, or push), and per-project
  scripts (package.json, Cargo.toml, Makefile, Gradle).
- Presets: conservative, aggressive, and yolo (yolo is denylist-first and sandbox-only),
  via `apply_preset` and the `preset` config key.
- Layer coordination: with `cc_hook_enabled` on, the keystroke layer defers Claude
  permission prompts to the hook (`looks_like_cc_permission`, logged as DEFER-cc) while
  still answering AskUserQuestion.
- Runaway guard capping approvals per minute (`runaway_max_per_min`, default 30).
- Dry-run, global (`dry_run`) and per-tab (`user.autopilot_dryrun`), logging WOULD-style
  decisions without acting.

Settings panel:

- The toolbelt panel (`panel.py`) is now interactive, served by a localhost server with
  token-gated POST requests. It surfaces global settings, presets, a per-tab table,
  detected tools with a rescan button, pending approvals with add and dismiss, the allow
  and deny lists, and a live log.

Attention routing:

- `focus_on_skip` selects a tab that needs you when you are looking elsewhere.
- A per-tab attention count, reset when the screen changes, written to `state.json` and
  exposed as `user.autopilot_badge` for the iTerm Profile Badge format.
- Cmd-Opt-J jumps to the next tab needing attention (`autopilot_focus_next`).
- A sound on destructive escalations (`sound_on_destructive`), with terminal-notifier used
  when present.

Per-tab overrides, CLI, and hotkeys:

- Answer-all, opting a tab into answering destructive prompts: per tab via Cmd-Opt-Shift-A
  or `autopilot all on|off`, or globally via `answer_destructive`. Such tabs get an extra
  title marker and a warning colour.
- CLI subcommands: `autopilot dry`, `autopilot rule`, `autopilot rescan`, `autopilot cc`.
- Hotkey functions Cmd-Opt-D (`autopilot_toggle_dry`) and Cmd-Opt-J
  (`autopilot_focus_next`).

Install, config, and tests:

- Opt-in hooks: `ITERM_AUTOPILOT_INSTALL_HOOK=1 ./install.sh` merges the hooks into
  `~/.claude/settings.json` without removing existing hooks; `uninstall.sh` removes them.
- New config keys: `cc_policy`, `preset`, `dry_run`, `cc_hook_enabled`,
  `sound_on_destructive`, `runaway_max_per_min`, `focus_on_skip`.
- `state.json` is rewritten each tick with per-tab and global state for the CLI, panel, and
  hooks.
- A pytest suite over `autopilot_core`, `panel`, and the hooks, with ruff linting and a
  GitHub Actions workflow on push and pull request.

## [0.1.0] - 2026-06-12

Initial release.

### Added

- Auto-answer daemon (`autopilot.py`) that watches armed iTerm2 tabs and presses the
  configured option on idle numbered prompts.
- Decision rules: binary-only (default), always-1, press-last.
- Per-tab arm and disarm three ways: a hotkey function, the shell CLI, and the status bar
  item.
- Status bar item with knobs for rule, idle, notify, and colours.
- Tab colours: green when armed, amber when paused, cleared on disarm.
- A read-only toolbelt dashboard served over localhost.
- Safety: destructive prompts are skipped, a contiguous 1..N block is required, per-tab
  cooldown, and a global pause and resume.
- Installer that auto-detects iTerm's Application Support folder and wires AutoLaunch.
- A kit for building a double-click .its archive.

### Fixed

- Prompt detection: iTerm returns NUL for styled or empty cells and a non-breaking space
  for padding; both are now normalised before matching (this was the main "nothing gets
  pressed" bug).
- Option counting now anchors on the last `1.` and scans downward, so a command preview
  shown above the options cannot corrupt the count.
- Toolbelt registration switched from a file URL (rejected by iTerm) to a localhost server.
