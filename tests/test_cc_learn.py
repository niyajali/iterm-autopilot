"""Hermetic tests for the PostToolUse learn-on-approve hook (hooks/cc_learn.py).

Subprocess-invoked under the same python3, with a temp ITERM_AUTOPILOT_DIR,
ITERM_SESSION_ID, and a written state.json. Stdlib only.
"""
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(REPO, "hooks", "cc_learn.py")

SID = "w0t0p0:ABCDEF12-3456-7890-ABCD-EF1234567890"
SID_TAIL = SID.split(":")[-1]

CC_POLICY = {
    "posture": "allowlist-first",
    "allow": ["Bash(git status)", "Bash(ls *)"],
    "deny": ["Bash(rm -rf *)"],
    "ask": [],
}


def _state(armed=True, paused=False):
    return {
        "paused": paused,
        "cc_policy": CC_POLICY,
        "detected_tools": {},
        "tabs": {SID_TAIL: {"armed": armed}},
    }


def _run(tmp_path, payload, state, sid=SID):
    cfg = str(tmp_path)
    with open(os.path.join(cfg, "state.json"), "w") as f:
        json.dump(state, f)
    env = dict(os.environ)
    env["ITERM_AUTOPILOT_DIR"] = cfg
    if sid is None:
        env.pop("ITERM_SESSION_ID", None)
    else:
        env["ITERM_SESSION_ID"] = sid
    proc = subprocess.run(
        [sys.executable, HOOK],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
    )
    return proc


def _learn(tmp_path):
    p = os.path.join(str(tmp_path), "learn.json")
    if not os.path.exists(p):
        return None
    with open(p) as f:
        return json.load(f)


# An unmatched tool (allowlist-first miss) → human approved → learned.
NOT_ALLOWED = {"tool_name": "Bash", "tool_input": {"command": "gradle assemble"}, "cwd": "/proj"}
NOT_ALLOWED_KEY = "Bash(gradle *)"

# A tool covered by the allow-list → hook auto-allowed → NOT learned.
ALLOWED = {"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": "/proj"}


def test_not_allowed_is_learned_and_count_bumps(tmp_path):
    proc = _run(tmp_path, NOT_ALLOWED, _state())
    assert proc.returncode == 0
    assert proc.stdout == ""
    learned = _learn(tmp_path)
    assert learned == [{"pattern": NOT_ALLOWED_KEY, "count": 1}]

    proc = _run(tmp_path, NOT_ALLOWED, _state())
    assert proc.returncode == 0
    learned = _learn(tmp_path)
    assert learned == [{"pattern": NOT_ALLOWED_KEY, "count": 2}]


def test_allowed_tool_is_not_learned(tmp_path):
    proc = _run(tmp_path, ALLOWED, _state())
    assert proc.returncode == 0
    assert proc.stdout == ""
    # learn.json never written (or, if present, empty list)
    learned = _learn(tmp_path)
    assert learned in (None, [])


def test_ask_decision_is_learned(tmp_path):
    state = _state()
    state["cc_policy"] = dict(CC_POLICY, ask=["Bash(gradle *)"])
    proc = _run(tmp_path, NOT_ALLOWED, state)
    assert proc.returncode == 0
    assert _learn(tmp_path) == [{"pattern": NOT_ALLOWED_KEY, "count": 1}]


def test_unarmed_tab_does_not_learn(tmp_path):
    proc = _run(tmp_path, NOT_ALLOWED, _state(armed=False))
    assert proc.returncode == 0
    assert _learn(tmp_path) in (None, [])


def test_paused_does_not_learn(tmp_path):
    proc = _run(tmp_path, NOT_ALLOWED, _state(paused=True))
    assert proc.returncode == 0
    assert _learn(tmp_path) in (None, [])


def test_missing_sid_does_not_learn(tmp_path):
    proc = _run(tmp_path, NOT_ALLOWED, _state(), sid=None)
    assert proc.returncode == 0
    assert _learn(tmp_path) in (None, [])


def test_bad_stdin_exits_clean(tmp_path):
    cfg = str(tmp_path)
    with open(os.path.join(cfg, "state.json"), "w") as f:
        json.dump(_state(), f)
    env = dict(os.environ)
    env["ITERM_AUTOPILOT_DIR"] = cfg
    env["ITERM_SESSION_ID"] = SID
    proc = subprocess.run(
        [sys.executable, HOOK],
        input="not json{{{",
        capture_output=True,
        text=True,
        env=env,
    )
    assert proc.returncode == 0
    assert _learn(tmp_path) in (None, [])


def test_logs_cc_learn_line(tmp_path):
    _run(tmp_path, NOT_ALLOWED, _state())
    log = os.path.join(str(tmp_path), "actions.log")
    assert os.path.exists(log)
    with open(log) as f:
        contents = f.read()
    assert f"CC-LEARN {NOT_ALLOWED_KEY} sid={SID_TAIL[:8]}" in contents
