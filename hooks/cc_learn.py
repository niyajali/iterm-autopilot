#!/usr/bin/env python3
"""iterm-autopilot PostToolUse hook — learn-on-approve.

Runs under the system `python3`. When a tool that the PreToolUse hook did NOT
auto-allow (an allowlist-first miss → decision None, or an explicit `ask`) runs
anyway, a human must have approved it. PostToolUse fires after the tool ran, so
we record the normalized pattern as an allow-list *candidate* (learn.json) with
a running count. The panel surfaces candidates for one-click promotion; we never
auto-add (preserving allowlist-first intent).

Never raises; always exits 0; emits nothing on stdout (PostToolUse needs no
decision).
"""
import json
import os
import sys
import time

# Resolve autopilot_core: the installer rewrites this with an absolute path; for
# the in-repo / test layout the module lives one directory up (the repo root).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from autopilot_core import (  # noqa: E402
    effective_cc_policy,
    learn_key,
    match_policy,
    project_tools,
)

CONFIG_DIR = os.environ.get("ITERM_AUTOPILOT_DIR") or os.path.expanduser(
    "~/.config/iterm-autopilot"
)


def _load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def _log(line):
    try:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(os.path.join(CONFIG_DIR, "actions.log"), "a") as f:
            f.write(f"{ts}  {line}\n")
    except Exception:
        pass


def main():
    try:
        payload = json.loads(sys.stdin.read() or "null")
    except Exception:
        return
    if not isinstance(payload, dict):
        return

    tool_name = payload.get("tool_name", "")
    tool_input = payload.get("tool_input", {})
    cwd = payload.get("cwd") or os.getcwd()

    sid = os.environ.get("ITERM_SESSION_ID", "").split(":")[-1]
    if not sid:
        return

    state = _load_json(os.path.join(CONFIG_DIR, "state.json"), {})
    if not isinstance(state, dict):
        return
    if state.get("paused"):
        return
    tab = (state.get("tabs") or {}).get(sid) or {}
    if not tab.get("armed"):
        return

    policy = effective_cc_policy(
        state.get("cc_policy") or {},
        state.get("detected_tools") or {},
        project_tools(cwd),
    )
    decision, _ = match_policy(tool_name, tool_input, policy)

    # Only learn when the hook did NOT auto-allow (None or 'ask'): a human
    # approved the escalation, so it's an allow-list candidate.
    if decision == "allow":
        return

    key = learn_key(tool_name, tool_input)
    learn_path = os.path.join(CONFIG_DIR, "learn.json")
    candidates = _load_json(learn_path, [])
    if not isinstance(candidates, list):
        candidates = []

    bumped = False
    for entry in candidates:
        if isinstance(entry, dict) and entry.get("pattern") == key:
            entry["count"] = int(entry.get("count", 0)) + 1
            bumped = True
            break
    if not bumped:
        candidates.append({"pattern": key, "count": 1})

    try:
        with open(learn_path, "w") as f:
            json.dump(candidates, f)
    except Exception:
        return

    _log(f"CC-LEARN {key} sid={sid[:8]}")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
