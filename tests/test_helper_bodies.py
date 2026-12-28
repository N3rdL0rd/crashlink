from crashlink.pseudo.paired.helper_bodies import recover


def _pair(kind, before, after):
    def parent(offset, ops):
        return {"children": {str(offset): {"type": kind, "ops": ops}}}

    return parent(3, before), parent(6, after)


def test_lifts_arrow_using_positional_context_projections():
    src = """        var f: ((Int) -> Int) = (arg: Int) -> __anon_7(__ClosureCtx_3.Ctx(base, this), arg);"""
    module = """
    public static function __anon_7(ctx: __ClosureCtx_3, value: Int): Int {
        (switch (ctx) { case __ClosureCtx_3.Ctx(_, __param): __param; }).log("ctx value");
        return (switch (ctx) { case __ClosureCtx_3.Ctx(__param, _): __param; }) + value;
    }
"""
    before, after = _pair(
        "fun(enum:__ClosureCtx,I32)->I32",
        ["EnumField. r3. r0. 0. 1", "Call2. r4. Example.log. r3. r5", "Add. r2. r3. r1", "Ret. r2"],
        [
            "EnumField. r3. r0. 0. 0",
            "EnumField. r4. r0. 0. 1",
            "MakeEnum. r5. 0. [3, 4]",
            "Call2. r2. $Example.__anon_7. r5. r1",
            "Ret. r2",
        ],
    )

    assert (
        recover(src, before, after, module)
        == """        var f: ((Int) -> Int) = function(arg: Int): Int {
            this.log("ctx value");
            return base + arg;
        };"""
    )


def test_lifts_direct_typed_delegate_without_renaming_member():
    src = "        obj.callback = function(arg: Int): Void { __anon_8(this, arg); };"
    module = """
    public static function __anon_8(owner: Example, value: Int): Void {
        owner.value = value;
    }
"""
    before, after = _pair(
        "fun(obj:Example,I32)->Void",
        ["SetField. r0. 0. r1", "Ret. r2"],
        ["Call2. r2. $Example.__anon_8. r0. r1", "Ret. r2"],
    )

    assert (
        recover(src, before, after, module)
        == """        obj.callback = function(arg: Int): Void {
            this.value = arg;
        };"""
    )


def test_preserves_delegate_that_would_rebind_a_capture():
    src = "        obj.callback = function(): Void { __anon_8(count); };"
    module = """
    public static function __anon_8(value: Int): Void {
        ++value;
        consume(value);
    }
"""
    before, after = _pair(
        "fun(I32)->Void",
        ["Call1. r1. $Example.consume. r0", "Ret. r1"],
        ["Call1. r1. $Example.__anon_8. r0", "Ret. r1"],
    )
    assert recover(src, before, after, module) == src


def test_preserves_delegate_when_nested_parameter_shadows_capture():
    src = "        obj.callback = () -> __anon_8(__ClosureCtx_7.Ctx(slot));"
    module = """
    public static function __anon_8(env: __ClosureCtx_7): Void {
        install(function(slot: String) {
            consume(slot, (switch (env) { case __ClosureCtx_7.Ctx(__param): __param; }));
        });
    }
"""
    before, after = _pair(
        "fun(enum:__ClosureCtx)->Void",
        ["InstanceClosure. r2. <none>. r0", "Call1. r1. $Example.install. r2", "Ret. r1"],
        ["EnumField. r2. r0. 0. 0", "MakeEnum. r3. 0. [2]", "Call1. r1. $Example.__anon_8. r3", "Ret. r1"],
    )
    assert recover(src, before, after, module) == src
