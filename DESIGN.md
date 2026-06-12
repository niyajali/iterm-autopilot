# Design — iterm-autopilot

**Date:** 2026-06-11

## Problem

Claude Code (and similar TUIs) pause on multiple-choice prompts that require a
keypress (1/2/3 or arrows+Enter). When running many parallel iTerm tabs, some are
routine and could safely auto-advance, while others need genuine human judgement.
We want to **auto-answer routine prompts in chosen tabs, on demand, without touching
the rest** — and toggle that per tab at any time.

## Approach chosen

A background **keystroke-injection daemon** over iTerm2's Python API. Rejected the
alternative (relaunching tabs with `AskUserQuestion` disabled) because it can't be
toggled mid-session — the explicit requirement is live, per-tab arm/disarm.

## Architecture

One shared piece of state ties everything together: the iTerm **session user-variable
`user.autopilot`** (`"on"`/`"off"`).

```
  ⌘⌥A hotkey  ── RPC ─────────┐
                              ├──▶  user.autopilot (per session)
  autopilot CLI ── OSC1337 ───┘            │  daemon reads
                                           ▼
                                  scan → detect → press
```

- **Hotkey:** iTerm "Invoke Script Function" → `autopilot_toggle(session_id)` RPC
  registered by the daemon → flips the variable + title marker.
- **CLI:** `autopilot on/off` prints an `OSC 1337 SetUserVar` escape that sets the same
  variable (works locally; SSH/tmux needs passthrough).
- **Daemon:** polls every `poll_seconds`; for each armed session reads the screen,
  detects idle + a `1..N` option block, applies the rule, injects keys.

### Components

| Unit | Responsibility | Depends on |
|---|---|---|
| `autopilot.py` | daemon: scan/detect/decide/act, RPC, marker, log, notify, state file | `iterm2`, config |
| `shell/autopilot.sh` | CLI: set var, pause flag, read state file for status/list/log | `state.json`, `ITERM_SESSION_ID` |
| `config.json` | tunables (idle, rule, cooldown, denylist, notify) | — |
| `state.json` | daemon→CLI mirror of armed tabs + global state | written each tick |
| `paused` (file) | global master switch shared daemon↔CLI | — |

### Decision flow (per armed session, per tick)

1. Hash screen text. If changed → record time, **not idle**, stop.
2. If within cooldown, or idle < `idle_seconds`, or this exact prompt already handled → stop.
3. Find a contiguous `1..N` option block; none → stop.
4. `decide(count, rule)`:
   - `binary-only` → `1` iff count==2, else None (escalate).
   - `always-1` → `1`; `press-last` → `count`.
5. If choice is None → mark handled, log `LEAVE`, stop.
6. If prompt text matches a destructive word → mark handled, log `SKIP`, notify, stop.
7. Else inject `send_format.format(n=choice)`, set cooldown, log `PRESS`, notify.

## Safety

- Unarmed tabs are never read for action.
- Contiguous-`1..N` requirement guards against false positives.
- Per-prompt dedupe (screen hash) + per-session cooldown prevent double-fire.
- Destructive binary prompts are escalated, not answered.
- Master `pause` freezes all action without disarming.
- Residual risk (documented): auto-answers happen unattended; keep judgement-heavy
  work in unarmed tabs.

## Defaults

`idle_seconds=8`, `poll_seconds=2`, `cooldown_seconds=20`, `rule=binary-only`,
`send_format="{n}\r"`, `notify=true`, destructive denylist of 12 words.

## Out of scope (YAGNI, v1)

Per-tab custom rules, auto-answering permission prompts vs questions differently,
free-text answers, arrow-key navigation prompts, Linux/non-iTerm terminals.

## v0.2 — Claude Code control plane

v0.2 turns the daemon into a **hands-off Claude Code control plane**: two layers, one
brain, both gated by the same per-tab arming (`user.autopilot`) via the shared
`state.json`.

- **Keystroke layer** (v0.1, unchanged) — still presses options on idle `1..N` pickers,
  including `AskUserQuestion` (which has no hook).
- **Semantic layer** (new) — a Claude Code **`PreToolUse` hook** auto-approves tool calls
  by real tool name + args (allow / deny / ask, deny wins), allowlist-first by default
  with auto-detected dev tools + per-project scripts; a **`PostToolUse` hook** records
  *learn-on-approve* candidates. When the hook is installed, the keystroke layer **defers**
  Claude permission prompts to it.

Supporting pieces: presets (`conservative`/`aggressive`/`yolo`), a runaway guard, global +
per-tab dry-run, an interactive nonce-protected toolbelt panel, attention routing
(focus-on-skip, a per-tab needs-attention badge, `⌘⌥J` jump-to-next), and opt-in hook
install (`ITERM_AUTOPILOT_INSTALL_HOOK=1`). The pure logic lives in stdlib-only
`autopilot_core.py` and is unit-tested.

The architecture above (per-tab arming, decision flow, safety floors) all still applies;
the semantic layer is an *additional* gate in front of Claude's own permission prompts,
not a replacement for it.

**Full design + rationale:**
[`docs/superpowers/specs/2026-06-12-claude-code-control-plane-design.md`](docs/superpowers/specs/2026-06-12-claude-code-control-plane-design.md)
(see §J attention, §L learn, plus presets/CLI/docs).
