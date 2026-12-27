"""Synthetic tests of typed interpolation and lifetime recovery."""

from crashlink.pseudo.refine.particle2 import recover


def test_repeated_ranges_use_original_saved_bounds():
    loop = "    var i: Int = 0;\n    while (i < n) {\n        i++;\n        emit();\n    }"
    source = "    var p: HParticle;\n" + loop + "\n" + loop.replace("var i: Int", "i")
    a = ["Int. r2. 0", "Mov. r3. r1", "Label", "JSGte. r2. r3. 7", "Incr. r2"]
    b = ["Int. r2. 0", "Label", "JSGte. r2. r1. 6", "Incr. r2"]
    assert recover(source, a * 2, b * 2).count("for (i in 0...n)") == 2
    assert recover(source, a, b) == source
    live = source + "\n    print(i);"
    assert recover(live, a * 2, b * 2) == live


def test_unbox_nullable_limit_inside_the_loop_only():
    source = "function draw(n: Null<Int>) {\n    for (i in 0...cast(n, Int)) {\n        var p: HParticle = emit(i);\n    }\n}"
    a = [
        "Int. r2. 0",
        "Mov. r4. r1",
        "Label",
        "SafeCast. r6. r4",
        "JSGte. r2. r6. 7",
        "Mov. r5. r2",
        "Incr. r2",
    ]
    b = [
        "Int. r2. 0",
        "SafeCast. r4. r1",
        "Label",
        "JSGte. r2. r4. 7",
        "Mov. r5. r2",
        "Incr. r2",
    ]
    assert recover(source, a, b) == source.replace("cast(n, Int)", "n")
    assert recover(source, b, a) == source
    other = source.replace("Null<Int>", "Dynamic")
    assert recover(other, a, b) == other


def test_split_scratch_slots_with_disjoint_uses():
    source = (
        "    var p: HParticle = emit();\n    var t: Float;\n"
        "    t = Math.random();\n    p.x = t;\n    t = Math.random();\n    p.y = t;"
    )
    a = ["Call0. r1. $Math.random"]
    b = a + ["Mov. r3. r1"]
    result = recover(source, a, b)
    assert "var t: Float = Math.random();" in result
    assert "var rtParticleValue4: Float = Math.random();" in result
    assert "p.y = rtParticleValue4;" in result
    assert recover(source, a, a) == source


def test_never_localize_a_branch_merge_or_loop_carried_state():
    source = (
        "    var p: HParticle = emit();\n    var x: Float;\n"
        "    if (flag) {\n        x = left();\n    } else {\n        x = right();\n    }\n"
        "    p.x = x;\n    var y: Float = 0.0;\n"
        "    while (ready()) {\n        y = y + 0.1;\n        p.y = y;\n    }"
    )
    assert recover(source, ["Ret. r1"], ["Mov. r2. r3"]) == source


def test_delay_guard_removes_only_repeated_product():
    source = (
        "    var p: HParticle = emit();\n    var prod: Float = time * fps;\n"
        "    var delay: Float = (time * fps < 0.0 ? 0.0 : prod);"
    )
    a = [
        "ToSFloat. r1. r5",
        "Mul. r2. r6. r1",
        "Float. r3. 0.0",
        "JNotLt. r2. r3. 2",
        "Float. r4. 0.0",
        "JAlways. 1",
        "Mov. r4. r2",
    ]
    b = [a[0], a[1], *a[1:]]
    assert recover(source, a, b) == source.replace("time * fps <", "prod <")
    other = source.replace("time * fps <", "time * speed <")
    assert recover(other, a, b) == other


def test_unsigned_channels_require_complete_triples_and_matching_start():
    source = "    var p: HParticle = emit();\n"
    for ch, op in zip("rgb", (" >>> 16", " >>> 8 & 255", " & 255")):
        source += (
            f"    var x{ch}: Float = 456{op};\n"
            f"    var y{ch}: Float = color{op};\n"
            f"    var z{ch}: Float = x{ch} + (y{ch} - x{ch}) * 1.0;\n"
            f"    p.{ch} = Std.int((x{ch} + (y{ch} - x{ch}) * 1.0 > 0.0 ? z{ch} + 0.5 : (z{ch} < 0.0 ? z{ch} - 0.5 : 0.0))) / 255.0;\n"
        )
    a = [
        "Float. r1. 1.0",
        "Int. r2. 456",
        "Int. r3. 16",
        "UShr. r2. r2. r3",
        "ToUFloat. r4. r2",
        "Int. r5. 16",
        "UShr. r2. r8. r5",
        "ToUFloat. r6. r2",
        "Sub. r6. r6. r4",
        "Mul. r6. r6. r1",
        "Add. r7. r4. r6",
    ] + ["ToUFloat. r9. r10"] * 4
    result = recover(source, a, [])
    assert result.count("rtBlendWeight") == 4
    assert "((color >>> 16) : UInt)" in result
    assert "p.g = Std.int((zg > 0.0 ?" in result
    broken = source.replace("color & 255", "other & 255")
    assert recover(broken, a, []) == broken
    assert recover(source, a[:-1], []) == source


def test_coordinate_order_requires_independent_one_use_temporaries():
    source = (
        "    var cosine: Float = Math.cos(a);\n    var sine: Float = Math.sin(a);\n"
        "    var p: HParticle = this.allocGroup(tile, x + cosine * d, y + sine * d, null);"
    )
    a = [
        "Call1. r2. std.math_cos. r1",
        "Mul. r2. r2. r3",
        "Add. r4. r5. r2",
        "Call1. r6. std.math_sin. r1",
        "Mul. r6. r6. r3",
    ]
    b = [a[0], a[3], a[1], a[2], a[4]]
    assert "x + Math.cos(a) * d, y + Math.sin(a) * d" in recover(source, a, b)
    live = source + "\n    print(cosine);"
    assert recover(live, a, b) == live
    assert recover(source, a, a) == source


def test_random_speed_bounds_are_evaluated_before_sampling():
    source = (
        "    var p: HParticle = emit();\n    var angle: Float = Math.cos(a);\n"
        "    var v: Float = r * 0.1 + Math.random() * (r * 0.2 - r * 0.1);"
    )
    a = [
        "Float. r1. 0.1",
        "Mul. r2. r3. r1",
        "Float. r4. 0.2",
        "Mul. r5. r3. r4",
        "Call0. r6. $Math.random",
        "Sub. r7. r5. r2",
        "Mul. r6. r6. r7",
        "Add. r8. r2. r6",
    ]
    result = recover(source, a, [])
    assert result.index("r * 0.2") < result.index("Math.random()")
    assert result.count("r * 0.1") == 1
    swapped = source.replace("r * 0.2", "r * 0.3")
    assert recover(swapped, a, []) == swapped


def test_shared_scale_uses_one_random_sample():
    source = "    var p: HParticle = emit();\n    var tmp: Float = Math.random();\n    p.x = p.y = 0.2 + tmp;"
    a = ["Float. r1. 0.2", "Call0. r2. $Math.random", "Add. r1. r1. r2"]
    assert "p.x = p.y = 0.2 + Math.random();" in recover(source, a, [])
    live = source + "\n    print(tmp);"
    assert recover(live, a, []) == live
