from autopilot_core import _color_knob_to_hex, hex_to_rgb


def test_hex_to_rgb_valid():
    assert hex_to_rgb("#3fa34d") == (63, 163, 77)
    assert hex_to_rgb("3fa34d") == (63, 163, 77)


def test_hex_to_rgb_invalid():
    assert hex_to_rgb("") is None
    assert hex_to_rgb("#xyz") is None
    assert hex_to_rgb(None) is None


def test_color_knob_string_passthrough():
    assert _color_knob_to_hex("#112233") == "#112233"
    assert _color_knob_to_hex("112233") == "#112233"


def test_color_knob_float_dict():
    d = {"Red Component": 1.0, "Green Component": 0.0, "Blue Component": 0.0}
    assert _color_knob_to_hex(d) == "#ff0000"


def test_color_knob_unrecognized():
    assert _color_knob_to_hex({"nope": 1}) is None
    assert _color_knob_to_hex(None) is None
