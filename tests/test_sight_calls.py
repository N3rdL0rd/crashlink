from textwrap import dedent

import pytest

from crashlink.pseudo.paired.sight_calls import fold, recover

WALK = """\
var err: Int = Math.floor((x1 - x0) / 2.0);
var valid: Bool = true;
if (steep) {
    for (i in x0...x1 + 1) {
        if (!probe(y0, i)) {
            valid = false;
            break;
        }
    }
} else {
    for (i in x0...x1 + 1) {
        if (!probe(i, y0)) {
            valid = false;
            break;
        }
    }
}
"""


def block(text: str, depth: int) -> str:
    return "".join("    " * depth + line + "\n" for line in text.splitlines()).rstrip("\n")


def entity_walk(result: str) -> str:
    return (
        dedent("""\
        var x0: Int = Std.int((this.cx + this.xr) * 24.0 / 24.0);
        var y0: Int = Std.int(((this.cy + this.yr) * 24.0 - this.hei * 0.5) / 24.0);
        var x1: Int = Std.int((e.cx + e.xr) * 24.0 / 24.0);
        var steep: Bool = false;
        var probe: ((Int, Int) -> Bool) = (flag ? this.isPositionEmptyWithoutOneWay : this.isPositionEmpty);
        """)
        + WALK
        + result
    )


DOOR = """\
if ((Std.is(e, en.inter.Door) || Std.is(e, en.active.EtheralDoorSocle)) && this.map.hasColl(e.cx, e.cy)) {
"""


def assigned(extra: str = "") -> str:
    return (
        "function f(e: Entity): Void {\n"
        "    var seen: Bool;\n"
        "    var flag: Bool = true;\n"
        "    var self: Entity = this;\n"
        "    "
        + DOOR
        + "        seen = this.sightCheckCase(e.cx - 1, e.cy) || this.sightCheckCase(e.cx + 1, e.cy);\n"
        "    } else {\n" + block(entity_walk("seen = valid;\n" + extra), 2) + "\n    }\n"
        "    this.use(seen);\n"
        "}"
    )


def returned(prefix: str = "") -> str:
    door = (
        DOOR
        + "    return self.hero.sightCheckCase(e.cx - 1, e.cy) || self.hero.sightCheckCase(e.cx + 1, e.cy);\n}\n"
    )
    return (
        "function f(e: Entity): Bool {\n"
        + block(
            "var flag: Bool = false;\n"
            + prefix
            + door
            + entity_walk("return valid;\n").replace("this.", "hero."),
            1,
        )
        + "\n}"
    )


def test_assigned_answer_passes_the_one_way_flag() -> None:
    assert fold(assigned()) == dedent("""\
        function f(e: Entity): Void {
            var seen: Bool;
            seen = this.sightCheck(e, true);
            this.use(seen);
        }""")


def test_returned_answer_of_another_receiver_becomes_a_return() -> None:
    src = returned().replace("self.hero.", "hero.")
    assert fold(src) == dedent("""\
        function f(e: Entity): Bool {
            return hero.sightCheck(e);
        }""")


def test_door_test_wrapped_in_a_guard_is_lifted_out() -> None:
    src = dedent("""\
        function f(e: Entity): Bool {
            var closed: Bool;
            var flag: Bool = false;
            if (this.near(e)) {
                if (Std.is(e, en.inter.Door) || Std.is(e, en.active.EtheralDoorSocle)) {
                    closed = this.map.hasColl(e.cx, e.cy);
                } else {
                    closed = false;
                }
            } else {
                return false;
            }
            if (closed) {
                return this.sightCheckCase(e.cx - 1, e.cy) || this.sightCheckCase(e.cx + 1, e.cy);
            }
        """)
    src += block(entity_walk("return valid;\n"), 1) + "\n}"
    assert fold(src) == dedent("""\
        function f(e: Entity): Bool {
            if (!(this.near(e))) {
                return false;
            }
            return this.sightCheck(e);
        }""")


@pytest.mark.parametrize(
    "src",
    [
        # A call the helper does not make would be lost.
        assigned("this.log(x0);\n"),
        # A coordinate of the expansion is read afterwards.
        assigned().replace("this.use(seen);", "this.use(x0);"),
        # Only one direction of the walk is there.
        assigned().replace("for (i in", "if (i in", 1),
        # The door branch checks two different receivers.
        returned().replace("self.hero.sightCheckCase(e.cx + 1", "other.sightCheckCase(e.cx + 1"),
    ],
)
def test_incomplete_entity_expansion_is_left_alone(src: str) -> None:
    assert fold(src) == src


def cells(extra: str = "") -> str:
    probe = dedent("""\
        if ({map} == null) {{
            {out} = true;
        }} else {{
            {out} = {x} >= 0 && {x} < map.wid && {y} >= 0 && {y} < map.hei && !this._level.map.hasColl({x}, {y});
        }}
        """)
    return (
        "function f(tx: Int, ty: Int): Bool {\n"
        + block(
            "var ax: Int = this.cx;\nvar ay: Int = this.cy;\n"
            "var map: LevelMap = (this._level == null ? null : this._level.map);\n"
            + probe.format(map="map", out="first", x="ax", y="ay")
            + "var second: Bool;\nif (first) {\n"
            + block(probe.format(map="this._level.map", out="second", x="tx", y="ty"), 1)
            + "\n} else {\n    second = false;\n}\n"
            + "var seen: Bool;\nif (!second) {\n    seen = false;\n} else {\n"
            + block(WALK.replace("probe(", "!this._level.map.hasColl(") + extra + "seen = valid;", 1)
            + "\n}\nreturn seen;",
            1,
        )
        + "\n}"
    )


def test_walk_between_two_cells_becomes_a_cell_check() -> None:
    assert fold(cells()) == dedent("""\
        function f(tx: Int, ty: Int): Bool {
            var ax: Int = this.cx;
            var ay: Int = this.cy;
            var seen: Bool = this.sightCheckCells(ax, ay, tx, ty);
            return seen;
        }""")


@pytest.mark.parametrize(
    ("test", "argument"),
    [("", ""), (" && this._level.map.collisions[tx] & 8 != 0", ", true")],
)
def test_platform_test_without_a_flag_is_passed_as_true(test: str, argument: str) -> None:
    src = cells().replace("!this._level.map.hasColl(tx, ty);", f"!this._level.map.hasColl(tx, ty){test};")
    assert f"this.sightCheckCells(ax, ay, tx, ty{argument});" in fold(src)


@pytest.mark.parametrize(
    "src",
    [
        cells("this.log(valid);\n"),
        cells().replace("== null", "!= null"),
        cells().replace("return seen;", "return first;"),
    ],
)
def test_incomplete_cell_walk_is_left_alone(src: str) -> None:
    assert fold(src) == src


def test_recover_needs_a_difference_and_opcodes() -> None:
    src = assigned()
    assert recover(src, [], ["Ret. r0"], "") == src
    assert recover(src, ["Ret. r0"], ["Ret. r0"], "") == src
    assert recover(src, ["Ret. r0"], ["Ret. r1"], "") == fold(src)
