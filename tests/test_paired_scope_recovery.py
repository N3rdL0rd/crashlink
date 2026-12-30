"""Small fixtures for the opt-in lexical-scope recovery pass."""

import hashlib

import pytest

from crashlink.pseudo.paired import scope_recovery as sr

OLD = {"type": "Void->Void", "ops": ["Call1", "Ret"], "digest": "old"}
NEW = {**OLD, "digest": "new"}

OPTION = """public function showAccessibility() {
    var label = "U29_ENABLE_BRIGHT_FLASHES_DESC";
    var other = "U29_SECRETS_OUTLINE";
    var cb = this.particleLimiterChanged;
    super.addSliderWidget(label, (v) -> Main.ME.options.alpha = v, current, 0.1, this.scrollerFlow, true, false, 0.0, 1.0, null);
    this.toggleOutlineFor(pr.Level.inlineL41(level.entitiesByClass, 1), Main.ME.options.outline, null);
    this.setOutlineColorFor(pr.Level.inlineL41(level.entitiesByClass, 2), Main.ME.options.color, null);
}"""


def test_receiver_and_optional_arguments():
    [(recipe, result)] = sr.candidates(OPTION, OLD, NEW)
    assert recipe == "accessibility-outline-receivers"
    assert "function(v: Float): Void { Main.ME.options.alpha = v; }" in result
    assert "this.scrollerFlow, true);" in result
    assert result.count("var rpEntities = ") == 2
    assert result.count("inlineL41(") == 2
    assert result.index("level.entitiesByClass, 1") < result.index("this.toggleOutlineFor(")
    assert not list(sr.candidates(result, OLD, NEW))


@pytest.mark.parametrize(
    "patch",
    [None, {}, {"type": "Other"}, {"digest": ""}, {"digest": "old"}, {"reason": "unsupported"}, {"ops": []}],
)
def test_declines_invalid_comparisons(patch):
    other = {**NEW, **patch} if patch else patch
    assert not list(sr.candidates(OPTION, OLD, other))
    assert not list(sr.candidates(OPTION, other, OLD))


@pytest.mark.parametrize(
    "bad",
    [
        OPTION[:-1],
        OPTION.replace("U29_SECRETS_OUTLINE", "OTHER"),
        "rpOccupied\n" + OPTION,
        "ctlKey\n" + OPTION,
        "@:analyzer(ignore)\n" + OPTION,
        "",
    ],
)
def test_require_source_shape(bad):
    assert not sr.accepts_source(bad)
    assert not list(sr.candidates(bad, OLD, NEW))


@pytest.mark.parametrize(
    ("helper", "field", "sig"),
    [
        (sr.batch_template, "_BE_DIGEST", "public function"),
        (sr.sprite_template, "_SPRITE_DIGEST", "public inline function"),
    ],
)
def test_donor_body_and_unique_declaration(monkeypatch, helper, field, sig):
    source = "    " + sig + " set(l: SpriteLib, id: String) {\n        load(id);\n    }\n"
    assert helper(source) is None
    monkeypatch.setattr(sr, field, hashlib.sha256(b"load(id);").hexdigest())
    assert helper(source) == "load(id);"
    assert helper(source + source) is None
    assert helper(source.replace("load(", "write(")) is None


def test_no_untrusted_donor():
    assert sr.area_template("") is None
    assert sr.hit_predicates("body", "changed", 1) is None
    assert sr.torch_glow("body", "changed") is None
    with pytest.raises(ValueError):
        sr.widget("body", "", "changed")


def test_captured_local_does_not_flatten_other_arrays():
    t = """    var shootAng: Array<Float> = [0.0];
    var var8: Array<Float> = shootAng;
    var8[0] = target;
    var unrelated: Array<Float> = [0.0];
    emit(shootAng[0], unrelated[0]);"""
    u = sr.boxed(t)
    assert "shootAng = target;" in u
    assert "emit(shootAng, unrelated[0]);" in u
    assert "var unrelated: Array<Float>" in u


def test_cooldown_requires_equal_fallbacks():
    t = """this.shoot.dynOnExecute = () -> {
    if (this.cd != null) {
        if (this.cd.fastCheck.exists(230686720)) {
            fire();
        } else {
            miss();
        }
    } else {
        miss();
    }
};
"""
    u = sr.fold_cooldowns(t)
    assert "this.cd != null && this.cd.fastCheck.exists(" in u
    assert u.count("miss();") == u.count("fire();") == 1
    different = t.replace("        miss();\n    }", "        cancel();\n    }")
    assert sr.fold_cooldowns(different) == different


def test_no_emitter_without_initialization_and_visibility():
    assert sr.water_pools("function f() { this.waterPools = []; }") is None


def test_pivots_keep_coordinates_and_omit_only_default():
    t = """tile = sheet.getTileRandom(name, 0.0, this.rng.random, flipMode, allow);
var var5: Int;
if (isFlipped) {
    var5 = tile.width - 24;
} else {
    var5 = 0;
}
pixelX = cx * 24 - var5;"""
    u = sr.slope_pivots(t)
    assert "cx * 24 - (isFlipped ? tile.width - 24 : 0)" in u
    assert "getTileRandom(name, this.rng.random, flipMode, allow)" in u
    assert "getTileRandom(name, 0.25," in sr.slope_pivots(t.replace("0.0,", "0.25,"))


@pytest.mark.parametrize("other", ["case 1:", "case 1, 2:", "default:", "default :"])
def test_switch_variable_shared_by_arms(other):
    code = """function test(x: Int) {
    var carry: Int;
    switch (x) {
        case 0:
            carry = 1;
            use(carry);
        OTHER
            carry = 2;
            use(carry);
    }
}""".replace("OTHER", other)
    assert sr.sink(code) == code


def test_single_arm_still_narrows_a_local():
    code = """function test(x: Int) {
    var item: Int;
    switch (x) {
        case 1:
            item = 3;
            use(item);
        default:
            return;
    }
}"""
    assert sr.sink(code) == code.replace("    var item: Int;\n", "").replace(
        "item = 3;", "var item: Int = 3;"
    )


def test_nested_switch_does_not_hide_an_outer_arm():
    code = """function test(x: Int, y: Int) {
    var carry: Int;
    switch (x) {
        case 0:
            switch (y) {
                case 1:
                    carry = 1;
                    use(carry);
                default:
                    return;
            }
        default:
            carry = 2;
            use(carry);
    }
}"""
    assert sr.sink(code) == code


def test_braced_arms_pop_before_the_next_statement():
    code = """function test(x: Int) {
    var item: Int;
    switch (x) {
        case 1: {
            use(x);
        }
        default: {
            use(x);
        }
    }
    item = 5;
    use(item);
}"""
    assert sr.sink(code) == code.replace("    var item: Int;\n", "").replace(
        "item = 5;", "var item: Int = 5;"
    )
