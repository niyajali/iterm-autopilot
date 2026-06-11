# Changelog

All notable changes to this project are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/); versions use [SemVer](https://semver.org/).

## [Unreleased]

### Added
- **Answer-all override (⚡)** — opt a tab into answering *destructive* prompts too,
  bypassing the `destructive_words` skip:
  - **Per tab:** `⌘⌥⇧A` hotkey (`autopilot_toggle_all` RPC, toggles the new
    `user.autopilot_all` session var) or `autopilot all on` / `autopilot all off` CLI.
  - **Globally:** `"answer_destructive": true` in config, or the new status-bar checkbox.
  - Effective state = per-tab override **or** (armed **and** global flag).
- **Visual signal** — answer-all tabs get a `⚡` title marker (`all_marker`) and turn red
  (`answer_all_color`, default `#c2502f`); shown in the status bar, toolbelt dashboard,
  and `autopilot status` / `autopilot list`.
- Action log now distinguishes destructive auto-answers as `PRESS⚡` and notifies with
  "(destructive!)".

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
