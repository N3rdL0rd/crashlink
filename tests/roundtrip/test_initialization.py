"""Generated fixtures for compiler-sensitive initialization and rejection paths."""

from crashlink.pseudo import roundtrip as rt


def blend(n):
    cases = "".join(f"        case {i}:\n            tmp = h2d.BlendMode.M{i};\n" for i in range(n))
    return "var tmp: h2d.BlendMode = cast null;\n    switch (infBlendMode) {\n" + cases + "    }\n"


def test_partial_switch_keeps_default():
    for n in [0, 1, 10, 12]:
        assert rt.exhaustive_values(blend(n)) == blend(n)
    for src in [
        blend(11).replace("case 0:", "case 1:"),
        blend(11).replace("tmp = h2d", "other = h2d", 1),
    ]:
        assert rt.exhaustive_values(src) == src


def test_complete_switch_defines_one_domain():
    recovered = rt.exhaustive_values(blend(11))
    assert "cast null" not in recovered
    assert recovered.count("case RtBlend_") == 11
    module = rt.switch_domains(recovered)
    assert module.count("private enum abstract RtBlendIndex") == 1
    assert "var RtBlend_10 = 10;" in module
    assert rt.switch_domains(module) == module


def test_factory_keys():
    src = """public static function create(k: String): en.Mob {
    var createFunc: (Int -> en.Mob) = null;
    switch (k) {
        case "Sample", "Other":
            createFunc = factory;
        case "Disabled":
            throw "disabled";
    }
    return createFunc(0);
}"""
    result = rt.switch_domains(rt.exhaustive_values(src))
    for v in ["Sample", "Other", "Disabled"]:
        assert f'var RtMob_{v} = "{v}";' in result
    assert result.count("private enum abstract RtMobKey") == 1
    fallback = src.replace('case "Disabled":', "default:")
    assert rt.exhaustive_values(fallback) == fallback


def test_no_global_null_stripping():
    src = "function load() { var a: Null<Int> = null; if (null != null) return 1; return 2; }"
    assert rt.init_recovery(src, "", "") == src
    assert rt.switch_domains(src) == src
    reserved = "var rtMix = 1.0;\n" + blend(11)
    assert rt.init_recovery(reserved, "", "") == reserved


def test_nullable_frame_result():
    src = """function addOrgue() {
        var rtChooser: Int -> Int;
        var chosen: Int = rtChooser(group.frames.length);
        var start: Null<Int>;
        start = chosen;
    }"""
    assert "var start: Null<Int> = rtChooser(group.frames.length);" in rt.variable_order(src, "")
    assert rt.variable_order(src.replace("= chosen;", "= other;"), "") == src.replace("= chosen;", "= other;")


def test_slot_rejects_escape_or_extra_write():
    fixture = """var flag: Array<Int> = [0];
    var tmp: Array<Int> = flag;
    tmp[0] = 3;
    return flag[0];"""
    assert "return flag;" in rt.numeric_slots(fixture)
    for extra in ["log(tmp);", "flag[1] = 2;", "flag[0] = 2;", "tmp[0] = 1;"]:
        candidate = fixture.replace("return", extra + " return")
        assert rt.numeric_slots(candidate) == candidate


def test_controller_without_key_source():
    src = "function f() { return pad.getMovementSticks(null); }"
    assert rt.restore_axis_inputs(src, "") == src


def test_color_constant_unrelated():
    src = "var a: Float = 16777215 >>> 16;"
    assert rt.restore_color_inputs(src, "") == src


def test_provider_is_guarded(tmp_path):
    import pytest

    module = tmp_path / "level" / "LevelDisp.hx"
    module.parent.mkdir()
    module.write_text("class LevelDisp {}")
    src = "switch (x : RtBlendIndex) { } super.getParallaxOnAddCallback(p, tiles, inf)"
    with pytest.raises(ValueError):
        rt.decision_provider(tmp_path, src)
    assert rt.decision_provider(tmp_path, "super.getParallaxOnAddCallback(p, tiles, inf)") is None
    stub = "function getParallaxOnAddCallback(p: ParallaxGroup, tiles: Array<Dynamic>, inf:Data) {}"
    module.write_text(stub)
    path, updated = rt.decision_provider(tmp_path, src)
    assert path == module and "Array<h2d.Tile>" in updated
    assert module.read_text() == stub


def test_typed_null_skips_only_known_optional_position():
    src = """function generateParallaxGroup() {
    var lmapBounds:Bounds;
    switch (infBlendMode : RtBlendIndex) { }
    if (infTileName == null) {
        p.hfillRand(tiles, this.rng.random, onAdd, 0.0, null);
    }
}"""
    assert "onAdd, (null:h2d.Tile));" in rt.restore_parallax_inputs(src, "")
    other = src.replace("RtBlendIndex", "Int")
    assert rt.restore_parallax_inputs(other, "") == other


def test_no_frame_collapse_when_temp_is_read_again():
    src = """function addOrgue() {
        var rtChooser: Int -> Int;
        var chosen: Int = rtChooser(group.frames.length);
        var start: Null<Int>;
        start = chosen;
        record(chosen);
    }"""
    assert rt.variable_order(src, "") == src


def test_skip_unresolved_context():
    src = """function initSkill() {
    s.dynOnCharging = function(__lam0: Float): Void { __anon_21(__ClosureCtx_4.Ctx(this), __lam0); };
}"""
    assert rt.skill_adapters(src, "") == src
    mismatch = """    public static function __anon_21(f: __ClosureCtx_4, x: Float): Void {
        use((switch (f) { case __ClosureCtx_4.Ctx(_, __param): __param; }), x);
    }"""
    assert rt.skill_adapters(src, mismatch) == src
    body = mismatch.replace("Ctx(_, __param)", "Ctx(__param)")
    result = rt.skill_adapters(src, body)
    assert "use(this, rtElapsed);" in result and "__anon_21" not in result


def test_do_not_collect_labels_from_strings():
    src = rt.exhaustive_values(blend(11)) + 'trace("RtBlend_99");\n'
    assert "var RtBlend_99" not in rt.switch_domains(src)


def test_reject_provider_path_escape(tmp_path):
    import pytest

    root = tmp_path / "src"
    root.mkdir()
    (root / "level").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        rt.decision_provider(root, "RtBlendIndex super.getParallaxOnAddCallback(p, tiles, inf)")


def test_pet_cache_join_checks_both_fallbacks():
    head = "    var shootAng: Float = 0.0;\n"
    block = """    if (this.cd != null) {
        if (this.cd.fastCheck.exists(230686720)) {
            useSpecial();
        } else {
            useDefault();
        }
    } else {
        useDefault();
    }
"""
    good = head + block * 3
    assert rt.pet_caches(good).count("useDefault();") == 3
    bad = good.replace("useDefault();", "other();", 1)
    assert rt.pet_caches(bad) == bad


def test_partial_track_dispatch_is_left_alone():
    sample = """this.leftArm.anim.state;
    var rtIndex = 0;
    if (true) {
        var value: Int;
        switch (var1) {
            case 0:
                value = 1;
        }
    }
"""
    assert rt.track_queue(sample * 2) == sample * 2


def test_missing_map_conditions_are_left_alone():
    sample = """    var flags: Int = 16777216;
    if (lmap.collisions[cx + cy * lmap.wid] & 225 == 1) {}
"""
    assert rt.restore_map_inputs(sample, "") == sample
