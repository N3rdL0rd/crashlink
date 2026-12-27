"""Synthetic probes for the source-assisted round trip stage."""

from crashlink.pseudo import roundtrip as rt


def test_gui_lookup_alias():
    def make(label):
        return (
            '    var x = Data.gui.byId.get("alpha");\n'
            "    if (x == null) {\n"
            '        throw "Castle - GUI : there is no float value for " + "' + label + '";\n    }'
        )

    result = rt.gui_keys(make("alpha"))
    assert result.count('"alpha"') == 1
    assert result.count("rtGuialpha") == 3
    assert rt.gui_keys(result) == result
    assert rt.gui_keys(make("beta")) == make("beta")


def test_inline_helper_checks_arity_and_slots():
    call = "function launchGame() { () -> __anon_22(__ClosureCtx_4.Ctx(a, b)); }"
    module = (
        "    public static function __anon_22(c: __ClosureCtx_4): Void {\n"
        "        f((switch (c) { case __ClosureCtx_4.Ctx(_, __param): __param; }));\n    }"
    )
    assert "f(b);" in rt.inline_callbacks(call, module)
    for bad in (
        module.replace("_, ", ""),
        module.replace("_, ", "__param, "),
        module.replace("22(", "21("),
    ):
        assert rt.inline_callbacks(call, bad) == call


def test_unrelated_inputs_unchanged():
    s = 'function unrelated() { this.tw.create_(x,y); if(true) trace("hello"); }'
    assert rt.remaining_forms(s, "") == s
    assert rt.particles(s) == s
    assert rt.selection_forms(s) == s


def test_absent_providers(tmp_path):
    root = tmp_path / "game"
    root.mkdir()
    s = "super(file, filePrefix, parent); this.addAnimationGroups(file); var features: Array<DynElem>"
    assert list(rt.related_sources(root, s)) == []
    assert (
        rt.level_rows(root, "parallax_: Dynamic; super(p, m, cast parallax_);")
        == "parallax_: Dynamic; super(p, m, cast parallax_);"
    )


def test_vendor_provider_is_a_proposal(tmp_path):
    root = tmp_path / "game"
    root.mkdir()
    path = tmp_path / "vendor/h2d/KeyFrames.hx"
    path.parent.mkdir(parents=True)
    before = "function new(file: { var features: Array<Dynamic>; }, suffix: String) {}"
    path.write_text(before)
    trigger = "super(file, filePrefix, parent); this.addAnimationGroups(file); var features: Array<DynElem>"
    assert list(rt.related_sources(root, trigger)) == [
        (path, before.replace("Array<Dynamic>", "Array<DynElem>"))
    ]
    assert list(rt.related_sources(root, trigger.replace("DynElem", "String"))) == []
    assert path.read_text() == before


def test_map_provider_guard():
    header = "getAllLinkSwaps(links: Array<Array<Dynamic>>, filter: Array<RoomTemplateLink>): Array<Dynamic>"
    assert rt.final_providers(header) == header
    body = "getAllValidExitCombos(parentRoom: RoomNode): Array<Array<RoomTemplateLink>>\n" + header
    updated = rt.final_providers(body)
    assert "links: Array<Array<RoomTemplateLink>>" in updated
    assert rt.final_providers(updated) == updated


def test_helper_without_context_preserved():
    s = "function launchGame() { () -> __anon_33(missing); }"
    assert rt.inline_callbacks(s, "") == s


def test_receiver_list_type_needs_supported_producer():
    s = """    this.teleJump.listAlikes = function(): Array<Dynamic> {
    var result: Array<Entity> = ([] : Array<Entity>);
    for (thing in things) {
        result.push(thing);
    }
    return result;
};"""
    assert rt.list_owner_shape(s) == s.replace("Array<Dynamic>", "Array<Entity>")
    for bad in [
        s.replace("return result", "return other"),
        s.replace("Array<Entity>", "Array<String>"),
        s.replace("listAlikes", "other"),
    ]:
        assert rt.list_owner_shape(bad) == bad


def test_non_particle_keeps_defaults():
    original = "function other(){ x.alloc(a, false, null, null); }"
    assert rt.particles(original) == original


def test_empty_callback_skeleton_is_untouched():
    s = "function onActivate() { gc.heroWalkUntil(x); }"
    assert rt.remaining_forms(s, "") == s


def test_mismatched_closure_type_is_ignored():
    call = "function launchGame() { () -> __anon_22(__ClosureCtx_4.Ctx(a)); }"
    module = (
        "    public static function __anon_22(c: __ClosureCtx_6): Void {\n"
        "        f((switch (c) { case __ClosureCtx_6.Ctx(__param): __param; }));\n    }"
    )
    assert rt.inline_callbacks(call, module) == call


def test_ambiguous_provider_skipped(tmp_path):
    root = tmp_path / "game"
    file = root / "level/DynamicBiomeDisp.hx"
    file.parent.mkdir(parents=True)
    trigger = "super(p, m, biome1, biome2, blendConf, records); var parallax: Array<DynElem>;"
    before = "function new(parallaxInfo: Array<Dynamic>) { }"
    file.write_text(before + "\n" + before)
    assert list(rt.related_sources(root, trigger)) == []
    file.write_text(before)
    assert list(rt.related_sources(root, trigger)) == [
        (file, before.replace("Array<Dynamic>", "Array<DynElem>"))
    ]


def test_no_out_of_tree_provider(tmp_path):
    root = tmp_path / "src/game"
    path = root / "tool/skill/mobSkill/TeleJump.hx"
    path.parent.mkdir(parents=True)
    other = tmp_path / "outside.hx"
    other.write_text("public dynamic function listAlikes(): Array<Dynamic> { return null; }")
    path.symlink_to(other)
    text = "this.teleJump.listAlikes = function(): Array<Entity> { var items: Array<Entity> = ([] : Array<Entity>); return items; };"
    assert list(rt.related_sources(root, text)) == []
    path.unlink()
    path.write_text(other.read_text())
    assert list(rt.related_sources(root, text)) == [(path, other.read_text().replace("Dynamic", "Entity"))]


def test_incomplete_closure_capture_ignored():
    s = "function launchGame() { () -> __anon_7(__ClosureCtx_1.Ctx(a)); }"
    module = "    public static function __anon_7(c: __ClosureCtx_1): Void {\n        use(__param);\n    }"
    assert rt.inline_callbacks(s, module) == s


def test_tween_receiver_sequence_and_mismatched_locals():
    s = """    this.isOpening = true;
    var var3: (Void -> Dynamic) = () -> sprite.alpha;
    var var4: (Void -> Float) = (var3 == null ? null : () -> cast(var3(), Float));
    var var5: ((Dynamic) -> Void) = (next) -> sprite.alpha = cast(next, Float);
    var6 = var5;
    var _tween: Tween = tw.create_(var4, var6, null, 1.0, null, 100.0);"""
    after = rt.direct_tweens(s)
    assert "tw.create_(function():Dynamic" in after
    assert "function(next:Dynamic)" in after
    assert "var4" not in after
    for bad in (
        s.replace("var6 = var5", "var6 = other"),
        s.replace("var4, var6,", "var4, other,"),
    ):
        assert rt.direct_tweens(bad) == bad


def test_malformed_listener_dispatch_preserved():
    s = "queue8.drainDisabled = true; var rtIndex = 0;\n" + "".join(
        f"  while (var{i} < listeners2.length) {{ var{i}++; }}\n" for i in range(6)
    )
    assert rt.queue_indices(s) == s


def test_gui_name_collision_is_skipped():
    s = '    var rtGuiexample = 0;\n    var x = Data.gui.byId.get("example");\n    if (x == null) {\n        throw "Castle - GUI : there is no float value for " + "example";\n    }'
    assert rt.gui_keys(s) == s
