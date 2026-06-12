from autopilot_core import PRESETS, apply_preset, should_focus, validate_config

DEFAULTS = {"idle_seconds": 8, "rule": "binary-only", "notify": True}


def test_validate_passes_good_config():
    clean, errors = validate_config({"idle_seconds": 5, "rule": "always-1"}, DEFAULTS)
    assert errors == []
    assert clean["idle_seconds"] == 5
    assert clean["rule"] == "always-1"


def test_validate_rejects_bad_rule():
    clean, errors = validate_config({"rule": "bogus"}, DEFAULTS)
    assert any("rule" in e for e in errors)
    assert clean["rule"] == "binary-only"  # fell back to default


def test_validate_flags_unknown_key_and_wrong_type():
    clean, errors = validate_config({"nope": 1, "idle_seconds": "eight"}, DEFAULTS)
    assert any("unknown key" in e for e in errors)
    assert any("idle_seconds" in e for e in errors)
    assert clean["idle_seconds"] == 8  # kept default


def test_apply_preset_known_and_unknown():
    assert apply_preset("conservative")["rule"] == "binary-only"
    assert apply_preset("yolo")["answer_destructive"] is True
    assert apply_preset("does-not-exist") == {}


def test_presets_have_three_named():
    assert set(PRESETS) == {"conservative", "aggressive", "yolo"}


def test_presets_carry_complete_cc_policy():
    cons = apply_preset("conservative")["cc_policy"]
    assert cons["posture"] == "allowlist-first"
    assert "Bash(rm -rf *)" in cons["deny"]
    assert "Bash(git status)" in cons["allow"]
    assert cons["ask"] == []

    aggr = apply_preset("aggressive")["cc_policy"]
    assert "Bash(*)" in aggr["allow"]
    # destructive entries still denied even with a broad allow
    assert "Bash(rm -rf *)" in aggr["deny"]
    assert "Bash(sudo *)" in aggr["deny"]

    yolo = apply_preset("yolo")
    assert yolo["cc_policy"]["posture"] == "denylist-first"
    assert yolo["answer_destructive"] is True
    assert "Bash(rm -rf *)" in yolo["cc_policy"]["deny"]


def test_apply_preset_returns_isolated_copy():
    p = apply_preset("conservative")
    p["cc_policy"]["allow"].append("Bash(pwned *)")
    fresh = apply_preset("conservative")
    assert "Bash(pwned *)" not in fresh["cc_policy"]["allow"]
    assert "Bash(pwned *)" not in PRESETS["conservative"]["cc_policy"]["allow"]


def test_should_focus_only_when_elsewhere_and_enabled():
    assert should_focus("A", "B", True) is True      # on a different tab, enabled
    assert should_focus("B", "B", True) is False     # already on the target tab
    assert should_focus("A", "B", False) is False     # disabled
    assert should_focus(None, "B", True) is True      # unknown focus -> route to target
