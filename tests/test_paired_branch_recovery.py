"""Synthetic tests for the opt-in branch and event proposal stage."""

import pytest

from crashlink.pseudo.paired import branch_recovery as br

SRC = """public function advanceTime(time: Float) {
    var var49: Float = time * this.timeScale * state2.timeScale;
    if (!queue9.drainDisabled) use(state2.tracks[var8].mixingFrom, var49);
}"""
REF = {"type": "Float -> Void", "digest": "a", "ops": ["Mul", "Ret"]}
BUILT = {**REF, "digest": "b"}


def test_requires_anchor_and_does_not_repeat():
    assert br.accepts_source(SRC)
    [(name, new)] = br.candidates(SRC, REF, BUILT)
    assert name == "advance-tracks"
    assert new.startswith("@:analyzer(ignore) ")
    assert "var49 *= state2.timeScale;" in new
    assert not br.accepts_source(new)
    assert not list(br.candidates(new, REF, BUILT))
    for other in (
        "",
        SRC.replace("mixingFrom", "mix"),
        SRC.replace("var49", "ctlValue"),
        SRC.replace("advanceTime", "step"),
    ):
        assert not br.accepts_source(other)
        assert not list(br.candidates(other, REF, BUILT))


@pytest.mark.parametrize(
    "bad", [None, {}, {"type": "Void"}, {"ops": []}, {"reason": "unresolved"}, {"digest": ""}, {"type": ""}]
)
def test_unsupported_pair(bad):
    for a, b in [(REF, BUILT), (BUILT, REF)]:
        incomplete = {**b, **bad} if bad else bad
        assert not list(br.candidates(SRC, a, incomplete))
        assert not list(br.candidates(SRC, incomplete, a))
    assert not list(br.candidates(SRC, REF, REF))


def queue(labels):
    cases = "".join(f"            case {k}:\n                emit({k});\n" for k in labels)
    return "    if (true) {\n        switch (kind) {\n" + cases + "        }\n    }"


def test_queue_exits_and_order():
    body = br.queue_dispatch(queue(range(6)))
    assert body.count("break;") == 7
    assert body.count("while (true)") == 1
    for k in range(6):
        assert body.count(f"if (kind == {k})") == 1
        assert body.count(f"emit({k});") == 1
    assert body.index("emit(2);") < body.index("emit(3);")
    assert br.queue_dispatch(body) == body


@pytest.mark.parametrize(
    "src",
    [
        queue(range(5)),
        queue(range(7)),
        queue("120345"),
        queue("0012345"),
        queue("012345A"),
        queue(range(6)).replace("emit(0);", ""),
        queue(range(6)).replace("        }\n", "            default:\n                fail();\n        }\n"),
    ],
)
def test_unrecognized_queue_is_untouched(src):
    assert br.queue_dispatch(src) == src


def test_reuse_immediate_comparison_only():
    src = "    var hit: Bool = x >= 0;\n    if (x >= 0) fire();"
    assert br.cached_bool(src) == src.replace("if (x >= 0)", "if (hit)")
    for other in [src.replace("if (x", "if (y"), src.replace("    if", "    x++;\n    if")]:
        assert br.cached_bool(other) == other


def test_track_resize_keeps_size_and_length_distinct():
    src = """    var items = state.tracks;
    var z = items.length;
    if (z > 1) {
        items.splice(1, 1 - z);
    } else {
        if (z < 1) {
            items[1 - 1] = null;
        }
    }"""
    new = br.track_size(src)
    assert new.index("var ctlSize = 1;") < new.index("var z =")
    assert "items.splice(ctlSize, ctlSize - z);" in new
    assert "items[ctlSize - 1] = null;" in new
    other = src.replace("z > 1", "z > 0")
    assert br.track_size(other) == other


def test_collision_flag_false_branch_must_be_true():
    src = """    var flag: Bool;
    if (check) {
        flag = levelMap5.collisions[pos] & 289 == 1 || second;
    } else {
        flag = true;
    }
    result = flag;"""
    assert br.collision_flags(src) == "    result = !check || levelMap5.collisions[pos] & 289 == 1 || second;"
    other = src.replace("= true;", "= false;")
    assert br.collision_flags(other) == other
