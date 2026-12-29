from textwrap import dedent

from crashlink.pseudo.paired.condition_tests import _shared_fallbacks, recover

_PAIR = [
    "InstanceClosure. r5. Entity.isPositionEmptyWithoutOneWay. r0",
    "InstanceClosure. r5. Entity.isPositionEmpty. r0",
]
_DIRECT = ["InstanceClosure. r5. Entity.isPositionEmpty. r0"]


def _method(body):
    lines = dedent(body).strip("\n").split("\n")
    return "\n".join(["    public function probe(): Void {", *("        " + line for line in lines), "    }"])


_FOLDED = _method("""
    if (false) {
        var3 = this.isPositionEmptyWithoutOneWay;
    } else {
        var3 = this.isPositionEmpty;
    }
""")


def test_folded_position_test_is_chosen_by_a_local():
    out = recover(_FOLDED, _PAIR, _DIRECT, "")
    assert "var probeFlag0: Bool = false;" in out
    assert "if (probeFlag0) {" in out
    assert "if (false)" not in out


def test_constant_branch_stays_when_the_original_has_one_position_test():
    assert recover(_FOLDED, _DIRECT, _DIRECT + ["Ret. r0"], "") == _FOLDED


def test_each_probe_gets_its_own_flag_and_its_lookups_follow():
    src = _method("""
        if (false) {
            if (a._level == null) {
                m = null;
            }
        }
        f = (false ? a.isPositionEmptyWithoutOneWay : a.isPositionEmpty);
        g = (false ? b.isPositionEmptyWithoutOneWay : b.isPositionEmpty);
    """)
    out = recover(src, _PAIR + _PAIR, _DIRECT, "")
    assert "if (probeFlag0) {\n            if (a._level == null)" in out
    assert "(probeFlag0 ? a." in out
    assert "(probeFlag1 ? b." in out


def test_flag_used_only_in_a_closure_is_declared_inside_it():
    src = _method("""
        var go = function(): Void {
            f = (false ? a.isPositionEmptyWithoutOneWay : a.isPositionEmpty);
        };
    """)
    out = recover(src, _PAIR, _DIRECT, "")
    assert "function(): Void {\n            var probeFlag0: Bool = false;" in out


_ONE_WAY = """
if (flag) {
    m2 = (this._level == null ? null : this._level.map);
    if (x >= 0 && x < m2.wid && y >= 0 && y < m2.hei) {
        cells = m2.collisions;
        width = m2.wid;
        at = x + y * width;
        cell = cells[at];
        if (cell & 8 != 0) {
            if (m2.hasColl(x, y + 1)) {
                hit = x >= 0 && x < m2.wid && y - 1 >= 0 && y - 1 < m2.hei && m2.collisions[x + (y - 1) * m2.wid] & 512 != 0;
            } else {
                hit = true;
            }
        } else {
            hit = false;
        }
    } else {
        hit = false;
    }
} else {
    hit = false;
}
"""


def _tree(outside):
    inner = "\n".join(
        [
            "if (x >= 0 && x < m.wid && y >= 0 && y < m.hei) {",
            "var solid: Bool;",
            "if (x >= 0 && x < m.wid && y >= 0 && y < m.hei) {",
            "solid = m.collisions[x + y * m.wid] & 1 != 0;",
            "} else {",
            "solid = true;",
            "}",
            "if (solid) {",
            "if (m.collisions[x + y * m.wid] & 4 == 0) {",
            _ONE_WAY.strip(),
            "} else {",
            "hit = true;",
            "}",
            "} else {",
            "hit = true;",
            "}",
            "} else {",
            outside.strip(),
            "}",
        ]
    )
    return _method(inner)


_REPEATED = ["JSGte. r1. r2. 3"] * 2
_SINGLE = ["JSGte. r1. r2. 3"]


def test_sight_tree_with_a_repeated_arm_becomes_one_expression():
    out = recover(_tree(_ONE_WAY), _SINGLE, _REPEATED, "")
    assert (
        "hit = (x >= 0 && x < m.wid && y >= 0 && y < m.hei) && (!(m.hasColl(x, y) && "
        "m.collisions[x + y * m.wid] & 4 == 0)) || (flag && ({ var probeMap: LevelMap" in out
    )
    assert "solid" not in out


def test_sight_tree_with_different_arms_is_left_alone():
    src = _tree(_ONE_WAY.replace("& 512", "& 256"))
    assert recover(src, _SINGLE, _REPEATED, "") == src


def test_sight_tree_needs_repeated_bounds_tests():
    src = _tree(_ONE_WAY)
    assert recover(src, _REPEATED, _SINGLE, "") == src


_LENGTH = """
var span: {type} = b - a;
n = Math.floor(((span < 0 ? -span : span)));
if (m.hasColl(x, y)) {{
}}
"""


def test_integer_magnitude_is_converted_once():
    src = _method(_LENGTH.format(type="Int"))
    out = recover(src, ["ToSFloat. r1. r2"], ["ToSFloat. r1. r2"] * 2, "")
    assert "Math.floor(cast((span < 0 ? -span : span), Int))" in out


def test_float_magnitude_is_not_cast():
    src = _method(_LENGTH.format(type="Float"))
    assert recover(src, ["ToSFloat. r1. r2"], ["ToSFloat. r1. r2"] * 2, "") == src


FALLBACK = """\
    var ok: Bool;
    if (level != null) {
        var m: Map;
        var y: Int;
        if (level.hasColl(cx, cy)) {
            var g: Float = level.ground(cx, cy);
            if (this.yr >= g && this.dy == 0.0) {
                ok = true;
            } else {
                if (!this.flat && small(this.dy)) {
                    m = level;
                    y = this.cy;
                    ok = y >= 0 && y < m.hei && m.cells[y] & 512 != 0;
                } else {
                    ok = false;
                }
            }
        } else {
            if (!this.flat && small(this.dy)) {
                m = level;
                y = this.cy;
                ok = y >= 0 && y < m.hei && m.cells[y] & 512 != 0;
            } else {
                ok = false;
            }
        }
    } else {
        ok = false;
    }
"""


def test_duplicated_fallback_becomes_one_disjunction():
    result = _shared_fallbacks(FALLBACK + "    use(ok);")
    assert result == (
        "    var ok: Bool;\n"
        "    ok = level != null && (level.hasColl(cx, cy) && this.yr >= level.ground(cx, cy) && this.dy == 0.0"
        " || !this.flat && small(this.dy) && "
        "({ var m: Map = level; var y: Int = this.cy; y >= 0 && y < m.hei && m.cells[y] & 512 != 0; }));\n"
        "    use(ok);"
    )


def test_different_fallbacks_stay_separate():
    source = FALLBACK.replace("y = this.cy;", "y = this.cy + 1;", 1)
    assert _shared_fallbacks(source) == source


def test_fallback_temporaries_read_later_stay_in_place():
    source = FALLBACK + "    use(ok, m);"
    assert _shared_fallbacks(source) == source
