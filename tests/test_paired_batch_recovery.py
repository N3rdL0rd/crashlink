"""Small generated Haxe fragments for the opt-in paired batch rules."""

import pytest

from crashlink.pseudo.paired import batch_captures, batch_flows, batch_grid, batch_inline, batch_scopes
from crashlink.pseudo.paired import batch_recovery as recovery

LOOPS = "for (var59 in 0...2) {\n    for (var62 in 0...1) {}\n}"
BEFORE = {"ops": ["Ret. r1"], "type": "fun()->Int", "reason": None, "digest": "A"}
AFTER = dict(BEFORE, digest="B")


def propose(body):
    return dict(recovery.candidates(body, BEFORE, AFTER))


@pytest.mark.parametrize(
    "delta",
    [
        {"ops": []},
        {"reason": "unsupported"},
        {"type": None},
        {"type": "fun()->Float"},
        {"digest": None},
        {"digest": "B"},
    ],
)
def test_pair_guards(delta):
    a = {**BEFORE, **delta}
    assert list(recovery.candidates(LOOPS, a, AFTER)) == []
    assert list(recovery.candidates(LOOPS, AFTER, a)) == []


def test_two_bounds():
    out = propose(LOOPS)["lantern-loops"]
    assert "0...rtRows" in out and "0...rtCols" in out
    assert not propose(out)
    assert not propose(LOOPS.splitlines()[0])


def test_generic_slot():
    src = "function readNextMo(k1:String) {\n    var v: String = this.texts.get(k1);\n}"
    out = propose(src)["generic-text"]
    assert "readNextMo<RTString:String>" in out
    assert "v: RTString = cast this.texts.get(k1)" in out
    assert not propose(src.replace("k1", "k2"))


def test_marker_order():
    assert not propose("    var var107: Int;\n    emit(16760576);\n    var item3: Int;")
    assert not propose("var fogColorBlend: UInt = 0; use(this.level.scroller.lightCombine.shader);")
    assert not propose("this.level.scroller.lightCombine.shader")


def test_field_read():
    t = "    var fogColorBlend: Int = Std.int(k * 255.0);\n    var v = (cast this.level.scroller.lightCombine.shader : CombineLight);"
    out = propose(t)["shader-field"]
    assert "var rtMix0 = k;" in out and "Std.int(rtScale0)" in out
    assert "RecoveredField.read(" in out
    assert "Context.unify(proto.t, field.t)" in recovery.FIELD_HELPER


def test_optional_bool():
    assert not propose("function absent() { return { f: true }; }")
    out = propose("function applyDifficulty() { return { f: true }; }")["optional-bool"]
    assert "f: (true : Null<Bool>)" in out


def test_move_local_into_single_arm():
    src = "function f() {\n    var x: Int;\n    if (a) {\n        x = 1;\n        use(x);\n    }\n}"
    out = batch_inline.sink(src)
    assert "        var x: Int = 1;" in out
    assert out.count("var x:") == 1


def test_both_arms_keep_outer_declaration():
    src = "function f() {\n    var x: Int;\n    if (a) {\n        x = 1;\n    } else {\n        x = 2;\n    }\n    use(x);\n}"
    assert batch_inline.sink(src) == src


def test_nested_array():
    src = "var affects2: Array<Dynamic> = this.affects;\nvar var1263: Int;\nif (0 + 1 >= 0 && 0 + 1 < 128) {}"
    out = propose(src)["nested-array"]
    assert "Array<Array<Affect>>" in out and "rtIndex + 1 < 128" in out
    assert not propose(out)


def test_life_guard():
    src = "    if (p.life > 0 && !p.destroyed) {\n        ok = test();\n    } else {\n        ok = false;\n    }"
    out = batch_flows.lifetest(src)
    assert "p.life <= 0 || p.destroyed" in out
    assert out.index("ok = false;") < out.index("test();")
    other = src.replace("!p.", "!q.")
    assert batch_flows.lifetest(other) == other


def test_controller():
    assert (
        batch_scopes.nohold("controller8.isDown(k)")
        == "(!controller8.isInputLocked() && controller8.parent.isDown(k))"
    )
    assert batch_scopes.nohold("device.isDown(k)") == "device.isDown(k)"


def test_keys_must_match():
    src = '    var g = Data.gui.byId.get("title");\n    if (g == null) {\n        throw "Missing " + "title";\n    }'
    out = batch_captures.guikeys(src)
    assert out.count('"title"') == 1 and out.count("rtGui0") == 3
    other = src.replace('+ "title"', '+ "other"')
    assert batch_captures.guikeys(other) == other


def test_grid_probe_uses_one_column():
    src = "    hit = x + d < 0 || x + d >= m.wid || y < 0 || y >= m.hei || m.collisions[x + d + y * m.wid] & 1 != 0;"
    out = batch_grid.tilecoll(src)
    assert out.count("x + d") == 1 and "m.collisions[rtCol0 + y * m.wid]" in out
    other = src.replace("y >= m.hei", "y >= n.hei")
    assert batch_grid.tilecoll(other) == other
