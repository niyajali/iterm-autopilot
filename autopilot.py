#!/usr/bin/env python3
"""
iterm-autopilot daemon — auto-answers idle multiple-choice prompts (Claude Code
permission/AskUserQuestion pickers, and similar TUIs) in iTerm2 tabs you have
explicitly armed.

Single source of truth per session: the iTerm user variable `user.autopilot`
("on" / "off"), set by the ⌘⌥A hotkey RPC, the `autopilot` shell CLI, or a click on
the status-bar component. The daemon ONLY ever acts on armed sessions.

Surfaces (each registered defensively — a failure in one never stops the core loop):
  • watch loop      — detect idle prompt → press the key
  • RPC + onclick   — toggle arming from the hotkey or the status-bar item
  • status bar      — live per-tab state + knobs settings UI (rule/idle/notify/colors)
  • tab colors      — armed = green, paused = amber, cleared on disarm
  • toolbelt panel  — read-only HTML dashboard (armed tabs + recent actions)

Runs as an iTerm2 AutoLaunch script (iTerm's bundled Python provides `iterm2`).
"""
import asyncio
import json
import os
import secrets
import shutil
import time

import iterm2

import panel
from autopilot_core import (
    _color_knob_to_hex,
    apply_preset,
    decide,
    detect_tools,
    extract_question,
    find_options,
    hex_to_rgb,
    is_destructive,
    looks_like_cc_permission,
    should_focus,
    strip_markers,
    validate_config,
)

CONFIG_DIR = os.environ.get("ITERM_AUTOPILOT_DIR") or os.path.expanduser("~/.config/iterm-autopilot")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LOG_PATH = os.path.join(CONFIG_DIR, "actions.log")
STATE_PATH = os.path.join(CONFIG_DIR, "state.json")
PAUSE_PATH = os.path.join(CONFIG_DIR, "paused")
DASHBOARD_PATH = os.path.join(CONFIG_DIR, "dashboard.html")
LEARN_PATH = os.path.join(CONFIG_DIR, "learn.json")
RESCAN_PATH = os.path.join(CONFIG_DIR, "rescan")

# Mirrors autopilot_core._VALID_RULES; used to validate per-tab rule overrides
# without importing a private name (keeps the import block stable).
_VALID_RULES = ("binary-only", "always-1", "press-last")

SB_IDENTIFIER = "com.iterm-autopilot.statusbar"
TOOL_IDENTIFIER = "com.iterm-autopilot.toolbelt"

DEFAULTS = {
    "idle_seconds": 8,
    "poll_seconds": 2,
    "cooldown_seconds": 20,
    "rule": "binary-only",        # binary-only | always-1 | press-last
    "send_format": "{n}\r",
    "marker": "🤖",
    "all_marker": "⚡",           # title suffix shown when a tab also answers destructive prompts
    "notify": True,
    "debug": False,               # log what the daemon sees when an armed tab is idle
    "answer_destructive": False,  # global: armed tabs answer destructive prompts too (per-tab ⌘⌥⇧A overrides)
    "focus_on_skip": True,         # select a tab when it needs you and you're elsewhere
    "tab_colors": True,
    "armed_color": "#3fa34d",     # green
    "paused_color": "#e0a73a",    # amber
    "answer_all_color": "#c2502f",  # red — tab will press destructive prompts
    "destructive_words": [
        "delete", "remove", "overwrite", "force", "reset",
        "drop", "wipe", "rm ", "deploy", "push", "discard", "revert",
    ],
    # ── Phase 2: semantic Claude Code control plane ──
    "dry_run": False,
    "preset": "conservative",
    "cc_hook_enabled": False,
    "sound_on_destructive": True,
    "runaway_max_per_min": 30,
    "cc_policy": {
        "posture": "allowlist-first",
        "allow": [
            "Bash(git status)", "Bash(git diff)", "Bash(git log *)",
            "Bash(git add *)", "Bash(git commit *)", "Bash(ls *)",
            "Bash(cat *)", "Read(./**)", "Edit(./src/**)",
        ],
        "deny": [
            "Bash(sudo *)", "Bash(rm -rf *)", "Bash(git push *)",
            "Bash(curl *)", "Bash(wget *)", "Read(.env)",
            "Read(~/.ssh/**)", "Edit(.env)",
        ],
        "ask": [],
    },
}

# ───────────────────────────── config ─────────────────────────────
# Populated by load_config() via validate_config; tick() reads it for the
# state.json snapshot. Stays empty when the config is clean.
_CONFIG_ERRORS = []


def load_config():
    """Return the merged config (file over DEFAULTS). Validation errors do NOT drop
    keys here — we keep the merged dict so existing callers are unaffected — but they
    are recorded in the module global _CONFIG_ERRORS for tick()/the panel to surface."""
    global _CONFIG_ERRORS
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH) as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"[autopilot] bad config, using defaults: {e}")
    try:
        _clean, errors = validate_config(cfg, DEFAULTS)
        _CONFIG_ERRORS = errors
    except Exception:
        _CONFIG_ERRORS = []
    return cfg


def save_config_merge(updates):
    """Merge `updates` into config.json (used by the status-bar knobs)."""
    cfg = load_config()
    cfg.update(updates)
    keep = {k: cfg[k] for k in DEFAULTS}  # don't persist transient keys
    try:
        with open(CONFIG_PATH, "w") as f:
            json.dump(keep, f, indent=2)
    except Exception as e:
        print(f"[autopilot] could not write config: {e}")


# ───────────────────────────── helpers ────────────────────────────
def log(line):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(LOG_PATH, "a") as f:
            f.write(f"{ts}  {line}\n")
    except Exception:
        pass


def recent_log(n=8):
    try:
        with open(LOG_PATH) as f:
            return f.readlines()[-n:]
    except Exception:
        return []


def read_learn_candidates():
    """Read the PostToolUse learn hook's allow-list candidates (default [])."""
    try:
        with open(LEARN_PATH) as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


async def notify(cfg, title, msg, sound=None):
    if not cfg.get("notify"):
        return
    msg = msg.replace('"', "'")[:180]
    title = title.replace('"', "'")
    # Prefer terminal-notifier when installed (richer, supports grouping); best-effort —
    # any failure falls through to the osascript path below.
    # NOTE: a future enhancement could add -execute to POST /activate (click-to-focus).
    try:
        tn = shutil.which("terminal-notifier")
    except Exception:
        tn = None
    if tn:
        try:
            args = [tn, "-title", title, "-message", msg,
                    "-group", "com.iterm-autopilot"]
            if sound:
                args += ["-sound", "Funk"]
            p = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await p.wait()
            return
        except Exception:
            pass  # fall back to osascript
    try:
        cmd = f'display notification "{msg}" with title "{title}"'
        if sound:
            cmd += ' sound name "Funk"'
        p = await asyncio.create_subprocess_exec(
            "osascript", "-e", cmd,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await p.wait()
    except Exception:
        pass


def all_sessions(app):
    out = []
    for w in app.windows:
        for t in w.tabs:
            out.extend(t.sessions)
    out.extend(app.buried_sessions)
    return out


async def session_name(sess):
    try:
        return (await sess.async_get_variable("autoName")) or ""
    except Exception:
        return ""


async def set_markers(sess, armed, eff_all, marker, all_marker):
    """Title prefix reflects state: 🤖 when armed, ⚡ when the tab will answer
    destructive prompts (eff_all). Idempotent — only renames when it differs."""
    try:
        name = await session_name(sess)
        bare = strip_markers(name, (marker, all_marker))
        prefix = (marker if armed else "") + (all_marker if eff_all else "")
        desired = (f"{prefix} {bare}".strip() if prefix else bare)
        if desired != name:
            await sess.async_set_name(desired)
    except Exception:
        pass


def hex_to_color(h):
    rgb = hex_to_rgb(h)
    return iterm2.Color(*rgb) if rgb else None


async def apply_tab_color(sess, hexcolor):
    """hexcolor=None clears the tab color; otherwise set + enable it."""
    try:
        p = iterm2.LocalWriteOnlyProfile()
        col = hex_to_color(hexcolor) if hexcolor else None
        if col is not None:
            p.set_tab_color(col)
            p.set_use_tab_color(True)
        else:
            p.set_use_tab_color(False)
        await sess.async_set_profile_properties(p)
    except Exception:
        pass


async def focus_session(app, sess):
    """Select the tab/window owning `sess` and request attention — used when a tab
    needs the human and they're on a different tab."""
    try:
        # NOTE: confirm async_activate kwargs against the installed iterm2 API version.
        await sess.async_activate(select_tab=True, order_window_front=True)
    except Exception:
        pass


async def toggle_var(app, session_id, varname):
    """Flip a per-session "on"/"off" user-var; returns the new value (None if no session)."""
    sess = app.get_session_by_id(session_id)
    if not sess:
        return None
    cur = await sess.async_get_variable(varname)
    newv = "off" if cur == "on" else "on"
    await sess.async_set_variable(varname, newv)
    return newv


async def toggle_session(app, session_id, marker):
    """⌘⌥A — arm/disarm this tab."""
    await toggle_var(app, session_id, "user.autopilot")
    # The next daemon tick reconciles markers/colors; nothing else to do here.


async def toggle_answer_all(app, session_id):
    """⌘⌥⇧A — toggle this tab's 'answer destructive prompts too' override."""
    return await toggle_var(app, session_id, "user.autopilot_all")


# ─────────────────────────── the daemon ───────────────────────────
class Autopilot:
    def __init__(self, app):
        self.app = app
        self.cfg = load_config()
        self.s = {}        # session_id -> idle/cooldown runtime state
        self.colors = {}   # session_id -> last applied tab color (or None)
        # Probe PATH once at startup for installed dev tools → safe allow patterns.
        # (Panel "rescan" can refresh this later; cheap enough to do here.)
        try:
            self.detected = detect_tools()
        except Exception:
            self.detected = {}

    def st(self, sid):
        return self.s.setdefault(sid, {
            "hash": None, "last_change": 0.0,
            "cooldown_until": 0.0, "handled": None, "attention": 0})

    async def tick(self):
        self.cfg = load_config()  # reload so knob/config edits take effect live
        # CLI 'autopilot rescan' drops a trigger file; re-probe PATH for dev tools.
        if os.path.exists(RESCAN_PATH):
            try:
                self.detected = detect_tools()
            except Exception:
                pass
            try:
                os.remove(RESCAN_PATH)
            except Exception:
                pass
        paused = os.path.exists(PAUSE_PATH)
        glob_all = bool(self.cfg.get("answer_destructive"))
        glob_rule = self.cfg["rule"]
        # v2 state.json (the shared bus for the CC hook + CLI + panel).
        global_block = {
            "rule": glob_rule,
            "idle_seconds": self.cfg["idle_seconds"],
            "poll_seconds": self.cfg["poll_seconds"],
            "cooldown_seconds": self.cfg["cooldown_seconds"],
            "answer_destructive": glob_all,
            "dry_run": bool(self.cfg.get("dry_run")),
            "preset": self.cfg.get("preset", "conservative"),
            "cc_hook_enabled": bool(self.cfg.get("cc_hook_enabled")),
            "focus_on_skip": bool(self.cfg.get("focus_on_skip", True)),
            "sound_on_destructive": bool(self.cfg.get("sound_on_destructive", True)),
            "runaway_max_per_min": self.cfg.get("runaway_max_per_min", 30),
            "throttled": False,
        }
        snapshot = {
            "paused": paused,
            "global": global_block,
            "cc_policy": self.cfg.get("cc_policy", {}),
            "detected_tools": self.detected,
            "learn_candidates": read_learn_candidates(),
            "tabs": {},
            "config_errors": list(_CONFIG_ERRORS),
        }
        now = time.time()
        for sess in all_sessions(self.app):
            sid = sess.session_id
            try:
                armed = (await sess.async_get_variable("user.autopilot")) == "on"
            except Exception:
                continue
            try:
                per_tab_all = (await sess.async_get_variable("user.autopilot_all")) == "on"
            except Exception:
                per_tab_all = False
            # Per-tab dry-run override ("on"/"off"); defaults off.
            try:
                tab_dry = (await sess.async_get_variable("user.autopilot_dryrun")) == "on"
            except Exception:
                tab_dry = False
            # Per-tab rule override (string; "" = inherit global). Only valid values win.
            try:
                tab_rule_raw = (await sess.async_get_variable("user.autopilot_rule")) or ""
            except Exception:
                tab_rule_raw = ""
            eff_rule = tab_rule_raw if tab_rule_raw in _VALID_RULES else glob_rule
            # Effective: this tab will answer destructive prompts if its own override is
            # set, OR it's armed and the global flag is on.
            eff_all = per_tab_all or (armed and glob_all)
            await set_markers(sess, armed, eff_all, self.cfg["marker"], self.cfg["all_marker"])
            await self.reconcile_color(sess, armed, paused, eff_all)
            if not armed:
                self.s.pop(sid, None)
                continue
            name = await session_name(sess)
            attention = self.st(sid)["attention"]
            snapshot["tabs"][sid] = {
                "armed": True,
                "all": eff_all,
                "dry_run": tab_dry,
                "rule": tab_rule_raw if tab_rule_raw in _VALID_RULES else "",
                "needs_attention": attention,
                "name": name,
            }
            try:
                await sess.async_set_variable("user.autopilot_badge", str(attention))
            except Exception:
                pass
            if not paused:
                await self.evaluate(sess, now, eff_all, eff_rule)
        self.write_state(snapshot)
        self.write_dashboard(snapshot)

    async def reconcile_color(self, sess, armed, paused, eff_all):
        if not self.cfg.get("tab_colors", True):
            return
        sid = sess.session_id
        desired = None
        if armed:
            if paused:
                desired = self.cfg["paused_color"]
            elif eff_all:
                desired = self.cfg.get("answer_all_color", self.cfg["armed_color"])
            else:
                desired = self.cfg["armed_color"]
        if self.colors.get(sid) != desired:
            await apply_tab_color(sess, desired)
            self.colors[sid] = desired

    async def evaluate(self, sess, now, eff_all, eff_rule=None):
        sid = sess.session_id
        if eff_rule is None:
            eff_rule = self.cfg["rule"]
        st = self.st(sid)
        try:
            contents = await sess.async_get_screen_contents()
            # iTerm returns NUL (\x00) for styled/empty cells inside prompt boxes and
            # \xa0 (non-breaking space) for padding — normalize both to real spaces so
            # the option regex matches (this was THE detection bug). See actions.log dumps.
            lines = [contents.line(i).string.replace("\x00", " ").replace("\xa0", " ")
                     for i in range(contents.number_of_lines)]
        except Exception:
            return
        text = "\n".join(lines)
        h = hash(text)

        if st["hash"] != h:
            st["hash"] = h
            st["last_change"] = now
            st["attention"] = 0  # human acted / output moved on
            return
        if now < st["cooldown_until"]:
            return
        if now - st["last_change"] < self.cfg["idle_seconds"]:
            return
        if st["handled"] == h:
            return

        # Layer coordination (§K): when the PreToolUse hook is installed it OWNS Claude Code
        # permission prompts. The keystroke layer must not press a key on them (that would
        # bypass the allowlist on an intentional escalation). AskUserQuestion / other TUIs
        # still fall through to normal handling below.
        if self.cfg.get("cc_hook_enabled") and looks_like_cc_permission(lines):
            st["handled"] = h
            st["attention"] += 1
            log(f"DEFER-cc sid={sid[:8]}")
            await self.maybe_focus(sess)
            return

        opts = find_options(lines)
        if self.cfg.get("debug"):
            # raw repr of the bottom lines so hidden/leading chars are visible
            dump = " ".join(repr(ln) for ln in lines[-14:] if ln.strip())
            log(f"DEBUG idle sid={sid[:8]} options={len(opts) if opts else 0} "
                f"lines={dump[:700]}")
        if not opts:
            if self.cfg.get("debug"):
                st["handled"] = h   # dedupe debug spam; any real change resets the hash
            return
        count = len(opts)
        q = extract_question(lines, opts[0][0])
        choice = decide(count, eff_rule)
        if self.cfg.get("debug"):
            log(f"DEBUG idle, {count} options, rule={eff_rule} "
                f"-> choice={choice} sid={sid[:8]} q=[{q}]")

        if choice is None:
            st["handled"] = h
            st["attention"] += 1
            log(f"LEAVE   ({count} opts) [{q}]  sid={sid[:8]}")
            await self.maybe_focus(sess)
            return
        destructive = is_destructive(text, self.cfg["destructive_words"])
        if destructive and not eff_all:
            st["handled"] = h
            st["attention"] += 1
            log(f"SKIP-destructive ({count} opts) [{q}]  sid={sid[:8]}")
            await self.maybe_focus(sess)
            await notify(self.cfg, "Autopilot needs you",
                         f"Skipped a destructive prompt: {q}",
                         sound=self.cfg.get("sound_on_destructive", True))
            return

        seq = self.cfg["send_format"].format(n=choice)
        try:
            await sess.async_send_text(seq)
        except Exception as e:
            log(f"ERROR send: {e}  sid={sid[:8]}")
            return
        st["handled"] = h
        st["cooldown_until"] = now + self.cfg["cooldown_seconds"]
        tag = "PRESS⚡" if destructive else "PRESS "  # ⚡ = answered a destructive prompt
        log(f"{tag} {choice} ({count} opts) [{q}]  sid={sid[:8]}")
        verb = "Pressed (destructive!)" if destructive else "Pressed"
        await notify(self.cfg, "Autopilot answered", f"{verb} {choice}: {q}",
                     sound=(self.cfg.get("sound_on_destructive", True) if destructive else None))

    async def maybe_focus(self, sess):
        enabled = self.cfg.get("focus_on_skip", True)
        if not enabled:
            return
        try:
            win = self.app.current_terminal_window
            focused = (win.current_tab.current_session.session_id
                       if win and win.current_tab and win.current_tab.current_session
                       else None)
        except Exception:
            focused = None
        if should_focus(focused, sess.session_id, enabled):
            await focus_session(self.app, sess)

    def write_state(self, snapshot):
        try:
            with open(STATE_PATH, "w") as f:
                json.dump(snapshot, f)
        except Exception:
            pass

    def write_dashboard(self, snapshot):
        try:
            tabs = snapshot.get("tabs", {})
            glob = snapshot.get("global", {})
            rows = "".join(
                f"<li>🤖{'⚡' if a.get('all') else ''} {(a.get('name') or sid[:8])}</li>"
                for sid, a in tabs.items()
            ) or "<li class=dim>(no armed tabs)</li>"
            logs = "".join(f"<div class=log>{ln.strip()}</div>"
                           for ln in recent_log(10)) or "<div class=dim>no actions yet</div>"
            status = "⏸ PAUSED" if snapshot["paused"] else "● active"
            if glob.get("answer_destructive"):
                status += " · ⚡all"
            html = f"""<!doctype html><meta charset=utf-8>
<meta http-equiv=refresh content=2>
<style>
 body{{font:12px -apple-system,Menlo,monospace;margin:8px;color:#ddd;background:#1e1e1e}}
 h3{{margin:4px 0;font-size:12px}} ul{{margin:4px 0;padding-left:16px}}
 .dim{{color:#888}} .log{{color:#9cdcfe;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
 .hd{{display:flex;justify-content:space-between}} .pill{{color:#3fa34d}}
</style>
<div class=hd><b>Autopilot</b><span class=pill>{status} · {glob.get('rule', '')}</span></div>
<h3>Armed tabs</h3><ul>{rows}</ul>
<h3>Recent</h3>{logs}
<div class=dim style=margin-top:6px>toggle: ⌘⌥A · pause: <code>autopilot pause</code></div>"""
            with open(DASHBOARD_PATH, "w") as f:
                f.write(html)
        except Exception:
            pass


# ──────────────────── status-bar knob value mapping ───────────────
_knob_cache = {}


def sync_knobs_to_config(knobs):
    """Persist knob values into config.json (only when they actually change)."""
    updates = {}
    if "rule" in knobs and knobs["rule"]:
        updates["rule"] = knobs["rule"]
    if "idle_seconds" in knobs and knobs["idle_seconds"]:
        try:
            updates["idle_seconds"] = float(knobs["idle_seconds"])
        except Exception:
            pass
    if "notify" in knobs:
        updates["notify"] = bool(knobs["notify"])
    if "answer_destructive" in knobs:
        updates["answer_destructive"] = bool(knobs["answer_destructive"])
    for key in ("armed_color", "paused_color"):
        hx = _color_knob_to_hex(knobs.get(key))
        if hx:
            updates[key] = hx
    if updates and updates != {k: _knob_cache.get(k) for k in updates}:
        _knob_cache.update(updates)
        save_config_merge(updates)


# ─────────────────────────── registration ─────────────────────────
async def register_statusbar(connection, app, cfg):
    knobs = [
        iterm2.StringKnob("Rule (binary-only|always-1|press-last)",
                          "binary-only", cfg["rule"], "rule"),
        iterm2.PositiveFloatingPointKnob("Idle seconds", cfg["idle_seconds"],
                                         "idle_seconds"),
        iterm2.CheckboxKnob("Notify on action", cfg["notify"], "notify"),
        iterm2.CheckboxKnob("Answer destructive prompts (all armed tabs)",
                            cfg["answer_destructive"], "answer_destructive"),
        iterm2.ColorKnob("Armed tab color",
                         hex_to_color(cfg["armed_color"]), "armed_color"),
        iterm2.ColorKnob("Paused tab color",
                         hex_to_color(cfg["paused_color"]), "paused_color"),
    ]
    component = iterm2.StatusBarComponent(
        short_description="Autopilot",
        detailed_description="Arm/disarm this tab for auto-answering idle prompts.",
        knobs=knobs,
        exemplar="🤖 ON",
        update_cadence=None,
        identifier=SB_IDENTIFIER,
    )

    @iterm2.StatusBarRPC
    async def coro(knobs, arm=iterm2.Reference("user.autopilot?"),
                   allv=iterm2.Reference("user.autopilot_all?")):
        try:
            sync_knobs_to_config(knobs)
        except Exception:
            pass
        if os.path.exists(PAUSE_PATH):
            return "⏸ paused"
        if arm == "on":
            eff_all = (allv == "on") or bool(load_config().get("answer_destructive"))
            return "🤖⚡ ON" if eff_all else "🤖 ON"
        # ⚡ even when not armed, if this tab's own override is set (honest signal).
        return "⚡ off" if allv == "on" else "· off"

    async def onclick(session_id):
        await toggle_session(app, session_id, cfg["marker"])

    await component.async_register(connection, coro, onclick=onclick)


async def _read_http_request(reader):
    """Read a full HTTP request (request line + headers + Content-Length body) and
    return the raw bytes. Tolerant of missing/short body."""
    raw = b""
    # headers terminate at the first blank line
    while b"\r\n\r\n" not in raw and b"\n\n" not in raw:
        chunk = await reader.readline()
        if not chunk:
            break
        raw += chunk
    # figure out Content-Length and read the body
    head = raw.split(b"\r\n\r\n", 1)[0] if b"\r\n\r\n" in raw else raw.split(b"\n\n", 1)[0]
    clen = 0
    for ln in head.split(b"\n"):
        if ln.lower().startswith(b"content-length:"):
            try:
                clen = int(ln.split(b":", 1)[1].strip())
            except Exception:
                clen = 0
            break
    if clen:
        sep = b"\r\n\r\n" if b"\r\n\r\n" in raw else b"\n\n"
        already = len(raw.split(sep, 1)[1]) if sep in raw else 0
        remaining = clen - already
        if remaining > 0:
            try:
                raw += await reader.readexactly(remaining)
            except Exception:
                pass
    return raw


def _make_dashboard_handler(app, ap, nonce):
    """Build the per-server HTTP request router, closing over the iTerm app, the live
    Autopilot instance (so /rescan mutates the instance the tick loop reads), and a
    per-start nonce that authenticates every mutating POST.

    Every branch is defensive: any error answers 500 and the server keeps looping so a
    panel bug can never stop the auto-answer loop."""
    async def handler(reader, writer):
        try:
            raw = await _read_http_request(reader)
            req = panel.parse_http_request(raw)
            method = req.get("method", "GET")
            path = req.get("path", "/")
            query = req.get("query", {})
            headers = req.get("headers", {})
            body_str = req.get("body", "") or ""

            if method == "GET":
                if path == "/":
                    resp = panel.html_response(panel.render_page(nonce))
                elif path == "/state":
                    try:
                        with open(STATE_PATH, "rb") as f:
                            state = json.loads(f.read() or b"{}")
                    except Exception:
                        state = {}
                    resp = panel.json_response(state)
                elif path == "/log":
                    resp = panel.json_response(
                        {"lines": [ln.rstrip() for ln in recent_log(40)]})
                else:
                    resp = panel.json_response({"error": "not found"}, 404)
            elif method == "POST":
                if not panel.check_token(headers, query, nonce):
                    resp = panel.json_response({"error": "bad token"}, 403)
                else:
                    try:
                        body = json.loads(body_str) if body_str.strip() else {}
                    except Exception:
                        body = {}
                    if not isinstance(body, dict):
                        body = {}
                    resp = await _dispatch_post(app, ap, path, body, query)
            else:
                resp = panel.json_response({"error": "not found"}, 404)

            writer.write(resp)
            await writer.drain()
        except Exception as e:
            log(f"panel handler error: {e}")
            try:
                writer.write(panel.json_response({"error": "internal"}, 500))
                await writer.drain()
            except Exception:
                pass
        finally:
            try:
                writer.close()
            except Exception:
                pass
    return handler


async def _dispatch_post(app, ap, path, body, query):
    """Dispatch an authenticated POST to its action. Returns response bytes."""
    if path == "/config":
        updates = body if isinstance(body, dict) else {}
        save_config_merge(updates)
        return panel.json_response({"ok": True})

    if path == "/preset":
        name = body.get("name")
        ups = apply_preset(name)
        if ups:
            save_config_merge(ups)
        return panel.json_response({"ok": bool(ups)})

    if path == "/tab":
        sid = body.get("sid")
        key = body.get("key")
        value = body.get("value")
        varmap = {
            "armed": "user.autopilot",
            "all": "user.autopilot_all",
            "dry_run": "user.autopilot_dryrun",
            "rule": "user.autopilot_rule",
        }
        varname = varmap.get(key)
        sess = app.get_session_by_id(sid) if sid else None
        if sess and varname:
            setval = value if key == "rule" else ("on" if value else "off")
            await sess.async_set_variable(varname, setval)
        return panel.json_response({"ok": True})

    if path == "/rescan":
        try:
            ap.detected = detect_tools()
        except Exception:
            ap.detected = {}
        return panel.json_response({"ok": True, "tools": list(ap.detected.keys())})

    if path == "/learn":
        pattern = body.get("pattern")
        action = body.get("action")
        if action == "add" and pattern is not None:
            cur = list((load_config().get("cc_policy") or {}).get("allow", []))
            if pattern not in cur:
                cur.append(pattern)
            pol = dict(load_config().get("cc_policy") or {})
            pol["allow"] = cur
            save_config_merge({"cc_policy": pol})
        # add and dismiss both drop the candidate from learn.json
        if action in ("add", "dismiss") and pattern is not None:
            try:
                items = read_learn_candidates()
                items = [it for it in items
                         if not (isinstance(it, dict) and it.get("pattern") == pattern)]
                with open(LEARN_PATH, "w") as f:
                    json.dump(items, f)
            except Exception:
                pass
        return panel.json_response({"ok": True})

    if path == "/activate":
        sid = body.get("sid") or query.get("sid")
        sess = app.get_session_by_id(sid) if sid else None
        if sess:
            await focus_session(app, sess)
        return panel.json_response({"ok": True})

    if path == "/pause":
        try:
            open(PAUSE_PATH, "w").close()
        except Exception:
            pass
        return panel.json_response({"ok": True})

    if path == "/resume":
        try:
            if os.path.exists(PAUSE_PATH):
                os.remove(PAUSE_PATH)
        except Exception:
            pass
        return panel.json_response({"ok": True})

    return panel.json_response({"error": "not found"}, 404)


async def register_toolbelt(connection, app, ap):
    """iTerm rejects file:// (REQUEST_MALFORMED), so serve over localhost http.
    Now an interactive router (panel.py) backed by `app` (iTerm sessions) and `ap`
    (the live Autopilot instance the tick loop reads — so /rescan mutates the same
    .detected the daemon writes to state.json). A per-start nonce authenticates POSTs.
    Returns the server so the caller can keep a reference (prevents GC)."""
    nonce = secrets.token_hex(16)
    handler = _make_dashboard_handler(app, ap, nonce)
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
    await iterm2.tool.async_register_web_view_tool(
        connection, "Autopilot", TOOL_IDENTIFIER, True, url)
    log(f"toolbelt serving on {url}")
    return server


# ───────────────────────────── main ───────────────────────────────
async def main(connection):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    cfg = load_config()
    app = await iterm2.async_get_app(connection)

    # Hotkey: ⌘⌥A → Invoke Script Function → autopilot_toggle(session_id: id)
    @iterm2.RPC
    async def autopilot_toggle(session_id):
        await toggle_session(app, session_id, cfg["marker"])
    try:
        await autopilot_toggle.async_register(connection)
        log("registered hotkey RPC")
    except Exception as e:
        log(f"RPC register failed: {e}")

    # Hotkey: ⌘⌥⇧A → Invoke Script Function → autopilot_toggle_all(session_id: id)
    # Per-tab override: make THIS tab answer destructive prompts too.
    @iterm2.RPC
    async def autopilot_toggle_all(session_id):
        newv = await toggle_answer_all(app, session_id)
        log(f"answer-all {newv} sid={(session_id or '')[:8]}")
    try:
        await autopilot_toggle_all.async_register(connection)
        log("registered answer-all hotkey RPC")
    except Exception as e:
        log(f"answer-all RPC register failed: {e}")

    # Hotkey: ⌘⌥D → toggle this tab's dry-run override (user.autopilot_dryrun).
    @iterm2.RPC
    async def autopilot_toggle_dry(session_id):
        newv = await toggle_var(app, session_id, "user.autopilot_dryrun")
        log(f"dry-run {newv} sid={(session_id or '')[:8]}")
    try:
        await autopilot_toggle_dry.async_register(connection)
        log("registered toggle-dry hotkey RPC")
    except Exception as e:
        log(f"toggle-dry RPC register failed: {e}")

    # Status bar component (settings knobs + click-to-toggle) — non-fatal.
    try:
        await register_statusbar(connection, app, cfg)
        log("registered status bar component")
    except Exception as e:
        log(f"status bar register failed (core loop continues): {e}")

    # The single Autopilot instance that backs BOTH the tick loop and the panel.
    # Sharing it is what makes a panel POST /rescan affect the state.json the loop
    # writes (ap.detected is read by tick()).
    ap = Autopilot(app)

    # Hotkey: ⌘⌥J → jump to the next armed tab that needs attention (wraps around).
    # Defined AFTER `ap` so it can read the live attention counts the tick loop maintains.
    @iterm2.RPC
    async def autopilot_focus_next(session_id):
        try:
            sessions = all_sessions(app)
            ids = [s.session_id for s in sessions]
            start = ids.index(session_id) + 1 if session_id in ids else 0
            ordered = sessions[start:] + sessions[:start]
            for s in ordered:
                if ap.s.get(s.session_id, {}).get("attention", 0) > 0:
                    await focus_session(app, s)
                    return
        except Exception as e:
            log(f"focus-next error: {e}")
    try:
        await autopilot_focus_next.async_register(connection)
        log("registered focus-next hotkey RPC")
    except Exception as e:
        log(f"focus-next RPC register failed: {e}")

    # Toolbelt dashboard — served over localhost http; non-fatal.
    # NOTE: _dash_server is held in this long-lived scope so it isn't garbage-collected.
    _dash_server = None
    try:
        _dash_server = await register_toolbelt(connection, app, ap)
        log("registered toolbelt panel")
    except Exception as e:
        log(f"toolbelt register failed (core loop continues): {e}")

    log(f"daemon started (rule={cfg['rule']}, idle={cfg['idle_seconds']}s)")
    while True:
        try:
            await ap.tick()
        except Exception as e:
            log(f"tick error: {e}")
        await asyncio.sleep(ap.cfg["poll_seconds"])


iterm2.run_forever(main)
