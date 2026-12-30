"""Small synthetic examples, plus guard rails on paired recovery."""

import pytest

from crashlink.pseudo.paired import guided_recovery as recovery

OLD = {"type": "test", "ops": ["Ret"], "digest": "a"}
NEW = {"type": "test", "ops": ["Ret"], "digest": "b"}
AXIS = """function update() {
    pressed = GamePad.axisValue(e, i, dz) != 0.0;
}"""


def test_axis_recovery_evaluates_threshold_once():
    [(name, text)] = recovery.candidates(AXIS, OLD, NEW)
    assert name == "gamepad-dead-zone"
    assert text.count(" = dz;") == 1
    assert "e.device != null" in text
    assert "ctlIndex < e.device.values.length" in text
    assert text.endswith("pressed = ctlAxis != 0.0;\n}")
    assert not list(recovery.candidates(text, OLD, NEW))


@pytest.mark.parametrize(
    "other",
    [
        OLD,
        {},
        None,
        dict(NEW, digest=None),
        dict(NEW, reason="unsupported"),
        dict(NEW, type="other"),
        dict(NEW, ops=[]),
    ],
)
def test_paired_requirements(other):
    assert not list(recovery.candidates(AXIS, OLD, other))
    assert not list(recovery.candidates(AXIS, other, OLD))


def test_partial_anchor_rejected():
    assert not list(recovery.candidates(AXIS.replace("update", "poll"), OLD, NEW))
    s = """function newGame() {
        var13 = Data.item.byId.get(var90);
        switch (mode) { case NewScoringGame: }
        var8 = this.itemMeta.getDeathMoneyRetrieval();
    }"""
    assert not list(recovery.candidates(s, OLD, NEW))


def test_read_before_array_store():
    s = "    grid[index] = grid[index] | mask;"
    out = recovery.readfirst(s)
    assert out.count("grid[index]") == 2
    assert out.index(" = grid[index];") < out.index("grid[index] = ")
    assert out.endswith(" | mask;")
    different = s.replace("= grid[index]", "= other[index]")
    assert recovery.readfirst(different) == different


def test_cooldown_rate_uses_same_receiver():
    s = "    hero.cd._setS(-7, 0.25, false);"
    assert recovery.cdseconds(s) == "    hero.cd._setF(-7, 0.25 * hero.cd.baseFps, false);"
    s = "    lookup().cd._setS(-7, 0.25, false);"
    assert recovery.cdseconds(s) == s


def test_pivot_receiver_and_negation():
    s = "    if (!a.pivot.isUndefined && !a.pivot.usingFactor) {"
    assert recovery.pivotvar(s) == (
        "    var ctlPivot = a.pivot;\n    if (!ctlPivot.isUndefined && !ctlPivot.usingFactor) {"
    )
    mixed = s.replace("!a.pivot.using", "!b.pivot.using")
    assert recovery.pivotvar(mixed) == mixed


def test_input_binding_order_is_part_of_the_pattern():
    s = """    ctl.getMovementSticks(true);
    var x = 0;
    var speed = 1.0;
    var y: Float;
    if (!ctl.manualLock) {
        var a = ctl.get_bindings().primary[12];
        var b = ctl.get_bindings().primary[10];
        y = -1.0 * speed;
    } else {
        y = 0.0;
    }"""
    out = recovery.heldaxis(s)
    assert out.index("ctl.isInputLocked()") < out.index("isHeld(ctlBacky)") < out.index("isHeld(ctlForwardy)")
    wrong = s.replace("primary[10]", "primary[9]")
    assert recovery.heldaxis(wrong) == wrong


def test_missing_panel_keys_do_not_synthesize_data():
    with pytest.raises(ValueError):
        recovery.panel_keys("var ctlKey1 = 'title';")


def test_disabled_implicit_default():
    s = "    shot.playReleaseSfx(null, null, false, null, null);"
    assert recovery.omitted(s) == "    shot.playReleaseSfx(null, null);"
    assert recovery.omitted(s.replace("false", "true")) == s.replace("false", "true")


def test_prefilter_only_observes_source():
    assert recovery.accepts_source(AXIS)
    assert not recovery.accepts_source(AXIS.replace("update", "poll"))
    assert not recovery.accepts_source("")
    assert not list(recovery.candidates(AXIS, OLD, OLD))


def test_walk_requires_template_and_matching_bytecode():
    src = "function fixedUpdate() { if (null != null) {} }"
    assert recovery.scoped_walk(src, OLD, NEW, None) == src
    assert recovery.scoped_walk(src, OLD, NEW, object()) == src
