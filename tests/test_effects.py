"""Synthetic bounds and call staging examples."""

from crashlink.pseudo.retry.effects import recover


def _pair(src, left, right):
    a = {"children": {"1": {"ops": left, "digest": "a"}}}
    b = {"children": {"1": {"ops": right, "digest": "b"}}}
    return recover(src, a, b)


def test_typed_range_requires_same_array_and_one_use_of_temporaries():
    src = """    this.data = cast hl.types.ArrayBase.allocI32(new hl.Bytes(0), 0);
    var end: Int = this.start + amount;
    for (i in this.start - amount...end) {
        this.data.push(i);
    }
    var n: Int = this.data.length;
    var ratio: Float = cast(params.ratio, Float);
    var scaled: Float = n * ratio;"""
    a = ["NullCheck", "Int", "Call1", "Int", "Int", "Call2. r2. ArrayBase.allocI32. r1. r4", "SetField"]
    b = "Int Call1 EnumField NullCheck Int Call2 SetField".split()
    fixed = _pair(src, a, b)
    assert "this.data = ([] : Array<Int>);" in fixed
    assert "this.start - amount...this.start + amount" in fixed
    assert "this.data.length * cast(params.ratio, Float)" in fixed
    for other in (src + "\n    return n;", src.replace("this.data.push", "this.tmp.push")):
        assert _pair(other, a, b) == other
    assert _pair(src, b, a) == src


def test_receiver_precedes_argument_reads():
    src = """    receiver = this;
    copy = receiver.node;
    emitter = receiver.node.emitter;
    size = (offset + 1.0) * 4.0;
    if (this.node == null) {
        table = null;
    } else {
        table = this.node.table;
    }
    owner = this;
    secondary = owner.line;
    height = table.read(offset, owner.line, null, null) * 4;
    config = settings;
    values = config.values;
    emitter.draw(size, height, cast(config.values.phase, Float), 18);"""
    left = "Field NullCheck Field NullCheck ToSFloat Float Add Float Mul".split() + [
        "CallN. r1. Emitter.draw. []"
    ]
    right = "Field Field NullCheck Field ToSFloat Float Add Float Mul".split()
    fixed = _pair(src, left, right)
    assert "this.node.emitter.draw((offset + 1.0) * 4.0, " in fixed
    assert "(this.node == null ? null : this.node.table).read(offset, this.line, null, null) * 4" in fixed
    assert "cast(settings.values.phase, Float)" in fixed
    live = src + "\n    return copy;"
    assert _pair(live, left, right) == live
    assert _pair(src, left[:-1], right) == src
