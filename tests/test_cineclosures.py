"""Rule checks for nested calls with identical normalized parent instructions."""

from crashlink.pseudo.retry.cineclosures import _dispatch, _order, recover


def paired_site(delta=True) -> tuple[dict, dict]:
    ops = [
        "StaticClosure. r3. <none>",
        "Int. r4. 7",
        "Null. r5",
        "Call4. r1. Scheduler.push. r2. r3. r4. r5",
    ]

    def one(digest, inside):
        return {
            "ops": ops.copy(),
            "children": {"0": {"ops": inside, "regs": [], "digest": digest}},
        }

    left = one("a", ["Null. r1", "Call2. r2. Writer.set. r0. r1"])
    right = one("b" if delta else "a", ["Int. r3. 2", "Ref. r4. r3", "Call2. r2. Writer.set. r0. r4"])
    return left, right


_SIG = {"Writer.set": (1, {0: "2"}, ["Int"], False)}
_SOURCE = "q.push(() -> out.set(2), 7, null);"


def test_boxed_default_in_callback():
    assert recover(_SOURCE, *paired_site(), _SIG) == "q.push(() -> out.set(), 7, null);"


def test_differences_require_all_three_witnesses():
    assert recover(_SOURCE, *paired_site(), {}) == _SOURCE
    assert recover(_SOURCE, *paired_site(False), _SIG) == _SOURCE
    left, right = paired_site()
    right["ops"][1] = "Int. r4. 3"
    assert recover(_SOURCE, left, right, _SIG) == _SOURCE


def test_register_and_literal_must_reach_callee():
    left, right = paired_site()
    for node in (left, right):
        node["ops"][0] = "StaticClosure. r7. <none>"
    assert recover(_SOURCE, left, right, _SIG) == _SOURCE
    text = _SOURCE.replace("7,", "3,")
    assert recover(text, *paired_site(), _SIG) == text


def test_ambiguous_source_and_quoted_invocations():
    both = _SOURCE + "\n" + _SOURCE
    assert recover(both, *paired_site(), _SIG) == both
    quoted = 'var usage = "q.push(";\n'
    assert recover(quoted + _SOURCE, *paired_site(), _SIG) == quoted + "q.push(() -> out.set(), 7, null);"


def test_only_anonymous_site_is_updated():
    first = "q.push(fn, 3, null);\n"
    left, right = paired_site()
    for node in (left, right):
        node["ops"].insert(0, "Call4. r1. Scheduler.push. r2. r3. r4. r5")
        node["children"]["1"] = node["children"].pop("0")
    assert recover(first + _SOURCE, left, right, _SIG) == first + "q.push(() -> out.set(), 7, null);"


def test_virtual_call_needs_a_unique_receiver_type():
    src = "    var x: Concrete = input;\n    x.paint(1, 2, 3);"
    a = ["Call1. r3. Surface.width. r0", "CallMethod. r1. 4. [0, 2, 3, 4]"]
    b = ["Call1. r3. Surface.width. r0", "Call4. r1. Concrete.paint. r0. r2. r3. r4"]
    assert _dispatch(src, a, b) == src.replace("x.paint", "(x : Surface).paint")
    assert _dispatch(src, ["Call1. r3. Layer.type. r0", *a], b) == src


def test_preserve_scaled_comparison_operand_order():
    src = "    var sum: Float = a.x + a.y;\n    sign = ((b.x + b.y) * 3.0 < sum * 3.0 ? -1 : 1);"
    a = "Field Add Float Mul EnumField".split()
    b = "Field Add Float Mul Float Mul JNotLt".split()
    assert _order(src, a, b) == "    sign = ((a.x + a.y) * 3.0 > (b.x + b.y) * 3.0 ? -1 : 1);"
    src += "\n    use(sum);"
    assert _order(src, a, b) == src


def test_bound_adapters_require_matching_helpers():
    text = """function run() {
    this.finish = () -> {
    var g: (Void -> Dynamic) = () -> box.size;
    if (g == null) {
        r = null;
    } else {
        r = (__anon_8).bind(g);
    }
    var h: ((Dynamic) -> Void) = (value) -> box.size = cast(value, Float);
    if (h == null) {
        w = null;
    } else {
        w = (__anon_9).bind(h, _);
    }
    timeline.create_(r, w, 5);
};
}"""

    def parent(size):
        opts = ["InstanceClosure. r1. <none>. r0"] * size + ["Call3. r2. Tweenie.create_. r4. r5. r6"]
        fields = {str(i): {"ops": []} for i in range(size)}
        child = {"digest": str(size), "children": fields, "ops": opts}
        return {
            "ops": ["InstanceClosure. r3. <none>. r0", "SetThis. 4. r3", "Ret. r1"],
            "children": {"0": child},
        }

    a, b = parent(4), parent(6)
    helper = b["children"]["0"]["children"]
    helper["2"]["ops"].append("Call1. r1. Thing.__anon_8. r0")
    assert recover(text, a, b) == text
    helper["5"]["ops"].append("Call2. r2. Thing.__anon_9. r0. r1")
    result = recover(text, a, b)
    assert "function():Dynamic { return box.size; }" in result
    assert ".bind(" not in result


def test_typed_null_survives_argument_fold():
    source = """() -> {
    var v: Null<Int>;
    if (enabled) {
        v = 1;
    } else {
        v = -1;
    }
    sink.choose(v, (null : (Void -> Void)));
    return;
}"""
    original = "EnumField NullCheck Field NullCheck EnumField JAlways Int Call3".split()
    trial = "EnumField NullCheck Field EnumField JAlways Int NullCheck Call3".split()
    result = _order(source, original, trial)
    assert "sink.choose((enabled ? 1 : -1 : Null<Int>), (null : (Void -> Void)))" in result
    assert _order(source, original, original) == source


def test_nested_callback_preserves_two_independent_repairs():
    from crashlink.pseudo.retry.cineclosures import _unwrapped

    left, right = paired_site()
    raw = left["children"]["0"]
    built = right["children"]["0"]
    right["ops"] = [
        "StaticClosure. r3. <none>",
        "JNotNull. r3. 2",
        "Null. r6",
        "JAlways. 1",
        "InstanceClosure. r6. <none>. r3",
        "Int. r4. 7",
        "Null. r5",
        "Call4. r1. Scheduler.push. r2. r6. r4. r5",
    ]
    right["children"]["4"] = {"digest": "c"}
    text = "() -> q.push(function(): Void { out.set(2); }, 7, null)"
    assert "out.set();" in _unwrapped(text, left, right, _SIG)
    built["digest"] = raw["digest"]
    assert _unwrapped(text, left, right, _SIG) == text


def test_adapter_target_requires_identical_read_and_write_fields():
    from crashlink.pseudo.retry.cineclosures import _witnessed_setter

    prefix = ["NullCheck. r0", "Field. r2. r0. 10", "NullCheck. r2"]
    read = [*prefix, "Field. r3. r2. 12", "ToDyn. r4. r3", "Ret. r4"]
    write = [*prefix, "SafeCast. r3. r1", "SetField. r2. 12. r3", "Ret. r4"]
    a = {"children": {"0": {"ops": read}, "1": {"ops": []}, "2": {"ops": write}, "3": {"ops": []}}}
    b = {"children": {**a["children"], "4": {"ops": ["Call2. r2. Settings.__anon_8. r0. r1"]}}}
    assert _witnessed_setter(a, b, "__anon_8")
    assert not _witnessed_setter(a, b, "__anon_9")
    write[4] = "SetField. r2. 14. r3"
    assert not _witnessed_setter(a, b, "__anon_8")


def test_box_after_join_uses_declared_type():
    src = """() -> {
    var v: Int;
    if (item == null) {
        v = fallback;
    } else {
        v = (x > y ? -1 : 1);
    }
    sink.use(v, (null : (Void -> Void)));
    return;
}"""
    a = "EnumField NullCheck Field NullCheck EnumField JNotLt Int JAlways Int ToDyn Null Null CallN".split()
    b = "EnumField NullCheck Field EnumField JAlways Int NullCheck JNotLt Int ToDyn Int CallN".split()
    result = _order(src, a, b)
    assert "((item == null ? fallback : (x > y ? -1 : 1)) : Int)" in result
    assert "(null : (Void -> Void))" in result


def test_shared_multiplier_and_inverted_guard_require_loop_local():
    from crashlink.pseudo.retry.cineclosures import _iterator_branch

    src = """function run() {
    var v: Sample;
    while (seq.hasNext()) {
        v = seq.next();
        var a: Float = x + y - (v.x + v.y);
        var b: Float = u + w - 0.25 * size - (v.u + v.w - 0.25 * v.size);
        if (v.count > 0 && !v.skip) {
            valid = check(a, b);
        } else {
            valid = false;
        }
        if (valid) {
            keep(v);
        }
    }
}"""
    common = ["Int. r1. 0", "JSGte. r1. r5. 2", "Field. r2. r3. 4"]
    call = "Call1. r3. Iterator.next. r0"
    scale = "Float. r6. 0.25"
    left = [
        call,
        "NullCheck. r3",
        scale,
        *common,
        "JFalse. r2. 3",
        "Bool. r4. False",
        "Mov. r2. r4",
        "JAlways. 4",
    ]
    right = [call, "Mov. r8. r3", scale, scale, *common, "JTrue. r2. 4"]
    a = {"children": {"2": {"digest": "a", "ops": left}}}
    b = {"children": {"2": {"digest": "b", "ops": right}}}
    out = _iterator_branch(src, a, b)
    assert "var v: Sample = seq.next();" in out
    assert "if (v.count <= 0 || v.skip)" in out
    assert out.count("0.25") == 1
    escape = src[:-1] + "    keep(v);\n}"
    assert _iterator_branch(escape, a, b) == escape
    right.remove(scale)
    assert _iterator_branch(src, a, b) == src


def test_capture_load_is_moved_after_argument():
    from crashlink.pseudo.retry.cineclosures import _stage_receiver

    outer = ["EnumField. r2. r0. 0. 1", "NullCheck. r2"]
    argument = [
        "GetGlobal. r3. global[String]",
        "Call2. r4. Box.find. r2. r3",
        "NullCheck. r4",
        "Field. r5. r4. 3",
    ]
    invocation = ["Call2. r6. Box.put. r2. r5"]
    a = {"ops": outer + argument + outer + invocation}
    other = ["EnumField. r7. r0. 0. 1", "NullCheck. r7"]
    b = {"ops": outer + other + [line.replace("r2", "r7") for line in argument] + invocation}
    text = '    this.put((this.find("index").size));'
    assert (
        _stage_receiver(text, [(a, b)])
        == '    var rtCapturedArg = this.find("index").size;\n    this.put(rtCapturedArg);'
    )
    b["ops"][2] = "EnumField. r7. r0. 0. 2"
    assert _stage_receiver(text, [(a, b)]) == text
