from autopilot_core import (
    effective_cc_policy,
    is_runaway,
    learn_key,
    prune_recent,
)

CC_POLICY = {
    "posture": "allowlist-first",
    "allow": ["Bash(git status)", "Bash(npm *)"],
    "deny": ["Bash(sudo *)", "Bash(rm -rf *)"],
    "ask": ["Bash(curl *)"],
}


# ── effective_cc_policy ───────────────────────────────────────────
def test_effective_merges_and_dedupes_preserving_order():
    detected = {
        "git": ["Bash(git status)", "Bash(git diff)"],  # first dupes cc_policy allow
        "npm": ["Bash(npm install)"],
    }
    project = ["Bash(make build)", "Bash(npm *)"]  # last dupes cc_policy allow
    eff = effective_cc_policy(CC_POLICY, detected, project)
    assert eff["allow"] == [
        "Bash(git status)",
        "Bash(npm *)",
        "Bash(git diff)",
        "Bash(npm install)",
        "Bash(make build)",
    ]


def test_effective_preserves_posture_deny_ask():
    eff = effective_cc_policy(CC_POLICY, {})
    assert eff["posture"] == "allowlist-first"
    assert eff["deny"] == ["Bash(sudo *)", "Bash(rm -rf *)"]
    assert eff["ask"] == ["Bash(curl *)"]


def test_effective_defaults_when_missing():
    eff = effective_cc_policy({}, {})
    assert eff["posture"] == "allowlist-first"
    assert eff["allow"] == []
    assert eff["deny"] == []
    assert eff["ask"] == []


def test_effective_no_project_pats():
    eff = effective_cc_policy(CC_POLICY, {"git": ["Bash(git diff)"]})
    assert eff["allow"] == ["Bash(git status)", "Bash(npm *)", "Bash(git diff)"]


# ── learn_key ─────────────────────────────────────────────────────
def test_learn_key_bash_command():
    assert learn_key("Bash", {"command": "npm run build"}) == "Bash(npm *)"


def test_learn_key_powershell_command():
    assert learn_key("PowerShell", {"command": "  Get-ChildItem -Path ."}) == "PowerShell(Get-ChildItem *)"


def test_learn_key_no_arg_command():
    assert learn_key("Bash", {"command": ""}) == "Bash"
    assert learn_key("Bash", {}) == "Bash"
    assert learn_key("Bash", None) == "Bash"


def test_learn_key_read_file_path():
    assert learn_key("Read", {"file_path": "/tmp/x.py"}) == "Read(/tmp/x.py)"


def test_learn_key_edit_path_fallback():
    assert learn_key("Edit", {"path": "/tmp/y.py"}) == "Edit(/tmp/y.py)"


def test_learn_key_write_empty_path():
    assert learn_key("Write", {}) == "Write()"


def test_learn_key_other_tool():
    assert learn_key("WebFetch", {"url": "https://x"}) == "WebFetch"


# ── prune_recent ──────────────────────────────────────────────────
def test_prune_recent_drops_old():
    ts = [0.0, 30.0, 59.0, 100.0]
    now = 100.0
    # window=60: keep t where 100 - t < 60, i.e. t > 40
    assert prune_recent(ts, now) == [59.0, 100.0]


def test_prune_recent_window():
    ts = [40.0, 90.0]
    assert prune_recent(ts, 100.0, window=20.0) == [90.0]


# ── is_runaway ────────────────────────────────────────────────────
def test_is_runaway_at_threshold():
    ts = [100.0] * 30
    assert is_runaway(ts, 100.0, max_per_min=30) is True


def test_is_runaway_over_threshold():
    ts = [100.0] * 31
    assert is_runaway(ts, 100.0, max_per_min=30) is True


def test_is_runaway_under_threshold():
    ts = [100.0] * 29
    assert is_runaway(ts, 100.0, max_per_min=30) is False


def test_is_runaway_ignores_old():
    ts = [0.0] * 40 + [100.0] * 5
    assert is_runaway(ts, 100.0, max_per_min=30) is False
