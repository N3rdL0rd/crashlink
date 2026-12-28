from crashlink.pseudo.paired.cell_inputs import recover


def test_loop_uses_the_randomized_value_without_mutating_its_input():
    src = """function emit(radius: Float) {
    for (i in 0...10) {
        radius *= Math.random();
        particle.radius = radius;
    }
    record(radius);
}"""
    ops = ["Label", "Call0. r2. $Math.random", "Mul. r3. r1. r2", "SetField. r4. 0. r3", "JAlways. -5"]
    rebuilt = ops[:3] + ["Mov. r1. r3", "SetField. r4. 0. r1", "JAlways. -6"]
    assert recover(src, ops, rebuilt) == src.replace(
        "radius *= Math.random();", "var rtLoopInput: Float = radius * (Math.random());"
    ).replace("particle.radius = radius", "particle.radius = rtLoopInput")

    early_read = src.replace("radius *=", "sample(radius);\n        radius *=")
    assert recover(early_read, ops, rebuilt) == early_read
    reassigned = src.replace("particle.radius = radius;", "radius++;\n        particle.radius = radius;")
    assert recover(reassigned, ops, rebuilt) == reassigned
    nonloop = src.replace("for (i in 0...10)", "if (ready)")
    assert recover(nonloop, ops, rebuilt) == nonloop


def test_snapshots_only_the_field_read_before_the_native_random_call():
    src = """function scatter() {
    var first: Float = Math.random() * this.width;
    var second: Float = Math.random();
}"""
    original = ["GetThis. r3. 4", "Call0. r4. $Math.random", "Mul. r1. r4. r3", "Call0. r2. $Math.random"]
    rebuilt = ["Call0. r6. $Math.random", "GetThis. r7. 4", "Mul. r5. r6. r7", "Call0. r8. $Math.random"]
    assert recover(src, original, rebuilt) == src.replace(
        "var first: Float = Math.random() * this.width;",
        "var rtRandomInput: Float = this.width;\n    var first: Float = Math.random() * rtRandomInput;",
    )
    assert recover(src, original, [*rebuilt[:1], "GetThis. r7. 5", *rebuilt[2:]]) == src
    assert recover(src, original, rebuilt[:-1]) == src


def test_same_window_input_and_output_register_restores_a_join_expression():
    src = """function measure() {
    var width: Int = Config.viewportWidth;
    if (width > 0) {
        width = Config.viewportWidth;
    } else {
        width = hxd.Window.getInstance().get_width();
    }
    this.resize(width);
}"""
    original = [
        "GetGlobal. r1. global[Config]",
        "Field. r2. r1. 0",
        "Int. r3. 0",
        "JSGte. r3. r2. 3",
        "GetGlobal. r1. global[Config]",
        "Field. r2. r1. 0",
        "JAlways. 3",
        "Call0. r4. hxd.$Window.getInstance",
        "NullCheck. r4",
        "Call1. r2. hxd.Window.get_width. r4",
    ]
    rebuilt = [*original[:5], "Field. r5. r1. 0", *original[6:9], "Call1. r5. hxd.Window.get_width. r4"]
    assert (
        recover(src, original, rebuilt)
        == """function measure() {
    var width: Int;
    width = Config.viewportWidth > 0 ? Config.viewportWidth : hxd.Window.getInstance().get_width();
    this.resize(width);
}"""
    )
    incompatible = [*rebuilt[:-1], rebuilt[-1].replace("get_width", "get_height")]
    assert recover(src, original, incompatible) == src


def test_keeps_the_checked_bound_comparison_attached_to_its_addressed_cell():
    src = """function verify(key: String) {
    var zero: Int = 0;
    if (key == null || zero < 0 || !this.groups.exists(key) || !(zero < (this.groups.get(key) : Group).frames.length)) {
        throw "missing group";
    }
    this.set(key, 0);
}"""
    original = [
        "Int. r3. 0",
        "JNull. r1. 15",
        "Int. r4. 0",
        "JSLt. r3. r4. 13",
        "NullCheck. r5",
        "Call2. r6. haxe.ds.StringMap.exists. r5. r1",
        "JFalse. r6. 9",
        "NullCheck. r5",
        "Call2. r7. haxe.ds.StringMap.get. r5. r1",
        "UnsafeCast. r8. r7",
        "NullCheck. r8",
        "Field. r9. r8. 4",
        "NullCheck. r9",
        "Field. r10. r9. 0",
        "JSLt. r3. r10. 2",
        "Int. r10. 0",
        "Ref. r11. r10",
    ]
    rebuilt = [*original[:13], "Field. r12. r9. 0", "JSLt. r3. r12. 2", *original[15:]]
    assert recover(src, original, rebuilt) == src.replace(
        "!(zero < (this.groups.get(key) : Group).frames.length)",
        "(this.groups.get(key) : Group).frames.length <= zero",
    )
    assert recover(src, original[:-1], rebuilt[:-1]) == src


def test_nullable_map_keeps_its_builder_local_to_the_allocating_branch():
    src = """function read(count: Int, n: Int) {
    var result: haxe.Constraints.IMap<String, Int>;
    if (count == 0) {
        result = null;
    } else {
        result = new haxe.ds.StringMap<Int>();
        while (--n > 0) {
            result.set(readKey(), readValue());
        }
    }
    this.entries = result;
}"""
    alloc = "Call1. r0. haxe.ds.$StringMap.__constructor__. r3"
    original = [
        "Int. r2. 0",
        "JNotEq. r1. r2. 2",
        "Null. r3",
        "JAlways. 3",
        "New. r3",
        alloc,
        "Decr. r4",
        "SetThis. 0. r3",
    ]
    rebuilt = [
        "Int. r2. 0",
        "JNotEq. r1. r2. 3",
        "Null. r3",
        "Mov. r5. r3",
        "JAlways. 4",
        "New. r3",
        alloc,
        "Mov. r5. r3",
        "Decr. r4",
        "SetThis. 0. r5",
    ]
    assert (
        recover(src, original, rebuilt)
        == """function read(count: Int, n: Int) {
    this.entries = if (count == 0) null else {
        var result: haxe.Constraints.IMap<String, Int> = new haxe.ds.StringMap<Int>();
        while (--n > 0) {
            result.set(readKey(), readValue());
        }
        result;
    };
}"""
    )
    escaped = src.replace("this.entries = result;", "this.entries = result;\n    log(result);")
    assert recover(escaped, original, rebuilt) == escaped


def test_four_constructor_arguments_share_only_the_proven_factor():
    src = """function set(i: Int, c: Int) {
    this.values[i] = new math.Vector(
        (c >> 16 & 255) * 0.5,
        (c >> 8 & 255) * 0.5,
        (c & 255) * 0.5,
        (c >>> 24) * 0.5
    );
}"""
    receiver = ["GetThis. r1. 4", "NullCheck. r1", "New. r2"]
    original, rebuilt = ["Float. r3. 0.5", *receiver], receiver.copy()
    for i in range(4):
        dst, ref = i + 4, i + 8
        conversion = f"ToSFloat. r{dst}. r1"
        mul, address = f"Mul. r{dst}. r{dst}. r3", f"Ref. r{ref}. r{dst}"
        original.extend([conversion, mul, address])
        rebuilt.extend([conversion, "Float. r3. 0.5", mul, address])
    call = "CallN. r0. math.$Vector.__constructor__. [2, 8, 9, 10, 11]"
    original.append(call)
    rebuilt.append(call)
    target = src.index("    this.values")
    name = f"rtCtorScale{target}"
    assert recover(src, original, rebuilt) == src.replace("* 0.5", f"* {name}").replace(
        "    this.values", f"    var {name}: Float = 0.5;\n    this.values"
    )
    mixed = src.replace("(c >>> 24) * 0.5", "(c >>> 24) * 1.0")
    assert recover(mixed, original, rebuilt) == mixed
    collision = src + f"\ntrace({name});"
    assert recover(collision, original, rebuilt) == collision


def test_failed_candidate_does_not_consume_a_remaining_slot():
    src = """function fill(count: Int) {
    var valid: Bool;
    while (scan()) {
        if (!(box.width >= limit) && !(box.height >= limit)) {
            candidates.push(box);
        }
    }
    for (candidate in candidates) {
        valid = true;
        if (!accept(candidate)) {
            valid = false;
        }
        if (valid) {
            store(candidate);
        }
        count--;
        if (count <= 0) {
            break;
        }
    }
}"""
    tail = [
        "GetThis. r3. 2",
        "NullCheck. r3",
        "Call1. r0. Bucket.store. r3",
        "Decr. r1",
        "Int. r4. 0",
        "JSLt. r4. r1. 1",
        "Ret. r0",
    ]
    original = ["Label", "JNotGte. r2. r3. 1", "JAlways. -3", "JFalse. r2. 4", *tail]
    rebuilt = ["Label", "JSGte. r2. r3. 1", "JFalse. r2. 3", *tail]
    assert (
        recover(src, original, rebuilt)
        == """function fill(count: Int) {
    while (scan()) {
        if (box.width >= limit || box.height >= limit) {
            continue;
        }
        candidates.push(box);
    }
    for (candidate in candidates) {
        var valid: Bool = true;
        if (!accept(candidate)) {
            valid = false;
        }
        if (valid) {
            store(candidate);
            count--;
        }
        if (count <= 0) {
            break;
        }
    }
}"""
    )
    not_tail = src.replace(
        "candidates.push(box);\n        }", "candidates.push(box);\n        }\n        sample(box);"
    )
    assert recover(not_tail, original, rebuilt) == not_tail


def test_noise_inputs_evaluate_within_the_call_and_bounds_within_their_ranges():
    src = """function sample(grid: Grid, noise: hxd.Perlin, scale: Float) {
    var width: Int;
    width = grid.width;
    for (x in 0...width) {
        var height: Int;
        height = grid.height;
        for (y in 0...height) {
            var seed: Int;
            seed = this.config.seed;
            var px: Float;
            px = x * scale;
            var py: Float;
            py = y;
            py *= scale;
            var value: Float;
            value = noise.perlin(seed, px, py, 4);
            var out: Float;
            out = (value + 1.0) * 0.5;
            if (out < 0.25) {
                mark(x, y);
            }
        }
    }
}"""
    original = []
    rebuilt = []
    for field, ctr in [(0, 4), (1, 5)]:
        load = ["NullCheck. r1", f"Field. r6. r1. {field}"]
        original.extend([f"Int. r{ctr}. 0", *load, "Label", f"JSGte. r{ctr}. r6. 10"])
        rebuilt.extend([*load, f"Int. r{ctr}. 0", "Mov. r7. r6", "Label", f"JSGte. r{ctr}. r7. 10"])
    args = ["Mul. r8. r4. r3", "Mul. r9. r5. r3"]
    call = "CallN. r10. hxd.Perlin.perlin. [2, 11, 8, 9, 12, 13, 14]"
    original.extend(["NullCheck. r2", *args, call])
    rebuilt.extend([*args, "NullCheck. r2", call])
    assert (
        recover(src, original, rebuilt)
        == """function sample(grid: Grid, noise: hxd.Perlin, scale: Float) {
    for (x in 0...grid.width) {
        for (y in 0...grid.height) {
            var value: Float = (noise.perlin(this.config.seed, x * scale, y * scale, 4) + 1.0) * 0.5;
            if (value < 0.25) {
                mark(x, y);
            }
        }
    }
}"""
    )
    live_bound = src.replace("mark(x, y);", "mark(x, y, width);")
    assert recover(live_bound, original, rebuilt) == live_bound
