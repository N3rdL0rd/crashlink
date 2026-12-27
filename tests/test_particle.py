"""Synthetic instruction traces for the inline particle recovery pass."""

from crashlink.pseudo.refine.particle import recover


def test_pick_checks_both_receivers_before_random():
    source = (
        "    var a: Array<Tile> = cast tiles.red;\n"
        "    var b: Array<Tile> = cast tiles.red;\n"
        "    var j: Int = Std.random(tiles.red.length);\n"
        "    var p: HParticle = this.make(a[j], x);"
    )
    a = [
        "Field. r4. r2. 16",
        "NullCheck. r4",
        "Field. r5. r2. 16",
        "NullCheck. r5",
        "Field. r6. r5. 0",
        "Call1. r6. $Std.random. r6",
        "Field. r7. r4. 0",
    ]
    b = a[:1] + a[2:6] + a[1:2] + a[6:]
    assert (
        recover(source, a, b)
        == "    var p: HParticle = this.make(tiles.red[Std.random(tiles.red.length)], x);"
    )
    assert recover(source, a, a) == source
    reused = source + "\n    keep(b);"
    assert recover(reused, a, b) == reused
    assert recover(source, [a[0].replace("16", "3")] + a[1:], b) == source


def test_range_requires_saved_bound_and_dead_index():
    source = (
        "    var i: Int = 0;\n    while (i < n) {\n        i++;\n        var p: HParticle = make();\n    }"
    )
    a = ["Int. r2. 0", "Mov. r4. r1", "Label", "JSGte. r2. r4. 4", "Incr. r2"]
    b = ["Int. r2. 0", "Label", "JSGte. r2. r1. 3", "Incr. r2"]
    assert "for (i in 0...n)" in recover(source, a, b)
    assert recover(source, b, b) == source
    reused = source.replace("make()", "make(i)")
    assert recover(reused, a, b) == reused


def test_optional_bool_removes_only_the_observed_adapter():
    source = "    var rnd: ((Float, Float, ?Null<Bool>) -> Float) = Lib.rnd;"
    a = ["StaticClosure. r1. x.$Lib.rnd", "StaticClosure. r2. std.math_sin"]
    b = (
        a[:1]
        + [
            "JNotNull. r1. 2",
            "Null. r3",
            "JAlways. 1",
            "InstanceClosure. r3. <none>. r1",
        ]
        + a[1:]
    )
    assert recover(source, a, b) == source.replace("?Null<Bool>", "?Bool")
    assert recover(source, a, a) == source
    assert recover(source, a, b[:4] + b[5:]) == source


def test_typed_null_skips_optional_flags_only_when_signature_matches():
    source = "    var p: HParticle = this.allocGroup(tile, x, y, false, null);"
    module = "function allocGroup(t: Tile, x: Float, y: Float, f: Bool = false, p: { var __alloc: Int; }, g: Bool = false): HParticle {"
    a = [
        "Null. r6",
        "Null. r7",
        "Null. r8",
        "CallN. r5. T.allocGroup. [0, 2, 3, 4, 6, 7, 8]",
    ]
    b = ["Bool. r9. False", "Ref. r6. r9"] + a[1:]
    assert "(null : { var __alloc: Int; })" in recover(source, a, b, module)
    assert recover(source, a, b, "") == source
    assert recover(source, a, a, module) == source


def test_reorder_one_shot_product_with_matching_constants_only():
    source = (
        "    var p: HParticle = make();\n    var f: Float = Math.random() * 0.3;\n    p.x = p.y = 0.8 + f;"
    )
    a = [
        "Float. r1. 0.8",
        "Call0. r2. $Math.random",
        "Float. r3. 0.3",
        "Mul. r4. r2. r3",
        "Add. r1. r1. r4",
    ]
    assert "p.x = p.y = 0.8 + Math.random() * 0.3;" in recover(source, a, [])
    reused = source + "\n    print(f);"
    assert recover(reused, a, []) == reused
    assert recover(source, a[1:], []) == source


def test_native_field_alias_requires_surplus_read_and_no_live_use():
    source = "    var p: HParticle = make();\n    var tmp: Float = p.x;\n    var dx: Float = x - p.x;"
    a = ["Field. r2. r1. 0"]
    b = a + ["Field. r3. r1. 0"]
    assert "var tmp" not in recover(source, a, b)
    assert recover(source, a, a) == source
    live = source + "\n    use(tmp);"
    assert recover(live, a, b) == live


def test_shift_keeps_both_uint_annotations():
    source = "    var rtRgbMix0: Float = 1.0;\n    var x: Float = ((12345 >>> 16) : UInt);"
    a = ["Int. r1. 12345", "Int. r2. 16", "UShr. r3. r1. r2"]
    assert "(((12345 : UInt) >>> 16) : UInt)" in recover(source, a, [])
    assert recover(source, a, a) == source
    assert recover(source, ["Int. r1. 12346"] + a[1:], []) == source


def test_native_closure_position_is_anchored_by_both_neighbors():
    source = (
        "    var rad: ((Float) -> Float) = MLib.toRad;\n"
        "    var mod: ((Float, Float) -> Float) = MLib.sMod;\n"
        "    var p: HParticle = make();"
    )
    a = [
        "StaticClosure. r1. libs.$MLib.toRad",
        "StaticClosure. r2. std.math_pow",
        "StaticClosure. r3. libs.$MLib.sMod",
    ]
    b = [a[0], a[2], "InstanceClosure. r3. <none>. r2"]
    assert "MLib.toRad;\n    var rtParticlePow = Math.pow;\n    var mod:" in recover(source, a, b)
    assert recover(source, a[:2], b) == source
    assert recover(source, a, b + [a[1]]) == source


def test_allocator_branch_needs_both_adapters():
    source = (
        "    var fn: ((Tile, Float, Float, ?Null<Bool>, { var __alloc: Int; }, ?Null<Bool>) -> HParticle);\n"
        "    if (flag) fn = this.allocRed; else fn = this.allocBlue;\n"
        "    var p: HParticle = fn(tile, x, y, null, null);"
    )
    a = [
        "InstanceClosure. r1. T.allocRed. r0",
        "JAlways. 1",
        "InstanceClosure. r1. T.allocBlue. r0",
        "Null. r6",
        "Null. r7",
        "Null. r8",
        "CallClosure. r2. r1. [3, 4, 5, 6, 7, 8]",
    ]
    adapter = [
        "JNotNull. r1. 2",
        "Null. r2",
        "JAlways. 1",
        "InstanceClosure. r2. <none>. r1",
    ]
    b = [a[0], *adapter, "JAlways. 5", a[2], *adapter]
    edited = recover(source, a, b)
    assert "?Null<Bool>" not in edited
    assert "fn(tile, x, y, (null : { var __alloc: Int; }))" in edited
    assert recover(source, a, b[:-4]) == source
