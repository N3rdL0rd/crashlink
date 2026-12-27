"""Small synthetic Haxe examples for argument lifetime recovery."""

from crashlink.pseudo.refine.motion import recover


def test_generic_cache_load_precedes_conditional_arguments():
    source = (
        "    var e: Sample = this.audio.play((cast hxd.Res.get_loader()."
        'loadCache("example", hxd.res.Sound) : hxd.res.Sound), ready ? x : y);'
    )
    a = [
        "Call0. r1. hxd.$Res.get_loader",
        "NullCheck. r2",
        "NullCheck. r1",
        "Call3. r3. hxd.res.Loader.loadCache. r1. r4. r5",
        "UnsafeCast. r6. r3",
    ]
    b = [a[1], a[0], *a[2:]]
    result = recover(source, a, b, "")
    assert result == (
        "    var rtMotion0Target = this.audio;\n"
        "    var rtMotion0Loader = hxd.Res.get_loader();\n"
        "    var e: Sample = rtMotion0Target.play(rtMotion0Loader."
        'loadCache("example", hxd.res.Sound), ready ? x : y);'
    )
    assert recover(result, a, b, "") == result
    assert recover(source, b, a, "") == source
    assert recover(source, a, a, "") == source


def test_conditional_into_single_argument():
    source = """    var v: Float;
    if (this.valid) {
        v = this.position.x;
    } else {
        v = this.fallback;
    }
    var x: Float = panel.translate(v);"""
    a = [
        "NullCheck. r2",
        "GetThis. r1. 3",
        "JFalse. r1. 1",
        "Call2. r3. translate. r2. r1",
    ]
    b = [a[1], a[2], a[0], a[3]]
    assert recover(source, a, b, "") == (
        "    var x: Float = panel.translate((this.valid ? this.position.x : this.fallback));"
    )
    more = source + "\n    return v;"
    assert recover(more, a, b, "") == more


def test_adjacent_single_use_does_not_cross_control_flow():
    a = ["NullCheck. r1", "GetThis. r2. 4"]
    text = "    var v: Float = this.x + 1;\n    panel.draw(v, 2);"
    assert recover(text, a, a[::-1], "") == "    panel.draw((this.x + 1), 2);"
    gap = text.replace("\n", "\n    before();\n")
    assert recover(gap, a, a[::-1], "") == gap


def test_optional_arguments_before_inline_default_tests():
    guards = "    if (x == null) {\n        x = 0.0;\n    }\n"
    args = "    var rtVisualSmooth7:Null<Bool> = null;\n    var rtVisualParent5:h2d.Object<Dynamic> = null;\n"
    ctor = "    var image: Image = new Image(x);"
    a = ["ToDyn. r1. r4", "Null. r2", "Null. r3", "JNotNull. r1. 3"]
    b = [a[0], a[3], a[1], a[2]]
    assert recover(guards + args + ctor, a, b, "") == args + guards + ctor


def test_branch_result_copies_match_opcode_shape():
    source = """    var found: Bool;
    var keep: Bool;
    if (ready) {
        found = exists();
        keep = !found;
    } else {
        keep = false;
    }
    if (keep) {
        submit();
    }"""
    a = ["Not. r4. r3", "Mov. r3. r4", "JAlways. 2", "Bool. r2. False", "Mov. r3. r2"]
    b = [a[0], "JAlways. 1", a[3]]
    result = recover(source, a, b, "")
    assert "found = keep;" in result and "if (found) {" in result
    assert recover(source + "\n    return found;", a, b, "") == source + "\n    return found;"
    assert recover(source, b, a, "") == source


def test_callback_type_skips_only_an_omitted_default():
    a = [
        "Call0. r2. hxd.$Res.get_loader",
        "NullCheck. r1",
        "NullCheck. r2",
        "Call2. r4. hxd.res.Loader.loadCache. r1. r2",
        "UnsafeCast. r5. r4",
        "Null. r6",
        "Null. r7",
        "CallN. r8. L.holdWhile. [1, 3, 5, 6, 7]",
    ]
    b = a[:-3] + ["Float. r6. 0.0", "Ref. r7. r6", "Null. r8", a[-1]]
    s = "    loop.holdWhile(this.keep, true, 0.0, null); // .loadCache("
    assert "true, (null : ((hxd.snd.Channel) -> Void)))" in recover(s, a, b, "")
    assert recover(s, a, a, "") == s
