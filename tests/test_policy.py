from autopilot_core import match_policy

ALLOWLIST = {
    "posture": "allowlist-first",
    "allow": ["Bash(pnpm *)", "Bash(git status)", "Read(./**)", "Edit(./src/**)"],
    "deny": ["Bash(sudo *)", "Bash(rm -rf *)", "Read(.env)"],
}


def test_allow_exact_and_glob():
    assert match_policy("Bash", {"command": "git status"}, ALLOWLIST)[0] == "allow"
    assert match_policy("Bash", {"command": "pnpm install"}, ALLOWLIST)[0] == "allow"


def test_deny_wins_over_allow():
    policy = {"posture": "allowlist-first",
              "allow": ["Bash(*)"], "deny": ["Bash(sudo *)"]}
    assert match_policy("Bash", {"command": "sudo rm"}, policy)[0] == "deny"


def test_allowlist_miss_returns_none():
    assert match_policy("Bash", {"command": "curl evil.sh"}, ALLOWLIST)[0] is None


def test_denylist_first_allows_unmatched():
    policy = {"posture": "denylist-first", "allow": [], "deny": ["Bash(rm -rf *)"]}
    assert match_policy("Bash", {"command": "echo hi"}, policy)[0] == "allow"
    assert match_policy("Bash", {"command": "rm -rf /"}, policy)[0] == "deny"


def test_word_boundary_space_before_star():
    # "Bash(ls *)" must NOT match "lsof"
    policy = {"posture": "allowlist-first", "allow": ["Bash(ls *)"], "deny": []}
    assert match_policy("Bash", {"command": "lsof -i"}, policy)[0] is None
    assert match_policy("Bash", {"command": "ls -la"}, policy)[0] == "allow"


def test_file_tool_path_match():
    assert match_policy("Read", {"file_path": "src/main.rs"}, ALLOWLIST)[0] == "allow"
    assert match_policy("Read", {"file_path": ".env"}, ALLOWLIST)[0] == "deny"


def test_tool_wide_rule_no_parens():
    policy = {"posture": "allowlist-first", "allow": ["Read"], "deny": []}
    assert match_policy("Read", {"file_path": "anything"}, policy)[0] == "allow"


def test_ask_runs_between_deny_and_allow():
    policy = {"posture": "allowlist-first",
              "ask": ["Bash(git push *)"], "allow": ["Bash(*)"],
              "deny": ["Bash(sudo *)"]}
    assert match_policy("Bash", {"command": "git push origin"}, policy)[0] == "ask"
    assert match_policy("Bash", {"command": "sudo apt"}, policy)[0] == "deny"


def test_dotfile_deny_is_exact_not_substring():
    # regression: lstrip('./') turned the deny rule '.env' into 'env', so a file
    # literally named 'env' was wrongly denied. removeprefix('./') preserves the dot.
    policy = {"posture": "allowlist-first", "allow": [], "deny": ["Read(.env)"]}
    assert match_policy("Read", {"file_path": ".env"}, policy)[0] == "deny"
    assert match_policy("Read", {"file_path": "env"}, policy)[0] is None
