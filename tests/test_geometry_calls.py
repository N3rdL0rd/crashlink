from crashlink.pseudo.paired import geometry_calls

MAP = "(e._level == null ? null : e._level.map)"
SLOPE = (
    f"({{ var m: LevelMap = {MAP}; var x: Int = e.cx; var y: Int = e.cy; "
    "x >= 0 && x < m.wid && y >= 0 && y < m.hei && m.collisions[x + y * m.wid] & 512 != 0; })"
)
SUPPORT = f"{MAP}.hasColl(e.cx, e.cy + 1) && e.yr >= {MAP}.getGroundYr(e.cx, e.cy, e.xr, e.yr) && e.dy == 0.0"
SLIDING = f"!e.ignoreSlopes && Math.abs(e.dy) < 0.1 && {SLOPE}"
ON_GROUND = f"e._level != null && {MAP} != null && ({SUPPORT} || {SLIDING})"
ORIG = ["CallN. r16. level.LevelMap.getGroundYr. [20, 7, 8, 11, 25]"]


def recover(src):
    return geometry_calls.recover(src, ORIG, ["Ret. r0"], "")


def test_folds_the_boolean_expression():
    src = f"    public function f(): Void {{\n        onGround = {ON_GROUND};\n    }}"
    assert "onGround = e.isOnGround();" in recover(src)


def test_keeps_the_other_conjuncts():
    src = f"    public function f(): Void {{\n        if (ready && {ON_GROUND} && e.dx == 0.0) {{\n            g();\n        }}\n    }}"
    assert "if (ready && e.isOnGround() && e.dx == 0.0) {" in recover(src)


def test_folds_a_redundantly_parenthesized_expression_without_the_guard():
    src = f"    public function f(): Void {{\n        v = ((({MAP})).hasColl(e.cx, (e.cy + 1))) && (e.yr : Float) >= {MAP}.getGroundYr(e.cx, e.cy, e.xr, e.yr) && e.dy == 0.0 || {SLIDING};\n    }}"
    assert "v = e.isOnGround();" in recover(src)


def test_refuses_an_expression_that_tests_something_else():
    for changed in (
        ON_GROUND.replace("& 512", "& 8"),
        ON_GROUND.replace("e.cy + 1", "e.cy + 2"),
        ON_GROUND.replace(" && e.dy == 0.0", ""),
        ON_GROUND.replace("!e.ignoreSlopes && ", ""),
        ON_GROUND.replace(f"{SUPPORT} ||", f"{SUPPORT} &&"),
    ):
        src = f"    public function f(): Void {{\n        onGround = {changed};\n    }}"
        assert recover(src) == src


TREE = """    public function f(): Void {
        var flag: Bool;
        var m: LevelMap;
        if (e._level != null && (e._level == null ? null : e._level.map) != null) {
            var probe: LevelMap = (e._level == null ? null : e._level.map);
            var x: Int = e.cx;
            var y: Int = e.cy + 1;
            if (!(probe.hasColl(x, y) && e.yr >= (e._level == null ? null : e._level.map).getGroundYr(e.cx, e.cy, e.xr, e.yr) && e.dy == 0.0)) {
                if (!e.ignoreSlopes && Math.abs(e.dy) < 0.1) {
                    if (e._level == null) {
                        m = null;
                    } else {
                        m = e._level.map;
                    }
                    flag = e.cx >= 0 && e.cx < m.wid && e.cy >= 0 && e.cy < m.hei && m.collisions[e.cx + e.cy * m.wid] & 512 != 0;
                } else {
                    flag = false;
                }
            } else {
                flag = true;
            }
        } else {
            flag = false;
        }
        if (flag) {
            g();
        }
    }"""


def test_folds_a_statement_tree_and_drops_its_temporaries():
    assert recover(TREE) == (
        "    public function f(): Void {\n        var flag: Bool;\n        flag = e.isOnGround();\n"
        "        if (flag) {\n            g();\n        }\n    }"
    )


def test_refuses_a_tree_with_a_side_effect_or_another_result():
    action = TREE.replace("flag = true;", "flag = true;\n                g();")
    assert recover(action) == action
    inverted = TREE.replace("flag = true;", "flag = false;")
    assert recover(inverted) == inverted
    live = TREE.replace("            g();", "            g(m);")
    assert recover(live) == live


def test_refuses_without_evidence():
    src = f"    public function f(): Void {{\n        onGround = {ON_GROUND};\n    }}"
    assert geometry_calls.recover(src, ["Ret. r0"], ["Ret. r1"], "") == src
    assert geometry_calls.recover(src, ORIG, ORIG, "") == src


def test_keeps_the_condition_in_front_of_a_tree():
    guarded = TREE.replace("if (e._level != null &&", "if (ready && e._level != null &&")
    assert "flag = ready && e.isOnGround();" in recover(guarded)


def tree(body, declare="var d: Float;"):
    return f"    public function f(): Void {{\n        {declare}\n{body}\n        g(d);\n    }}"


def folded(call, declare="var d: Float;"):
    return f"    public function f(): Void {{\n        {declare}\n        d = {call};\n        g(d);\n    }}"


CASE_SQUARED = """            var k: Float = 0.020833333333333332;
            var dx: Float = this.cx + this.xr - (e.cx + e.xr);
            var dy: Float;
            dy = this.cy + this.yr;
            dy -= k * this.hei;
            dy -= e.cy + e.yr - k * e.hei;
            {out} = dx * dx + dy * dy;"""


def case_squared(out):
    return (
        f"        if (e == null) {{\n            {out} = 99999.0;\n        }} else {{\n"
        f"{CASE_SQUARED.format(out=out)}\n        }}"
    )


def case_distance():
    return (
        "        if (e == null) {\n            d = 99999.0;\n        } else {\n            var sq: Float;\n"
        f"{case_squared('sq')}\n            d = Math.sqrt(sq);\n        }}"
    )


def pixels(value):
    return (
        "        if (e == null) {\n            d = 99999.0;\n        } else {\n"
        "            var ax: Float = (this.cx + this.xr) * 24.0;\n"
        "            var ay: Float = (this.cy + this.yr) * 24.0 - this.hei * 0.5;\n"
        "            var bx: Float = (e.cx + e.xr) * 24.0;\n"
        "            var by: Float = (e.cy + e.yr) * 24.0 - e.hei * 0.5;\n"
        f"            d = {value};\n        }}"
    )


SQUARES = "(ax - bx) * (ax - bx) + (ay - by) * (ay - by)"


def test_folds_the_distances():
    for body, call in (
        (case_distance(), "this.distCase(e)"),
        (case_squared("d"), "this.distCaseSqr(e)"),
        (pixels(f"Math.sqrt({SQUARES})"), "this.distPx(e)"),
        (pixels(SQUARES), "this.distPxSqr(e)"),
    ):
        assert geometry_calls.fold(tree(body)) == folded(call)


def test_refuses_other_distances():
    for body in (
        case_distance().replace("99999.0", "0.0"),
        case_distance().replace("k * this.hei", "k * this.radius"),
        case_squared("d").replace("e.cy + e.yr", "e.cy - e.yr"),
        pixels(f"Math.sqrt({SQUARES})").replace("e.hei * 0.5", "e.hei"),
        pixels(SQUARES).replace("(ay - by) * (ay - by)", "(ay - by) * (ax - bx)"),
    ):
        assert geometry_calls.fold(tree(body)) == tree(body)


def test_keeps_a_temporary_that_is_read_later():
    live = tree(case_distance().replace("var sq: Float;\n", "")).replace("g(d);", "g(d, sq);")
    assert "distCase(" not in geometry_calls.fold(live)


def test_folds_a_distance_passed_to_a_call():
    src = "    public function f(): Void {\n        g(Math.sqrt((e == null ? 99999.0 : " + (
        "(this.cx + this.xr - (e.cx + e.xr)) * (this.cx + this.xr - (e.cx + e.xr)) + "
        "(this.cy + this.yr - 0.020833333333333332 * this.hei - (e.cy + e.yr - 0.020833333333333332 * e.hei)) * "
        "(this.cy + this.yr - 0.020833333333333332 * this.hei - (e.cy + e.yr - 0.020833333333333332 * e.hei)))));\n    }"
    )
    assert "g(Math.sqrt(this.distCaseSqr(e)));" in geometry_calls.fold(src)


FACING = "(e == null ? this.dir : ((this.cx + this.xr) * 24.0 > (e.cx + e.xr) * 24.0 ? -1 : 1))"


def test_folds_the_direction_to_a_target():
    src = f"    public function f(): Void {{\n        var d: Int = {FACING};\n    }}"
    assert "var d: Int = this.dirTo(e);" in geometry_calls.fold(src)


def test_refuses_the_direction_compared_the_other_way():
    swapped = FACING.replace(
        "(this.cx + this.xr) * 24.0 > (e.cx + e.xr) * 24.0",
        "(e.cx + e.xr) * 24.0 < (this.cx + this.xr) * 24.0",
    )
    src = f"    public function f(): Void {{\n        var d: Int = {swapped};\n    }}"
    assert geometry_calls.fold(src) == src
