import re
from textwrap import dedent

from crashlink.pseudo.paired.channel_inputs import recover


SHIFTS = (" >>> 16", " >>> 8 & 255", " & 255")


def bits(source, shift, mask):
    code = []
    if shift:
        code += [f"Int. r21. {shift}", f"UShr. r20. {source}. r21"]
        source = "r20"
    if mask:
        code += ["Int. r21. 255", f"And. r20. {source}. r21"]
    return code


def mix_ops(left="16777215", folded=False):
    code = [] if folded else ["Float. r9. 1.0"]
    for shift, mask in ((16, False), (8, True), (0, True)):
        if folded:
            code.append("Float. r10. 255.0")
        else:
            code += [f"Int. r19. {left}", *bits("r19", shift, mask), "ToUFloat. r10. r20"]
        code += bits("r1", shift, mask)
        code += ["ToUFloat. r11. r20", "Sub. r11. r11. r10"]
        if not folded:
            code.append("Mul. r11. r11. r9")
        code.append("Add. r12. r10. r11")
    return code


def method(left="16777215", split=True):
    lines = ["function recolor(color: Int, pixel: Pixel): Void {"]
    for c, shift in zip("rgb", SHIFTS):
        base, delta, value = f"{c}Base", f"{c}Delta", f"{c}Value"
        lines.append(f"    var {base}: Float = {left}{shift};")
        mix = f"((color{shift}) - {base}) * 1.0"
        if split:
            lines.extend((f"    var {delta}: Float = {mix};", f"    var {value}: Float = {base} + {delta};"))
            condition = f"{base} + {delta}"
        else:
            lines.append(f"    var {value}: Float = {base} + {mix};")
            condition = value
        lines.append(
            f"    pixel.{c} = Std.int(({condition} > 0.0 ? {value} + 0.5 : "
            f"({value} < 0.0 ? {value} - 0.5 : 0.0))) / 255.0;"
        )
    return "\n".join([*lines, "}"])


def test_restores_unsigned_interpolation_and_reuses_split_rounding_result():
    src = method(left="64767")
    actual = recover(src, mix_ops(left="64767"), mix_ops(folded=True), "")
    actual = re.sub(r"\brtChannelWeight\d+\b", "weight", actual)
    expected = src.replace("    var rBase", "    var weight: Float = 1.0;\n    var rBase", 1)
    for ch, suffix in zip("rgb", SHIFTS):
        expected = expected.replace(f"64767{suffix}", f"(((64767 : UInt){suffix}) : UInt)")
        expected = expected.replace(f"(color{suffix})", f"((color{suffix}) : UInt)")
        expected = expected.replace(f"{ch}Base + {ch}Delta > 0.0", f"{ch}Value > 0.0")
    expected = expected.replace(" * 1.0;", " * weight;")
    assert actual == expected
    assert recover(expected, mix_ops(left="64767"), mix_ops(folded=True), "") == expected


def test_skips_mismatched_source_groups_or_disconnected_bytecode():
    src = method(split=False)
    rebuilt = mix_ops(folded=True)
    original = mix_ops()
    ambiguous = src.replace("color >>> 8", "other >>> 8")
    assert recover(ambiguous, original, rebuilt, "") == ambiguous
    duplicate = src[:-1] + src[src.index("\n") + 1 :]
    assert recover(duplicate, original, rebuilt, "") == duplicate
    disconnected = ["ToUFloat. r11. r30" if op == "ToUFloat. r11. r20" else op for op in original]
    assert recover(src, disconnected, rebuilt, "") == src


def test_preserves_unsigned_division_of_normalized_channels():
    src = dedent("""\
        function normalized(color: Int): Float {
            var r: Float = (color >>> 16 & 255) / (cast 255);
            var g: Float = (color >>> 8 & 255) / (cast 255);
            var b: Float = (color & 255) / (cast 255);
            return r + g + b;
        }""")
    original = []
    for shift in (16, 8, 0):
        original.extend(
            [
                *bits("r1", shift, True),
                "ToUFloat. r10. r20",
                "Int. r21. 255",
                "ToUFloat. r11. r21",
                "SDiv. r12. r10. r11",
            ]
        )
    rebuilt = [op.replace("ToUFloat", "ToSFloat") for op in original]
    expected = src
    for suffix in (" >>> 16 & 255", *SHIFTS[1:]):
        expected = expected.replace(
            f"(color{suffix}) / (cast 255)", f"((color{suffix}) : UInt) / (255 : UInt)"
        )
    assert recover(src, original, rebuilt, "") == expected
    assert recover(src, original, original, "") == src


_CLAMP = dedent("""\
    function pack(value: Float): Int {
        var out: Float;
        if (value < 0.0) {
            out = 0.0;
        } else {
            if (value > 1.0) {
                out = 1.0;
            } else {
                out = value;
            }
        }
        return Std.int(out * 255.0 + 0.499);
    }""")
_CLAMP_OPS = [
    "Float. r2. 0.0",
    "Float. r3. 1.0",
    "JNotLt. r1. r2. 2",
    "Mov. r4. r2",
    "JAlways. 4",
    "JNotLt. r3. r1. 2",
    "Mov. r4. r3",
    "JAlways. 1",
    "Mov. r4. r1",
    "Float. r5. 255.0",
    "Mul. r4. r4. r5",
    "Float. r5. 0.499",
    "Add. r4. r4. r5",
    "ToInt. r6. r4",
    "Ret. r6",
]


def test_stages_clamp_bounds_without_changing_unordered_branch():
    expected = _CLAMP.replace("0.0", "lower").replace("1.0", "upper")
    expected = expected.replace(
        "    if", "    var lower: Float = 0.0;\n    var upper: Float = 1.0;\n    if", 1
    )
    folded = [op for op in _CLAMP_OPS if op != "Float. r3. 1.0"]
    actual = recover(_CLAMP, _CLAMP_OPS, folded, "")
    actual = re.sub(r"\brtChannelMin\d+\b", "lower", actual)
    actual = re.sub(r"\brtChannelMax\d+\b", "upper", actual)
    assert actual == expected
    other = _CLAMP.replace("out = value;", "out = 0.5;")
    assert recover(other, _CLAMP_OPS, folded, "") == other


def test_preserves_shared_scale_only_for_matching_channel_flow():
    scale = "0.00392156862745098"
    src = dedent(f"""\
        function components(color: Int): Float {{
            var r: Float = (color >> 16 & 255) * {scale};
            var g: Float = (color >> 8 & 255) * {scale};
            var b: Float = (color & 255) * {scale};
            var a: Float = (color >>> 24) * {scale};
            return r + g + b + a;
        }}""")
    original = [f"Float. r2. {scale}"]
    for register, shift in zip(range(3, 7), (16, 8, 0, 24)):
        extraction = bits("r1", shift, shift != 24)
        if shift in (16, 8):
            extraction = [op.replace("UShr", "SShr") for op in extraction]
        original.extend([*extraction, f"ToSFloat. r{register}. r20", f"Mul. r{register}. r{register}. r2"])
    duplicated_scale = [*original[:7], f"Float. r7. {scale}", *original[7:]]
    duplicated_scale[-1] = "Mul. r6. r6. r7"
    expected = src.replace(f" * {scale};", " * factor;")
    expected = expected.replace("    var r:", f"    var factor: Float = {scale};\n    var r:", 1)
    actual = recover(src, original, duplicated_scale, "")
    assert re.sub(r"\brtChannelScale\d+\b", "factor", actual) == expected
    assert recover(
        src.replace("color >>> 24", "other >>> 24"), original, duplicated_scale, ""
    ) == src.replace("color >>> 24", "other >>> 24")
