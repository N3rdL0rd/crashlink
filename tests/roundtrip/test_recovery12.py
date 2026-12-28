"""Small synthetic regressions. The separate round trip checks all 315 signatures."""

from crashlink.pseudo.roundtrip import (
    followup,
    inline_defaults,
    local_forms,
    decision_provider,
    skill_cells,
    bind_adapters,
    scalar_captures,
    decision_loops,
)


def test_optional_arguments():
    method = """    var lamp: Emitter = new Emitter("lamp", 4);
    if (null != null) {
        lamp.x = cast(null, Float);
    }
    if (null != null) {
        lamp.y = cast(null, Float);
    }
    if (null != null) {
        lamp.tickS = cast(null, Float);
    }"""
    assert inline_defaults(method).count(":Null<Float> = null;") == 3
    changed = method.replace("lamp.y", "other.y")
    assert inline_defaults(changed) == changed


def test_reads_sprite_before_math():
    source = "    var rtClock = get();\n    this.lamp.a = 0.5 + Math.cos(phase);"
    out = followup(source, "")
    assert "var rtSprite = this.lamp;" in out
    assert followup(out, "") == out
    assert followup(source.splitlines()[1], "") == source.splitlines()[1]


def test_capture_is_local():
    s = """    var flag: Array<Int> = [0];
    var writer: Array<Int> = flag;
    writer[0] = 7;
    read(flag[0]);"""
    assert "read(flag);" in local_forms(s)
    for escape in ["observe(flag);", "read(flag[2]);"]:
        assert local_forms(s + escape) == s + escape


def test_no_scalar_without_writer():
    src = "    var a: Array<Float> = [0.0];\n    return a[0];"
    assert scalar_captures(src) == src


def test_prefix_increment():
    src = """    var id: Array<Int> = [0];
    var a: Array<Int> = id;
    a[0] = 0;
    var b: Array<Int> = id;
    var n: Int = b[0] + 1;
    b[0] = n;"""
    assert "var n: Int = ++id;" in scalar_captures(src)


def test_missing_provider_is_not_needed(tmp_path):
    assert decision_provider(tmp_path, "no typed read") is None
    assert decision_loops("    return entries[i].item;") == "    return entries[i].item;"


def test_provider_dry_run(tmp_path):
    base = tmp_path / "tool"
    base.mkdir()
    src = base / "DecisionHelper.hx"
    body = """@:native("tool._DecisionHelper.DecisionElement")
class DecisionElement {
    public var item: Dynamic;
    public function new(item: Dynamic) { this.item = item; }
}"""
    src.write_text(body)
    path, result = decision_provider(tmp_path, "tool.DecisionHelper.RecoveredElement<Point>")
    assert path == src and src.read_text() == body
    assert "typedef DecisionElement = RecoveredElement<Dynamic>;" in result
    assert "var item: T;" in result and "new(item: T)" in result


def test_unknown_helper_stays_wrapped():
    adapter = "    a.f = function(x: Float): Void { __anon_1(__ClosureCtx_1.Ctx(this), x); };"
    assert bind_adapters(adapter, "", "") == adapter
    assert skill_cells(adapter, "", "") == adapter


def test_post_increment():
    src = """    var idx: Int = (@:privateAccess buf.pos);
    @:privateAccess buf.pos = idx + 1;"""
    assert "buf.pos++" in local_forms(src)
    other = src.replace("idx + 1", "idx + 2")
    assert local_forms(other) == other


def test_alpha_renaming_preserves_captures():
    from crashlink.pseudo.roundtrip import pair_callbacks

    src = "    shot.hit = (x: A, y: B) -> __anon_7(__ClosureCtx_3.Ctx(this, shot), x, y);"
    module = """    public static function __anon_7(ctx: __ClosureCtx_3, owner: A, shot: B): Void {
        owner.use(shot, (switch (ctx) { case __ClosureCtx_3.Ctx(_, __param): __param; }));
    }"""
    assert "x.use(y, shot);" in pair_callbacks(src, module)
    bad = module.replace("_, __param", "_, _, __param")
    assert pair_callbacks(src, bad) == src


def test_direction_with_no_declaration_unchanged():
    from crashlink.pseudo.roundtrip import direction_local

    src = """    if (actor == null) {
        choice = this.dir;
    } else {
        choice = (a > b ? -1 : 1);
    }"""
    assert direction_local(src) == src
    assert "var choice: Int = (actor == null ?" in direction_local("    var choice: Int;\n" + src)


def test_input_indices_must_agree():
    from crashlink.pseudo.roundtrip import input_bindings

    src = "    var pad: tool.Controller.ControllerAccess = this.controller;\n"
    for field in ("padA", "padB", "padC", "primary", "secondary", "third"):
        src += f"    read(parent.get_bindings().{field}[5]);\n"
    assert input_bindings(src).count("[rtAction]") == 6
    mixed = src.replace("third[5]", "third[6]")
    assert input_bindings(mixed) == mixed


def test_range_uses_preincrement_index_everywhere():
    from crashlink.pseudo.roundtrip import angle_calls

    src = """    attack.dynOnExecute = () -> {
    var angle = Math.atan2(y, x);
    var count: Null<Int> = owner.props.count;
    for (i in 1...cast(count, Int)) {
        renderer.linePreviewFaded(angle * i, i * delay);
    }
    };"""
    out = angle_calls(src, "", "")
    assert "var i = rtCounter++;" in out
    assert "angle * i, i * delay" in out
    assert "while (rtCounter < cast(count, Int))" in out
