"""Synthetic regression fragments. No bytecode image or game checkout required."""

import textwrap

from crashlink.pseudo.paired import callback_bindings as bindings
from crashlink.pseudo.paired import callback_emitters as emitters
from crashlink.pseudo.paired import callback_flows as flows
from crashlink.pseudo.paired import callback_lifetimes as lifetimes
from crashlink.pseudo.paired import callback_predicates as predicates
from crashlink.pseudo.paired import callback_recovery as recovery
from crashlink.pseudo.paired import callback_spawn as spawn
from crashlink.pseudo.paired import callback_widgets as widgets


def record(key, *ops, children=None, t="fun()->Void"):
    return {"type": t, "ops": list(ops) or ["Ret. r0"], "children": children or {}, "digest": key}


def bound_pair():
    first = record(
        "a",
        "EnumField. r2. r0. 0. 0",
        "NullCheck. r2",
        "EnumField. r3. r0. 0. 1",
        "Float. r4. 1.25",
        "Int. r5. 123",
        "Ref. r6. r5",
        "CallClosure. r1. r2. [3, 4, 6]",
        "Ret. r1",
    )
    second = record(
        "b", *first["ops"][:3], "Float. r4. 0.5", "Null. r5", "CallClosure. r1. r2. [3, 4, 5]", "Ret. r1"
    )
    old = record("old", children={"17": second, "4": first})
    new = record(
        "new",
        children={
            "12": record("x", "Call1. r1. A.__anon_6. r2"),
            "26": record("y", "Call1. r1. A.__anon_7. r2"),
        },
    )
    return old, new


BIND = """a.after = () -> __anon_6(__ClosureCtx_51.Ctx(this.paint, a));
b.after = () -> __anon_7(__ClosureCtx_51.Ctx(this.paint, b));"""


def test_bound_argument_order_and_optional_int():
    old, new = bound_pair()
    result = dict(recovery.candidates(BIND, old, new))
    assert result == {
        "bound-call": "a.after = this.paint.bind(a, 1.25, 123);\nb.after = this.paint.bind(b, 0.5);"
    }
    assert not list(recovery.candidates(result["bound-call"], old, new))


def test_mismatched_capture_order_is_rejected():
    old, new = bound_pair()
    old["children"]["4"]["ops"][-2] = "CallClosure. r1. r2. [4, 3, 6]"
    assert not list(recovery.candidates(BIND, old, new))


def test_unsupported_and_equal_pairs_are_rejected():
    old, new = bound_pair()
    for row in [
        old,
        {},
        dict(new, type="other"),
        dict(new, digest=None),
        dict(new, reason="unknown"),
        dict(new, children=old["children"]),
    ]:
        assert not list(recovery.candidates(BIND, old, row))
    new["children"]["12"]["reason"] = "partial"
    assert not list(recovery.candidates(BIND, old, new))


def test_recursive_differences_and_numeric_order():
    a, b = bound_pair()
    same = record("c", children={"4": a})
    other = record("c", children={"4": b})
    assert recovery._tree([same]) != recovery._tree([other])
    assert [v["digest"] for v in recovery.children(a)] == ["a", "b"]


def test_optional_range_adapter_needs_both_shapes():
    body = """var pick: ((Float, Float, Null<Bool>) -> Float) = this.source.sample;
    var cb: ((Float, Float, ?Null<Bool>) -> Float) = (pick == null ? null : (a0, a1, ?a2) -> pick(a0, a1, a2));
    return rank.getScoredRandom(cb);
}"""
    a = record("a", t="fun(env,F64,F64,Ref(Bool))->F64")
    b = record("b", t="fun(env,F64,F64,Null(Bool))->F64")
    assert bindings.decision(body, [a], [b, a]) == "return rank.getScoredRandom(this.source.sample);\n}"
    assert bindings.decision(body, [a], [b]) == body
    assert bindings.decision(body, [a], [a, b]) == body


def test_grid_requires_typed_evidence_and_known_write():
    old = record("a", t="fun(obj:T,I32,I32,obj:hl.types.ArrayObj)->Bool")
    new = record("b", t=old["type"].replace("ArrayObj", "ArrayDyn"))
    src = """var data: Array<Dynamic> = [];
var marks: Array<Dynamic> = data;
var h: ((Int, Int, Array<Dynamic>) -> Bool) = function(cx: Int, cy: Int, holeGrid: Array<Dynamic>): Bool { return false; };
    var pos: Int;
    var cell: Int;
    pos = x + y * this.lmap.wid;
    if (x >= 0) {
        cell = m.decoGrid[x + y * m.wid];
    } else {cell = 0;}
    marks[pos] = cell & 4 == 0;
    if (t == null) { return; }
    layer.addTransform(cx * 12, cy * 12, t);""".replace("{cell = 0;}", "{ cell = 0; }")
    assert emitters.grid(src, [old], [old]) == src
    result = emitters.grid(src, [old], [new])
    assert result.count("Array<Bool>") == 4 and "rtX = cx * 12" in result
    other = src.replace("cell = 0", "cell = 1")
    assert emitters.grid(other, [old], [new]) == other


def test_local_setter_shadow_is_renamed():
    helper = """    public static function __anon_4(item: Layer, arg: Dynamic): Void {
        item.alpha = cast(arg, Float);
    }"""
    result = flows._setters("(__anon_4).bind(arg, _)", helper)
    assert "arg.alpha = cast(rtValue, Float);" in result
    assert "function(rtValue: Dynamic)" in result


def test_distinct_fallback_must_survive():
    block = "update();\n"
    for cond in reversed(
        ("!box.destroyed", "box.lib != null", "box.groupName != null", "box.frameData != null")
    ):
        block = "if (" + cond + ") {\n" + textwrap.indent(block, "    ") + "} else {\n    reset();\n}\n"
    src = textwrap.indent(block + "box.rawTile.dx = 0;", "    ")
    assert flows.collapse(src).count("reset();") == 1
    other = src.replace("reset();", "notify();", 1)
    assert flows.collapse(other) == other


def test_tween_does_not_swallow_other_calls():
    src = """    a = () -> row.e.alpha;
    b = (a == null ? null : () -> cast(a(), Float));
    notify();
    w.create_(b, function(var1: Dynamic): Void { row.e.alpha = cast(var1, Float); }, null, 1.0);"""
    assert flows.tweens(src, "") == src
    assert "return row.e.alpha;" in flows.tweens(src.replace("    notify();\n", ""), "")


def test_enum_forwarder_uses_exact_context():
    call = "function(): Void { __anon_9(__ClosureCtx_2.Ctx(obj, this)); }"
    module = """    public static function __anon_9(obj: __ClosureCtx_2): Void {
        (switch (obj) { case __ClosureCtx_2.Ctx(__param, _): __param; }).tick();
        (switch (obj) { case __ClosureCtx_2.Ctx(_, __param): __param; }).update();
    }"""
    result = lifetimes.simple_context(call, module)
    assert "obj.tick();" in result and "this.update();" in result
    assert lifetimes.simple_context(call, module.replace("__ClosureCtx_2", "__ClosureCtx_3")) == call
    assert lifetimes.simple_context(call, module + "\n" + module) == call


def test_flag_storage_lives_across_its_reads():
    src = """    var local: Bool;
    var shared: Bool;
    if (a) {
        local = x();
        shared = local;
    }
    trace(shared);"""
    result = predicates.scope_flags(src)
    assert result.index("var local") > result.index("if (a)")
    assert result.index("var shared") < result.index("if (a)")


def test_incomplete_pairs_do_not_trigger_partial_transforms():
    raw = "var n: Array<Float> = [0.0];\nthis.x = n[1];"
    assert lifetimes.distance(raw, "") == raw
    assert bindings.scalar(raw, record("a", "Call1. r9. std.alloc_bytes. r10")) == raw
    assert lifetimes.angle(raw, "") == raw
    assert predicates.flag_area(raw) == raw
    assert predicates.targets(raw, record("old"), []) == raw
    assert bindings.bitmap(raw, [], "") == raw
    assert (
        widgets.widget("optionWidget.onValidate = () -> {}", "", "") == "optionWidget.onValidate = () -> {}"
    )
    assert widgets.layout(raw, [], []) == raw
    assert lifetimes.kick(raw) == raw
    assert lifetimes.ground_cases(raw, []) == raw
    assert spawn.spawn(raw, record("t"), "") == raw
    assert emitters.emitters(raw, []) == raw
    assert flows.tween_end(raw, [], []) == raw


def test_typed_emitter_parameters_and_loop_rejection():
    sample = """    var field: Emitter = new Emitter(key, rate);
    if (null != null) { field.x = cast(null, Float); }
    if (null != null) { field.y = cast(null, Float); }
    if (null != null) { field.tickS = cast(null, Float); }
    field.padding = 33;"""
    out = emitters._INIT.sub(emitters._init, sample)
    assert out.count("Null<Float> = null;") == 3
    assert out.endswith("field.padding = 33;") and "field.tickS = rttickSfield;" in out
    other = sample.replace("field.x", "other.x")
    assert emitters._INIT.sub(emitters._init, other) == other
    assert emitters.emitter_loop(sample, record("x"), []) == sample


def test_alpha_conversion_requires_matching_accessors():
    src = """read = () -> this.entries[0].e.alpha;
    if (read == null) { actual = null; } else { actual = () -> cast(read(), Float); }
    write = (v) -> this.entries[0].e.alpha = cast(v, Float);
    callback = write;
    result = tw.create_(actual, callback, 1.0);"""
    out = flows.first_alpha(src)
    assert out.count("this.entries[0].e.alpha") == 2 and "function(rtV: Dynamic)" in out
    other = src.replace("[0]", "[1]", 1)
    assert flows.first_alpha(other) == other


def test_liveness_order_requires_a_false_fallback():
    src = """    if (g.life > 0 && !g.destroyed) {
        if (g.useRectHitbox) { ok = a; } else { ok = b; }
    } else {
        ok = false;
    }"""
    assert "g.life <= 0 || g.destroyed" in predicates._early(src)
    other = src.replace("ok = false;", "ok = true;")
    assert predicates._early(other) == other


def test_unknown_helper_and_optional_flag_are_preserved():
    src = "() -> __anon_99(__ClosureCtx_4.Ctx(u, v))"
    assert bindings.lift(src, "") == src
    assert bindings.lift(src.replace("u, v", "u, u"), "") == src.replace("u, v", "u, u")
    body = "this.cd._setS(44, cast(job.ttl, Float), false);"
    assert predicates.cooldown(body) == "this.cd._setF(44, cast(job.ttl, Float) * this.cd.baseFps, false);"
    changed = body.replace("false", "true")
    assert predicates.cooldown(changed) == changed


def sort_fixture():
    src = ""
    module = ""
    old, new = [], []
    for i in (0, 1):
        src += f"""    var items{i}: Array<p.Item>;
    items{i} = cast this.items;
    var temp{i}: ((Dynamic, Dynamic) -> Int) = (__anon_{i} == null ? null : __anon_{i});
    items{i}.sort(temp{i});
"""
        module += f"""    public static function __anon_{i}(a: p.Item, b: p.Item): Int {{
        return {i};
    }}
"""
        cmp = record(f"cmp{i}")
        adapter = record("adapter", "SafeCast.", "SafeCast.", "CallClosure.", "Ret.")
        old.extend([cmp, adapter])
        new.extend([cmp, cmp, adapter])
    return src, module, old, new


def test_paired_sorts_preserve_typed_helpers():
    src, module, old, new = sort_fixture()
    out = predicates._typed_sorts(src, module, old, new)
    assert out.count("this.items.sort(function(a: p.Item, b: p.Item): Int") == 2
    assert "__anon_" not in out
    assert out.index("return 0;") < out.index("return 1;")


def test_paired_sorts_fail_closed_for_unrelated_or_reused_comparators():
    src, module, old, new = sort_fixture()
    assert predicates._typed_sorts(src, module, old, new[1:]) == src
    assert predicates._typed_sorts(src, module, old, [new[3], *new[1:]]) == src
    assert predicates._typed_sorts(src, module + module, old, new) == src
    assert predicates._typed_sorts(src, module.replace("p.Item", "Dynamic"), old, new) == src
    reused = src + "    consume(temp0);\n"
    assert predicates._typed_sorts(reused, module, old, new) == reused
    assert predicates.paired_sorts(src, record("no-proof"), old, new, module) == src
