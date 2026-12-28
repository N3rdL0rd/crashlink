from crashlink.pseudo.paired.ground_inputs import recover


def _ops(**counts):
    """An opcode listing holding ``count`` instructions of each named kind."""
    return ["Label"] + [f"{name}. r1" for name, count in counts.items() for _ in range(count)]


def _recover(src, orig=None, rebuilt=None):
    return recover(src, _ops(**(orig or {})), _ops(**(rebuilt or {})), "")


_SLOPE = """if (!this.ignoreSlopes && Math.abs(this.dy) < 0.1) {
    slope = (this._level == null ? null : this._level.map);
    sx = this.cx;
    sy = this.cy;
    stands = sx >= 0 && sx < slope.wid && sy >= 0 && sy < slope.hei && slope.collisions[sx + sy * slope.wid] & 512 != 0;
} else {
    stands = false;
}"""


def _indented(text, pad):
    return "\n".join(pad + line for line in text.split("\n"))


def _ground(fallback=_SLOPE):
    return f"""    function onGround(): Bool {{
        var stands: Bool;
        if (this._level != null) {{
            var guard: LevelMap = (this._level == null ? null : this._level.map);
            if (guard != null) {{
                if (this._level == null) {{
                    probe = null;
                }} else {{
                    probe = this._level.map;
                }}
                var px: Int;
                px = this.cx;
                var py: Int;
                py = this.cy + 1;
                if (probe.hasColl(px, py)) {{
                    var height: Float;
                    height = this.yr;
                    var floor: Float;
                    floor = probe.getGroundYr(this.cx, this.cy, this.xr, this.yr);
                    if (height >= floor && this.dy == 0.0) {{
                        stands = true;
                    }} else {{
{_indented(_SLOPE, " " * 24)}
                    }}
                }} else {{
{_indented(fallback, " " * 20)}
                }}
            }} else {{
                stands = false;
            }}
        }} else {{
            stands = false;
        }}
        return stands;
    }}"""


_WORK = {"rebuilt": {"JSLt": 1}}


def test_rejoins_ground_support_into_its_short_circuit_query():
    actual = _recover(_ground(), **_WORK)
    level = "(this._level == null ? null : this._level.map)"
    assert (
        f"stands = this._level != null && {level} != null && ({level}.hasColl(this.cx, this.cy + 1) && "
        in actual
    )
    assert "if (" not in actual
    # The receiver and coordinate locals only fed the expanded calls.
    assert "var px" not in actual and "var height" not in actual


def test_keeps_ground_tree_whose_two_fallbacks_differ():
    src = _ground(_SLOPE.replace("& 512 != 0", "& 256 != 0"))
    assert _recover(src, **_WORK) == src


_BLOCKED = (
    "        if (x < 0 || x >= map.wid || y + 1 < 0 || y + 1 >= map.hei "
    "|| map.collisions[x + (y + 1) * map.wid] & 1 != 0) {"
)


def test_restores_collision_call_for_a_computed_coordinate():
    actual = _recover(_BLOCKED, rebuilt={"Add": 1})
    assert actual == "        if (map.hasColl(x, y + 1)) {"


def test_keeps_bounds_test_reading_a_different_cell():
    src = _BLOCKED.replace("(y + 1) * map.wid", "(y - 1) * map.wid")
    assert _recover(src, rebuilt={"Add": 1}) == src


_PROBE = (
    "        hit = x >= 0 && x < map.wid && y - 1 >= 0 && y - 1 < map.hei "
    "&& map.collisions[x + (y - 1) * map.wid] & 512 != 0;"
)


def test_binds_probe_coordinate_before_testing_bounds():
    actual = _recover(_PROBE, rebuilt={"Sub": 1})
    assert actual == (
        "        hit = ({ var probeY: Int = y - 1; x >= 0 && x < map.wid && probeY >= 0 && probeY < map.hei "
        "&& map.collisions[x + probeY * map.wid] & 512 != 0; });"
    )


def test_leaves_plain_coordinates_unbound():
    src = _PROBE.replace("y - 1", "y")
    assert _recover(src, rebuilt={"Sub": 1}) == src


_ARMS = """    function f() {
        if (x >= 0 && x < wid) {
            if (map.collisions[x] & 4 == 0) {
                open = walk(x);
            } else {
                open = false;
            }
        } else {
            open = walk(x);
        }
    }"""


def test_merges_duplicated_arm_into_short_circuit_condition():
    assert (
        _recover(_ARMS, rebuilt={"JSLt": 1})
        == """    function f() {
        if ((x >= 0 && x < wid) && (map.collisions[x] & 4 != 0)) {
            open = false;
        } else {
            open = walk(x);
        }
    }"""
    )


def test_keeps_nested_branch_with_distinct_arms():
    src = _ARMS.replace(
        "            open = walk(x);\n        }\n    }", "            open = walk(x + 1);\n        }\n    }"
    )
    assert _recover(src, rebuilt={"JSLt": 1}) == src


def test_omits_written_sight_default_as_a_typed_null():
    src = "        seen = this.sightCheckCase(e.cx + 1, e.cy, false, null);"
    assert (
        _recover(src, rebuilt={"Ref": 1})
        == "        seen = this.sightCheckCase(e.cx + 1, e.cy, (null : Null<Int>));"
    )
    assert _recover(src, orig={"Ref": 1}) == src


def test_types_the_null_a_written_boolean_default_replaced():
    src = "        play(null, null, false, null, null);"
    assert _recover(src, rebuilt={"Ref": 1}) == "        play(null, null, (null : Null<Bool>), null, null);"
    mixed = src.replace("play(null,", "play(x,")
    assert _recover(mixed, rebuilt={"Ref": 1}) == mixed


_AIMED = """        var side: Int;
        if (e == null) {
            side = b.dir;
        } else {
            side = 1;
        }
        e.bump(side * 0.3, -0.2, null);"""


def test_checks_the_bumped_target_before_its_heading():
    actual = _recover(_AIMED, orig={"NullCheck": 1})
    assert actual.startswith("        var sideChecked: Int = e.cx;\n        var side: Int;\n")
    assert _recover(actual, orig={"NullCheck": 1}) == actual
    other = _AIMED.replace("e.bump(", "b.bump(")
    assert _recover(other, orig={"NullCheck": 1}) == other


_PICK = """    function sight() {
        if (false) {
            trace(1);
        }
        var probe: ((Int, Int) -> Bool) = (false ? owner.isEmptyStrict : owner.isEmpty);
    }"""


def test_keeps_constant_callback_parameters_in_locals():
    assert (
        _recover(_PICK, orig={"InstanceClosure": 1})
        == """    function sight() {
        var pickFlag0: Bool = false;
        if (pickFlag0) {
            trace(1);
        }
        var probe: ((Int, Int) -> Bool) = (pickFlag0 ? owner.isEmptyStrict : owner.isEmpty);
    }"""
    )


def test_keeps_constant_branch_without_a_callback_selector():
    src = _PICK.replace("(false ? owner.isEmptyStrict : owner.isEmpty)", "owner.isEmpty")
    assert _recover(src, orig={"InstanceClosure": 1}) == src


def test_branches_on_the_stored_comparison():
    src = "        var steep: Bool;\n        steep = dy > dx;\n        if (dy > dx) {\n        }"
    assert _recover(src, orig={"JFalse": 1}).endswith("        if (steep) {\n        }")
    other = src.replace("if (dy > dx)", "if (dy > dz)")
    assert _recover(other, orig={"JFalse": 1}) == other


_HEADING = """        if (e == null) {
            side = b.dir;
        } else {
            var x: Float;
            x = e.cx;
            side = (x < b.cx ? -1 : 1);
        }"""


def test_assigns_heading_in_each_arm():
    actual = _recover(_HEADING, orig={"JAlways": 1})
    assert actual.endswith(
        "            if (x < b.cx) {\n                side = -1;\n            } else {\n"
        "                side = 1;\n            }\n        }"
    )


def test_keeps_heading_ternary_outside_a_missing_target_branch():
    src = _HEADING.replace("side = b.dir;", "side = 0;")
    assert _recover(src, orig={"JAlways": 1}) == src


def test_binds_the_flag_index_of_an_expanded_spot_test():
    src = """        var index: Int = x + y * map.wid;
        if (index >= map.fastSpots.length) {
        } else {
            var word: Int = (31 < 5 ? spot.high : spot.low);
            water = word & 1 << 5 != 0;
        }"""
    actual = _recover(src, orig={"Shl": 1})
    assert actual.startswith("        var spotBit0: Int = 5;\n        var index")
    assert "(31 < spotBit0 ? spot.high : spot.low)" in actual and "word & 1 << spotBit0 != 0" in actual
    other = src.replace("1 << 5", "1 << 6")
    assert _recover(other, orig={"Shl": 1}) == other


_COMPOUND = """        var old: Float;
        old = this.dx;
        if (this._info == null) {
            this._info = load();
        }
        this.dx = old - this._info.speed;"""


def test_restores_compound_field_assignment():
    orig = ["Label", "NullCheck. r0"]
    assert recover(_COMPOUND, orig, _ops(), "") == (
        "        this.dx -= {\n        if (this._info == null) {\n            this._info = load();\n"
        "        }\n        this._info.speed;\n        };"
    )
    kept = _COMPOUND + "\n        log(old);"
    assert recover(kept, orig, _ops(), "") == kept


def test_reads_cooldown_rate_through_the_snapshot():
    src = (
        "        var cd: Cooldown = this.cd;\n"
        "        var frames: Float = (1.0 + Math.random()) * this.cd.baseFps;"
    )
    assert _recover(src, rebuilt={"GetThis": 1}).endswith("* cd.baseFps;")
    other = src.replace("var cd: Cooldown = this.cd;", "var cd: Cooldown = other.cd;")
    assert _recover(other, rebuilt={"GetThis": 1}) == other


def test_drops_only_an_unread_array_snapshot():
    src = "        var list: Array<Dynamic>;\n        list = o.affects;\n        count = 1;"
    assert _recover(src, rebuilt={"SafeCast": 1}) == "        count = 1;"
    used = src.replace("count = 1;", "count = list.length;")
    assert _recover(used, rebuilt={"SafeCast": 1}) == used


_CALL = """        var fx: Fx = this.level.fx;
        var x: Float = this.cx + 1.0;
        var dir: Int = this.dir;
        fx.play("a", x * 24.0, dir, null);"""
_EARLY_CHECK = ["Field. r2. r1. 3", "NullCheck. r2", "Float. r3. 1.0"]


def test_passes_arguments_inline_so_the_receiver_is_checked_first():
    assert recover(_CALL, _EARLY_CHECK, _ops(), "") == (
        '        this.level.fx.play("a", (this.cx + 1.0) * 24.0, this.dir, null);'
    )


def test_keeps_argument_locals_when_inlining_would_reorder_them():
    src = _CALL.replace("x * 24.0, dir", "dir, x * 24.0")
    assert recover(src, _EARLY_CHECK, _ops(), "") == src


def test_needs_an_opcode_difference_to_rewrite():
    assert recover(_ground(), _ops(), _ops(), "") == _ground()
