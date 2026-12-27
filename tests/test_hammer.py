"""Generated source fixtures with nested delayed callbacks."""

from crashlink.pseudo.retry.hammer import recover, _inline_defaults


def _pair():
    src = {"digest": "src", "ops": ["Label", "SafeCast. r5. r1", "JSGte. r2. r5. 12"], "children": {}}
    dst = {"digest": "dst", "ops": ["SafeCast. r5. r1", "Label", "JSGte. r2. r5. 12"], "children": {}}
    return {"children": {"2": src}}, {"children": {"2": dst}}


def test_capture_bound_once_and_cast_at_each_test():
    body = """    var limit: Null<Int> = state.count;
    for (index in 0...cast(limit, Int)) {
        schedule(() -> handle(index));
    }"""
    original, trial = _pair()
    edit = recover(body, original, trial)
    assert edit.count("state.count") == 1
    assert edit.index(" = 0;") < edit.index("var limit") < edit.index("while (")
    assert "var index = rtIndex0++;" in edit
    assert recover(edit, original, trial) == edit
    assert recover(body, trial, original) == body
    assert recover(body + "\n" + body, original, trial) == body + "\n" + body


def test_restore_typed_default_and_short_circuit():
    body = """    var value: Dynamic = owner.input;
    if (value == null) {
        return;
    }
    if (kind != hl.types.ArrayBase) {
        if (kind != String) {
            output = 0.0;
        } else {
            output = parse(value);
        }
    } else {
        if (!false && !flags.disabled) {
            if (null == null) {
                doSomething();
            } else {
                null.seed = null.seed;
            }
        } else {
            output = data[0];
        }
        if (null == null) {
            output = 0.0;
        } else {
            null.seed = null.seed;
        }
    }"""
    evidence = {
        "ops": ["Field. r1. r0. 4", "Null. r2", "Bool. r3. False", "JNotNull. r1. 2"],
        "regs": ["Dyn", "Dyn", "obj:tools.Stream", "Bool"],
    }
    edit = _inline_defaults(body, evidence)
    assert "var rtRandom:tools.Stream = null;" in edit
    assert "rtRandomOff || flags.disabled" in edit
    assert "null.seed" not in edit
    assert _inline_defaults(body, {**evidence, "regs": ["Dyn"] * 4}) == body


def test_repeated_scale_preserves_one_evaluation_per_component():
    from crashlink.pseudo.retry.hammer import _DISTANCE, _scale

    source = """    var dx: Float;
    var dy: Float;
    if (enabled) {
        dx = a.x - b.x;
        dy = a.y - 0.123456789 * a.h - (b.y - 0.123456789 * b.h);
        distance = dx * dx + dy * dy;
    }"""
    result = _DISTANCE.sub(_scale, source)
    assert result.count("0.123456789") == 1
    assert result.count("rtScale") == 3
    mixed = source.replace("0.123456789 * a.h", "0.234567891 * a.h")
    assert _DISTANCE.sub(_scale, mixed) == mixed
    used = source.replace("    }", "        trace(dx);\n    }")
    assert _DISTANCE.sub(_scale, used) == used
