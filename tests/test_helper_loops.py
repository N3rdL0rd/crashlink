from textwrap import dedent, indent

from crashlink.pseudo.paired.helper_loops import element_type, fold, recover


def _method(*body: str) -> str:
    head = "var dh: tool.DecisionHelper<Dynamic> = new tool.DecisionHelper((cast rooms : Array<Dynamic>));\n"
    return (
        "    function pick(): Room {\n" + indent(head + "".join(dedent(b) for b in body), " " * 8) + "    }"
    )


SCORE = """\
    var count: Int = dh.elementsCount;
    for (i in 0...count) {
        if (!dh.all[i].out) {
            var element: tool.DecisionHelper.DecisionElement<Dynamic>;
            element = dh.all[i];
            element.score += (dh.all[i].item : Room).width * 0.5;
        }
    }
"""


def test_restores_typed_score_lambda():
    result = fold(_method(SCORE, "return dh.getBest();\n"))
    assert "dh.score(function(element1) return element1.width * 0.5);" in result
    assert "new tool.DecisionHelper<Room>((cast rooms : Array<Room>));" in result
    assert "elementsCount" not in result


def test_removal_polarity_selects_the_method():
    loop = """\
        for (i in 0...(dh.elementsCount)) {{
            if (!dh.all[i].out) {{
                if ({test}) {{
                    dh.all[i].out = true;
                }}
            }}
        }}
    """
    drop = fold(_method(loop.format(test="this.isUsed(dh.all[i].item)")))
    assert "dh.remove(function(element1) return this.isUsed(element1));" in drop
    keep = fold(_method(loop.format(test="!(this.isUsed(dh.all[i].item))")))
    assert "dh.keepOnly(function(element1) return this.isUsed(element1));" in keep
    # The negation applies to one operand here, not to the whole predicate.
    mixed = fold(_method(loop.format(test="!(a) || (this.isUsed(dh.all[i].item))")))
    assert "dh.remove(function(element1) return !(a) || (this.isUsed(element1)));" in mixed


def test_joined_guard_becomes_the_predicate():
    loop = """\
        for (i in 0...dh.elementsCount) {
            var drop: Bool;
            if (!dh.all[i].out) {
                var room: Room;
                room = dh.all[i].item;
                drop = room.x == e.x && room.y == e.y;
            } else {
                drop = false;
            }
            if (drop) {
                dh.all[i].out = true;
            }
        }
    """
    result = fold(_method(loop))
    assert "dh.remove(function(element1) return element1.x == e.x && element1.y == e.y);" in result
    assert "Array<Room>" in result


def test_loops_that_are_not_calls_are_left_alone():
    escapes = SCORE.replace("element.score +=", "last = dh.all[i];\n            element.score +=")
    assert "elementsCount" in fold(_method(escapes))
    reused = _method(SCORE, "trace(count);\n")
    assert "0...count" in fold(reused)
    stops = SCORE.replace(
        "element = dh.all[i];",
        "element = dh.all[i];\n            if (stop) {\n                break;\n            }",
    )
    assert "elementsCount" in fold(_method(stops))


def test_element_type_comes_from_the_checked_register():
    ops = [
        "Field. r2. r1. 0",
        "UnsafeCast. r3. r2",
        "Call1. r4. tool.DecisionHelper.getBest. r0",
        "UnsafeCast. r3. r4",
    ]
    regs = [
        "obj:tool.DecisionHelper",
        "obj:tool._DecisionHelper.DecisionElement",
        "Dyn",
        "obj:level.Room",
        "Dyn",
    ]
    assert element_type(ops, regs) == "level.Room"
    assert element_type(ops, [*regs[:3], "obj:String", "Dyn"]) is None
    assert element_type(ops[:2], ["Dyn", "obj:Other", *regs[2:]]) is None


def test_recovery_needs_a_trace_of_the_literal():
    source = _method(SCORE)
    plain = ["GetThis. r1. 2", "Field. r2. r1. 0"]
    assert recover(source, plain, plain[:1], "") == source
    assert recover(source, ["Mov. r1. r0", *plain], plain, "") != source
    assert recover(source, [*plain, "UnsafeCast. r3. r2"], plain, "") != source
