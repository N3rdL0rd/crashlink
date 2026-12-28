from crashlink.pseudo.paired.collision_reads import recover


_HEADING = (
    "(target == null ? this.dir : ((this.cx + this.xr) * 24.0 > (target.cx + target.xr) * 24.0 ? -1 : 1))"
)
_EDGE_BLOCK = f"""    function move() {{
        var target: Entity = this.aTarget;
        var heading: Int = {_HEADING};
        var edge: Int;
        if (-heading == -1) {{
            edge = platform.left;
        }} else {{
            edge = platform.left + platform.wid - 1;
        }}
        driver.goto(edge, this.cy);
    }}"""
_TARGET = "GetThis. r2. 20\n"
_HEADING_OPS = "JNotNull. r2. 2\nGetThis. r7. 5\nJAlways. 1\nInt. r7. 1\n"
_EDGE_OPS = """Neg. r7. r7
Int. r8. 4294967295
JNotEq. r7. r8. 3
NullCheck. r3
Field. r7. r3. 1
JAlways. 6
NullCheck. r3
Field. r7. r3. 1
Field. r8. r3. 4
Add. r7. r7. r8
Int. r8. 1
Sub. r7. r7. r8
"""
_GOTO_OPS = "GetThis. r8. 27\nCallMethod. r9. 0. [4, 7, 8]"
_EARLY = _TARGET + "NullCheck. r4\n" + _HEADING_OPS + _EDGE_OPS + _GOTO_OPS
_LATE = _TARGET + _HEADING_OPS + _EDGE_OPS + "NullCheck. r4\n" + _GOTO_OPS


def test_restores_receiver_check_before_evaluating_platform_edge():
    actual = recover(_EDGE_BLOCK, _EARLY.splitlines(), _LATE.splitlines(), "")
    assert (
        actual
        == f"""    function move() {{
        var target: Entity = this.aTarget;
        driver.goto((-{_HEADING} == -1 ? platform.left : platform.left + platform.wid - 1), this.cy);
    }}"""
    )


def test_does_not_move_check_for_a_different_receiver():
    orig = _EARLY.replace("NullCheck. r4", "NullCheck. r5")
    assert recover(_EDGE_BLOCK, orig.splitlines(), _LATE.splitlines(), "") == _EDGE_BLOCK


def test_inlines_platform_edge_into_comparison_without_changing_its_polarity():
    src = _EDGE_BLOCK.replace("driver.goto(edge, this.cy);", "outside = cx != edge;")
    tail = "JNotEq. r6. r7. 2\nBool. r9. False"
    original = _EDGE_OPS + tail
    rebuilt = (
        _EDGE_OPS.replace("r8. 3\nNullCheck", "r8. 4\nNullCheck").replace(
            "JAlways. 6", "Mov. r10. r7\nJAlways. 7"
        )
        + "Mov. r10. r7\n"
        + tail.replace("r6. r7", "r6. r10")
    )
    assert (
        recover(src, original.splitlines(), rebuilt.splitlines(), "")
        == f"""    function move() {{
        var target: Entity = this.aTarget;
        outside = cx != (-{_HEADING} == -1 ? platform.left : platform.left + platform.wid - 1);
    }}"""
    )


def _color_example():
    source, expected, old, new = [], ["    var colorWeight: Float = 1.0;"], ["Float. r0. 1.0"], []
    for i, (channel, bits) in enumerate(zip("rgb", (" >>> 16", " >>> 8 & 255", " & 255")), 1):
        rounding = f"    color.{channel} = Std.int((value{i} > 0.0 ? value{i} + 0.5 : (value{i} < 0.0 ? value{i} - 0.5 : 0.0))) / 255.0;"
        source.extend(
            (
                f"    var c{i}: Float;",
                f"    c{i} = 66051{bits};",
                f"    var value{i}: Float;",
                f"    value{i} = c{i} + ((263430{bits}) - c{i}) * 1.0;",
                rounding,
            )
        )
        expected.extend(
            (
                f"    var c{i}: Float = ({{ var rgb1: UInt = 66051; rgb1{bits}; }} : UInt);",
                f"    var value{i}: Float = c{i} + (({{ var rgb2: UInt = 263430; rgb2{bits}; }} : UInt) - c{i}) * colorWeight;",
                rounding,
            )
        )
        for reg, color in ((3, 66051), (4, 263430)):
            old.append(f"Int. r1. {color}")
            if i < 3:
                old.extend((f"Int. r2. {(3 - i) * 8}", "UShr. r1. r1. r2"))
            if i > 1:
                old.extend(("Int. r2. 255", "And. r1. r1. r2"))
            old.append(f"ToUFloat. r{reg}. r1")
        old.extend(("Sub. r4. r4. r3", "Mul. r4. r4. r0", "Add. r5. r3. r4"))
        new.extend((f"Float. r3. {i}.0", f"Float. r4. {i + 3}.0", "Sub. r4. r4. r3", "Add. r5. r3. r4"))
    return "\n".join(source), "\n".join(expected), old, new


def test_recovers_unsigned_channels_without_changing_rounding():
    src, expected, old, new = _color_example()
    assert recover(src, old, new, "") == expected


def test_preserves_color_blend_without_unsigned_extraction_evidence():
    src, _, old, new = _color_example()
    old = [op.replace("ToUFloat.", "ToSFloat.") for op in old]
    assert recover(src, old, new, "") == src
