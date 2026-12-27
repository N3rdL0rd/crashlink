"""Getter/setter fusion is a candidate for verification, never a score rule."""

from crashlink.pseudo.refine.tween import recover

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


def test_tween_multi_statement_setter():
    source = SOURCE.replace(
        "(v) -> this.x = cast(v, Float);",
        "function(v: Dynamic) {\n        this.dirty = true;\n        this.x = cast(v, Float);\n    };",
    )
    new = recover(source, A, B)
    assert new != source and "this.dirty = true;" in new
    assert new.count("cast(v, Float)") == 1
