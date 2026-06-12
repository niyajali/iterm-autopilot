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


def test_should_focus_only_when_elsewhere_and_enabled():
    assert should_focus("A", "B", True) is True      # on a different tab, enabled
    assert should_focus("B", "B", True) is False     # already on the target tab
    assert should_focus("A", "B", False) is False     # disabled
    assert should_focus(None, "B", True) is True      # unknown focus -> route to target
