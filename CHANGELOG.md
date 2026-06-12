# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/); versions use [SemVer](https://semver.org/).

## [0.2.0] — Unreleased

The **hands-off Claude Code control plane**: two layers (keystroke daemon + semantic
Claude Code hook) sharing one brain, gated by the same per-tab arming.

### Added

#### Semantic Claude Code layer
- **`PreToolUse` hook** (`hooks/cc_autopilot.py`) — auto-approves Claude Code tool calls
  by **real tool name + args**, returning `allow` / `deny` / `ask`. Reads the shared
  `state.json`, so it only acts in **armed** tabs and respects dry-run.
- **`PostToolUse` hook** (`hooks/cc_learn.py`) — *learn-on-approve*: records each approved
  call as a candidate in `learn.json` for one-click promotion in the panel.
- **Allowlist-first policy** with `match_policy` (deny always wins). The allow-set merges a
  curated base, **auto-detected dev tools** on `PATH` (`pnpm`/`yarn`/`npm`/`bun`/`cargo`/
  `gradle`/`mvn`/`go`/`git`/`docker` — SAFE subcommands only, never publish/deploy/push),
  and **per-project scripts** (`package.json` / `Cargo.toml` / `Makefile` / Gradle).
- **Presets** — `conservative` | `aggressive` | `yolo` (yolo = denylist-first,
  sandbox-only) via `apply_preset` / `preset` config key.
- **Layer coordination** — when `cc_hook_enabled` is on, the keystroke layer **defers**
  Claude permission prompts to the hook (`looks_like_cc_permission`, logged `DEFER-cc`)
  while still answering `AskUserQuestion`.
- **Runaway guard** — `is_runaway` / `prune_recent` cap auto-approvals per minute
  (`runaway_max_per_min`, default 30).
- **Dry-run** — `dry_run` (global) + per-tab `user.autopilot_dryrun`; logs `WOULD-*`
  without acting.

#### Interactive settings panel
- **Toolbelt panel** (`panel.py`) upgraded from read-only to interactive: a localhost
  server with **nonce-protected** POSTs. Surfaces global settings, presets, a per-tab
  table, detected tools + **Rescan**, **Pending approvals** (Add/Dismiss learn
  candidates), CC allow/deny editors, and a live log.

#### Attention routing
- **Focus-on-skip** (`focus_on_skip`, `should_focus`) — auto-select a tab that needs you
  when you're looking elsewhere.
- **Per-tab needs-attention count** — incremented on each escalation (LEAVE /
  SKIP-destructive / DEFER-cc), reset when the screen changes; written to
  `state.json` (`needs_attention`) and exposed as `user.autopilot_badge` for the iTerm
  Profile **Badge** format `\(user.autopilot_badge)`.
- **`⌘⌥J` jump-to-next-attention** (`autopilot_focus_next` RPC).
- **Sound on destructive** — `sound_on_destructive` (default true) adds a sound to the
  notification when a destructive prompt is escalated/answered.

#### Per-tab overrides, CLI & hotkeys
- **Answer-all override (⚡)** — opt a tab into answering *destructive* prompts too,
  bypassing the `destructive_words` skip:
  - **Per tab:** `⌘⌥⇧A` hotkey (`autopilot_toggle_all` RPC, toggles `user.autopilot_all`)
    or `autopilot all on` / `autopilot all off` CLI.
  - **Globally:** `"answer_destructive": true` in config, or the status-bar checkbox.
  - Effective state = per-tab override **or** (armed **and** global flag).
  - Answer-all tabs get a `⚡` title marker (`all_marker`) and turn red (`answer_all_color`,
    default `#c2502f`); action log distinguishes destructive auto-answers as `PRESS⚡`.
- **New CLI subcommands** — `autopilot dry on|off`, `autopilot rule <name>`,
  `autopilot rescan`, `autopilot cc`.
- **New hotkey RPCs** — `⌘⌥D` (`autopilot_toggle_dry`) and `⌘⌥J`
  (`autopilot_focus_next`), registered by the daemon.
- **Rescan trigger** — `autopilot rescan` drops a `rescan` file the daemon picks up on its
  next tick to re-run tool detection.

#### Install, config, tests
- **Opt-in hooks** — `ITERM_AUTOPILOT_INSTALL_HOOK=1 ./install.sh` merges the
  `PreToolUse`/`PostToolUse` hooks into `~/.claude/settings.json` (idempotent, never
  clobbers); `uninstall.sh` removes them.
- **New config keys** — `cc_policy`, `preset`, `dry_run`, `cc_hook_enabled`,
  `sound_on_destructive`, `runaway_max_per_min`, `focus_on_skip`.
- **`state.json` v2** — written each tick with per-tab + global state for the CLI, panel,
  and hooks.
- **Tests + CI** — pytest suite over `autopilot_core` + `panel` + hooks; ruff lint; a
  GitHub Actions workflow runs both on push/PR.

## [0.1.0] — 2026-06-12

Initial release.

### Added
- **Auto-answer daemon** (`autopilot.py`) — watches *armed* iTerm2 tabs and presses
  the configured option on idle multiple-choice prompts (Claude Code permission /
  `AskUserQuestion` pickers and similar TUIs).
- **Decision rules** — `binary-only` (default: press `1` on 2-option prompts, leave 3+),
  `always-1`, `press-last`.
- **Per-tab arm/disarm, three ways** — `⌘⌥A` hotkey (RPC), `autopilot` shell CLI, and
  clicking the status-bar component.
- **Status bar component** with knobs (rule / idle / notify / armed+paused colors) — a
  settings surface inside iTerm's *Configure Component* dialog; live per-tab state.
- **Tab colors** — armed tabs turn green, paused amber, cleared on disarm.
- **Toolbelt dashboard** — read-only HTML panel (armed tabs + recent actions), served
  over a localhost http server.
- **Safety** — destructive 2-option prompts (`delete`/`push`/`rm`/`reset`/…) are skipped;
  contiguous-`1..N` block required; per-tab cooldown; global `pause`/`resume`.
- **Installer** (`install.sh`) — curl-installable, auto-detects iTerm's active Application
  Support folder (custom-prefs relocation + symlinked AppSupport), AutoLaunch wiring.
- **Full-env `.its` plugin kit** (`plugin/`) for building a double-click-installable
  archive.
- Docs: `README.md`, `DESIGN.md`, `plugin/README.md`, `LICENSE`.

### Fixed
- **Prompt detection** — iTerm returns NUL (`\x00`) for styled/empty prompt-box cells and
  `\xa0` for padding; these are now normalized to spaces before matching (was the core
  "nothing gets pressed" bug).
- **Option counting** — detector now anchors on the last `1.` and scans downward, so a
  bash command preview shown above the options can't corrupt the count.
- **Toolbelt registration** — switched the webview URL from `file://` (rejected with
  `REQUEST_MALFORMED`) to a localhost `http://` server.
