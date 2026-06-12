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
- **Works out-of-the-box per machine**: auto-detect installed dev tools (pnpm/yarn/cargo/
  make/gradle/…) and project scripts, and auto-populate a *safe* allow-list.
- **One dedicated settings page** (interactive, in-iTerm) to configure the whole system.
- **Attention routing**: when a prompt needs a human, surface it loudly and bring the user
  to the right tab.
- **Trust-building**: a dry-run mode that shows what *would* happen without acting, plus a
  learn-on-approve loop that grows the allow-list from real use.
- **Per-tab granularity**: a tab can override the global rule/timing.
- **Quality backbone**: unit tests for the pure logic (none exist today) + CI.
- **Safe defaults**: allowlist-first approval — auto-approve only what the user curates or
  what auto-detection deems safe; destructive actions always escalate.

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
| `autopilot_core.py` (NEW) | pure logic: detection, decision, policy matcher, tool/project detection, config validation, presets | stdlib only | — |
| `autopilot.py` | daemon: scan/detect/keystroke, RPC, markers, colors, attention routing, state file, HTTP server, panel routes | iTerm bundled Python | `iterm2`, `autopilot_core` |
| `hooks/cc_autopilot.py` (NEW) | PreToolUse hook: resolve tab, read state, apply policy (+project-aware), runaway guard, emit decision, log | system `python3` | `autopilot_core`, `state.json` |
| `hooks/cc_learn.py` (NEW) | PostToolUse hook: record human-approved escalations as allow-list candidates | system `python3` | `state.json` |
| `panel/` (NEW, or inline) | interactive settings page (vanilla HTML+JS, no build) | webview | HTTP routes |
| `shell/autopilot.sh` | CLI: set vars, pause, new subcommands, read state v2 | zsh | `state.json` |
| `tests/` (NEW) | pytest over `autopilot_core` | system `python3` | `autopilot_core` |
| `.github/workflows/ci.yml` (NEW) | ruff lint + pytest | CI | — |
| `terminal-notifier` (optional, external) | clickable notifications that activate the originating session | external | auto-used if on `PATH` |

### A. Core refactor — `autopilot_core.py`

Move out of `autopilot.py` (and keep importing them there): `find_options`, `decide`,
`extract_question`, `is_destructive`, `strip_markers`, `hex_to_color`,
`_color_knob_to_hex`. Add:

- `match_policy(tool_name, tool_input, policy) -> ("allow"|"deny"|"ask"|None, reason)` —
  the semantic matcher. Branches on `policy.posture`: allowlist-first → unmatched returns
  `None` (human prompt); denylist-first → unmatched returns `allow`. Bash matches against
  the command string; file tools match against the path; supports `*` wildcards and `./`,
  `/`, `//`, `~` path anchors (a pragmatic subset of Claude Code's syntax that we implement
  ourselves, since *we* decide).
- `detect_tools(path_env) -> {tool: [safe_subcommands]}` — probe `PATH` for known dev tools
  and return the safe allow-patterns to add (see §I).
- `project_tools(cwd) -> [patterns]` — parse `package.json` scripts, `Cargo.toml`,
  `Makefile` targets, `build.gradle`/`gradlew` in `cwd` to allow only commands that exist
  there (see §I).
- `looks_like_cc_permission(lines) -> bool` — heuristic to distinguish a Claude Code
  *permission* prompt from an `AskUserQuestion` picker, for layer coordination (see §K).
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
4. Build the effective allow-set = `state.cc_policy.allow` ∪ `detect_tools()` patterns ∪
   `project_tools(cwd)` patterns (the last two are also cached in `state.json` so the panel
   can show/prune them).
5. **Runaway guard** (see §L): if auto-approvals in the last 60s exceed the threshold, do
   not auto-allow — escalate (no decision) and flag the tab as throttled.
6. `decision, reason = match_policy(tool_name, tool_input, effective_policy)`:
   - `deny` → emit `permissionDecision: "deny"` (or `"ask"` to escalate, per posture).
   - `allow` → emit `permissionDecision: "allow"` **unless dry-run** (see 7).
   - `None` (allowlist-first miss) → exit 0, no decision (Claude prompts the human).
7. **Dry-run** (tab `dry_run` or global `dry_run`): never emit `allow`. Log
   `WOULD-ALLOW`/`WOULD-DENY <tool> <summary>` and exit 0 (human still decides).
8. Append every decision to the shared `actions.log` (e.g. `CC-ALLOW Bash[npm test] sid=…`).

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
             "answer_destructive":false,"dry_run":false,"preset":"conservative",
             "cc_hook_enabled":true,"focus_on_skip":true,"throttled":false},
  "cc_policy": {"posture":"allowlist-first",
                "allow":["Bash(pnpm *)","Bash(cargo build)","Bash(git status)",
                         "Read(./**)","Edit(./src/**)"],
                "deny":["Bash(sudo *)","Bash(rm -rf *)","Read(.env)","Read(~/.ssh/**)"]},
  "detected_tools": {"pnpm":["Bash(pnpm install)","Bash(pnpm run *)"],"cargo":["Bash(cargo test)"]},
  "learn_candidates": [{"pattern":"Bash(gradle assemble)","count":3}],
  "tabs": {"<sid>": {"armed":true,"all":false,"dry_run":false,"rule":"always-1",
                     "needs_attention":0,"name":"…"}},
  "config_errors": [] }
```

`shell/autopilot.sh` status/list/whoami readers are updated to the v2 schema.

### D. Settings panel — interactive toolbelt webview

The existing localhost HTTP server (today serve-only) gains routes:

- `GET /` → interactive panel HTML (with an embedded per-start **nonce token**).
- `GET /state` → merged `state.json` + `config.json` for the JS to render (polled ~1.5s).
- `POST /config` → validate + merge into `config.json` (rule/idle/cooldown/colors/notify/
  `answer_destructive`/`dry_run`/`focus_on_skip`/`sound_on_destructive`/`cc_policy`).
- `POST /tab` → set a per-tab user-var (`armed`/`all`/`dry_run`/`rule`) for a given `sid`;
  the daemon applies it via `async_set_variable`.
- `POST /preset` → apply a named preset.
- `POST /rescan` → re-run `detect_tools` (and re-cache).
- `POST /learn` → accept/dismiss a `learn_candidate` (accept appends to `cc_policy.allow`).
- `POST /activate?sid=…` → select/raise that session (used by `terminal-notifier` click).
- `POST /pause` · `POST /resume`.

The panel gains a **Detected tools** section (toggle auto-allowed tools + rescan), a
**Pending approvals** section (learn candidates → one-click add), and a per-tab
**attention** indicator.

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
  install status + recent CC decisions), `autopilot rescan` (re-detect tools),
  `autopilot config` (open the panel URL in a browser).
- Hotkeys: optional ⌘⌥D → `autopilot_toggle_dry(session_id: id)`; ⌘⌥J →
  `autopilot_focus_next(session_id: id)` (jump to next tab needing attention).
- Installer: **opt-in** step that (a) writes the hook scripts with absolute paths and
  (b) **merges** `hooks.PreToolUse` (→ `cc_autopilot.py`) and `hooks.PostToolUse` (→
  `cc_learn.py`) entries into `~/.claude/settings.json` without clobbering existing hooks.
  Warns if `python3` is missing; notes `terminal-notifier` as an optional enhancement.
  Fully reversible via `uninstall.sh`.

### H. Tests + CI

`pytest` over `autopilot_core` only (no iTerm needed): detection edge cases (box-drawing,
NUL/NBSP normalization, `1.` anchoring), `decide` for every rule + per-tab override,
`extract_question`, `is_destructive`, `strip_markers`, `hex_to_color`,
`_color_knob_to_hex`, `match_policy` (allow/deny precedence, both postures, `*` globs, path
anchors, Bash word-boundary), `detect_tools` (PATH-stubbed), `project_tools` (fixture repos:
package.json/Cargo.toml/Makefile/gradle), `looks_like_cc_permission` (permission vs
AskUserQuestion fixtures), `validate_config`, `apply_preset`. CI: GitHub Actions running
`ruff` + `pytest` on `ubuntu-latest` (core is platform-agnostic).

### I. Tool auto-detection & project-awareness

**Machine-level (`detect_tools`).** On daemon startup and on a panel "rescan", probe `PATH`
for known dev tools and add their **safe** subcommands to the effective allow-list. Known map
(extensible), allowing read/build/test/lint, **never** publish/deploy/push/destroy:

| Tool | Auto-allowed | Never auto-allowed |
|---|---|---|
| `pnpm`/`yarn`/`npm`/`bun` | `install`, `run *`, `test`, `build`, `lint`, `dlx`/`exec` (read) | `publish` |
| `cargo` | `build`, `test`, `check`, `clippy`, `run`, `fmt` | `publish` |
| `make` | `make`, `make <target>` (targets that exist) | targets named `deploy`/`release`/`publish` |
| `gradle`/`./gradlew` | `build`, `test`, `check`, `assemble` | `publish`, `uploadArchives` |
| `mvn` | `compile`, `test`, `package`, `verify` | `deploy`, `release:*` |
| `go` | `build`, `test`, `vet`, `run` | — |
| `git` | `status`, `diff`, `log`, `show`, `branch`, `add`, `commit` | `push`, `reset --hard`, `clean -fdx` |
| `docker` | `build`, `ps`, `logs` | `push`, `rm`, `system prune` |

Detected results are written into `state.json` (`detected_tools`) and rendered in the panel
as toggles, so the user can prune anything they don't trust. Detection is additive to the
curated `cc_policy.allow`; the deny-list always wins.

**Project-level (`project_tools(cwd)`).** The hook knows the tool's `cwd`. Parse the project
to allow only commands that actually exist there:
- `package.json` `scripts` → allow `pnpm run <script>` / `yarn <script>` for each script.
- `Cargo.toml` present → cargo subcommands above.
- `Makefile` → enumerate targets → allow `make <target>` (minus deploy-ish names).
- `build.gradle`/`gradlew` → gradle subcommands above.
- **Per-project policy:** an optional `.claude/iterm-autopilot.json` in the repo can extend
  allow/deny for that project (travels with the repo, lowest precedence under user deny).

This makes auto-approval precise (only real scripts/targets) instead of blanket globs.

### J. Attention routing & attention center

When a prompt needs a human (keystroke `LEAVE`/`SKIP-destructive`, or a hook `deny`/`ask`/
allowlist-miss that surfaces a prompt):

- **Always:** request iTerm attention on that session (flash/bounce) and increment a
  per-tab `needs_attention` counter in `state.json`.
- **Auto-switch (`focus_on_skip`, default on):** if the currently focused session
  (`app.current_terminal_window.current_tab.current_session`) is **not** the one needing
  attention, select that tab (and raise its window). Skipped only when you're already there.
- **Tab badge:** the daemon sets a title badge / marker showing the pending-attention count.
- **Jump-to-next-attention hotkey (⌘⌥J):** `autopilot_focus_next(session_id)` RPC selects
  the next tab with `needs_attention > 0`, round-robin.
- **Notifications:** grouped (no spam — one per prompt, deduped by screen hash), with a
  distinct **sound on destructive** escalations (`sound_on_destructive`, default on).
- **Clickable activation (best-effort):** if `terminal-notifier` is on `PATH`, notifications
  are sent through it with `-execute` calling back the localhost server
  (`POST /activate?sid=…&token=…`) so a click selects the exact session. Absent it, we fall
  back to the plain notification plus auto-switch. Detected automatically; no hard dependency.

Attention is cleared for a tab when its screen changes (the human acted) or it's re-armed.

### K. Layer coordination (no double-acting)

With the hook installed, most Claude permission prompts never render (auto-allowed) — but an
allowlist **miss** intentionally renders a prompt for the human. The keystroke layer must not
then blindly press `1` on it (that would bypass the allowlist). Rule:

- `state.global.cc_hook_enabled` is true when the PreToolUse hook is installed.
- When `cc_hook_enabled` **and** `looks_like_cc_permission(lines)` is true, the keystroke
  layer **skips** that prompt (the hook owns Claude permissions). It still auto-answers
  `AskUserQuestion` and non-Claude pickers.
- When the hook is **not** installed (keystroke-only mode), behavior is exactly v0.1 — the
  daemon answers permission prompts too.

`looks_like_cc_permission` heuristic: option text contains Claude permission tells such as
"don't ask again" / "tell Claude what to do" / "Yes, proceed" patterns. Conservative — when
unsure it treats the prompt as a permission prompt (safer: defer to the hook/human). Unit-tested.

### L. Learn-on-approve & runaway guard

**Learn-on-approve (`hooks/cc_learn.py`, PostToolUse).** When a tool the hook *escalated*
(allowlist miss) runs anyway, the human must have approved it. The PostToolUse hook records
the `(tool_name, normalized_pattern)` as an allow-list **candidate** in `state.json`
(`learn_candidates`), with a count. The panel surfaces candidates with a one-click "add to
allow-list" (never auto-added — explicit confirmation, preserving allowlist-first intent).

**Runaway guard.** The PreToolUse hook keeps a rolling 60s count of its auto-allows in a small
state file. If it exceeds `runaway_max_per_min` (default 30), it stops auto-allowing
(escalates instead) and sets `state.global.throttled=true` + notifies once — protection
against an agent stuck in a tight allowed-tool loop. Cleared after a quiet period or via the
panel/CLI.

## Decision flow (unified)

**Keystroke layer (daemon, per armed tab per tick)** — v0.1 flow plus: effective rule/timing
is per-tab-or-global; in dry-run it logs `WOULD-PRESS` instead of sending; answer-all (⚡)
bypasses the destructive skip (shipped); when `cc_hook_enabled` and
`looks_like_cc_permission`, it **skips** (the hook owns it, §K); on any `LEAVE`/`SKIP`, it
triggers **attention routing** (§J).

**Semantic layer (hook, per tool call)** — see §B. Only armed tabs; allowlist-first with
auto-detected + project-aware additions; runaway-guarded; dry-run defers to human; escalations
trigger attention routing; all decisions logged to the shared `actions.log`. Manual approvals
of escalated tools are captured by the PostToolUse learn hook (§L).

## Safety

- The hook **only auto-acts in armed tabs** and never in `paused` state — identical gating
  to keystrokes.
- **Allowlist-first** default: an unmatched tool falls through to Claude's own human prompt.
- Destructive patterns are always denied/escalated regardless of posture (except explicit
  `yolo`, which is documented sandbox-only). **Auto-detected** tools only ever add *safe*
  subcommands — publish/deploy/push/destroy are never auto-allowed.
- **Layer coordination** stops the keystroke layer from bypassing the allowlist on rendered
  permission prompts (§K).
- **Runaway guard** caps auto-approvals/minute; **learn-on-approve** never auto-adds rules
  (explicit confirmation only).
- **Dry-run** lets the user watch decisions before trusting them.
- Panel POSTs (including `/activate`) are nonce-protected and localhost-bound.
- Installer never clobbers `~/.claude/settings.json`; the hook change is opt-in and reversible.
- Residual risk (documented): hands-off automation can still make a wrong call; keep
  judgement-heavy work in unarmed tabs and prefer allowlist growth over yolo.

## Risks / things to verify early

1. **Hook schema** — confirm `hookSpecificOutput.permissionDecision` + exit-2 semantics, and
   `PostToolUse` payload, against the installed Claude Code before finalizing (some research
   details were uncertain).
2. **`ITERM_SESSION_ID`** missing under tmux/ssh → hook no-ops (graceful). Verify the
   sid-mapping holds for processes launched in a tab.
3. **WKWebView `fetch` → `127.0.0.1` POST** from the toolbelt page — verify; fallback is
   form-encoded GET with the nonce.
4. **Two Python runtimes** sharing `autopilot_core` — keep stdlib-only; resolve the import
   path at install time.
5. **`looks_like_cc_permission` heuristic** — must be validated against real Claude Code
   permission + `AskUserQuestion` screens; tune conservatively (false-positive = defer to
   human, the safe direction).
6. **iTerm focus/attention API** — verify `current_terminal_window…current_session` and
   session `async_activate`/attention-request availability; `terminal-notifier` `-execute`
   callback path is optional and only used when present.

## Phasing (the implementation plan will detail this)

1. **Phase 1 — foundation + auto-switch:** extract `autopilot_core.py`, add `validate_config`,
   `detect_tools`/`project_tools`/`match_policy`/`looks_like_cc_permission`, wire tests + CI;
   **plus auto-switch-on-skip** (`focus_on_skip`) — when the keystroke layer hits a
   `LEAVE`/`SKIP` and you're on a different tab, select that tab + request attention. (Only
   needs the existing daemon + a focused-session check, so it lands early as a quick daily win.)
2. **Phase 2 — semantic layer (headline):** `state.json` v2, the `cc_autopilot.py` PreToolUse
   hook with tool/project-aware allow-list, **layer coordination**, runaway guard, dry-run
   plumbing, installer opt-in wiring (PreToolUse + PostToolUse).
3. **Phase 3 — settings panel:** HTTP routes (+ `/rescan`, `/learn`, `/activate`) + nonce +
   interactive webview page (Global · Presets · Tabs · Detected tools · Pending approvals ·
   CC rules · Log).
4. **Phase 4 — attention center & polish:** the rest of attention routing (pending-count badge,
   ⌘⌥J jump hotkey, sound on destructive, terminal-notifier click-to-activate), `cc_learn.py`
   learn-on-approve, per-tab rule/timing overrides, presets with daily build tools, new CLI
   subcommands/hotkeys, docs (README/DESIGN/CHANGELOG), uninstall coverage.

Each phase is independently shippable.

## Phase 1 review carry-overs (address in Phase 2)

From the final holistic review of the Phase 1 implementation:

- **Centralize the destructive-verb skip list.** `project_tools` now filters
  `_SKIP_TARGETS` for both Makefile targets and `package.json` scripts; before the hook
  consumes `detect_tools`/`project_tools`, factor the skip list into one shared filter all
  manifest parsers use.
- **Document the `git add */commit *` convenience.** They are in the conservative allow-set
  by design (non-destructive to the tree, unlike `reset --hard`/`clean -fdx`/`push -f` which
  are deliberately excluded). State this tradeoff explicitly in the Phase 2 spec.
- **`validate_config` round-trip test.** When Phase 2 routes `load_config` through
  `validate_config`, add a test that the daemon's real `DEFAULTS` (colors, `destructive_words`
  list, `focus_on_skip`, etc.) validate cleanly.
- **Verify `async_activate` kwargs.** Confirm `async_activate(select_tab=…,
  order_window_front=…)` against the installed iterm2 version and remove the NOTE in
  `focus_session`.

## Defaults (new/changed)

- `cc_policy.posture = allowlist-first`.
- Curated default allow (conservative preset): `[Bash(git status), Bash(git diff),
  Bash(git log *), Bash(git add *), Bash(git commit *), Bash(ls *), Bash(cat *), Read(./**),
  Edit(./src/**)]` — **plus** whatever `detect_tools` finds (pnpm/yarn/npm/bun, cargo, make,
  gradle/gradlew, mvn, go, docker — safe subcommands per §I) **plus** `project_tools(cwd)`.
- Default deny (always): `[Bash(sudo *), Bash(rm -rf *), Bash(git push *), Bash(curl *),
  Bash(wget *), Read(.env), Read(~/.ssh/**), Edit(.env)]`.
- `dry_run=false`, `preset=conservative`, `focus_on_skip=true`, `sound_on_destructive=true`,
  `runaway_max_per_min=30`, `cc_hook_enabled` reflects install state.
- **Presets:** *conservative* = above. *aggressive* = `rule=always-1`, broader allow
  (detected tools + common `Bash(*)` read/build), destructive still denied. *yolo* =
  `rule=always-1`, `answer_destructive=true`, posture `denylist-first` (auto-allow except
  deny-list) — documented **sandbox/container-only**.
- All overridable via the panel/config; auto-detected and project entries are additive and
  always subordinate to the deny-list.
