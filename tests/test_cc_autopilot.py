"""Subprocess tests for the PreToolUse hook (hooks/cc_autopilot.py).

Each test runs the hook as a real subprocess under system python3 with a private
ITERM_AUTOPILOT_DIR tmpdir and a written state.json, so the suite is hermetic and
exercises the actual stdin/stdout/exit contract Claude Code relies on.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_HOOK = os.path.join(_REPO, "hooks", "cc_autopilot.py")

_SID = "SID123"
_ITERM_SESSION_ID = "w0t0p0:" + _SID


def _state(**overrides):
    tab = {"armed": True, "all": False, "dry_run": False, "rule": "",
           "needs_attention": 0, "name": ""}
    tab.update(overrides.pop("tab", {}))
    st = {
        "paused": False,
        "global": {"dry_run": False, "runaway_max_per_min": 30},
        "cc_policy": {
            "posture": "allowlist-first",
            "allow": ["Bash(git status)", "Bash(ls *)"],
            "deny": ["Bash(rm -rf *)"],
            "ask": [],
        },
        "detected_tools": {},
        "tabs": {_SID: tab},
    }
    st.update(overrides)
    return st


def _run(tmpdir, state, tool_name, tool_input, session_id=_ITERM_SESSION_ID):
    with open(os.path.join(tmpdir, "state.json"), "w") as f:
        json.dump(state, f)
    env = dict(os.environ)
    env["ITERM_AUTOPILOT_DIR"] = tmpdir
    if session_id is None:
        env.pop("ITERM_SESSION_ID", None)
    else:
        env["ITERM_SESSION_ID"] = session_id
    stdin = json.dumps({
        "tool_name": tool_name, "tool_input": tool_input, "cwd": tmpdir,
    })
    proc = subprocess.run(
        [sys.executable, _HOOK], input=stdin, env=env,
        capture_output=True, text=True,
    )
    return proc


class CcAutopilotHookTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmpdir = self._td.name
        self.addCleanup(self._td.cleanup)

    def _decision(self, stdout):
        return json.loads(stdout)["hookSpecificOutput"]["permissionDecision"]

    def test_armed_allow_rule(self):
        p = _run(self.tmpdir, _state(), "Bash", {"command": "git status"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self._decision(p.stdout), "allow")

    def test_armed_deny_rule(self):
        p = _run(self.tmpdir, _state(), "Bash", {"command": "rm -rf /tmp/x"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self._decision(p.stdout), "deny")

    def test_armed_ask_rule(self):
        st = _state()
        st["cc_policy"]["ask"] = ["Bash(npm *)"]
        p = _run(self.tmpdir, st, "Bash", {"command": "npm publish"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self._decision(p.stdout), "ask")

    def test_unarmed_tab_empty(self):
        p = _run(self.tmpdir, _state(tab={"armed": False}),
                 "Bash", {"command": "git status"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "")

    def test_missing_tab_empty(self):
        st = _state()
        st["tabs"] = {}
        p = _run(self.tmpdir, st, "Bash", {"command": "git status"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "")

    def test_paused_empty(self):
        p = _run(self.tmpdir, _state(paused=True),
                 "Bash", {"command": "git status"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "")

    def test_no_session_id_empty(self):
        p = _run(self.tmpdir, _state(), "Bash", {"command": "git status"},
                 session_id=None)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "")

    def test_allowlist_miss_empty(self):
        # allowlist-first: an unmatched call defers to the human (no output).
        p = _run(self.tmpdir, _state(), "Bash", {"command": "echo hello"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "")

    def test_dry_run_tab_allow_empty(self):
        # dry_run tab + allow rule -> empty stdout, only a WOULD-ALLOW logged.
        p = _run(self.tmpdir, _state(tab={"dry_run": True}),
                 "Bash", {"command": "git status"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "")
        with open(os.path.join(self.tmpdir, "actions.log")) as f:
            log = f.read()
        self.assertIn("CC-WOULD-ALLOW", log)
        # never recorded a real allow in the rate file
        self.assertFalse(os.path.exists(os.path.join(self.tmpdir, "cc_rate.json")))

    def test_global_dry_run_allow_empty(self):
        st = _state()
        st["global"]["dry_run"] = True
        p = _run(self.tmpdir, st, "Bash", {"command": "git status"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "")

    def test_allow_logs_and_records_rate(self):
        p = _run(self.tmpdir, _state(), "Bash", {"command": "git status"})
        self.assertEqual(self._decision(p.stdout), "allow")
        with open(os.path.join(self.tmpdir, "actions.log")) as f:
            self.assertIn("CC-ALLOW", f.read())
        with open(os.path.join(self.tmpdir, "cc_rate.json")) as f:
            self.assertEqual(len(json.load(f)), 1)

    def test_runaway_throttles(self):
        import time
        now = time.time()
        with open(os.path.join(self.tmpdir, "cc_rate.json"), "w") as f:
            json.dump([now] * 30, f)  # already at the default cap
        p = _run(self.tmpdir, _state(), "Bash", {"command": "git status"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, "")
        with open(os.path.join(self.tmpdir, "actions.log")) as f:
            self.assertIn("CC-THROTTLE", f.read())

    def test_bad_stdin_exits_zero(self):
        env = dict(os.environ)
        env["ITERM_AUTOPILOT_DIR"] = self.tmpdir
        env["ITERM_SESSION_ID"] = _ITERM_SESSION_ID
        proc = subprocess.run(
            [sys.executable, _HOOK], input="not json", env=env,
            capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, "")

    def test_project_tools_extends_allow(self):
        # a package.json script in cwd is auto-allowed without being in cc_policy.
        with open(os.path.join(self.tmpdir, "package.json"), "w") as f:
            json.dump({"scripts": {"build": "tsc"}}, f)
        p = _run(self.tmpdir, _state(), "Bash", {"command": "npm run build"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(self._decision(p.stdout), "allow")


if __name__ == "__main__":
    unittest.main()
