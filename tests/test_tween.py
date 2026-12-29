"""Getter/setter fusion is a candidate for verification, never a score rule."""

from crashlink.pseudo.refine.tween import fold_adapters, recover

SOURCE = """    var getter: (Void -> Dynamic) = () -> this.x * 2.0;
    if (getter == null) {
        rd = null;
    } else {
        rd = () -> cast(getter(), Float);
    }
    var setter: ((Dynamic) -> Void) = (v) -> this.x = cast(v, Float);
    wr = setter;
    t = Tweenie.inlineL357(m, rd, wr, cast 1, 0.0, 500.0);
"""
A = ["CallN. r1. Tweenie.create_. [1, 2, 3]"]
B = ["InstanceClosure. r4. <none>. r0"]


def test_inline_tween():
    new = recover(SOURCE, A, B)
    assert "t = m.create_(function():Dynamic { return this.x * 2.0; }" in new
    assert "function(v:Dynamic) { this.x = cast(v, Float); }, cast 1, 0.0, null, 500.0);" in new
    assert recover(SOURCE, A, A) == SOURCE
    assert recover(SOURCE, [], B) == SOURCE
    live = SOURCE + "    next(wr);\n"
    assert recover(live, A, B) == live


def test_ternary_getter_drops_only_the_redundant_adapter():
    source = (
        SOURCE[: SOURCE.index("    if")]
        + "    var rd: (Void -> Float) = (getter == null ? null : () -> cast(getter(), Float));\n"
        + SOURCE[SOURCE.index("    var setter") :]
    )
    assert recover(source, A, B) == recover(SOURCE, A, B)
    wrong = source.replace("cast(getter()", "cast(other()")
    assert recover(wrong, A, B) == wrong
    live = source + "    consume(rd);\n"
    assert recover(live, A, B) == live
    captured = source.replace("this.x = cast", "this.x = getter() + cast")
    assert recover(captured, A, B) == captured
    argument = source.replace("cast 1,", "getter(),")
    assert recover(argument, A, B) == argument


def test_tween_multi_statement_setter():
    source = SOURCE.replace(
        "(v) -> this.x = cast(v, Float);",
        "function(v: Dynamic) {\n        this.dirty = true;\n        this.x = cast(v, Float);\n    };",
    )
    new = recover(source, A, B)
    assert new != source and "this.dirty = true;" in new
    assert new.count("cast(v, Float)") == 1


def test_split_adapter_and_block_setter_move_into_the_call():
    source = """function close() {
    var getter: (Void -> Float);
    var read: (Void -> Dynamic) = () -> this.box.y;
    if (read == null) {
        getter = null;
    } else {
        getter = () -> cast(read(), Float);
    }
    var write: ((Dynamic) -> Void) = function(v: Dynamic) {
        var box = this.box;
        box.y = cast(v, Float);
    };
    if (tall) {
        limit = 1;
    }
    tw.create_(getter, write, null, limit, TType.TEase, 150.0).onEnd = () -> done();
}"""
    result = fold_adapters(source)
    assert "read" not in result and "getter" not in result and "write" not in result
    assert "tw.create_(function(): Dynamic { return this.box.y; }, function(v: Dynamic): Void {" in result
    assert "null, limit, TType.TEase, 150.0).onEnd = () -> done();" in result
    assert "limit = 1;" in result


def test_inline_helper_restores_the_omitted_curve():
    source = """function fade() {
    var read: (Void -> Dynamic) = () -> icon.alpha;
    Tweenie.inlineL357(this.tw, ((read == null ? null : () -> cast(read(), Float))), (v) -> icon.alpha = v, null, 1.0, 50.0);
}"""
    assert (
        fold_adapters(source)
        == """function fade() {
    this.tw.create_(function(): Dynamic { return icon.alpha; }, function(v: Dynamic): Void { icon.alpha = v; }, null, 1.0, null, 50.0);
}"""
    )


def test_reused_names_keep_unrelated_values():
    source = """function run() {
    var slot: (Void -> Dynamic) = () -> a.x;
    tw.create_(((slot == null ? null : () -> cast(slot(), Float))), (v) -> a.x = v, null, 1.0, null, 1.0);
    if (level == null) {
        slot = null;
    } else {
        slot = level.reader;
    }
    use(slot);
}"""
    result = fold_adapters(source)
    assert "slot = null;" in result and "slot = level.reader;" in result
    assert "() -> a.x" not in result


def test_unknown_closures_are_left_alone():
    source = """function run() {
    tw.create_(owner.reader, (v) -> a.x = v, null, 1.0, null, 1.0);
}"""
    assert fold_adapters(source) == source
