"""Tests for paired source proposals. No game files are required."""

import pytest

from crashlink.pseudo.paired import shape_recovery as sr

SRC = """public function renderFrontVegetation() {
    var addElem: Dynamic = (k, k1, cx, cy, sx, sy, xr) -> {
        return sx + sy + xr;
    };
}"""
A = {"type": "Void->Void", "digest": "original", "ops": ["Null", "Ret"]}
B = {**A, "digest": "built"}


def test_guarded_nullable_callback_parameters():
    assert sr.accepts_source(SRC)
    [(label, candidate)] = sr.candidates(SRC, A, B)
    assert label == "vegetation-defaults"
    assert "sx, sy: Null<Float> = 0.5, xr: Null<Float> = 0.5)" in candidate
    assert not sr.accepts_source(candidate)
    assert not list(sr.candidates(candidate, A, B))


@pytest.mark.parametrize("other", ["", "rpIndex", "ctlKey", "@:analyzer(ignore)"])
def test_reject_missing_anchor_and_conflicting_names(other):
    src = SRC.replace("addElem", "other") if not other else other + "\n" + SRC
    assert not sr.accepts_source(src)
    assert not list(sr.candidates(src, A, B))


@pytest.mark.parametrize(
    "change", [None, {}, {"digest": ""}, {"ops": []}, {"type": "Bool->Void"}, {"reason": "unsupported"}]
)
def test_pair_must_be_usable_on_both_sides(change):
    for x, y in ((A, B), (B, A)):
        bad = {**x, **change} if change else change
        assert not list(sr.candidates(SRC, bad, y))
        assert not list(sr.candidates(SRC, y, bad))
        assert not list(sr.candidates(SRC, x, x))


def test_identical_fallback_only():
    source = """public function pickHealing(chanceSmall: Int) {
    if (active) {
        if (pr.Game.ME != null && pr.Game.ME.data.cgData != null) {
            var var58: CustomGameData;
            if (var58.prctOfInfectedFood >= 0.0) {
                var var24: Bool;
                i.addAffix("CleanFood", true);
            } else {
                var91 = this.rseed;
                draw(var91);
            }
        } else {
            var91 = this.rseed;
            draw(var91);
        }
    }
    return i;
}"""
    [(label, recovered)] = sr.candidates(source, A, B)
    assert label == "shared-food-roll"
    assert recovered.count("draw(var91)") == 1
    for different in (
        source.replace("draw(var91)", "take(var91)", 1),
        source.replace("} else {", "} else if (rare) {"),
    ):
        assert not list(sr.candidates(different, A, B))


def test_filter_keeps_input_and_output_separate():
    source = """    var ncolSelector1: Selector;
            ys = ([] : Array<Int>);
            for (var717 in ys) {
                if (isFree(var717)) {
                    ys.push(var717);
                }
            }"""
    recovered = sr.lightfilters(source)
    assert "rpPositions = ys;" in recovered
    assert "var717 = rpPositions[rpI];" in recovered
    assert "rpYs.push(var717)" in recovered
    assert "ys = (" not in recovered
    assert recovered.index("rpI++;") < recovered.index("isFree(")


def test_explicit_random_frame_and_optional_slot_types():
    src = """    var tile = art.getTileRandom(sprName, (null : Null<Float>), (null : Null<Float>), null, null);
    var p = pool.alloc(stage, tile, x, offsetY + var177, false, null, empty);"""
    out = sr.particleopt(src)
    assert "(null : Int->Int), null" in out
    assert "(null : {var __alloc: Int;})" in out
    assert sr.particleopt(out) == out


def test_loop_counter_and_frame_lifetime():
    body = """    var i: Int = 0;
    while (i < 5) {
        i++;
        setFrame();
    }"""
    assert sr.ceiloop(body) == "    for (i in 0...5) {\n        setFrame();\n    }"
    assert sr.ceiloop(body.replace("i < 5", "i < 8")) == body.replace("i < 5", "i < 8")


def test_generated_decision_helpers_use_the_requested_element_type():
    src = """    var dh: tool.DecisionHelper<Dynamic> = new tool.DecisionHelper((cast pts : Array<Dynamic>));
    var item: tool.DecisionHelper.DecisionElement<Dynamic> = dh.all[0];"""
    for element in ("Room", "tool.CPoint", "{ var pf: Platform; var x: Int; }"):
        out = sr.dbridge(src, element)
        assert out.count("<" + element + ">") == 4
        assert "<Dynamic>" not in out


def test_food_proposal_is_stable_for_nonmatching_methods():
    assert not list(sr.candidates("function draw() {}", A, B))
    assert not sr.accepts_source("function draw() {}")
