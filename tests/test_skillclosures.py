"""Paired field callback proposals from synthetic HashLink inputs."""

from crashlink.pseudo.retry.skillclosures import declarations, optional_sites, recover


def _parent(ops):
    return {"ops": ["InstanceClosure. r2. <none>. r0"], "children": {"0": {"ops": ops}}}


def test_restore_nullable_tail_only_for_resolved_callee():
    method = "samples.Delay.wait"
    call = "CallN. r8. samples.Delay.wait. [0, 1, 2, 3, 4]"
    original = _parent(["Null. r2", "Null. r3", "Null. r4", call])
    trial = _parent(["Bool. r5. False", "Ref. r2. r5", "Float. r6. 0.0", "Ref. r3. r6", "Null. r4", call])
    sig = (4, {1: "false", 2: "0.0"}, ["Int", "Bool", "Float", "Null<Float>"], False)
    body = "a.start = () -> job.wait(3, false, 0.0, null);"
    assert recover(body, original, trial, {method: sig}) == "a.start = () -> job.wait(3);"
    assert recover(body, original, trial, {}) == body
    assert recover(body, trial, trial, {method: sig}) == body
    assert sig[1] == {1: "false", 2: "0.0"}
    declaration = (
        "    public function wait(t: Int, flag: Bool = false, time: Float = 0.0, jitter: Null<Float>): Void {"
    )
    source = (
        "package samples;\nclass Delay {\n"
        + declaration
        + "\n    }\n}\nclass Noise {\n"
        + declaration
        + "\n    }\n}"
    )
    sites = optional_sites(original, trial)
    assert sites == {method}
    result = declarations(source, sites)
    assert result == source.replace("Null<Float>", "Null<Float> = null", 1)
    assert declarations(result, sites) == result
    assert declarations(source, set()) == source


def test_unsigned_conversion_requires_unambiguous_evidence():
    original = _parent(["UShr. r1. r2. r3", "ToUFloat. r4. r1"])
    trial = _parent(["UShr. r1. r2. r3", "ToSFloat. r4. r1"])
    body = "a.start = () -> { var n: Float = color >>> 16; };"
    assert recover(body, original, trial) == body.replace("color >>> 16", "(color >>> 16 : UInt)")
    assert recover(body + body, original, trial) == body + body
    assert recover(body, original, original) == body
    assert recover(body, original, {**trial, "ops": ["Ret. r1"]}) == body


def test_short_circuit_uses_original_bounds_value():
    body = "a.test = () -> { if (x < 0 || x >= t.w || y < 0 || y >= t.h || t.bits[x + y * t.w] & 8 != 0 && !g()) return; };"
    original = _parent(
        [
            "JNotEq. r2. r3. 2",
            "Bool. r4. False",
            "JAlways. 1",
            "Bool. r4. True",
            "JAlways. 1",
            "Bool. r4. True",
            "JFalse. r4. 3",
        ]
    )
    trial = _parent(["JEq. r2. r3. 3"])
    assert "? t.bits[x + y * t.w] & 8 != 0 : true) && !g()" in recover(body, original, trial)
    assert recover(body, trial, trial) == body


def test_mixed_virtual_and_direct_calls_need_agreement():
    direct = "CallN. r9. samples.Timer.mark. [1, 2, 3, 4, 5]"
    virtual = "CallMethod. r9. 17. [0, 2, 3, 4, 5]"
    old = ["Null. r4", "Null. r5"]
    new = ["Float. r6. 0.0", "Ref. r4. r6", "Null. r5"]
    original = _parent([*old, direct, *old, virtual])
    trial = _parent([*new, direct, *new, virtual])
    sig = {"samples.Timer.mark": (4, {2: "0.0", 3: "false"}, ["Int", "Float", "Float", "Null<Bool>"], False)}
    body = "a.start = () -> { job.mark(3, 0.3, 0.0, null); ptr.mark(4, 1.0, 0.0, null); };"
    assert recover(body, original, trial, sig) == body.replace(", 0.0, null", "")
    mixed = _parent([*new, direct, *old, virtual])
    assert recover(body, original, mixed, sig) == body


def test_unrelated_callable_does_not_permit_optionalizing_a_declaration():
    call = "CallN. r8. samples.Delay.wait. [0, 1, 2, 3, 4]"
    original = _parent(["Null. r2", "Null. r3", "Null. r4", call])
    trial = _parent(
        [
            "Bool. r5. False",
            "Ref. r2. r5",
            "Float. r6. 0.0",
            "Ref. r3. r6",
            "Null. r4",
            call.replace("Delay", "Clock"),
        ]
    )
    assert optional_sites(original, trial) == set()


def test_local_load_in_order_before_an_argument():
    original = _parent(["Field. r2. r0. 4", "Field. r3. r0. 4", "EnumField. r4. r5. 0. 1"])
    trial = _parent(["Field. r2. r0. 4", "EnumField. r4. r5. 0. 1", "Field. r3. r0. 4"])
    body = "a.start = () -> {\n    x = obj.clock;\n    r = Math.ffloor(delay() * obj.clock.rate * 100.0);\n};"
    result = recover(body, original, trial)
    assert result.index("var rtSaved") < result.index("delay()")
    assert result.count("obj.clock;") == 2
    assert recover(body, original, original) == body


def test_keep_bitfield_condition_and_integer_magnitude():
    from crashlink.pseudo.retry.skillclosures import _bitsets

    source = """    if (bucket != null) {
        if (bit > 31) {
            word = bucket.hi;
        } else {
            word = bucket.lo;
        }
        set = word & 1 << bit != 0;
    } else {
        set = false;
    }
    var total: Int = Math.floor((n < 0 ? -n : n));"""
    out = _bitsets(source)
    assert "set = bucket != null && (bit > 31 ? bucket.hi : bucket.lo) & 1 << bit != 0;" in out
    assert "var rtMagtotal:Int = (n < 0 ? -n : n);" in out
    assert "Math.floor(rtMagtotal)" in out
    assert _bitsets(out) == out
    assert "if (bucket != null)" in _bitsets(source.replace("bucket.lo", "other.lo"))


def test_grid_next_index_evaluated_only_once():
    from crashlink.pseudo.retry.skillclosures import _grid

    source = (
        "    if (x < 0 || x >= t.w || y + 1 < 0 || y + 1 >= t.h || t.cells[x + (y + 1) * t.w] & 1 != 0) {"
    )
    out = _grid(source)
    assert out.count("y + 1") == 1
    assert "var rtBelow0 = y + 1;" in out
    assert "? t.cells[x + rtBelow0 * t.w] & 1 != 0 : true" in out
    assert _grid(source.replace("t.h", "other.h")) == source.replace("t.h", "other.h")


def test_captured_receiver_checked_before_argument_arithmetic():
    source = """    signal.post = () -> {
    var host: Worker = this;
    var a: Float = this.count + this.extra;
    var b: Int = this.scale * 8;
    var c: { var gain: Float; } = options;
    host.update(a * 8.0 + b * c.gain);
};"""
    load = "EnumField. r1. r0. 0. 2"
    other = "EnumField. r2. r0. 0. 2"
    original = _parent([load, "NullCheck. r1", other, "NullCheck. r2"])
    trial = _parent([load, other, "NullCheck. r2", "NullCheck. r1"])
    result = recover(source, original, trial)
    assert "this.update((this.count + this.extra) * 8.0 + (this.scale * 8) * options.gain);" in result
    assert recover(source, original, original) == source


def test_iteration_value_does_not_escape_loop():
    from crashlink.pseudo.retry.skillclosures import _inline_copies

    body = """    var entry: Value;
    while (it.hasNext()) {
        entry = it.next();
        var rtCopyA = entry;
    }"""
    assert "var entry: Value = it.next();" in _inline_copies(body)
    escaped = body + "\n    use(entry);"
    assert _inline_copies(escaped) == escaped


def test_erased_traversal_inputs_require_matching_evidence():
    from crashlink.pseudo.retry.skillclosures import _sight

    fragment = (
        """    var host: Owner = this;
    if (!Std.is(x, A) && !Std.is(x, B)) {
        visit = false;
    } else {
        visit = cell.mask[i] & 1 != 0;
    }
    if (null != null) {
"""
        + "        use(cast(null, Int));\n" * 4
        + "    }\n"
        + "    if (false) toggle();\n" * 8
        + """    if (false) {
        test = this.scan;
    } else {
        test = this.fast;
    }"""
    )
    ops = "Bool. r0. False\nNull. r1\nEnumField. r2. r3. 0. 0\nGetMem. r4. r5. r6"
    out = _sight(fragment, ops, "")
    assert out.count("cast(rtLimit0, Int)") == 4
    assert out.count("if (rtFlag0)") == 9
    assert _sight(fragment, ops, ops) == fragment
    partial = fragment.replace("use(cast(null, Int));", "", 1)
    assert _sight(partial, ops, "") == partial


def test_shared_exit_preserves_short_circuit_before_decrement():
    source = """    job.visit = () -> {
    while (true) {
        var stop: Bool = x < 0 || x >= t.w || y < 0 || y >= t.h || t.bits[x + y * t.w] & 1 != 0;
        if (!stop) {
            break;
        }
        var old: Int = remaining;
        remaining--;
        if (old <= 0) {
            break;
        }
        visit();
    }
};"""
    prefix = [
        "JNotLt. r1. r2. 2",
        "Neg. r3. r1",
        "JAlways. 1",
        "Mov. r3. r1",
        "GetMem. r4. r5. r6",
    ]
    original = _parent(
        [
            *prefix,
            "JFalse. r7. 4",
            "Mov. r8. r9",
            "Decr. r9",
            "Int. r10. 0",
            "JSLt. r10. r8. 1",
        ]
    )
    trial = _parent([*prefix, "JTrue. r7. 1", "JAlways. 9"])
    result = recover(source, original, trial)
    assert "if (!(stop && remaining-- > 0))" in result
    assert "var old: Int" not in result
    assert "var old: Int" in recover(source, _parent(prefix), trial)


def test_narrow_address_taken_result_to_its_fork():
    from crashlink.pseudo.retry.skillclosures import _narrow_locals

    source = """    job.visit = () -> {
    var width: Int;
    if (ready) {
        var n: Int = this.size;
        if (n > 0 && !this.busy) {
            if (this.range() == null) {
                dx = 0.0;
            } else {
                var pos: Float = this.x;
                if (sign == -1) {
                    width = this.range().start;
                } else {
                    item = this.range();
                    width = item.start + item.count;
                }
                var diff: Float = pos - width;
            }
        }
    }
};"""
    result = _narrow_locals(source)
    assert "if (this.size > 0 && !this.busy)" in result
    assert result.index("var pos:") < result.index("var width:") < result.index("if (sign")
    escaped = source.replace("\n};", "\n    use(width);\n};")
    assert _narrow_locals(escaped) == escaped
    assert _narrow_locals(result) == result
