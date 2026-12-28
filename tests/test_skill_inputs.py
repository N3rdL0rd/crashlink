from crashlink.pseudo.retry import skill_inputs


def snapshot(*children):
    """A registration method whose closures have the given instructions."""
    nodes = {str(i): {"ops": list(ops), "children": {}} for i, ops in enumerate(children)}
    return {"ops": [], "children": nodes}


def recover(source, original=None, trial=None, module=""):
    original = original or snapshot(["Ret. r1"])
    return skill_inputs.recover(source, original, trial or original, module)


MODULE = """class Mob {
    public static function __anon_7(mob: __ClosureCtx_3, count: Float): Void {
        var count_: Int = 1;
        (switch (mob) { case __ClosureCtx_3.Ctx(__param, _): __param; }).hit((switch (mob) { case __ClosureCtx_3.Ctx(_, __param): __param; }), count);
    }
}
enum __ClosureCtx_3 {
    Ctx(arg0: Skill, arg1: Int);
}
"""
FORWARDER = ["EnumField. r2. r0. 0. 0", "MakeEnum. r3. 0. [2]", "Call2. r4. Mob.__anon_7. r3. r1", "Ret. r4"]
CALLBACK = (
    "    s.run = function(__lam0: Float): Void { __anon_7(__ClosureCtx_3.Ctx(skill, count), __lam0); };"
)


def test_forwarder_is_replaced_by_the_helper_body():
    result = recover(CALLBACK, trial=snapshot(FORWARDER), module=MODULE)

    assert "__anon_7" not in result
    assert "s.run = function(__lam0: Float): Void {" in result
    # The capture keeps its name, so the helper's local of that name moves aside.
    assert "skill.hit(count, __lam0);" in result


def test_literal_context_value_keeps_the_helper():
    source = CALLBACK.replace("Ctx(skill, count)", "Ctx(skill, false)")

    assert recover(source, trial=snapshot(FORWARDER), module=MODULE) == source


def test_boxed_cell_returns_to_a_captured_local():
    source = """        var done = [false];
        s.start = function(): Void { done[0] = true; };"""

    assert (
        recover(source)
        == """        var done = false;
        s.start = function(): Void { done = true; };"""
    )


def test_array_read_as_a_whole_stays_an_array():
    source = """        var done = [false];
        s.start = function(): Void { done[0] = true; this.keep(done); };"""

    assert recover(source) == source


STORE = """        var cd2: tool.Cooldown = this.cd;
        var frames: Float = Math.ffloor(2.0 * this.cd.baseFps * 1000.0) / 1000.0;
        var inst: tool.Cooldown.CdInst = cd2.fastCheck.get(64);
        if (inst == null || !(frames < inst.frames) || !false) {
            if (frames <= 0.0 && inst != null) {
                if (inst != null) {
                    cd2.cdList.remove(inst);
                    inst.frames = 0.0;
                    cd2.fastCheck.remove(inst.k);
                }
            } else {
                if (inst != null) {
                    inst.frames = frames;
                } else {
                    ci = new tool.Cooldown.CdInst(64, frames);
                    cd2.fastCheck.set(64, ci);
                    cd2.cdList.push(ci);
                }
            }
        }"""


def test_expanded_cooldown_store_becomes_the_inline_call():
    assert recover(STORE) == "        this.cd._setF(64, 2.0 * this.cd.baseFps, false);"


def test_store_with_a_different_body_is_kept():
    source = STORE.replace("inst.frames = 0.0;", "inst.frames = 1.0;")

    assert recover(source) == source


def test_longer_only_guard_keeps_the_flag():
    source = STORE.replace(" || !false) {", ") {")

    assert recover(source) == "        this.cd._setF(64, 2.0 * this.cd.baseFps, true);"


def clock(fps_register):
    """Instructions of a cooldown store whose fastCheck belongs to r4."""
    return [
        "Int. r9. 64",
        f"Field. r5. {fps_register}. 1",
        "Mul. r6. r7. r5",
        "Call1. r6. std.math_ffloor. r6",
        "Field. r8. r4. 3",
        "Call2. r10. haxe.ds.IntMap.get. r8. r9",
    ]


def test_single_clock_load_selects_seconds():
    source = "        this.cd._setF(64, 2.0 * this.cd.baseFps, false);"

    assert recover(source, snapshot(clock("r4"))) == "        this.cd._setS(64, 2.0, false);"


def test_second_clock_load_keeps_frames():
    source = "        this.cd._setF(64, 2.0 * this.cd.baseFps, false);"

    assert recover(source, snapshot(clock("r3"))) == source


def test_single_use_locals_fold_into_the_reading_statement():
    source = """        s.run = function(): Void {
        var owner: en.Hero;
        owner = this.owner;
        var speed: Int = this.speed;
        owner.bump(speed, 0.0);
    };"""

    assert (
        recover(source)
        == """        s.run = function(): Void {
        this.owner.bump(this.speed, 0.0);
    };"""
    )


def test_local_read_twice_is_kept():
    source = """        s.run = function(): Void {
        var owner: en.Hero = this.owner;
        owner.bump(1.0, 0.0);
        owner.stop();
    };"""

    assert recover(source) == source


def test_two_way_assignment_folds_into_its_reader():
    source = """        var side: Int;
        if (target == null) {
            side = this.dir;
        } else {
            side = 1;
        }
        move.jump(-side);"""

    assert recover(source) == "        move.jump(-(target == null ? this.dir : 1));"


def test_facing_test_swaps_only_with_closure_evidence():
    source = "        this.hit(((t.cx + t.xr) * 24.0 < (this.cx + this.xr) * 24.0 ? -1 : 1), 0);"
    original = snapshot(["JNotLt. r2. r1. 2"])

    assert recover(source, original, snapshot(["JNotLt. r1. r2. 2"])) == (
        "        this.hit(((this.cx + this.xr) * 24.0 > (t.cx + t.xr) * 24.0 ? -1 : 1), 0);"
    )
    assert recover(source, original) == source


def test_method_without_closures_is_left_alone():
    source = "        var done = [false];\n        done[0] = true;"

    assert skill_inputs.recover(source, {"ops": [], "children": {}}, {"ops": [], "children": {}}) == source


def test_copied_negation_selects_the_inline_abs():
    source = "        dist = (x < 0.0 ? -x : x);"
    original = snapshot(["Neg. r2. r1", "JAlways. 1", "Mov. r2. r1"])

    assert recover(source, original, snapshot(["Neg. r1. r1"])) == "        dist = hxd.Math.abs(x);"
    assert recover(source, snapshot(["Neg. r1. r1"]), snapshot(["Ret. r1"])) == source


def test_call_computed_before_a_string_stays_a_local():
    source = """        var speed: Int = skill.getSpeed();
        fx.play("atk", speed);"""
    early = snapshot(
        ["Call1. r2. Skill.getSpeed. r1", "GetGlobal. r3. global[String]", "Call2. r4. Fx.play. r3. r2"]
    )
    late = snapshot(
        ["GetGlobal. r3. global[String]", "Call1. r2. Skill.getSpeed. r1", "Call2. r4. Fx.play. r3. r2"]
    )

    assert recover(source, early) == source
    assert recover(source, late) == '        fx.play("atk", skill.getSpeed());'
