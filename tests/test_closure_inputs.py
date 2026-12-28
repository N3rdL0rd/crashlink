from crashlink.pseudo.retry.closure_inputs import inline_helpers, recover


def node(*ops, regs=(), type="", children=()):
    return {
        "ops": list(ops),
        "regs": list(regs),
        "type": type,
        "children": {str(i): child for i, child in enumerate(children)},
    }


def helper(name, params, returns, body):
    return f"    public static function {name}({params}): {returns} {{\n{body}    }}\n"


def test_delegate_becomes_literal_without_capturing_names():
    module = helper(
        "__anon_1",
        "base: Int, this_: String",
        "Void",
        "        var limit: Int = base;\n        for (i in 0...base) {}\n        trace('${this_}_$base', limit);\n",
    )
    source = "    run(function(limit: String): Void { __anon_1(limit_value, limit); });"

    result = inline_helpers(source, module)

    assert "__anon_1" not in result
    assert "var limit_2: Int = limit_value;" in result
    assert "for (i in 0...limit_value)" in result
    assert "trace('${limit}_$limit_value', limit_2);" in result


def test_delegate_keeps_helper_which_reads_an_uncaptured_receiver():
    module = helper("__anon_1", "value: Int", "Void", "        this.apply(value);\n")
    source = "    run(function(x: Int): Void { __anon_1(x); });"

    assert inline_helpers(source, module) == source


def test_context_projection_and_bound_capture_are_restored():
    projection = "(switch (env) { case __ClosureCtx_3.Ctx(__param, _): __param; })"
    module = helper("__anon_2", "env: __ClosureCtx_3, x: Int", "Void", f"        {projection}.add(x);\n")
    module += helper("__anon_3", "target: Box, value: Dynamic", "Void", "        target.put(value);\n")
    source = "    a = () -> __anon_2(__ClosureCtx_3.Ctx(list, other), 1);\n"
    source += "    b = (__anon_3).bind(value, _);\n"

    result = inline_helpers(
        source.replace("() -> __anon_2(__ClosureCtx_3.Ctx(list, other), 1)", "null"), module
    )

    assert "function(value_in: Dynamic): Void {" in result
    assert "value.put(value_in);" in result

    delegate = "    c = (n: Int) -> __anon_2(__ClosureCtx_3.Ctx(list, other), n);\n"
    assert "list.add(n);" in inline_helpers(delegate, module)


def test_statement_callback_declares_void_only_when_its_slot_moved():
    source = "    function run() {\n        add(() -> {\n            go();\n            return;\n        });\n    }"
    original = node(children=[node("Ret. r2", regs=["obj:A", "obj:B", "Void"], type="fun()->Void")])
    moved = node(children=[node("Ret. r0", regs=["Void", "obj:A", "obj:B"], type="fun()->Void")])

    result = recover(source, original, moved)

    assert "add(function(): Void {" in result
    assert "return;" not in result
    assert recover(source, original, original) == source


def test_early_literal_exit_moves_behind_the_branch():
    source = (
        "    function f() {\n"
        "        add(function(): Bool {\n"
        "            if (moving) {\n"
        "                return false;\n"
        "            }\n"
        "            return other;\n"
        "        });\n"
        "    }"
    )
    original = node(children=[node("JTrue. r1. 2", "Ret. r2", "Bool. r1. False", "Ret. r1")])
    early = node(children=[node("JFalse. r1. 2", "Bool. r1. False", "Ret. r1", "Ret. r2")])

    result = recover(source, original, early)

    assert "if (!moving) {\n                return other;\n            }\n            return false;" in result
    # The original itself exits early: the source order is already right.
    assert recover(source, early, original) == source


def test_tween_owner_local_is_dropped_only_when_the_result_register_comes_first():
    source = (
        "    function f() {\n"
        "        add(function(): Void {\n"
        "            var tw2: Tweenie = this.tw;\n"
        "            var t: Tween = tw2.create_(get, set);\n"
        "        });\n"
        "    }"
    )
    tween, owner = "obj:libs.misc.Tween", "obj:libs.misc.Tweenie"
    result_first = node(children=[node("Ret. r0", regs=[tween, owner])])
    owner_first = node(children=[node("Ret. r1", regs=[owner, tween])])

    assert "this.tw.create_(get, set);" in recover(source, result_first, owner_first)
    assert recover(source, owner_first, result_first) == source


def test_staged_operand_is_bound_inside_the_branch():
    source = (
        "    function f() {\n"
        "        var grounded: Bool;\n"
        "        if (ready) {\n"
        "            grounded = probe();\n"
        "            falling = !grounded;\n"
        "        } else {\n"
        "            falling = false;\n"
        "        }\n"
        "    }"
    )
    staged = node("Mov. r2. r5", "JAlways. 2", "Bool. r1. False", "Mov. r2. r1")

    result = recover(source, staged, node("Bool. r2. False"))

    assert "var rtStaged = probe();\n            falling = !rtStaged;" in result
    assert recover(source, node("Bool. r2. False"), staged) == source


def test_negated_conjunction_becomes_a_disjunction():
    source = (
        "    function f() {\n"
        "        if (!near && !cached) {\n"
        "            ready = false;\n"
        "        } else {\n"
        "            ready = speed >= limit;\n"
        "        }\n"
        "    }"
    )
    fallthrough = node("JTrue. r1. 3", "Bool. r2. True")
    skipping = node("JTrue. r1. 2", "Bool. r2. False", "JAlways. 4")

    assert "ready = (near || cached) && (speed >= limit);" in recover(source, fallthrough, skipping)
    assert recover(source, skipping, fallthrough) == source


def test_one_element_cell_returns_to_a_scalar_only_when_every_use_indexes_it():
    source = (
        "    function f() {\n        var t: Array<Item> = [null];\n        t[0] = make(() -> t[0].id);\n    }"
    )
    shared = source.replace("make(() -> t[0].id)", "make(t)")

    result = recover(source, node("Ret. r0"), node("Ret. r1"))

    assert "var t: Item = null;\n        t = make(() -> t.id);" in result
    assert recover(shared, node("Ret. r0"), node("Ret. r1")) == shared


def test_loop_variable_drops_the_copy_which_the_original_never_initialized():
    source = (
        "    function f() {\n"
        "        var id: String = null;\n"
        "        for (id_it in this.names) {\n"
        "            id = id_it;\n"
        "            use(id);\n"
        "        }\n"
        "    }"
    )

    result = recover(source, node("Label"), node("Null. r1", "Label"))

    assert "for (id in this.names) {\n            use(id);" in result
    assert "var id" not in result
    assert recover(source, node("Null. r1", "Label"), node("Null. r1", "Label")) == source
    assert "var id: String;\n" in recover(
        source.replace("\n        }\n    }", "\n        }\n        last(id);\n    }"),
        node("Label"),
        node("Null. r1", "Label"),
    )


def test_range_reads_the_length_after_its_start():
    source = "    function f() {\n        var n: Int = xs.length;\n        for (i in 0...n) {}\n    }"
    lazy = node("Int. r1. 0", "NullCheck. r2", "Field. r3. r2. 0")
    eager = node("NullCheck. r2", "Field. r3. r2. 0", "Int. r1. 0")

    assert "for (i in 0...xs.length)" in recover(source, lazy, eager)
    assert recover(source, eager, lazy) == source


def test_sheet_rows_are_read_before_the_index():
    source = (
        "    function f() {\n"
        "        for (row in (cast (cast (Data.skin.all)) : Array<Skin>)) {\n"
        "            use(row);\n"
        "        }\n"
        "    }"
    )
    rows_first = node("Int. r1. 0", "Label")
    index_first = node("Int. r1. 0", "GetGlobal. r2. global[$Data]", "Label")

    result = recover(source, rows_first, index_first)

    assert "var rowRows: Array<Skin> = cast Data.skin.all;\n        var rowIndex = 0;" in result
    assert "var row = rowRows[rowIndex++];" in result
    assert recover(source, index_first, rows_first) == source


def test_transition_groups_scope_receiver_sources_and_targets():
    source = (
        "    function f() {\n"
        '        var targets: Array<String> = ["idle"];\n'
        '        var a_src = ["land"];\n'
        "        for (a in a_src) {\n"
        "            for (b in targets) {\n"
        '                this.spr.get_anim().registerTransition(a, b, "rise");\n'
        "            }\n"
        "        }\n"
        "    }"
    )

    result = recover(source, node("Ret. r0"), node("Ret. r1"))

    receiver = result.index("var groupAnim0: AnimManager = this.spr.get_anim();")
    assert receiver < result.index("var a_src") < result.index("var targets")
    assert 'groupAnim0.registerTransition(a, b, "rise");' in result
    assert recover(source, node("Ret. r0"), node("Ret. r0")) == source


def test_inline_setter_receives_its_written_frame_constant():
    source = '    function f() {\n        spr.set(null, "open");\n    }'
    substituted = node("Null. r1", "JNull. r1. 3")
    materialized = node("Null. r1", "Int. r3. 0", "JNull. r1. 3")

    assert 'spr.set(null, "open", 0);' in recover(source, substituted, materialized)
    assert recover(source, materialized, substituted) == source


def test_setter_value_is_converted_before_its_receiver():
    source = (
        "    function f() {\n"
        "        tween(function(v: Dynamic): Void { this.move(x(), cast(v, Float)); });\n"
        "    }"
    )
    first = node(children=[node("SafeCast. r2. r1", "NullCheck. r0")])
    last = node(children=[node("NullCheck. r0", "SafeCast. r2. r1")])

    result = recover(source, first, last)

    assert "var rtValue: Float = cast(v, Float); this.move(x(), rtValue);" in result
    assert recover(source, last, first) == source


def test_captured_record_is_built_before_its_store():
    source = '    function f() {\n        files.set(key, { content: read(), extra: "" });\n    }'
    built_first = node("New. r1", "EnumField. r2. r0. 0. 0", "NullCheck. r2")
    built_last = node("EnumField. r2. r0. 0. 0", "NullCheck. r2", "New. r1")

    result = recover(source, built_first, built_last)

    assert 'var rtEntry = { content: read(), extra: "" };\n        files.set(key, rtEntry);' in result
    assert recover(source, built_last, built_first) == source


def test_map_value_keeps_its_created_element_type():
    source = (
        "    function f() {\n"
        "        tree = new haxe.ds.StringMap<Array<Dynamic>>();\n"
        "        if (tree.exists(key)) {\n"
        "            (tree.get(key) : Array<Dynamic>).push(name);\n"
        "        } else {\n"
        "            tree.set(key, ([] : Array<String>));\n"
        "        }\n"
        "    }"
    )
    typed = node("Call2. r1. hl.types.ArrayObj.push. r2. r3")
    erased = node("Call2. r1. hl.types.ArrayDyn.push. r2. r3")

    result = recover(source, typed, erased)

    assert "(cast tree : haxe.ds.StringMap<Array<String>>).get(key).push(name);" in result
    assert recover(source, erased, typed) == source


def test_empty_scalar_array_literal_replaces_the_allocator_spelling():
    source = "    function f() {\n        this.sizes = cast hl.types.ArrayBase.allocI32(new hl.Bytes(0), 0);\n    }"
    literal = node("Int. r1. 0", "Int. r2. 0", "Call2. r3. hl.types.$ArrayBase.allocI32. r4. r2")
    spelled = node("Int. r1. 0", "Call2. r3. hl.types.$ArrayBase.allocI32. r4. r1")

    assert "this.sizes = [];" in recover(source, literal, spelled)
    assert recover(source, spelled, literal) == source


def test_only_the_differing_callback_is_rewritten():
    literal = "add(() -> {\n            go();\n            return;\n        });\n"
    source = f"    function f() {{\n        {literal}        {literal}    }}"
    regs = ["obj:A", "Void"]
    same = node("Ret. r1", regs=regs, type="fun()->Void")
    moved = node("Ret. r0", regs=["Void", "obj:A"], type="fun()->Void")

    result = recover(source, node(children=[same, same]), node(children=[same, moved]))

    assert result.count("add(() -> {") == 1
    assert result.index("add(() -> {") < result.index("add(function(): Void {")


def test_comparison_is_assigned_in_its_own_arm():
    source = "    function f() {\n        active = count > 0 && duration <= limit;\n    }"
    on_true = node("JSLte. r1. r2. 2", "Bool. r3. False", "JAlways. 1", "Bool. r3. True")
    on_false = node("JNotGte. r2. r1. 2", "Bool. r3. True", "JAlways. 1", "Bool. r3. False")

    result = recover(source, on_true, on_false)

    assert "if (count > 0) {\n            active = duration <= limit;\n        } else {" in result
    assert recover(source, on_false, on_true) == source


def test_erased_array_local_is_inferred_at_its_assignment():
    source = (
        "    function f() {\n"
        "        var list: Array<Dynamic>;\n"
        "        if (ready) {\n"
        "            list = this.affects[8];\n"
        "            use(list.length);\n"
        "        }\n"
        "    }"
    )
    typed = node("Field. r1. r2. 0")
    erased = node("Call1. r1. hl.types.ArrayDyn.get_length. r2")

    result = recover(source, typed, erased)

    assert "var list = this.affects[8];" in result
    assert "Array<Dynamic>" not in result
    leaked = source.replace("\n        }\n    }", "\n        }\n        use(list);\n    }")
    assert recover(leaked, typed, erased) == leaked


def test_value_arrow_behind_an_adapter_becomes_a_statement_callback():
    source = "    function f() {\n        tween.end(() -> icon.set_visible(false));\n    }"
    statement = node(children=[node("Ret. r2", regs=["Void"], type="fun()->Void")])
    value = node("Ret. r1", regs=["Bool"], type="fun()->Bool")
    adapter = node("CallClosure. r1. r0. []", type="fun(fun()->Bool)->Void")

    result = recover(source, statement, node(children=[value, adapter]))

    assert "tween.end(function(): Void { icon.set_visible(false); });" in result
    # Without an adapter the value is what the parameter asks for.
    assert recover(source, statement, node(children=[value])) == source


def test_leading_loop_exits_become_the_condition():
    source = (
        "    function f() {\n"
        "        while (true) {\n"
        "            var top: Int = y - height;\n"
        "            if (limit >= top) {\n"
        "                break;\n"
        "            }\n"
        "            if (tries >= 100) {\n"
        "                break;\n"
        "            }\n"
        "            step();\n"
        "        }\n"
        "    }"
    )
    condition = node("Label", "JSGte. r1. r2. 9")
    endless = node("Label", "Bool. r3. True", "JFalse. r3. 9")

    result = recover(source, condition, endless)

    assert "while ((y - height) > limit && tries < 100) {\n            step();" in result
    assert recover(source, endless, endless) == source


def test_local_holds_the_scaled_coordinate():
    source = (
        "    function f() {\n"
        "        var other: Float = npc.cx + npc.xr;\n"
        "        side = here < other * 24.0 ? -1 : 1;\n"
        "    }"
    )
    early = node("Add. r1. r1. r2", "Float. r3. 24.0", "Mul. r1. r1. r3", "NullCheck. r4")
    late = node("Add. r1. r1. r2", "NullCheck. r4", "Float. r3. 24.0", "Mul. r1. r1. r3")

    result = recover(source, early, late)

    assert "var other: Float = (npc.cx + npc.xr) * 24.0;\n        side = here < other ? -1 : 1;" in result
    assert recover(source, late, early) == source


def test_single_extra_checked_cast_is_removed_from_an_argument():
    source = "    function f() {\n        launch(mode, cast bosses);\n    }"

    result = recover(source, node("Ret. r0"), node("SafeCast. r1. r2", "Ret. r0"))

    assert "launch(mode, bosses);" in result
    assert recover(source, node("SafeCast. r1. r2"), node("SafeCast. r1. r2", "Ret. r0")) == source


def test_written_default_returns_to_a_null_argument():
    source = "    function f() {\n        walk(hero, x * 2.0, 2.0, null);\n    }"
    omitted = node("ToDyn. r1. r2", "Null. r3", "Call. r4")
    written = node("ToDyn. r1. r2", "Float. r5. 2.0", "Ref. r3. r5", "Call. r4")

    result = recover(source, omitted, written)

    assert "walk(hero, x * 2.0, (null : Null<Float>), null);" in result
    assert recover(source, written, omitted) == source
