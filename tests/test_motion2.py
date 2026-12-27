"""Synthetic examples of evaluation-order repairs."""

from crashlink.pseudo.refine.motion2 import recover


def test_fields_and_cached_constructor_arguments():
    a = ["NullCheck. r2", "GetThis. r3. 4", "Field. r4. r3. 1", "SetField. r2. 1. r4"]
    b = [a[1], a[2], a[0], a[3]]
    text = "    var value: Float = this.source.x;\n    target.x = -value;"
    assert recover(text, a, b, "") == "    target.x = -this.source.x;"
    for extra in ("\n    return value;", "\n    write(value);"):
        assert recover(text + extra, a, b, "") == text + extra
    assert recover(text, a, a, "") == text
    cache = """    var point: Point;
    if (this.loc == null) {
        point = this.getPoint();
        this.loc = point;
    } else {
        point = this.loc;
    }
    new Label(point.x);"""
    want = "    new Label((this.loc == null ? (this.loc = this.getPoint()) : this.loc).x);"
    assert recover(cache, ["New. r1"] + a, a + ["New. r1"], "") == want


def test_shared_receiver_read_before_call():
    a = [
        "GetThis. r4. 2",
        "GetThis. r5. 2",
        "Float. r6. 1.0",
        "Call0. r7. $Math.random",
        "Add. r7. r6. r7",
        "NullCheck. r5",
        "Field. r8. r5. 1",
        "Mul. r7. r7. r8",
    ]
    b = [a[0], *a[2:5], a[1], *a[5:]]
    text = (
        "    var clock: Clock = this.timer;\n    var v: Float = (1.0 + Math.random()) * this.timer.baseFps;"
    )
    result = recover(text, a, b, "")
    assert result.count(" = this.timer;") == 2
    assert result.index("rtMotionClock") < result.index("Math.random()")
    assert recover(text, b, a, "") == text


def test_array_loader_matches_element_type_and_count():
    a = [
        "Call0. r1. hxd.$Res.get_loader",
        "Type. r2. hxd.res.Sound",
        "Int. r3. 1",
        "Call2. r4. std.alloc_array. r2. r3",
    ]
    b = a[1:] + a[:1]
    text = '    this.samples = [(cast hxd.Res.get_loader().loadCache("x", hxd.res.Sound) : hxd.res.Sound)];'
    result = recover(text, a, b, "")
    assert result.count("hxd.Res.get_loader()") == 1
    assert result.index("hxd.Res.get_loader()") < result.index("this.samples = [")
    assert 'loader.loadCache("x", hxd.res.Sound)' in result
    assert recover(text, a[:2] + ["Int. r3. 2", a[3]], b, "") == text


def test_local_receiver_keeps_direct_adjustment():
    a = [
        "NullCheck. r0",
        "Field. r2. r0. 1",
        "Field. r3. r0. 2",
        "SetField. r0. 2. r2",
        "SetField. r0. 1. r2",
    ]
    b = ["GetThis. r2. 1", "GetThis. r3. 2", "SetThis. 2. r2", "SetThis. 1. r2"]
    source = "    var v: Float = (this.x + this.y) * 0.5;\n    this.x = this.y = v + this.amount;"
    result = recover(source, a, b, "")
    assert "var rtMotionSelf = this;" in result
    assert "rtMotionSelf.y = (rtMotionSelf.x + rtMotionSelf.y) * 0.5 + this.amount;" in result
    assert recover(source, a[:-1], b, "") == source


def test_comparison_preserves_predicate():
    text = "    if (this.left < item.x) {\n        hit();\n    }"
    a = ["NullCheck. r1", "Field. r3. r1. 4", "GetThis. r2. 7", "JSGte. r2. r3. 1"]
    b = [a[2], a[0], a[1], a[3]]
    assert "if (item.x > this.left)" in recover(text, a, b, "")
