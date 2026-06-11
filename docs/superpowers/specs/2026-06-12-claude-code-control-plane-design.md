# Design — iterm-autopilot v0.2: hands-off Claude Code control plane

**Date:** 2026-06-12
**Branch:** `feature/answer-all-and-enhancements`
**Status:** approved design, pre-implementation

## Problem

v0.1 auto-answers idle TUI prompts in armed iTerm2 tabs by **screen-scraping the
terminal and injecting keystrokes**. This is model-agnostic but *blind*: it presses a
key based on pixels, never knowing *what* it is approving. For a "vibe coder" running
Claude Code hands-off, that means it can only handle numbered pickers, can't reason
about the actual command being approved, and has no real safety beyond a word denylist.

Claude Code exposes programmatic integration points (hooks, permission rules) that let
an external tool approve actions **semantically** — by real tool name and arguments. We
want to evolve iterm-autopilot from a blind key-presser into a **unified hands-off
control plane for Claude Code**, while keeping the keystroke layer for the cases that
still need it.

## Goals

- **Semantic auto-approval** of Claude Code tool calls (Bash/Edit/Write/Read/WebFetch/MCP)
  via a `PreToolUse` hook, gated by the same per-tab arming that drives keystrokes.
- **One dedicated settings page** (interactive, in-iTerm) to configure the whole system.
- **Trust-building**: a dry-run mode that shows what *would* happen without acting.
- **Per-tab granularity**: a tab can override the global rule/timing.
- **Quality backbone**: unit tests for the pure logic (none exist today) + CI.
- **Safe defaults**: allowlist-first approval — auto-approve only what the user curates.

## Non-goals (this version)

- Auto-answering `AskUserQuestion` via hooks (Claude Code has no hook for it — keystroke
  injection remains its handler).
- Programmatically changing Claude Code permission *modes* from inside a hook (not supported).
- Non-iTerm terminals; Linux; arrow-key prompt navigation in the keystroke layer
  (still out of scope from v0.1, may be revisited later).

## Key research findings (Claude Code integration surface)

Confirmed (high confidence), to be re-verified against the *installed* Claude Code at
build time:

- **`PreToolUse` hook** receives JSON on stdin (`tool_name`, `tool_input`, `cwd`,
  `session_id`, `permission_mode`, `hook_event_name`) and can return a decision via
  stdout JSON: `hookSpecificOutput.permissionDecision = "allow" | "deny" | "ask"` with a
  `permissionDecisionReason`. Exit code `2` is a hard block. Exit `0` with no JSON = no
  decision (fall through to Claude's normal permission flow).
- **Permission rules** in `settings.json` (`permissions.allow/ask/deny`) use patterns like
  `Bash(npm run:*)` / `Bash(git status)` / `Read(./src/**)` / `WebFetch(domain:github.com)`;
  deny is evaluated most-restrictive-first. Settings precedence: enterprise > CLI flags >
  project `.claude/settings.local.json` > `.claude/settings.json` > user `~/.claude/settings.json`.
- **`AskUserQuestion`** has **no** hook interception — confirmed gap; keystroke injection stays.
- Hooks are configured under `settings.json` → `hooks.PreToolUse[].matcher` + `hooks[]`.

Uncertain / treat skeptically until verified: exotic/newer events and fields surfaced in
research (`defer` decision, `PermissionRequest`/`PermissionDenied` hooks, `updatedInput`,
`if` matcher field, `auto`/`dontAsk` modes, the long lifecycle-event list). The design
depends only on the confirmed core above.

## Architecture — two layers, one brain

```
        ⌘⌥A / ⌘⌥⇧A / CLI / settings panel   (set per-tab + global state)
                          │
                          ▼
              state.json  (daemon writes each tick — the shared bus)
                 │                                  │
         reads   │                                  │   reads
                 ▼                                  ▼
   DAEMON (existing, iTerm Python)        CLAUDE CODE HOOK (new, system python3)
   keystroke injection:                   PreToolUse → allow / deny / ask:
   • AskUserQuestion                      • Bash / Edit / Write / Read
   • any non-Claude TUI                   • WebFetch / MCP
   • fallback                             semantic, by tool + args
                          │
                          ▼
        SETTINGS PANEL (interactive toolbelt webview + localhost HTTP)
        edits BOTH the keystroke config AND the hook's approval policy
```

**One arming concept.** Per-tab `user.autopilot` ("on"/"off") gates *both* layers. The
hook resolves its own tab via `${ITERM_SESSION_ID##*:}` (the CLI already proves this equals
the daemon's `state.json` session id) and only auto-acts when that tab is armed and the
system is not paused.

## Components

| Unit | Responsibility | Runtime | Depends on |
|---|---|---|---|
| `autopilot_core.py` (NEW) | pure logic: detection, decision, policy matcher, config validation, presets | stdlib only | — |
| `autopilot.py` | daemon: scan/detect/keystroke, RPC, markers, colors, state file, HTTP server, panel routes | iTerm bundled Python | `iterm2`, `autopilot_core` |
| `hooks/cc_autopilot.py` (NEW) | PreToolUse hook: resolve tab, read state, apply policy, emit decision, log | system `python3` | `autopilot_core`, `state.json` |
| `panel/` (NEW, or inline) | interactive settings page (vanilla HTML+JS, no build) | webview | HTTP routes |
| `shell/autopilot.sh` | CLI: set vars, pause, new subcommands, read state v2 | zsh | `state.json` |
| `tests/` (NEW) | pytest over `autopilot_core` | system `python3` | `autopilot_core` |
| `.github/workflows/ci.yml` (NEW) | ruff lint + pytest | CI | — |

### A. Core refactor — `autopilot_core.py`

Move out of `autopilot.py` (and keep importing them there): `find_options`, `decide`,
`extract_question`, `is_destructive`, `strip_markers`, `hex_to_color`,
`_color_knob_to_hex`. Add:

- `match_policy(tool_name, tool_input, policy) -> ("allow"|"deny"|"ask"|None, reason)` —
  the semantic matcher. Bash matches against the command string; file tools match against
  the path; supports `*` wildcards and `./`, `/`, `//`, `~` path anchors (a pragmatic
  subset of Claude Code's syntax that we implement ourselves, since *we* decide).
- `validate_config(cfg) -> (clean_cfg, errors[])` — type/range checks; unknown keys warned.
- `apply_preset(name) -> cfg_updates` — `conservative | aggressive | yolo`.

Constraint: **stdlib only** so both Python runtimes can import it. The installer records
the absolute path to this file so the hook can `sys.path`-insert it.

### B. Claude Code hook — `hooks/cc_autopilot.py`

PreToolUse, matcher `*`. Algorithm:

1. Parse stdin JSON → `tool_name`, `tool_input`, `cwd`.
2. `sid = os.environ.get("ITERM_SESSION_ID", "").split(":")[-1]`. If empty (tmux/ssh) →
   exit 0, no decision (degrade gracefully).
3. Load `state.json`. If `paused`, or `tabs[sid].armed` is not true → exit 0, no decision.
4. `decision, reason = match_policy(tool_name, tool_input, state["cc_policy"])`:
   - `deny` → emit `permissionDecision: "deny"` (or `"ask"` to escalate, per posture).
   - `allow` → emit `permissionDecision: "allow"` **unless dry-run** (see 5).
   - `None` (allowlist-first miss) → exit 0, no decision (Claude prompts the human).
5. **Dry-run** (tab `dry_run` or global `dry_run`): never emit `allow`. Log
   `WOULD-ALLOW`/`WOULD-DENY <tool> <summary>` and exit 0 (human still decides).
6. Append every decision to the shared `actions.log` (e.g. `CC-ALLOW Bash[npm test] sid=…`).

Output schema (exit 0):
```json
{"hookSpecificOutput":{"hookEventName":"PreToolUse",
  "permissionDecision":"allow","permissionDecisionReason":"iterm-autopilot: Bash(npm *)"}}
```

### C. Shared state bus — `state.json` v2

Rewritten each tick by the daemon (replaces the v1 `{paused, rule, armed[]}` shape):

```json
{ "paused": false,
  "global": {"rule":"binary-only","idle_seconds":8,"cooldown_seconds":20,
             "answer_destructive":false,"dry_run":false,"preset":"conservative"},
  "cc_policy": {"posture":"allowlist-first",
                "allow":["Bash(npm *)","Bash(git status)","Read(./**)","Edit(./src/**)"],
                "deny":["Bash(sudo *)","Bash(rm -rf *)","Read(.env)","Read(~/.ssh/**)"]},
  "tabs": {"<sid>": {"armed":true,"all":false,"dry_run":false,"rule":"always-1","name":"…"}} }
```

`shell/autopilot.sh` status/list/whoami readers are updated to the v2 schema.

### D. Settings panel — interactive toolbelt webview

The existing localhost HTTP server (today serve-only) gains routes:

- `GET /` → interactive panel HTML (with an embedded per-start **nonce token**).
- `GET /state` → merged `state.json` + `config.json` for the JS to render (polled ~1.5s).
- `POST /config` → validate + merge into `config.json` (rule/idle/cooldown/colors/notify/
  `answer_destructive`/`dry_run`/`cc_policy`).
- `POST /tab` → set a per-tab user-var (`armed`/`all`/`dry_run`/`rule`) for a given `sid`;
  the daemon applies it via `async_set_variable`.
- `POST /preset` → apply a named preset.
- `POST /pause` · `POST /resume`.

All POSTs require the nonce token (defends against a stray local page driving the daemon;
the server is already bound to `127.0.0.1`). The page is vanilla HTML+JS — no build step,
consistent with the zero-dependency ethos.

UI note: a toolbelt is **window-global** and cannot know the *focused* tab, so the panel
shows a **per-tab table** (one row per session: armed / answer-all / dry-run / rule), plus
Global, Presets, CC allow/deny rule editors, and a live log. Quick "this tab" toggles stay
on the hotkey/CLI.

### E. Per-tab overrides

New per-tab user-vars read each tick and surfaced in `state.json.tabs[sid]`:
`user.autopilot_dryrun`, `user.autopilot_rule` (empty = inherit global). Optional
`user.autopilot_idle` / `user.autopilot_cooldown`. The daemon's `evaluate()` resolves the
effective rule/timing as **per-tab-or-global**.

### F. Config validation + presets

`load_config` calls `validate_config`; errors are **logged and surfaced in `/state`** so the
panel shows a banner — replacing today's silent fall-back-to-defaults. Presets:

- **conservative** — `rule=binary-only`, `answer_destructive=false`, posture `allowlist-first`
  with a small safe allow list.
- **aggressive** — `rule=always-1`, broader allow list, destructive still denied.
- **yolo** — `rule=always-1`, `answer_destructive=true`, posture `denylist-first` (auto-allow
  except destructive). Documented as sandbox/container-only.

### G. CLI + hotkeys + installer

- CLI: `autopilot rule <name>` (per-tab), `autopilot dry on|off`, `autopilot cc` (hook
  install status + recent CC decisions), `autopilot config` (open the panel URL in a browser).
- Optional hotkey ⌘⌥D → `autopilot_toggle_dry(session_id: id)` RPC.
- Installer: **opt-in** step that (a) writes `hooks/cc_autopilot.py` reference with absolute
  paths and (b) **merges** a `hooks.PreToolUse` entry into `~/.claude/settings.json` without
  clobbering existing hooks. Warns if `python3` is missing. Reversible via `uninstall.sh`.

### H. Tests + CI

`pytest` over `autopilot_core` only (no iTerm needed): detection edge cases (box-drawing,
NUL/NBSP normalization, `1.` anchoring), `decide` for every rule + per-tab override,
`extract_question`, `is_destructive`, `strip_markers`, `hex_to_color`,
`_color_knob_to_hex`, `match_policy` (allow/deny precedence, `*` globs, path anchors,
Bash word-boundary), `validate_config`, `apply_preset`. CI: GitHub Actions running `ruff`
+ `pytest` on `ubuntu-latest` (core is platform-agnostic).

## Decision flow (unified)

**Keystroke layer (daemon, per armed tab per tick)** — unchanged from v0.1 except:
effective rule/timing is per-tab-or-global; in dry-run it logs `WOULD-PRESS` instead of
sending; answer-all (⚡) bypasses the destructive skip as already shipped.

**Semantic layer (hook, per tool call)** — see §B. Only armed tabs; allowlist-first;
dry-run defers to human; all decisions logged to the shared `actions.log`.

## Safety

- The hook **only auto-acts in armed tabs** and never in `paused` state — identical gating
  to keystrokes.
- **Allowlist-first** default: an unmatched tool falls through to Claude's own human prompt.
- Destructive patterns are always denied/escalated regardless of posture (except explicit
  `yolo`, which is documented sandbox-only).
- **Dry-run** lets the user watch decisions before trusting them.
- Panel POSTs are nonce-protected and localhost-bound.
- Installer never clobbers `~/.claude/settings.json`; the hook change is opt-in and reversible.
- Residual risk (documented): hands-off automation can still make a wrong call; keep
  judgement-heavy work in unarmed tabs and prefer allowlist growth over yolo.

## Risks / things to verify early

1. **Hook schema** — confirm `hookSpecificOutput.permissionDecision` + exit-2 semantics
   against the installed Claude Code before finalizing (some research details were uncertain).
2. **`ITERM_SESSION_ID`** missing under tmux/ssh → hook no-ops (graceful). Verify the
   sid-mapping holds for processes launched in a tab.
3. **WKWebView `fetch` → `127.0.0.1` POST** from the toolbelt page — verify; fallback is
   form-encoded GET with the nonce.
4. **Two Python runtimes** sharing `autopilot_core` — keep stdlib-only; resolve the import
   path at install time.

## Phasing (the implementation plan will detail this)

1. **Phase 1 — foundation:** extract `autopilot_core.py`, add `validate_config`, wire tests + CI.
   Daemon behavior unchanged; safety net established.
2. **Phase 2 — semantic layer (headline):** `state.json` v2, `match_policy`, the
   `hooks/cc_autopilot.py` hook, installer opt-in wiring, dry-run plumbing.
3. **Phase 3 — settings panel:** HTTP routes + nonce + interactive webview page.
4. **Phase 4 — polish:** per-tab rule/timing overrides, presets, new CLI subcommands/hotkey,
   docs (README/DESIGN/CHANGELOG), uninstall coverage.

Each phase is independently shippable.

## Defaults (new/changed)

`cc_policy.posture=allowlist-first`; default allow `[Bash(npm *), Bash(git status),
Bash(git diff), Bash(ls *), Read(./**), Edit(./src/**)]`; default deny `[Bash(sudo *),
Bash(rm -rf *), Bash(curl *), Read(.env), Read(~/.ssh/**)]`; `dry_run=false`;
`preset=conservative`. All overridable via the panel/config.
