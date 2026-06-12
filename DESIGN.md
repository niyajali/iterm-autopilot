# Design notes

## Problem

Claude Code and similar terminal tools pause on multiple-choice prompts that need a
keypress. When you run many iTerm tabs at once, some prompts are routine and could
advance on their own, while others need a real decision. The goal is to auto-answer the
routine prompts in chosen tabs, on demand, without touching the rest, and to be able to
turn that on or off per tab at any time.

## Approach

A background daemon over iTerm2's Python API that injects keystrokes. The alternative,
relaunching tabs with AskUserQuestion disabled, was rejected because it cannot be toggled
mid-session, and live per-tab control is the main requirement.

## Architecture (v0.1)

Everything keys off one piece of shared state: the iTerm session variable
`user.autopilot`, set to "on" or "off".

- Hotkey: an "Invoke Script Function" binding calls the `autopilot_toggle` function that
  the daemon registers, which flips the variable and the title marker.
- CLI: `autopilot on` and `autopilot off` print an OSC 1337 escape that sets the same
  variable. This works locally; SSH and tmux need escape passthrough.
- Daemon: polls every `poll_seconds`; for each armed session it reads the screen, looks
  for an idle 1..N option block, applies the rule, and injects the keys.

Components:

| File | Responsibility |
|---|---|
| `autopilot.py` | daemon: scan, detect, decide, act, RPCs, markers, log, notify, state file, panel server |
| `autopilot_core.py` | pure standard-library logic (tested independently of iTerm) |
| `shell/autopilot.sh` | CLI: set variables, pause, read the state file |
| `config.json` | tunables |
| `state.json` | written each tick; read by the CLI, panel, and hooks |
| `paused` (file) | global freeze switch shared by the daemon and CLI |

Decision flow, per armed session per tick:

1. Hash the screen text. If it changed, record the time and stop (not idle yet).
2. Stop if within cooldown, if idle for less than `idle_seconds`, or if this exact prompt
   was already handled.
3. Find a contiguous 1..N option block; if there is none, stop.
4. Apply the rule: binary-only presses 1 only when there are two options; always-1
   presses 1; press-last presses the last option.
5. If the rule declines, mark handled, log LEAVE, and stop.
6. If the prompt text matches a destructive word, mark handled, log SKIP, notify, stop.
7. Otherwise inject the keys, set the cooldown, log PRESS, and notify.

Safety: unarmed tabs are never read for action; the contiguous 1..N requirement guards
against false positives; per-prompt deduplication and a per-session cooldown prevent
double-firing; destructive prompts are escalated rather than answered; pause freezes all
action without disarming.

## v0.2: the Claude Code hook layer

v0.2 adds a second layer next to the keystroke daemon. Both are gated by the same per-tab
arming and share `state.json`.

- The keystroke layer is unchanged. It still presses options on idle numbered menus,
  including AskUserQuestion, which has no hook.
- The semantic layer is a Claude Code PreToolUse hook that approves tool calls by their
  real name and arguments (allow, deny, or ask; deny wins). It is allowlist-first, with
  the allow list extended by tools detected on PATH and by per-project scripts. A
  PostToolUse hook records the approvals you make by hand as learn candidates.

When the hook is installed, the keystroke layer defers Claude's permission prompts to the
hook rather than pressing keys, so the two layers never act on the same prompt.

Supporting pieces: presets (conservative, aggressive, yolo), a runaway guard, global and
per-tab dry-run, an interactive token-gated toolbelt panel, attention routing
(focus-on-skip, a per-tab attention badge, Cmd-Opt-J to jump to the next), and opt-in hook
installation. The pure logic lives in `autopilot_core.py` and is unit-tested.

The semantic layer is an extra gate in front of Claude's own permission prompts, not a
replacement for them; the v0.1 architecture and safety rules still apply.

Full design and rationale:
[docs/superpowers/specs/2026-06-12-claude-code-control-plane-design.md](docs/superpowers/specs/2026-06-12-claude-code-control-plane-design.md)

## Out of scope

Free-text answers, arrow-key navigation menus, and terminals other than iTerm2.
