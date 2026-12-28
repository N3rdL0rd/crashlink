import textwrap

import pytest

from crashlink.pseudo.paired.shared import recover


_HEIGHT = [
    "CallN. r14. level.LevelMap.getGroundYr. [9, 6, 8, 15, 17]",
    "JNotGte. r13. r14. 3",
    "GetThis. r13. 31",
    "Float. r18. 0.0",
]
_ORIGINAL = _HEIGHT + [
    "JEq. r13. r18. 47",
    "GetThis. r7. 113",
    "JTrue. r7. 43",
    "GetThis. r13. 31",
    "Call1. r13. std.math_abs. r13",
]
_REBUILT = _HEIGHT + ["JNotEq. r13. r18. 2", "Bool. r7. True", "JAlways. 48"]
_SLOPE = """if (!this.ignoreSlopes && Math.abs(this.dy) < 0.1) {
    if (this._level == null) {
        slope = null;
    } else {
        slope = this._level.map;
    }
    sx = this.cx;
    sy = this.cy;
    grounded = sx >= 0 && sx < slope.wid && sy >= 0 && sy < slope.hei && slope.collisions[sx + sy * slope.wid] & 512 != 0;
} else {
    grounded = false;
}"""


def _probe(fallback=_SLOPE):
    return """public function check(): Bool {
    var grounded: Bool;
    var slope: LevelMap;
    var sx: Int;
    var sy: Int;
    if (this._level != null) {
        var current: LevelMap = (this._level == null ? null : this._level.map);
        if (current != null) {
            var ground: LevelMap = (this._level == null ? null : this._level.map);
            var x: Int = this.cx;
            var y: Int = this.cy + 1;
            if (ground.hasColl(x, y)) {
                var yr: Float = this.yr;
                var map: LevelMap = (this._level == null ? null : this._level.map);
                var height: Float = map.getGroundYr(this.cx, this.cy, this.xr, this.yr);
                if (yr >= height && this.dy == 0.0) {
                    grounded = true;
                } else {
FIRST
                }
            } else {
SECOND
            }
        } else {
            grounded = false;
        }
    } else {
        grounded = false;
    }
    return grounded;
}""".replace("FIRST", textwrap.indent(_SLOPE, " " * 20)).replace(
        "SECOND", textwrap.indent(fallback, " " * 16)
    )


def test_ground_probes_share_only_the_failure_path():
    result = recover(_probe(), _ORIGINAL, _REBUILT, "")
    assert "if (this._level != null && (this._level == null ? null : this._level.map) != null)" in result
    assert (
        "if (!(ground.hasColl(x, y) && this.yr >= (this._level == null ? null : this._level.map)"
        ".getGroundYr(this.cx, this.cy, this.xr, this.yr) && this.dy == 0.0)) {\n"
        "            if (!this.ignoreSlopes && Math.abs(this.dy) < 0.1) {"
    ) in result
    assert result.count(".collisions[") == 1
    assert "var sx: Int = this.cx;" in result
    assert "var sx: Int;" not in result
    assert recover(result, _ORIGINAL, _REBUILT, "") == result


@pytest.mark.parametrize(
    "source",
    [
        _probe(_SLOPE.replace("512", "256")),
        _probe(_SLOPE.replace("sy = this.cy;", "sy = this.cy + 1;")),
        _probe().replace("return grounded;", "return grounded && sx > 0;"),
    ],
)
def test_distinct_fallback_or_escaping_coordinate_is_not_discarded(source):
    assert recover(source, _ORIGINAL, _REBUILT, "") == source


def test_sight_pair_preserves_short_circuit_and_omits_the_optional_flag():
    source = (
        "ok = hero.sightCheckCase(e.cx - 1, e.cy, false, null) || "
        "hero.sightCheckCase(e.cx + 1, e.cy, false, null);"
    )
    left = ["Null. r24", "Null. r25", "CallMethod. r23. 42. [5, 14, 15, 24, 25]"]
    right = [
        "Bool. r19. False",
        "Ref. r20. r19",
        "Null. r21",
        "CallN. r19. Entity.sightCheckCase. [5, 12, 13, 20, 21]",
    ]
    original = left + ["JTrue. r23. 10"] + left
    rebuilt = right + ["JTrue. r19. 11"] + right
    assert recover(source, original, rebuilt, "") == (
        "ok = (cast hero : Entity).sightCheckCase(e.cx - 1, e.cy, (null : Null<Int>)) || "
        "(cast hero : Entity).sightCheckCase(e.cx + 1, e.cy, (null : Null<Int>));"
    )
    assert recover(source, original, right, "") == source
    assert recover(source, original, [op.replace("r20. r19", "r20. r18") for op in rebuilt], "") == source


def test_heading_is_evaluated_after_receiver_check_and_before_remaining_arguments():
    source = """    var dir: Int = (e == null ? this.dir : ((e.cx + e.xr) * 24.0 < (this.cx + this.xr) * 24.0 ? -1 : 1));
    walk.hJump(-dir * (limit - dist), speed, height, false);"""
    prefix = [
        "NullCheck. r17",
        "JNotNull. r5. 2",
        "GetThis. r3. 47",
        "JAlways. 17",
        "Float. r6. 24.0",
        "Mul. r7. r7. r6",
        "NullCheck. r5",
        "Field. r8. r5. 26",
        "ToSFloat. r9. r8",
        "Field. r10. r5. 28",
        "Add. r9. r9. r10",
        "Float. r10. 24.0",
        "Mul. r9. r9. r10",
    ]
    suffix = ["Int. r3. 4294967295", "JAlways. 1", "Int. r3. 1"]
    left = prefix + ["JNotLt. r9. r7. 2"] + suffix
    right = prefix[1:] + ["JNotLt. r7. r9. 2"] + suffix
    assert recover(source, left, right, "") == (
        "    walk.hJump(-(e == null ? this.dir : ((this.cx + this.xr) * 24.0 > "
        "(e.cx + e.xr) * 24.0 ? -1 : 1)) * (limit - dist), speed, height, false);"
    )
    assert recover(source, right, left, "") == source
    prepare = source.splitlines()[0] + "\n    swap.prepare(dir);"
    assert recover(prepare, left, right, "") == (
        "    swap.prepare(((e == null ? this.dir : ((this.cx + this.xr) * 24.0 > "
        "(e.cx + e.xr) * 24.0 ? -1 : 1)) : Int));"
    )


def test_restore_trace_omitted_limit_and_flag_without_reusing_live_error_local():
    source = """    if (!Std.is(e, Door) && !Std.is(e, Switch)) {
        solid = false;
    } else {
        solid = map.hasColl(x, y);
    }
    if (solid) {
        ok = this.sightCheckCase(e.cx, e.cy, (null : Null<Int>));
    } else {
        if (null != null) {
            limit = cast(null, Int);
        }
        for (i in 0...limit) {
            if (map.collisions[i] != 0) {
                return false;
            }
        }
        var cb = (false ? this.isPositionEmptyWithoutOneWay : this.isPositionEmpty);
        var next: Int = error - width;
        error = next;
        if (next < 0) {
            return cb(x, y);
        }
    }"""
    original = [
        "InstanceClosure. r4. Entity.isPositionEmptyWithoutOneWay. r0",
        "Call1. r5. std.math_floor. r6",
        "Call1. r7. std.math_floor. r8",
    ]
    rebuilt = ["InstanceClosure. r4. Entity.isPositionEmpty. r0"]
    result = recover(source, original, rebuilt, "")
    assert "if (rtLimit0 != null)" in result
    assert "rtFlag0 ? this.isPositionEmptyWithoutOneWay" in result
    assert "error -= width;\n        if (error < 0)" in result
    escaping = source.replace("return cb(x, y);", "return cb(x, next);")
    assert "error = next;" in recover(escaping, original, rebuilt, "")
    assert recover(source, original[:-1], rebuilt, "") == source
