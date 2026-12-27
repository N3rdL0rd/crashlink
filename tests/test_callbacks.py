"""Synthetic cases for helper and callback proposal guards."""

from crashlink.pseudo.refine.callbacks import recover


def test_static_helper_keeps_arguments_strings_and_comments():
    src = '    queue(__anon_27, "__anon_27"); // __anon_27'
    module = """    public static function __anon_27(x: Int): Int {
        return x + 2;
    }"""
    a = ["StaticClosure. r1. <none>"]
    b = ["StaticClosure. r4. demo.$A.__anon_27"]
    expected = '    queue(function(x: Int): Int {\n        return x + 2;\n    }, "__anon_27"); // __anon_27'
    assert recover(src, a, b, module) == expected
    assert recover(src, b, b, module) == src
    assert recover(src, a, b + b, module) == src
    assert recover(src, a, b, module + "\n" + module) == src
    assert recover(src, a, b, module.replace("x + 2", "__anon_27(x)")) == src


def test_environment_name_is_not_a_string_read():
    src = "    cb = (__anon_9).bind(__ClosureCtx_3.Ctx(x, this));"
    module = """    public static function __anon_9(env: __ClosureCtx_3): Void {
        (switch (env) { case __ClosureCtx_3.Ctx(_, __param): __param; }).log("env", (switch (env) { case __ClosureCtx_3.Ctx(__param, _): __param; }));
    }"""
    a = ["EnumAlloc. r1. 0"]
    b = ["MakeEnum. r3. 0. [1,0]"]
    assert recover(src, a, b, module) == '    cb = function(): Void {\n        this.log("env", x);\n    };'
    assert recover(src, a, b, module.replace('"env"', "env")) == src
    assert recover(src, a, b, module.replace('"env"', "'$env'")) == src
    assert recover(src, b, b, module) == src


def test_void_adapter_matches_consuming_register_and_call():
    src = "    new Timer(t, () -> log.add(12, 4));"
    a = [
        "InstanceClosure. r1. <none>. r0",
        "Call3. r5. pkg.$Timer.__constructor__. r4. r2. r1",
    ]
    b = [
        a[0],
        "JNotNull. r1. 2",
        "Null. r3",
        "JAlways. 1",
        "InstanceClosure. r3. <none>. r1",
        "Call3. r5. pkg.$Timer.__constructor__. r4. r2. r3",
    ]
    assert recover(src, a, b, "") == "    new Timer(t, function(): Void { log.add(12, 4); });"
    assert recover(src, a, b[:-1] + [a[-1]], "") == src
    assert recover(src, b, b, "") == src
    assert recover(src + src, a, b, "") == src + src


def test_nested_shadowing_keeps_captured_variables_distinct():
    src = "    cb = (__anon_9).bind(__ClosureCtx_3.Ctx(x, this), _);"
    module = """    public static function __anon_9(env: __ClosureCtx_3, x: Float): Void {
        (switch (env) { case __ClosureCtx_3.Ctx(_, __param): __param; }).log(x);
        f = (x) -> x + (switch (env) { case __ClosureCtx_3.Ctx(__param, _): __param; }).x;
    }"""
    a = ["EnumAlloc. r1. 0"]
    b = ["MakeEnum. r3. 0. [1,0]"]
    out = recover(src, a, b, module)
    assert "this.log(rtFreshFormal0)" in out
    assert "(rtFreshFormal0) -> rtFreshFormal0 + x.x" in out
    assert recover('"' + src + '"', a, b, module) == '"' + src + '"'


def test_record_array_requires_paired_type_and_length_order():
    a = ["Type. r5. Virtual[x, y]", "Int. r6. 1", "Call2. r4. std.alloc_array. r5. r6"]
    b = [a[1], a[0], a[2]]
    ty = "{ var x: Int; @:optional var y: Null<Int>; }"
    src = f"""    var tmp: hl.NativeArray<{ty}> = new hl.NativeArray<{ty}>(1);
    tmp[0] = cast {{ x: 3, y: 4 }};
    return cast hl.types.ArrayObj.alloc(tmp);"""
    expected = f"    return ([{{ x: 3, y: 4 }}] : Array<{ty}>);"
    assert recover(src, a, b, "") == expected
    assert recover(src, a, a, "") == src
    assert recover(src, b, b, "") == src
    for invalid in (
        src.replace("[0]", "[1]"),
        src + "\n    use(tmp);",
        src.replace("(1)", "(2)"),
    ):
        assert recover(invalid, a, b, "") == invalid
    stored = src.replace(
        "    tmp[0] = cast { x: 3, y: 4 };",
        f"""    var obj: {ty} = cast {{}};
    obj.x = 3;
    obj.y = 4;
    tmp[0] = cast obj;""",
    )
    assert recover(stored, a, b, "") == expected


def test_record_array_preserves_external_type_when_field_missing():
    a = ["Type. r5. Virtual[x, y]", "Int. r6. 1", "Call2. r4. std.alloc_array. r5. r6"]
    b = [a[1], a[0], a[2]]
    ty = "{ var x: Int; var y: Void -> Void; }"
    src = f"""    var tmp: hl.NativeArray<{ty}> = new hl.NativeArray<{ty}>(1);
    tmp[0] = cast {{ x: 3 }};
    super.queue(cast hl.types.ArrayObj.alloc(tmp));"""
    assert (
        recover(src, a, b, "")
        == "    super.queue(cast ([{ x: 3 }] : Array<{ var x: Int; @:optional var y: Void -> Void; }>));"
    )
