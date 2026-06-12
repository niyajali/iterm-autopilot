# iterm-autopilot

A **hands-off Claude Code control plane** for iTerm2. Two layers, one brain — both gated
by the **same per-tab arming** (the `user.autopilot` session var) so they only ever act
in the tabs you explicitly arm. Tabs you leave alone keep waiting for a real human.

1. **Keystroke daemon** (v0.1) — scans armed tabs and presses the right option on idle
   `1. / 2. / …` pickers: Claude Code's `AskUserQuestion`, and similar non-Claude TUIs.
2. **Semantic Claude Code hook** (v0.2) — a `PreToolUse` hook that auto-approves Claude's
   tool calls by **real tool name + args** (allow / deny / ask) against an allowlist-first
   policy, plus a `PostToolUse` hook that records *learn-on-approve* candidates.

`AskUserQuestion` has no hook, so keystrokes stay its handler. When the hook is installed,
the keystroke layer **defers** Claude permission prompts to the hook and keeps answering
`AskUserQuestion` — no double-handling.

```
  ⌘⌥A hotkey ─┐
              ├─▶  session user-var  autopilot = on/off  ◀─ daemon reads this
  autopilot CLI┘                 │                          ◀─ hook reads this (via state.json)
                                 ▼
                       tab title shows 🤖 when armed
```

## What it does

- A background daemon (an iTerm2 AutoLaunch script) scans **armed** tabs.
- When an armed tab has been **idle** (screen unchanged) for `idle_seconds` **and**
  shows a clean `1. / 2. / …` option block, it applies your **rule**:
  - **`binary-only`** (default): press `1` on 2-option prompts; leave 3+ for you.
  - `always-1`: press `1` regardless of option count.
  - `press-last`: press the last option.
- **Destructive 2-option prompts are skipped** (left for you) — any prompt whose text
  contains `delete`, `remove`, `overwrite`, `force`, `push`, `reset`, … (configurable).
  - **Answer-all (⚡)** overrides that skip: turn it on **per tab** (⌘⌥⇧A / `autopilot all on`)
    or **globally** (`"answer_destructive": true`) and the tab will answer destructive
    prompts too. Such tabs show a ⚡ marker and turn **red** — a deliberate "this tab will
    press dangerous prompts" warning.

## Semantic Claude Code layer (v0.2)

The keystroke daemon can only *see a prompt and press a key*. The **`PreToolUse` hook**
goes one level deeper: it inspects each Claude Code tool call by **real tool name and
arguments** and returns `allow` / `deny` / `ask` against your policy — so routine calls
are approved (or blocked) before a prompt is ever rendered.

- **Allowlist-first by default.** A small curated allow-set, *plus* tools auto-detected
  on your `PATH` (`pnpm`/`yarn`/`npm`/`bun`/`cargo`/`gradle`/`mvn`/`go`/`git`/`docker` —
  **SAFE subcommands only**, never `publish`/`deploy`/`push`), *plus* per-project scripts
  read from `package.json` / `Cargo.toml` / `Makefile` / Gradle. **Deny always wins.**
- **Presets:** `conservative` | `aggressive` | `yolo` (yolo flips to *denylist-first*,
  sandbox-only — block the dangerous, allow the rest).
- **Learn-on-approve.** The **`PostToolUse` hook** records every approved call as a
  *candidate* in `learn.json`; the toolbelt panel lists them with **Add / Dismiss** so you
  can promote a pattern into the allow-set in one click.
- **Runaway guard.** Auto-approvals are capped per minute (`runaway_max_per_min`).
- **Dry-run.** With dry-run on, the hook and daemon log `WOULD-*` decisions without acting.
- **Same arming.** The hook reads the shared `state.json`, so a tab must be **armed** for
  any auto-approval to happen — exactly like the keystroke layer.

The hooks are **opt-in**: see [Install](#install) for `ITERM_AUTOPILOT_INSTALL_HOOK=1`.

## Features

| Feature | How |
|---|---|
| Arm/disarm any tab, live | `⌘⌥A` hotkey **or** `autopilot on` / `autopilot off` |
| Answer-all per tab (⚡) | `⌘⌥⇧A` hotkey **or** `autopilot all on` / `autopilot all off` — this tab answers destructive prompts too |
| Answer-all globally | `"answer_destructive": true` (or the status-bar checkbox) — applies to every armed tab |
| Semantic CC auto-approval | `PreToolUse` hook (opt-in) approves/denies/asks by tool name + args; `cc_hook_enabled` gates the daemon's deferral |
| Learn-on-approve | `PostToolUse` hook records candidates; the toolbelt panel adds/dismisses them |
| Presets | `conservative` \| `aggressive` \| `yolo` — one knob sets rule + posture |
| Per-tab dry-run (⚪) | `autopilot dry on` / `autopilot dry off` — decides but doesn't press |
| Per-tab rule override | `autopilot rule binary-only\|always-1\|press-last` (`''` to inherit global) |
| Tool rescan | `autopilot rescan` — re-detect project tools on the next tick |
| Attention routing | auto-switch to a tab that needs you (`focus_on_skip`); a per-tab needs-attention count exposed as `user.autopilot_badge` |
| Runaway guard | caps auto-approvals/min (`runaway_max_per_min`, default 30) |
| Sound on destructive | destructive escalations notify *with a sound* (`sound_on_destructive`) |
| Visual marker | armed tabs get a `🤖` title prefix; answer-all tabs add `⚡` and turn red |
| Master pause (panic button) | `autopilot pause` / `autopilot resume` — freezes all tabs, keeps them armed |
| Action log | every press/skip/defer appended to `~/.config/iterm-autopilot/actions.log` (`autopilot log`) |
| macOS notification | on each auto-answer and each destructive skip (`"notify": false` to disable) |
| Safety floors | never touches unarmed tabs · requires a contiguous `1..N` block · per-tab cooldown · deny-wins policy |

## Requirements

- **macOS** + **iTerm2** (uses the iTerm2 Python API).
- **iTerm2 Python API enabled**: Settings → General → Magic → ✅ *Enable Python API*
  (first run downloads iTerm's bundled Python runtime — accept the prompt).
- No third-party Python packages — the daemon uses only the bundled `iterm2` module + stdlib.
- `zsh` (the CLI installs into `~/.zshrc`).

## Install

**From a clone** (recommended for this machine):

```bash
cd /Users/skniyajali/Projects/iterm-autopilot
./install.sh
```

**One-liner** (after the repo is pushed):

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/niyajali/iterm-autopilot/main/install.sh)"
```

The installer auto-detects iTerm's active Application Support folder (handling a
relocated custom-prefs folder or a symlinked AppSupport such as
`~/.config/iterm2/AppSupport`), links the daemon into its `Scripts/AutoLaunch`, seeds
config, sources the CLI in `~/.zshrc`, and tells you if the Python API still needs
enabling. Then complete the remaining steps it prints:

1. **iTerm2 → Settings → General → Magic → ✅ Enable Python API.** The first time, iTerm
   downloads its bundled Python runtime — accept the prompt.
2. Add to `~/.zshrc` and restart your shell:
   ```bash
   source "/Users/skniyajali/Projects/iterm-autopilot/shell/autopilot.sh"
   ```
3. Bind the hotkey (below).
4. **Restart iTerm2** so the AutoLaunch daemon starts.

### Enable the Claude Code hooks (opt-in)

The semantic `PreToolUse` / `PostToolUse` hooks are **not installed by default** — the
installer never touches your Claude Code config unasked. To merge them into
`~/.claude/settings.json`, re-run the installer with the env flag:

```bash
ITERM_AUTOPILOT_INSTALL_HOOK=1 ./install.sh
```

The merge is **idempotent** and **never clobbers** existing hooks (it appends ours).
`./uninstall.sh` removes them again. The hooks only auto-approve in **armed** tabs and
respect dry-run; set `"cc_hook_enabled": true` in config so the keystroke layer **defers**
Claude permission prompts to the hook (otherwise the daemon keeps handling them itself).

### Hotkey (⌘⌥A)

iTerm2 → **Settings → Keys → Key Bindings → `+`**

- **Keyboard Shortcut:** ⌘⌥A
- **Action:** `Invoke Script Function`
- **Function call:** `autopilot_toggle(session_id: id)`

Now ⌘⌥A toggles the focused tab. (The function is registered by the running daemon, so
the daemon must be loaded first — restart iTerm after install.)

### Answer-all hotkey (⌘⌥⇧A, optional)

Bind a second shortcut the same way to toggle the per-tab **answer-all** override:

- **Keyboard Shortcut:** ⌘⌥⇧A
- **Action:** `Invoke Script Function`
- **Function call:** `autopilot_toggle_all(session_id: id)`

A tab with answer-all on (⚡, red) answers destructive prompts too — use it on tabs where
you trust the agent to proceed unattended.

### More hotkeys (⌘⌥D, ⌘⌥J, optional)

Bind these the same way — both RPCs are registered by the running daemon:

| Shortcut | Function call | Effect |
|---|---|---|
| ⌘⌥D | `autopilot_toggle_dry(session_id: id)` | toggle per-tab **dry-run** (decide but don't press) |
| ⌘⌥J | `autopilot_focus_next(session_id: id)` | **jump to the next tab needing attention** |

## Usage

```bash
autopilot on              # arm this tab
autopilot off             # disarm this tab
autopilot all on          # this tab also answers DESTRUCTIVE prompts (⚡) — or ⌘⌥⇧A
autopilot all off         # back to skipping destructive prompts
autopilot dry on          # per-tab dry-run: decide but don't press (⚪) — or ⌘⌥D
autopilot dry off
autopilot rule always-1   # per-tab rule override (binary-only|always-1|press-last|'')
autopilot rescan          # re-detect project tools on the daemon's next tick
autopilot cc              # show Claude Code hook integration status
autopilot status          # this tab + global state
autopilot list            # all armed tabs
autopilot pause           # freeze everything (panic), keeps tabs armed
autopilot resume
autopilot log 30          # last 30 actions
```

…or just press **⌘⌥A** in any tab. Hotkey map: **⌘⌥A** arm · **⌘⌥⇧A** answer-all ·
**⌘⌥D** dry-run · **⌘⌥J** jump to next tab needing attention.

## Visual + settings surfaces

Three optional surfaces, all driven by the same daemon. Each is registered
defensively — if iTerm rejects one, the core auto-answer loop keeps running and the
reason is logged to **Scripts → Manage → Console**.

### Tab colors
Armed tabs turn **green**, paused tabs **amber**, and the color clears on disarm.
This is the real per-tab visual signal (iTerm has no script-settable image icons).
Colors come from `armed_color` / `paused_color` in config; disable with
`"tab_colors": false`.

### Status bar component (the in-iTerm settings UI)
A `🤖 Autopilot` status-bar item that:
- **shows this tab's state** — `🤖 ON` / `· off` / `⏸ paused`,
- **click toggles** arming for the tab (a third toggle, alongside ⌘⌥A and the CLI),
- exposes **knobs** that act as a settings panel inside iTerm's own *Configure
  Component* dialog: **rule**, **idle seconds**, **notify**, **answer destructive
  (all tabs)**, **armed/paused colors**.
  Changing a knob writes back to `config.json`, so it drives the daemon live.

Enable it once: **Settings → Profiles → Session → Status Bar Enabled →
Configure Status Bar**, drag **Autopilot** into the bar, then **Configure Component**
to see the knobs.

> Note: knob values are global defaults (per-component), not per-tab — per-tab arm/disarm
> stays on the hotkey / CLI / status-bar click. iTerm's Settings *window* itself can't be
> extended by scripts; the status-bar knob dialog is the supported settings surface.

### Toolbelt settings panel (interactive)
**View → Toolbelt → Autopilot** shows a live HTML panel served by a localhost server.
Its POSTs are **nonce-protected** (a per-session token embedded in the page), so only the
panel iTerm rendered can drive the daemon. It exposes:

- **Global settings** — dry-run, notify, sound, runaway cap, focus-on-skip.
- **Presets** — one click for `conservative` / `aggressive` / `yolo`.
- **Per-tab table** — arm / answer-all / dry-run state for every session.
- **Detected tools + Rescan** — what was auto-detected, with a **Rescan** button.
- **Pending approvals** — *learn-on-approve* candidates from the `PostToolUse` hook, each
  with **Add** (promote into the allow-set) / **Dismiss**.
- **CC allow / deny editors** — edit the Claude Code policy patterns inline.
- **Live log** — the action log, refreshing in place.

## Configuration

Edit `~/.config/iterm-autopilot/config.json` (restart iTerm to reload):

| Key | Default | Meaning |
|---|---|---|
| `idle_seconds` | `8` | screen must be unchanged this long before acting |
| `poll_seconds` | `2` | how often armed tabs are scanned |
| `cooldown_seconds` | `20` | min gap between actions on one tab |
| `rule` | `binary-only` | `binary-only` \| `always-1` \| `press-last` |
| `send_format` | `"{n}\r"` | keys sent for option *n* (digit + Enter) |
| `marker` | `🤖` | armed-tab title prefix |
| `all_marker` | `⚡` | title marker added when a tab also answers destructive prompts |
| `notify` | `true` | macOS notifications |
| `answer_destructive` | `false` | global: armed tabs answer destructive prompts too (per-tab ⌘⌥⇧A overrides) |
| `answer_all_color` | `#c2502f` | tab color for answer-all tabs (red warning) |
| `destructive_words` | see file | prompts containing any of these are skipped unless answer-all is on |
| `focus_on_skip` | `true` | auto-select a tab when it needs you and you're looking elsewhere |
| **Claude Code control plane (v0.2):** | | |
| `preset` | `conservative` | `conservative` \| `aggressive` \| `yolo` — sets rule + posture |
| `cc_policy` | see file | `{posture, allow[], deny[], ask[]}` — semantic tool policy (deny wins) |
| `cc_hook_enabled` | `false` | when true, the daemon **defers** Claude permission prompts to the hook |
| `dry_run` | `false` | global dry-run — log `WOULD-*` decisions without acting |
| `sound_on_destructive` | `true` | destructive escalations notify *with a sound* |
| `runaway_max_per_min` | `30` | cap on auto-approvals per minute (runaway guard) |

### Tuning `send_format`

`"{n}\r"` types the option number then Enter — correct for most pickers. If your prompt
selects on Enter alone, try `"\r"`; if it needs arrow navigation, that's not supported in
v1. Test on one tab before trusting it broadly.

## How it stays safe

- Only **armed** tabs are ever touched — everything else is invisible to the daemon.
- A prompt must render a **contiguous `1..N`** option block, so stray numbers in output
  don't trigger it.
- Each prompt is handled **once** (deduped by screen hash) and a **cooldown** prevents
  rapid re-fire.
- **Destructive** prompts are escalated to you, not answered — **unless** you opt a tab
  into answer-all (⚡/red), which is explicit and per-tab by design.
- Honest caveat: any auto-answer can occasionally make a wrong call without you watching.
  Keep work that genuinely needs your judgment in **unarmed** tabs.

## Distribute as a `.its` plugin (optional)

The install above is the idiomatic iTerm2 plugin pattern (AutoLaunch + `install.sh`,
exactly how plugins like Serenade ship). If you'd rather hand someone a
**double-click installable** archive that bundles its own Python, see
[`plugin/README.md`](plugin/README.md) — it walks through scaffolding a
full-environment script in iTerm, syncing this daemon in with
`plugin/sync-to-iterm.sh`, and using iTerm's **Export…** to produce `autopilot.its`.

## Troubleshooting

Open **Scripts → Manage → Console** (select `autopilot`) and check
`~/.config/iterm-autopilot/actions.log`.

| Symptom | Cause / fix |
|---|---|
| Nothing happens at all | Daemon not running — Console should show `daemon started`. Reload via **Console → Restart (↻)** or restart iTerm. The Python runtime must be downloaded (Scripts → Manage → New Python Script triggers it). |
| Edited a `.py` but no change | Code changes need a **daemon reload**; only `config.json` edits apply live (the daemon reloads config each tick). |
| Armed (🤖) but never presses | Set `"debug": true` in `config.json` and reproduce — the log dumps what it sees. Common causes: the prompt has **3+ options** (`binary-only` leaves those — switch `rule` to `always-1`), or the prompt text matched a **destructive word** (logged as `SKIP-destructive` — turn on answer-all with ⌘⌥⇧A / `autopilot all on` to answer those too). |
| Types the number but doesn't confirm | Tune `send_format`: `"{n}\r"` (digit+Enter, default) vs `"\r"` (Enter only). |
| Too slow / too fast | Adjust `idle_seconds` (wait after the screen settles) and `poll_seconds`. |
| Status bar / toolbelt missing | Non-fatal registration — check the log for `… register failed`. Status bar must be dragged in via *Configure Status Bar*; toolbelt via View → Toolbelt. |
| Hook never auto-approves | Install it: `ITERM_AUTOPILOT_INSTALL_HOOK=1 ./install.sh`. The tab must be **armed** and not in dry-run; deny patterns win over allow; check `autopilot cc` and the action log. |
| Claude still asks even with hook | Set `"cc_hook_enabled": true` so the keystroke layer **defers** to the hook (`DEFER-cc` in the log) instead of double-handling. `AskUserQuestion` is intentionally still answered by keystrokes (no hook exists for it). |
| Tab pulled focus unexpectedly | That's `focus_on_skip` jumping you to a tab that needs attention — set `"focus_on_skip": false` to disable, or use ⌘⌥J on demand instead. |
| Want a badge count | iTerm Profile → **Badge** format `\(user.autopilot_badge)` shows the per-tab needs-attention count. |

## Uninstall

```bash
./uninstall.sh
```

## Files

```
autopilot.py          the daemon (iTerm2 Python API) — single source of truth
autopilot_core.py     pure, stdlib-only logic: policy match, tool detection, presets,
                      learn keys, runaway guard, config validation (unit-tested)
panel.py              the toolbelt settings panel (localhost server, nonce-protected)
hooks/cc_autopilot.py Claude Code PreToolUse hook — semantic allow/deny/ask
hooks/cc_learn.py     Claude Code PostToolUse hook — learn-on-approve candidates
shell/autopilot.sh    the `autopilot` CLI (sourced from ~/.zshrc)
tests/                pytest suite over autopilot_core + panel + hooks
config.example.json   seed config (copied to ~/.config/iterm-autopilot/config.json)
install.sh            curl-installable linker / setup (ITERM_AUTOPILOT_INSTALL_HOOK=1 adds hooks)
uninstall.sh          remove daemon link + CLI line (and hooks, if installed)
plugin/               full-environment .its kit (sync-to-iterm.sh + README)
DESIGN.md             the design spec
CHANGELOG.md          version history
LICENSE               MIT
```
