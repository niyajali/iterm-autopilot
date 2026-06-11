# iterm-autopilot

Auto-answer idle multiple-choice prompts (Claude Code permission / `AskUserQuestion`
pickers, and similar TUIs) **only in the iTerm2 tabs you explicitly arm**. Tabs you
leave alone keep waiting for a real human.

```
  ⌘⌥A hotkey ─┐
              ├─▶  session user-var  autopilot = on/off  ◀─ daemon reads this
  autopilot CLI┘                 │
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

## Features

| Feature | How |
|---|---|
| Arm/disarm any tab, live | `⌘⌥A` hotkey **or** `autopilot on` / `autopilot off` |
| Answer-all per tab (⚡) | `⌘⌥⇧A` hotkey **or** `autopilot all on` / `autopilot all off` — this tab answers destructive prompts too |
| Answer-all globally | `"answer_destructive": true` (or the status-bar checkbox) — applies to every armed tab |
| Visual marker | armed tabs get a `🤖` title prefix; answer-all tabs add `⚡` and turn red |
| Master pause (panic button) | `autopilot pause` / `autopilot resume` — freezes all tabs, keeps them armed |
| Action log | every press/skip appended to `~/.config/iterm-autopilot/actions.log` (`autopilot log`) |
| macOS notification | on each auto-answer and each destructive skip (`"notify": false` to disable) |
| Safety floors | never touches unarmed tabs · requires a contiguous `1..N` block · per-tab cooldown |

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

## Usage

```bash
autopilot on        # arm this tab
autopilot off       # disarm this tab
autopilot all on    # this tab also answers DESTRUCTIVE prompts (⚡) — or ⌘⌥⇧A
autopilot all off   # back to skipping destructive prompts
autopilot status    # this tab + global state
autopilot list      # all armed tabs
autopilot pause     # freeze everything (panic), keeps tabs armed
autopilot resume
autopilot log 30    # last 30 actions
```

…or just press **⌘⌥A** in any tab.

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

### Toolbelt dashboard (read-only)
**View → Toolbelt → Autopilot** shows a live HTML panel: armed tabs, recent actions,
and global state, refreshing every 2s. Actions (pause/toggle) stay on the CLI/hotkey —
the webview is display-only in v1.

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

## Uninstall

```bash
./uninstall.sh
```

## Files

```
autopilot.py          the daemon (iTerm2 Python API) — single source of truth
shell/autopilot.sh    the `autopilot` CLI (sourced from ~/.zshrc)
config.example.json   seed config (copied to ~/.config/iterm-autopilot/config.json)
install.sh            curl-installable linker / setup (basic AutoLaunch path)
uninstall.sh          remove daemon link + CLI line
plugin/               full-environment .its kit (sync-to-iterm.sh + README)
DESIGN.md             the design spec
CHANGELOG.md          version history
LICENSE               MIT
```
