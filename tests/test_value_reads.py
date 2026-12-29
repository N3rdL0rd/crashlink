from crashlink.pseudo.paired.value_reads import recover


def _check(src, orig, rebuilt, pseudo=""):
    return recover(src, orig.split("\n"), rebuilt.split("\n"), pseudo)


ROTATE = "Mov. r5. r1\nMov. r1. r2\nMov. r2. r5"

SWAP = """    if (a > b) {
        a = b;
        b = a;
    }"""


def test_swap_regains_its_temporary():
    out = _check(SWAP, ROTATE, "Mov. r1. r2")
    assert "var swapValue = a;\n        a = b;\n        b = swapValue;" in out


def test_swap_from_fresh_rendering_when_opcodes_hide_it():
    pseudo = "    var t: Int = x;\n    x = y;\n    y = t;"
    assert "b = swapValue;" in _check(SWAP, "Ret. r0", "Ret. r1", pseudo)


def test_copy_back_without_witness_is_kept():
    assert _check(SWAP, "Mov. r1. r2", "Mov. r2. r1") == SWAP


POSITION = "ToSFloat. r4. r3\nField. r5. r1. 2\nAdd. r4. r4. r5"

STALE = """    v = this.xr;
    v = o.cx;
    v += o.xr;
    v *= 24.0;
    out = (v < (this.cx + v) * 24.0 ? -1 : 1);"""


def test_reused_scaled_register_becomes_the_cell_ratio():
    assert "(this.cx + this.xr) * 24.0" in _check(STALE, POSITION, "Ret. r0")


def test_register_kept_when_original_builds_no_extra_position():
    assert _check(STALE, POSITION, POSITION + "\nRet. r0") == STALE


def _facing(left, right):
    x, y = ("r2", "r1") if right == "reversed" else ("r1", "r2")
    return f"Float. r9. 24.0\nMul. {left}. {left}. r9\nToSFloat. r2. r3\nFloat. r8. 24.0\nMul. r2. r2. r8\nJNotLt. {x}. {y}. 2"


FACING = "    d = ((e.cx + e.xr) * 24.0 < (this.cx + this.xr) * 24.0 ? -1 : 1);"


def test_facing_test_evaluates_the_original_side_first():
    out = _check(FACING, _facing("r1", "reversed"), _facing("r1", "direct"))
    assert out == "    d = ((this.cx + this.xr) * 24.0 > (e.cx + e.xr) * 24.0 ? -1 : 1);"


def test_facing_test_already_in_order_is_kept():
    ops = _facing("r1", "direct")
    assert _check(FACING, ops, ops + "\nRet. r0") == FACING


FOOT = "Float. r3. 0.020833333333333332"

DISTANCE = """    var y1: Float = a.cy + a.yr - 0.020833333333333332 * a.hei;
    var y2: Float = b.cy + b.yr - 0.020833333333333332 * b.hei;
    d = dx * dx + (y1 - y2) * (y1 - y2);"""


def test_body_centre_constant_and_difference_are_computed_once():
    out = _check(DISTANCE, FOOT, FOOT + "\n" + FOOT)
    assert out.count("0.020833333333333332") == 1
    assert "var deltaY: Float = y1 - y2;\n    d = dx * dx + deltaY * deltaY;" in out


def test_constant_loaded_twice_originally_is_kept():
    ops = FOOT + "\n" + FOOT
    assert _check(DISTANCE, ops, ops + "\nRet. r0") == DISTANCE


RATE = "NullCheck. r2\nField. r6. r2. 2\nMul. r5. r5. r6\nInt. r7. 54525952"
EARLY_RATE = "GetThis. r2. 11\nFloat. r5. 0.2\n" + RATE
LATE_RATE = "Float. r5. 0.2\nGetThis. r2. 11\n" + RATE

COOLDOWN = "    this.cd._setCd(54525952, 0.2 * this.cd.baseFps, false, null);"


def test_frame_rate_owner_is_read_before_the_arguments():
    out = _check(COOLDOWN, EARLY_RATE, LATE_RATE)
    assert out == (
        "    var cooldownOwner = this.cd;\n"
        "    var cooldownRate = this.cd;\n"
        "    cooldownOwner._setCd(54525952, 0.2 * cooldownRate.baseFps, false, null);"
    )


def test_frame_rate_read_late_originally_is_kept():
    assert _check(COOLDOWN, LATE_RATE, LATE_RATE + "\nRet. r0") == COOLDOWN


def _component(slot):
    return f"GetThis. r1. 4\nNullCheck. r1\nField. r2. r1. {slot}"


ALIAS = """    var p = spr.pivot;
    o.x = -p.coordX;
    o.y = -p.coordY;"""


def test_each_pivot_component_reads_the_pivot_again():
    out = _check(ALIAS, _component(2) + "\n" + _component(3), _component(2) + "\nField. r3. r1. 3")
    assert out == "    o.x = -spr.pivot.coordX;\n    o.y = -spr.pivot.coordY;"


def test_shared_pivot_is_kept():
    ops = _component(2) + "\nField. r3. r1. 3"
    assert _check(ALIAS, ops, ops + "\nRet. r0") == ALIAS


GUARD = "JNotNull. r8. 7\nFloat. r2. 0.9\nCall0. r3. $Math.random"

SCALED = """    var f: Float;
    f = 0.9 + Math.random() * 0.2;
    v = arr[0] * f;"""


def test_scaled_element_is_read_before_its_factor():
    out = _check(SCALED, "GetMem. r1. r4. r5\n" + GUARD, GUARD + "\nGetMem. r1. r4. r5")
    assert out == (
        "    var rangeBase: Float = arr[0];\n"
        "    var f: Float;\n"
        "    f = 0.9 + Math.random() * 0.2;\n"
        "    v = rangeBase * f;"
    )


def test_element_read_after_its_factor_is_kept():
    ops = GUARD + "\nGetMem. r1. r4. r5"
    assert _check(SCALED, ops, ops + "\nRet. r0") == SCALED


FLAG = "JTrue. r1. 3\nGetGlobal. r2. global[$Cdb]\nField. r3. r2. 5\nJFalse. r3. 9"

ARMS = """    if (!false && !Cdb.NO_RANDOM) {
        v = roll();
    } else {
        v = arr[0];
    }"""


def test_deterministic_arm_comes_first_behind_its_flag():
    out = _check(ARMS, FLAG, "JTrue. r3. 9")
    assert out == (
        "    var deterministic: Bool = false;\n"
        "    if (deterministic || Cdb.NO_RANDOM) {\n"
        "        v = arr[0];\n"
        "    } else {\n"
        "        v = roll();\n"
        "    }"
    )


def test_arms_without_a_tested_flag_are_kept():
    assert _check(ARMS, "JTrue. r3. 9", "JTrue. r3. 8") == ARMS


FRAME = "Int. r1. 0\nInt. r2. 0\nJSLt. r1. r2. 14"

LOOKUP = """    if (0 < 0 || !lib.groups.exists(k) || (lib.groups.get(k) : LibGroup).frames.length <= 0) {
        throw k;
    }"""


def test_frame_number_becomes_a_tested_local():
    out = _check(LOOKUP, FRAME, "Ret. r0")
    assert out.startswith("    var spriteFrame: Int = 0;\n    if (spriteFrame < 0 ||")
    assert ".frames.length <= spriteFrame)" in out


def test_folded_frame_number_is_kept():
    assert _check(LOOKUP, "Ret. r0", "Ret. r1") == LOOKUP
