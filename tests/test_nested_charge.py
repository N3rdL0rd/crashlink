"""Tests of the source-assisted nested callback pass without game sources."""

import pytest

from crashlink.pseudo import roundtrip as rt


def test_coordinate_cells_and_shadowed_input():
    cells = "".join(
        f"    var {name}: Array<Float> = [0.0];\n"
        f"    var x{i}: Array<Float> = {name};\n"
        f"    x{i}[0] = {i}.0;\n"
        f"    function(destX: Dynamic): Void {{ this.x = cast(destX, Float); }}\n"
        for i, name in enumerate(("destX", "destY", "peakY"))
    )
    cells += """    var landCY: Array<Int> = [bottom];
    var a: Array<Int> = landCY;
    a[0] = y;
    var b: Array<Int>;
    b = landCY;
    b[0] = z;
    read(destX[0], destY[0], peakY[0], landCY[0]);"""
    out = rt._charge_cells(cells)
    assert out.count("function(rtValue: Dynamic)") == 3
    assert "var landCY: Int = bottom;" in out
    assert "landCY = z;" in out
    assert "read(destX, destY, peakY, landCY);" in out
    for escape in (
        "log(landCY);",
        "read(peakY[1]);",
        "log(destX);",
        "send(b);",
        "send(x0);",
    ):
        with pytest.raises(ValueError):
            rt._charge_cells(cells + "\n    " + escape)


def test_partial_helper_unchanged():
    s = (
        "var peakY: Array<Float> = [0.0];\n"
        "skill.dynOnTouchEntity = () -> "
        "__anon_32(__ClosureCtx_5.Ctx(this, destX, destY, peakY, info, atk));"
    )
    module = "    public var tweens: Array<Tween>;\n"
    assert rt.nested_charge(s, module) == s
    for body in ("run();", "var rtSpot = 1;", "run(__param);"):
        helper = (
            "    public static function __anon_32(c: __ClosureCtx_5): Void {\n        " + body + "\n    }"
        )
        assert rt.nested_charge(s, module + helper) == s


def test_ordered_loads():
    body = "    var a: Point = this;\n    var x: Float = a.cx;\n    var y: Float = x + a.xr;"
    assert rt._charge_reads(body, "y * 2") == "(this.cx + this.xr) * 2"
    for unsafe in ("a.run()", "a.cx++", "a.unknown", "a = b"):
        with pytest.raises(ValueError):
            rt._charge_reads(body + "\n    var z: Float = " + unsafe + ";", "y")


def test_duplicate_site_rejected():
    with pytest.raises(ValueError):
        rt._charge_sub("a a", "a", "b")
