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
import re
import time

import iterm2

CONFIG_DIR = os.path.expanduser("~/.config/iterm-autopilot")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LOG_PATH = os.path.join(CONFIG_DIR, "actions.log")
STATE_PATH = os.path.join(CONFIG_DIR, "state.json")
PAUSE_PATH = os.path.join(CONFIG_DIR, "paused")
DASHBOARD_PATH = os.path.join(CONFIG_DIR, "dashboard.html")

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
    "tab_colors": True,
    "armed_color": "#3fa34d",     # green
    "paused_color": "#e0a73a",    # amber
    "answer_all_color": "#c2502f",  # red — tab will press destructive prompts
    "destructive_words": [
        "delete", "remove", "overwrite", "force", "reset",
        "drop", "wipe", "rm ", "deploy", "push", "discard", "revert",
    ],
}

OPTION_RE = re.compile(r"^[\s│┃|>❯›❭*\-]*(\d+)[.)]\s+\S")
DECO = " \t│┃|>❯›❭*-"


# ───────────────────────────── config ─────────────────────────────
def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH) as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"[autopilot] bad config, using defaults: {e}")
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


# ───────────────────────── prompt detection ───────────────────────
def find_options(lines):
    """Find the option block as the LAST `1.` followed by `2.`, `3.`, … scanning
    downward (allowing one blank line between). Anchoring on the last `1.` ignores
    stray numbered text in a command/preview shown ABOVE the prompt (Claude Code
    bash-permission prompts render the command first, then the options)."""
    one_idx = None
    for i, l in enumerate(lines):
        m = OPTION_RE.match(l)
        if m and int(m.group(1)) == 1:
            one_idx = i
    if one_idx is None:
        return None
    block = [(one_idx, 1)]
    expected = 2
    blanks = 0
    j = one_idx + 1
    while j < len(lines):
        m = OPTION_RE.match(lines[j])
        if m and int(m.group(1)) == expected:
            block.append((j, expected))
            expected += 1
            blanks = 0
        elif lines[j].strip() == "":
            blanks += 1
            if blanks > 1:
                break
        else:
            break
        j += 1
    return block


def decide(num_options, rule):
    if rule == "always-1":
        return 1
    if rule == "press-last":
        return num_options
    return 1 if num_options == 2 else None  # binary-only


def extract_question(lines, first_opt_idx):
    out = []
    for i in range(first_opt_idx - 1, -1, -1):
        s = lines[i].strip(DECO).strip()
        if not s:
            if out:
                break
            continue
        out.append(s)
        if len(out) >= 2:
            break
    return " ".join(reversed(out))[:200]


def is_destructive(text, words):
    t = text.lower()
    return any(w in t for w in words)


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


async def notify(cfg, title, msg):
    if not cfg.get("notify"):
        return
    msg = msg.replace('"', "'")[:180]
    title = title.replace('"', "'")
    try:
        p = await asyncio.create_subprocess_exec(
            "osascript", "-e",
            f'display notification "{msg}" with title "{title}"',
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


def strip_markers(name, markers):
    """Remove any leading autopilot markers (in any order) so we can rebuild the prefix."""
    s = (name or "").strip()
    while True:
        for m in markers:
            if m and s.startswith(m):
                s = s[len(m):].strip()
                break
        else:
            return s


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
    h = (h or "").lstrip("#")
    if len(h) != 6:
        return None
    try:
        return iterm2.Color(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except Exception:
        return None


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

    def st(self, sid):
        return self.s.setdefault(sid, {
            "hash": None, "last_change": 0.0,
            "cooldown_until": 0.0, "handled": None})

    async def tick(self):
        self.cfg = load_config()  # reload so knob/config edits take effect live
        paused = os.path.exists(PAUSE_PATH)
        glob_all = bool(self.cfg.get("answer_destructive"))
        snapshot = {"paused": paused, "rule": self.cfg["rule"],
                    "answer_destructive": glob_all, "armed": []}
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
            # Effective: this tab will answer destructive prompts if its own override is
            # set, OR it's armed and the global flag is on.
            eff_all = per_tab_all or (armed and glob_all)
            await set_markers(sess, armed, eff_all, self.cfg["marker"], self.cfg["all_marker"])
            await self.reconcile_color(sess, armed, paused, eff_all)
            if not armed:
                self.s.pop(sid, None)
                continue
            snapshot["armed"].append(
                {"id": sid, "name": await session_name(sess), "all": eff_all})
            if not paused:
                await self.evaluate(sess, now, eff_all)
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

    async def evaluate(self, sess, now, eff_all):
        sid = sess.session_id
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
            return
        if now < st["cooldown_until"]:
            return
        if now - st["last_change"] < self.cfg["idle_seconds"]:
            return
        if st["handled"] == h:
            return

        opts = find_options(lines)
        if self.cfg.get("debug"):
            # raw repr of the bottom lines so hidden/leading chars are visible
            dump = " ".join(repr(l) for l in lines[-14:] if l.strip())
            log(f"DEBUG idle sid={sid[:8]} options={len(opts) if opts else 0} "
                f"lines={dump[:700]}")
        if not opts:
            if self.cfg.get("debug"):
                st["handled"] = h   # dedupe debug spam; any real change resets the hash
            return
        count = len(opts)
        q = extract_question(lines, opts[0][0])
        choice = decide(count, self.cfg["rule"])
        if self.cfg.get("debug"):
            log(f"DEBUG idle, {count} options, rule={self.cfg['rule']} "
                f"-> choice={choice} sid={sid[:8]} q=[{q}]")

        if choice is None:
            st["handled"] = h
            log(f"LEAVE   ({count} opts) [{q}]  sid={sid[:8]}")
            return
        destructive = is_destructive(text, self.cfg["destructive_words"])
        if destructive and not eff_all:
            st["handled"] = h
            log(f"SKIP-destructive ({count} opts) [{q}]  sid={sid[:8]}")
            await notify(self.cfg, "Autopilot needs you",
                         f"Skipped a destructive prompt: {q}")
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
        await notify(self.cfg, "Autopilot answered", f"{verb} {choice}: {q}")

    def write_state(self, snapshot):
        try:
            with open(STATE_PATH, "w") as f:
                json.dump(snapshot, f)
        except Exception:
            pass

    def write_dashboard(self, snapshot):
        try:
            rows = "".join(
                f"<li>🤖{'⚡' if a.get('all') else ''} {(a['name'] or a['id'][:8])}</li>"
                for a in snapshot["armed"]
            ) or "<li class=dim>(no armed tabs)</li>"
            logs = "".join(f"<div class=log>{l.strip()}</div>"
                           for l in recent_log(10)) or "<div class=dim>no actions yet</div>"
            status = "⏸ PAUSED" if snapshot["paused"] else "● active"
            if snapshot.get("answer_destructive"):
                status += " · ⚡all"
            html = f"""<!doctype html><meta charset=utf-8>
<meta http-equiv=refresh content=2>
<style>
 body{{font:12px -apple-system,Menlo,monospace;margin:8px;color:#ddd;background:#1e1e1e}}
 h3{{margin:4px 0;font-size:12px}} ul{{margin:4px 0;padding-left:16px}}
 .dim{{color:#888}} .log{{color:#9cdcfe;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
 .hd{{display:flex;justify-content:space-between}} .pill{{color:#3fa34d}}
</style>
<div class=hd><b>Autopilot</b><span class=pill>{status} · {snapshot['rule']}</span></div>
<h3>Armed tabs</h3><ul>{rows}</ul>
<h3>Recent</h3>{logs}
<div class=dim style=margin-top:6px>toggle: ⌘⌥A · pause: <code>autopilot pause</code></div>"""
            with open(DASHBOARD_PATH, "w") as f:
                f.write(html)
        except Exception:
            pass


# ──────────────────── status-bar knob value mapping ───────────────
_knob_cache = {}


def _color_knob_to_hex(v):
    """ColorKnob payload format isn't firmly documented — handle the likely
    shapes defensively and fall back to None (keeps config value) on anything odd."""
    try:
        if v is None:
            return None
        if isinstance(v, str):
            return v if v.startswith("#") else "#" + v
        if isinstance(v, dict):
            # iTerm color dicts use 0..1 float components.
            def comp(*keys):
                for k in keys:
                    if k in v:
                        return v[k]
                return None
            r = comp("Red Component", "red", "r")
            g = comp("Green Component", "green", "g")
            b = comp("Blue Component", "blue", "b")
            if None in (r, g, b):
                return None
            scale = 255 if max(r, g, b) <= 1.0 else 1
            return "#%02x%02x%02x" % (int(r * scale), int(g * scale), int(b * scale))
    except Exception:
        pass
    return None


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


async def _dashboard_http_handler(reader, writer):
    """Serve dashboard.html on each request (iTerm's webview polls via meta-refresh)."""
    try:
        await reader.readline()                 # request line
        while True:                             # drain headers
            line = await reader.readline()
            if line in (b"\r\n", b"\n", b""):
                break
        try:
            with open(DASHBOARD_PATH, "rb") as f:
                body = f.read()
        except Exception:
            body = b"<!doctype html><meta http-equiv=refresh content=2>starting\xe2\x80\xa6"
        head = ("HTTP/1.1 200 OK\r\n"
                "Content-Type: text/html; charset=utf-8\r\n"
                "Cache-Control: no-store\r\n"
                "Connection: close\r\n"
                "Content-Length: %d\r\n\r\n" % len(body)).encode()
        writer.write(head + body)
        await writer.drain()
    except Exception:
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def register_toolbelt(connection):
    """iTerm rejects file:// (REQUEST_MALFORMED), so serve over localhost http.
    Returns the server so the caller can keep a reference (prevents GC)."""
    server = await asyncio.start_server(_dashboard_http_handler, "127.0.0.1", 0)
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

    # Status bar component (settings knobs + click-to-toggle) — non-fatal.
    try:
        await register_statusbar(connection, app, cfg)
        log("registered status bar component")
    except Exception as e:
        log(f"status bar register failed (core loop continues): {e}")

    # Toolbelt dashboard — served over localhost http; non-fatal.
    # NOTE: _dash_server is held in this long-lived scope so it isn't garbage-collected.
    _dash_server = None
    try:
        ap_for_dash = Autopilot(app)
        ap_for_dash.write_dashboard({"paused": False, "rule": cfg["rule"], "armed": []})
        _dash_server = await register_toolbelt(connection)
        log("registered toolbelt panel")
    except Exception as e:
        log(f"toolbelt register failed (core loop continues): {e}")

    log(f"daemon started (rule={cfg['rule']}, idle={cfg['idle_seconds']}s)")
    ap = Autopilot(app)
    while True:
        try:
            await ap.tick()
        except Exception as e:
            log(f"tick error: {e}")
        await asyncio.sleep(ap.cfg["poll_seconds"])


iterm2.run_forever(main)
