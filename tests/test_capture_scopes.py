"""Reusing a register across closure captures does not imply one mutable local."""

from crashlink.pseudo.retry.capture_scopes import recover


_SOURCE = """public function register(): Void {
    var first: { var id: String; } = super.lookup("open");
    var a = make(first);
    a.run = function() { this.use(first); };
    var next = super.lookup("close");
    var b = make(next);
    b.run = function(first): Void { this.use(next, first); };
}"""


def _pair(second):
    ops = []
    children = {}
    for reg in ("r2", second):
        ops.extend(
            [
                "GetGlobal. r3. global[String]",
                f"Call2. {reg}. example.Host.lookup. r0. r3",
                f"Call1. r4. example.Job.make. {reg}",
                "EnumAlloc. r5. 0",
                f"SetEnumField. r5. 0. {reg}",
                "SetEnumField. r5. 1. r0",
            ]
        )
        children[str(len(ops))] = {"ops": ["EnumField. r1. r0. 0. 0"]}
        ops.extend(["InstanceClosure. r6. <none>. r5", "SetField. r4. 4. r6"])
    return {"ops": ops, "children": children}


def test_separate_scopes_for_independent_callback_captures():
    original, trial = _pair("r2"), _pair("r7")
    scoped = recover(_SOURCE, original, trial)
    assert (
        scoped
        == """public function register(): Void {
    {
        var first: { var id: String; } = super.lookup("open");
        var a = make(first);
        a.run = function() { this.use(first); };
    }
    {
        var next = super.lookup("close");
        var b = make(next);
        b.run = function(first): Void { this.use(next, first); };
    }
}"""
    )
    assert recover(scoped, original, trial) == scoped
    assert recover(_SOURCE, trial, original) == _SOURCE


def test_preserve_cross_block_dependencies_and_unrelated_enum_values():
    original, trial = _pair("r2"), _pair("r7")
    escaped = _SOURCE.replace("this.use(next, first)", "a.enqueue(next, first)")
    assert recover(escaped, original, trial) == escaped
    conditional = _SOURCE.replace("this.use(next, first);", "if (a) { this.use(next, first); }")
    assert recover(conditional, original, trial) == conditional
    nested = _SOURCE.replace("    var next", "    if (enabled) {\n    var next").replace("\n}", "\n    }\n}")
    assert recover(nested, original, trial) == nested
    trial["ops"][6] = trial["ops"][14] = "InstanceClosure. r6. <none>. r0"
    assert recover(_SOURCE, original, trial) == _SOURCE


def test_nested_arrow_and_quoted_name_do_not_reference_an_earlier_binding():
    body = _SOURCE.replace(
        "function(first): Void { this.use(next, first); }",
        """(first) -> {
        if (first) {
            this.use(next, "first");
        }
    }""",
    )
    scoped = recover(body, _pair("r2"), _pair("r7"))
    assert '    }\n    {\n        var next = super.lookup("close");' in scoped
    assert 'this.use(next, "first");' in scoped


def test_forwarded_argument_does_not_shadow_a_captured_local():
    module = """class Queue {
    public static function __anon_12(ctx: __ClosureCtx_7, task: Float): Void {
        (switch (ctx) { case __ClosureCtx_7.Ctx(_, __param): __param; }).run((switch (ctx) { case __ClosureCtx_7.Ctx(__param, _): __param; }), task);
    }
}"""
    source = """public function register(): Void {
    task.run = function(arg: Float): Void { __anon_12(__ClosureCtx_7.Ctx(task, this), arg); };
}"""
    original = {"ops": ["InstanceClosure. r3. <none>. r2"], "children": {"0": {"id": 12}}}
    ops = [
        "EnumField. r4. r0. 0. 0",
        "EnumField. r5. r0. 0. 1",
        "MakeEnum. r3. 0. [4, 5]",
        "Call2. r2. example.$Queue.__anon_12. r3. r1",
        "Ret. r2",
    ]
    trial = {"ops": ["InstanceClosure. r4. <none>. r2"], "children": {"0": {"ops": ops}}}
    assert (
        recover(source, original, trial, module)
        == """public function register(): Void {
    task.run = function(rtLiftedArg0: Float): Void {
        this.run(task, rtLiftedArg0);
    };
}"""
    )
    wrong_arg = source.replace("this), arg", "this), x")
    assert recover(wrong_arg, original, trial, module) == wrong_arg
    ops[-2] = "Call2. r2. example.$Queue.__anon_13. r3. r1"
    assert recover(source, original, trial, module) == source


def test_filter_receiver_and_saved_callback_share_the_original_capture_order():
    source = """public function subscribe(): Void {
    var previous: (Void -> Bool);
    var selected: Array<Job> = ([] : Array<Job>);
    for (entry in this.jobs) {
        if (entry.tag == this.tag) {
            selected.push(entry);
        }
    }
    if (selected.length > 0) {
        var job = selected[0];
        previous = job.ready;
        if (previous != null) {
            job.ready = () -> previous() && this.enabled;
        }
    }
}"""

    def image(captured):
        ops = ["Mov. r1. r0", "Field. r2. r3. 4"]
        ops.extend(["NullCheck. r1", "Field. r4. r1. 7"] if captured else ["GetThis. r4. 7"])
        ops.extend(["JNotEq. r2. r4. 1", "Call2. r5. hl.types.ArrayObj.push. r6. r3"])
        slots = ("r1", "r8") if captured else ("r8", "r1")
        ops.extend(["Field. r8. r3. 6", "JNull. r8. 5", "EnumAlloc. r9. 0"])
        ops.extend(f"SetEnumField. r9. {i}. {reg}" for i, reg in enumerate(slots))
        offset = str(len(ops))
        ops.extend(["InstanceClosure. r10. <none>. r9", "SetField. r3. 6. r10"])
        return {"ops": ops, "children": {offset: {}}}

    original, trial = image(True), image(False)
    result = recover(source, original, trial)
    assert "var selected = this.jobs.filter(function(entry) return entry.tag == this.tag);" in result
    assert "var previous: (Void -> Bool) = job.ready;" in result
    assert result.index("var previous") > result.index("var job")
    outer = source[:-1] + "    remember(previous);\n}"
    assert "    var previous: (Void -> Bool);\n" in recover(outer, original, trial)
    trial["ops"][2] = "GetThis. r4. 12"
    assert recover(source, original, trial) == source
