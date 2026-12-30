"""Exercise paired lifetime proposals on small synthetic methods."""

import pytest

from crashlink.pseudo.paired import lifetime_recovery as lr

SRC = """public function start() {
    var musicChanged: Array<Dynamic> = [false];
    var state: Array<Dynamic> = musicChanged;
    state[0] = true;
    if (musicChanged[0]) {
        nameBossTxt.posChanged = true;
        nameBossTxt.x = var81;
    }
}"""
A = {"type": "Void->Void", "ops": ["Ret"], "digest": "a"}
B = {**A, "digest": "b"}


def test_scalar_flag_and_position():
    [(label, t)] = lr.candidates(SRC, A, B)
    assert label == "boxed-music-flag"
    assert "var musicChanged = false;" in t and "musicChanged = true;" in t
    assert "[0]" not in t and "Array<Dynamic>" not in t
    assert t.index("var rpX: Float = var81;") < t.index("nameBossTxt.posChanged")
    assert "nameBossTxt.x = rpX;" in t
    assert not lr.accepts_source(t)
    assert not list(lr.candidates(t, A, B))


@pytest.mark.parametrize("prefix", ["rpX", "ctlKey", "@:analyzer(ignore)", ""])
def test_reject_conflict_or_missing_anchor(prefix):
    s = prefix + "\n" + SRC if prefix else SRC.replace("var81", "other")
    assert not lr.accepts_source(s)
    assert not list(lr.candidates(s, A, B))


@pytest.mark.parametrize(
    "invalid",
    [None, {}, {"digest": ""}, {"type": ""}, {"type": "Bool->Void"}, {"reason": "unsupported"}, {"ops": []}],
)
def test_reject_incomplete_or_matching_pair(invalid):
    bad = {**A, **invalid} if invalid else invalid
    for left, right in [(bad, B), (B, bad), (A, A)]:
        assert not list(lr.candidates(SRC, left, right))


def test_dynamic_callback_annotations():
    src = """    var get1: (Void -> Dynamic) = () -> this.amount;
    var set1: ((Dynamic) -> Void) = (v) -> this.amount = cast(v, Float);
    var get2 = () -> this.other;"""
    t = lr.typed_callbacks(src)
    assert "function(): Dynamic { return this.amount; }" in t
    assert "function(v: Dynamic): Void { this.amount = cast(v, Float); }" in t
    assert "var get2 = () -> this.other;" in t


def test_capture_frame_input_only_when_all_uses_agree():
    s = "    scale = (speed < 0.0 ? -speed : speed);"
    assert "rpTmp: Float = speed" in lr.frame_limit(s)
    changed = s.replace("-speed", "-delta")
    assert lr.frame_limit(changed) == changed


def test_evaluate_speed_once_before_stack_lookup():
    s = "    play2.stack[play2.stack.length - 1].speed = a.anim.length * rate();"
    t = lr.charge_speed(s)
    assert t.count("rate()") == 1
    assert t.index("var rpSpeed") < t.index("rate()") < t.index("play2.stack")
    assert t.endswith("= rpSpeed;")


def test_distinguish_different_uses_and_ignore_local_names():
    a = lr._loop_key("var var1 = var2 + var2;", "areaHor")
    assert a == lr._loop_key("var var7: Float = var9 + var9;", "areaHor")
    assert a != lr._loop_key("var var7 = var8 + var9;", "areaHor")
    with pytest.raises(ValueError):
        lr._loop_key("var var3 = 3; // do not move", "areaHor")


def test_reuse_only_matching_hit_tests_and_retain_each_body():
    src = "".join(
        f"""    while (o.hasNext()) {{
        var target = o.next();
        var {area}2: tool.Area = this.{area};
        var var{i}: Bool = {area}2.contains(target);
        if (var{i}) {{
            hit({i});
        }}
    }}
"""
        for i, area in enumerate(["areaHor"] * 3 + ["areaVertUp", "areaVertBot"])
    )
    t = lr.lance_model(src)
    assert t.count("if (var0)") == 5
    for i in range(5):
        assert t.count(f"hit({i});") == 1
    for bad in (src.replace("contains", "excludes", 1), src.replace("areaVertUp", "areaHor")):
        with pytest.raises(ValueError):
            lr.lance_model(bad)


def test_option_literals_require_every_index_and_owner():
    src = """    var var2: hl.NativeArray<String> = new hl.NativeArray<String>(2);
    var langT: GetText = Lang.t;
    var2[0] = GetText.inlineL113(langT, "FIRST", null);
    var langT1: GetText = Lang.t;
    var2[1] = GetText.inlineL113(langT1, "LAST", null);
    var opts: Array<String> = cast hl.types.ArrayObj.alloc(var2);"""
    t = lr.options_array(src)
    assert "var opts: Array<String> = [" in t
    assert t.count("GetText.inlineL113(Lang.t,") == 2
    assert t.index("FIRST") < t.index("LAST")
    for changed in [src.replace("[1]", "[0]"), src.replace("langT1,", "other,"), src.replace("(2);", "(3);")]:
        with pytest.raises(ValueError):
            lr.options_array(changed)


def test_slider_assignment_is_void_and_continue_uses_integer():
    src = "f((v) -> Main.ME.options.vol = v / 10.0, (v) -> Main.ME.options.a.gameContinue = v, 0)"
    t = lr.slider(src)
    assert "function(v: Float): Void { Main.ME.options.vol = v / 10.0; }" in t
    assert "function(v: Int): Void { Main.ME.options.a.gameContinue = v; }" in t
    assert lr.slider(t) == t


def test_branch_conversion_rejects_unhandled_case_or_effect():
    module = """public static function __anon_8(v: Int): Void {
        Main.ME.options.sfxThresholdId = v;
        switch (v) {
            case 0: Main.ME.options.sfxThreshold = 5;
            case 1: Main.ME.options.sfxThreshold = 3;
            case 2: Main.ME.options.sfxThreshold = 2;
            case 3: Main.ME.options.sfxThreshold = 1;
        }
    }"""
    body = "widget(0, __anon_8, 0)"
    fixed = lr.thresholds(body, module)
    assert fixed.count("if (v ==") == 4
    assert "sfxThreshold = 2;" in fixed
    for wrong in [module.replace("case 2:", "default:"), module.replace("case 1:", "effect(); case 1:")]:
        with pytest.raises(ValueError):
            lr.thresholds(body, wrong)


def test_incomplete_sprite_layout_has_no_proposal():
    source = """function new() {
    var __dcNp = null;
    this.rayOfLight = this.deadHero;
    chan.set_volume(this.dissolutionLevel);
}"""
    assert lr.accepts_source(source)
    assert not list(lr.candidates(source, A, B))
