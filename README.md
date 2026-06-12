# iterm-autopilot

Auto-answers routine prompts in the iTerm2 tabs you arm, and leaves the rest for you.

It works in two layers, both gated by the same per-tab switch (the `user.autopilot`
session variable):

- A keystroke daemon watches armed tabs and presses the right option on idle numbered
  prompts (Claude Code's AskUserQuestion and similar terminal menus).
- An optional Claude Code PreToolUse hook approves or denies tool calls by their real
  name and arguments, before a prompt is shown. A companion PostToolUse hook records the
  approvals you make by hand so you can add them to the allow list later.

A tab is only ever touched once you arm it. AskUserQuestion has no hook, so the keystroke
layer keeps handling it; when the hook is enabled, the keystroke layer leaves Claude's
permission prompts to the hook instead of pressing keys itself.

## How the keystroke layer works

The daemon runs as an iTerm2 AutoLaunch script. For each armed tab, when the screen has
been unchanged for `idle_seconds` and shows a numbered option block (1, 2, 3, ...), it
applies the configured rule:

- `binary-only` (default): press 1 on two-option prompts; leave anything with three or
  more options for you.
- `always-1`: press 1 regardless of option count.
- `press-last`: press the last option.

Prompts whose text contains a destructive word (delete, remove, push, reset, and so on)
are left for you. You can override this for a single tab or globally ("answer-all"); such
a tab will answer those prompts too and is marked and coloured as a warning.

## The Claude Code hook layer

The keystroke layer can only see a prompt and press a key. The PreToolUse hook reads the
actual tool call, so it can decide on the command itself:

- Allowlist-first by default: a call is approved only if it matches the allow list;
  anything else falls through to Claude's normal prompt. Deny rules always win.
- The allow list combines a small curated set, dev tools found on your PATH (pnpm, yarn,
  npm, bun, cargo, gradle, mvn, go, git, docker; safe subcommands only, never publish,
  deploy, or push), and scripts declared in the project (package.json, Cargo.toml,
  Makefile, Gradle).
- Presets pick a starting policy: `conservative`, `aggressive`, or `yolo` (yolo allows
  everything except the deny list and is meant for sandboxes only).
- Dry-run logs what it would do without acting.
- A runaway guard caps approvals per minute.
- The hook reads the same state file as the daemon, so it only acts in armed tabs.

The hooks are opt-in and are not installed unless you ask (see Install).

## Requirements

- macOS and iTerm2, with the iTerm2 Python API enabled (Settings > General > Magic >
  Enable Python API). The first run downloads iTerm's bundled Python.
- No third-party Python packages; the daemon uses the bundled iterm2 module and the
  standard library.
- zsh (the CLI is sourced from ~/.zshrc).

## Install

From a clone:

    ./install.sh

The installer links the daemon into iTerm's Scripts/AutoLaunch, seeds the config, and
sources the CLI in ~/.zshrc. Then:

1. Enable the Python API (Settings > General > Magic > Enable Python API) and accept the
   runtime download.
2. Source the CLI and restart your shell:

       source "<repo>/shell/autopilot.sh"

3. Bind the hotkeys (below).
4. Restart iTerm2 so the daemon loads.

### Enabling the Claude Code hooks

The hooks are not installed by default. To merge them into `~/.claude/settings.json`,
re-run the installer with the flag:

    ITERM_AUTOPILOT_INSTALL_HOOK=1 ./install.sh

The merge is idempotent and does not remove existing hooks; `uninstall.sh` removes them
again. Set `cc_hook_enabled` to true in the config so the keystroke layer defers Claude's
permission prompts to the hook instead of handling them itself.

### Hotkeys

In iTerm2, Settings > Keys > Key Bindings, add a binding with Action "Invoke Script
Function". The functions are registered by the running daemon, so restart iTerm after
installing.

| Shortcut | Function call | Effect |
|---|---|---|
| Cmd-Opt-A | `autopilot_toggle(session_id: id)` | arm or disarm this tab |
| Cmd-Opt-Shift-A | `autopilot_toggle_all(session_id: id)` | toggle answer-all for this tab |
| Cmd-Opt-D | `autopilot_toggle_dry(session_id: id)` | toggle dry-run for this tab |
| Cmd-Opt-J | `autopilot_focus_next(session_id: id)` | jump to the next tab needing attention |

## Usage

    autopilot on             arm this tab
    autopilot off            disarm this tab
    autopilot all on|off     also answer destructive prompts in this tab
    autopilot dry on|off     dry-run: decide but do not press
    autopilot rule <name>    per-tab rule override (binary-only|always-1|press-last; '' to inherit)
    autopilot rescan         re-detect project tools on the next tick
    autopilot cc             show Claude Code hook status
    autopilot status         this tab and global state
    autopilot list           all armed tabs
    autopilot pause|resume   freeze or unfreeze all tabs without disarming
    autopilot log [N]        last N actions (default 20)

## Settings surfaces

- Tab colours: armed tabs turn green, paused tabs amber, and the colour clears on disarm
  (`armed_color`, `paused_color`; set `tab_colors` to false to disable).
- Status bar item: shows the tab's state, clicking it toggles arming, and its knobs edit
  rule, idle seconds, notify, answer-destructive, and the colours. Add it via Settings >
  Profiles > Session > Status Bar Enabled > Configure Status Bar.
- Toolbelt panel (View > Toolbelt > Autopilot): a small panel served on localhost. Its
  POST requests carry a per-session token. It shows global settings, presets, a per-tab
  table, detected tools with a rescan button, pending learn candidates with add and
  dismiss, the allow and deny lists, and the action log.

## Configuration

Edit `~/.config/iterm-autopilot/config.json` (restart iTerm to reload):

| Key | Default | Meaning |
|---|---|---|
| `idle_seconds` | 8 | screen must be unchanged this long before acting |
| `poll_seconds` | 2 | how often armed tabs are scanned |
| `cooldown_seconds` | 20 | minimum gap between actions on one tab |
| `rule` | binary-only | binary-only, always-1, or press-last |
| `send_format` | `{n}\r` | keys sent for option n (digit then Enter) |
| `marker` | (set) | title prefix on armed tabs |
| `all_marker` | (set) | extra title marker on answer-all tabs |
| `notify` | true | macOS notifications |
| `answer_destructive` | false | armed tabs answer destructive prompts too |
| `focus_on_skip` | true | select a tab when it needs you and you are elsewhere |
| `destructive_words` | (list) | prompts containing any of these are left for you |
| `preset` | conservative | conservative, aggressive, or yolo |
| `cc_policy` | (object) | `{posture, allow, deny, ask}`; deny always wins |
| `cc_hook_enabled` | false | the daemon defers Claude permission prompts to the hook |
| `dry_run` | false | log decisions without acting |
| `sound_on_destructive` | true | add a sound when a destructive prompt is escalated |
| `runaway_max_per_min` | 30 | cap on hook approvals per minute |

`send_format` of `{n}\r` types the option number then Enter, which is correct for most
menus. If a prompt selects on Enter alone, use `\r`. Arrow-key menus are not supported.

## Safety

- Only armed tabs are read or acted on.
- A prompt must show a contiguous 1..N block, so stray numbers in output do not trigger it.
- Each prompt is handled once, and a cooldown prevents rapid re-firing.
- Destructive prompts are left for you unless you turn on answer-all for that tab.
- In the hook policy, deny rules always win; secrets and SSH keys are denied by default,
  and auto-detected tools never include publish, deploy, or push.
- Auto-answering is unattended and can occasionally make a wrong call. Keep work that
  needs your judgement in unarmed tabs.

## Troubleshooting

The daemon logs to `~/.config/iterm-autopilot/actions.log` and to the Console (Scripts >
Manage > Console, select `autopilot`).

| Symptom | Cause and fix |
|---|---|
| Nothing happens | The daemon is not running. The Console should show `daemon started`; restart iTerm or reload from the Console. The Python runtime must be downloaded first. |
| Edited a `.py` but nothing changed | Code changes need a daemon reload. Only `config.json` is reloaded live each tick. |
| Armed but never presses | Set `debug` to true and reproduce; the log shows what it sees. Common causes: three or more options under `binary-only` (use `always-1`), or a destructive word match (logged as SKIP-destructive). |
| The hook never approves | Install it with `ITERM_AUTOPILOT_INSTALL_HOOK=1 ./install.sh`. The tab must be armed and not in dry-run; deny wins over allow. Check `autopilot cc` and the log. |
| Claude still asks with the hook on | Set `cc_hook_enabled` to true so the keystroke layer defers to the hook (logged as DEFER-cc). AskUserQuestion is answered by keystrokes by design. |
| A tab pulled focus | That is `focus_on_skip`; set it to false, or use Cmd-Opt-J on demand instead. |
| Badge count | Set the iTerm Profile Badge format to `\(user.autopilot_badge)` to show the per-tab attention count. |

## Files

    autopilot.py           the daemon (iTerm2 Python API)
    autopilot_core.py      pure, standard-library logic: policy matching, tool detection,
                           presets, learn keys, runaway guard, config validation (tested)
    panel.py               the toolbelt settings panel (localhost server, token-gated)
    hooks/cc_autopilot.py  Claude Code PreToolUse hook (allow, deny, ask)
    hooks/cc_learn.py      Claude Code PostToolUse hook (learn-on-approve)
    shell/autopilot.sh     the autopilot CLI (sourced from ~/.zshrc)
    tests/                 pytest suite over autopilot_core, panel, and the hooks
    config.example.json    seed config
    install.sh             installer (ITERM_AUTOPILOT_INSTALL_HOOK=1 also adds the hooks)
    uninstall.sh           remove the daemon link, the CLI line, and the hooks
    plugin/                kit for building a double-click .its archive
    DESIGN.md              design notes
    CHANGELOG.md           version history

## Uninstall

    ./uninstall.sh

## License

MIT.
