from autopilot_core import (
    decide,
    extract_question,
    find_options,
    is_destructive,
    looks_like_cc_permission,
    strip_markers,
)


def test_find_options_simple_block():
    lines = ["question?", "1. yes", "2. no"]
    assert find_options(lines) == [(1, 1), (2, 2)]


def test_find_options_anchors_on_last_one():
    # a stray "1." in a command preview above the real prompt must be ignored
    lines = ["run: sed -n 1,2p", "1. echo", "", "Proceed?", "1. yes", "2. no"]
    assert find_options(lines) == [(4, 1), (5, 2)]


def test_find_options_none_when_absent():
    assert find_options(["just text", "no options"]) is None


def test_decide_rules():
    assert decide(2, "binary-only") == 1
    assert decide(3, "binary-only") is None
    assert decide(3, "always-1") == 1
    assert decide(4, "press-last") == 4


def test_extract_question_joins_preceding_lines():
    lines = ["│ Do you want to proceed?", "1. yes", "2. no"]
    assert "Do you want to proceed?" in extract_question(lines, 1)


def test_is_destructive_matches_word():
    assert is_destructive("please delete the file", ["delete", "rm "])
    assert not is_destructive("list the files", ["delete", "rm "])


def test_strip_markers_removes_known_prefixes():
    assert strip_markers("🤖⚡ my-tab", ("🤖", "⚡")) == "my-tab"
    assert strip_markers("plain", ("🤖", "⚡")) == "plain"


def test_permission_prompt_detected():
    lines = ["Do you want to proceed?", "1. Yes", "2. Yes, and don't ask again",
             "3. No, and tell Claude what to do differently"]
    assert looks_like_cc_permission(lines) is True


def test_askuserquestion_not_flagged():
    lines = ["Which database should we use?", "1. Postgres", "2. SQLite", "3. MySQL"]
    assert looks_like_cc_permission(lines) is False
