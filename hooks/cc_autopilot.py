#!/usr/bin/env python3
"""iterm-autopilot — Claude Code PreToolUse hook (runs under system python3).

Reads the tool call on stdin, resolves its iTerm tab via ITERM_SESSION_ID, and —
only when that tab is armed and the system is not paused — applies the shared
cc_policy (allowlist-first by default, with auto-detected + project-aware
additions) to emit an allow/deny/ask decision. A None decision (allowlist miss)
defers silently to the human. A runaway guard caps auto-allows/minute; dry-run
never emits an allow. The hook MUST NEVER crash a tool call: every read/write and
the whole body is wrapped, and any unexpected error exits 0 (no decision).
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from autopilot_core import (  # noqa: E402
    effective_cc_policy,
    is_runaway,
    match_policy,
    project_tools,
    prune_recent,
)

CONFIG_DIR = os.environ.get("ITERM_AUTOPILOT_DIR") or os.path.expanduser(
    "~/.config/iterm-autopilot"
)


def _load_json(name, default):
    """Read CONFIG_DIR/<name> as JSON; return `default` on any failure."""
    try:
        with open(os.path.join(CONFIG_DIR, name)) as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(name, data):
    """Write `data` as JSON to CONFIG_DIR/<name>; swallow any failure."""
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(os.path.join(CONFIG_DIR, name), "w") as f:
            json.dump(data, f)
    except Exception:
        pass


def _log(line):
    """Append a timestamped line to CONFIG_DIR/actions.log; swallow any failure."""
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(os.path.join(CONFIG_DIR, "actions.log"), "a") as f:
            f.write(f"{ts} {line}\n")
    except Exception:
        pass


def _emit(decision, reason):
    """Print the PreToolUse decision JSON to stdout (exit 0 still required by caller)."""
    out = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision,
            "permissionDecisionReason": f"iterm-autopilot: {reason}",
        }
    }
    sys.stdout.write(json.dumps(out))


def main():
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
    except Exception:
        return 0  # unparseable stdin -> defer to the human

    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        tool_input = {}
    cwd = payload.get("cwd") or os.getcwd()

    sid = os.environ.get("ITERM_SESSION_ID", "").split(":")[-1]
    if not sid:
        return 0  # no resolvable tab (tmux/ssh) -> degrade gracefully

    state = _load_json("state.json", {})
    if not isinstance(state, dict):
        return 0
    if state.get("paused"):
        return 0

    tabs = state.get("tabs") or {}
    tab = tabs.get(sid)
    if not isinstance(tab, dict) or not tab.get("armed"):
        return 0  # tab missing or not armed -> defer

    g = state.get("global") or {}
    dry = bool(tab.get("dry_run") or g.get("dry_run"))

    policy = effective_cc_policy(
        state.get("cc_policy") or {},
        state.get("detected_tools") or {},
        project_tools(cwd),
    )

    decision, reason = match_policy(tool_name, tool_input, policy)
    sid8 = sid[:8]

    if decision == "allow":
        now = time.time()
        rate = prune_recent(_load_json("cc_rate.json", []) or [], now)
        maxpm = int(g.get("runaway_max_per_min", 30))
        if is_runaway(rate, now, maxpm):
            _log(f"CC-THROTTLE {tool_name} sid={sid8} (runaway >{maxpm}/min)")
            return 0  # throttled -> defer to the human
        if dry:
            _log(f"CC-WOULD-ALLOW {tool_name} sid={sid8} ({reason})")
            return 0
        rate.append(now)
        _write_json("cc_rate.json", rate)
        _emit("allow", reason)
        _log(f"CC-ALLOW {tool_name} sid={sid8} ({reason})")
        return 0

    if decision in ("deny", "ask"):
        if dry:
            _log(f"CC-WOULD-{decision.upper()} {tool_name} sid={sid8} ({reason})")
            return 0
        _emit(decision, reason)
        _log(f"CC-{decision.upper()} {tool_name} sid={sid8} ({reason})")
        return 0

    return 0  # decision is None -> no output, defer to the human


if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except Exception:
        sys.exit(0)  # never crash a tool call
