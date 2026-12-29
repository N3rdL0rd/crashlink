"""Folding expanded cooldown setters and seeded range rolls back into calls."""

import textwrap

from crashlink.pseudo.paired.range_calls import fold, recover


def _source(body):
    return "function f(): Void {\n" + textwrap.indent(textwrap.dedent(body).strip("\n"), "    ") + "\n}"


def _roll(array, extra=""):
    return f"""
if ({array}.length == 1) {{
    if (Cdb.NO_RANDOM) {{
        r = {array}[0];
    }} else {{
        var base: Float = {array}[0];
        var k: Float = 0.9 + Math.random() * 0.2;
        var x: Float = base * k;
        r = (Type.typeof({array}[0]) == Type.ValueType.TInt ? Std.int(x + 0.5) : x);{extra}
    }}
}} else {{
    var omitted: Null<Int> = null;
    if (omitted == null) {{
        var low: Float = {array}[0];
        r = low + Math.random() * ({array}[1] - low);
    }} else {{
        var seeded: Float = (null.seed * 16807.0) % 2147483647.0;
        null.seed = seeded;
        r = seeded;
    }}
}}
""".strip("\n")


def test_array_roll_is_one_call():
    src = _source("var a: Array<Float> = [25.0];\n" + _roll("a"))
    assert fold(src) == _source("r = Cdb.rollRange([25.0]);")


def test_roll_with_another_effect_is_kept():
    src = _source(_roll("a", extra="\n        this.count();"))
    assert fold(src) == src


def _conversion(last):
    arm = textwrap.indent(_roll("arr"), "            ")
    return f"""
var r: Float;
if (v == null) {{
    r = 0.0;
}} else {{
    switch (Type.typeof(v)) {{
        case TInt, TFloat:
            r = cast(v, Float);
        case TBool:
            r = (cast(v, Bool) == true ? 1.0 : 0.0);
        case TClass(Array):
            var arr: Array<Float> = cast v;
{arm}
        case TClass(String):
            r = cast(Std.parseInt("0x" + (v == null ? null : Std.string(v)).substr(1, 999)), Int);
        default:
            r = {last};
    }}
}}
use(r);
"""


def test_dynamic_conversion_is_one_call():
    assert fold(_source(_conversion("0.0"))) == _source("var r: Float = Cdb.toFloat(v);\nuse(r);")


def test_dynamic_conversion_with_another_default_keeps_its_switch():
    result = fold(_source(_conversion("fallback")))
    assert "switch (Type.typeof(v))" in result
    assert "Cdb.toFloat" not in result
    assert "r = Cdb.rollTier(arr);" in result


def test_recover_needs_a_differing_build():
    src = _source(_roll("a"))
    ops = ["Ret. r0"]
    assert recover(src, ops, ops, "") == src
    assert recover(src, ops, ["Ret. r1"], "") != src


def test_captured_null_generator_stays_an_argument():
    roll = textwrap.indent(_roll("a").replace("omitted == null", "gen == null"), "    ").replace(
        "    var omitted: Null<Int> = null;\n", ""
    )
    src = _source(f"var gen: libs.Rand = null;\nvar cb = function(): Void {{\n{roll}\n}};")
    assert fold(src) == _source(
        "var gen: libs.Rand = null;\nvar cb = function(): Void {\n    r = Cdb.rollRange(a, gen);\n};"
    )


_DRAW = """
var v: Float = this.rng.seed;
v = this.rng.seed * 16807.0;
v %= 2147483647.0;
this.rng.seed = v;
var i: Int = Std.int(v);
k = 1073741823;
var j: Int = i & k;
var n: Int = len - 1;
var out: Int = j % n;
use(out);
"""


def test_draw_split_over_registers_is_one_call():
    assert fold(_source(_DRAW)) == _source(
        "var n: Int = len - 1;\nk = 1073741823;\nvar out: Int = this.rng.random(n);\nuse(out);".replace(
            "k = 1073741823;\n", ""
        )
    )


def test_draw_read_again_is_kept():
    src = _source(_DRAW + "use(i);")
    assert "16807.0" in fold(src)


def test_draw_in_a_condition():
    src = _source(
        """
var v: Float = (r.seed * 16807.0) % 2147483647.0;
r.seed = v;
if (((Std.int(v) & 1073741823) : Int) % 100 < 75) {
    use();
}
"""
    )
    assert fold(src) == _source("if (r.random(100) < 75) {\n    use();\n}")


def _flagged(mean="(a[0] + a[1]) * 0.5"):
    return (
        _roll("a")
        .replace("if (Cdb.NO_RANDOM) {", "if (det || Cdb.NO_RANDOM) {")
        .replace(
            "} else {\n    var omitted", "} else if (det) {\n    r = " + mean + ";\n} else {\n    var omitted"
        )
    )


def test_flagged_roll_keeps_its_flag():
    src = _source(
        "var det: Bool = this.det;\n" + _roll("a").replace("(Cdb.NO_RANDOM)", "(det || Cdb.NO_RANDOM)")
    )
    assert fold(src) == _source("var det: Bool = this.det;\nr = Cdb.rollTier(a, null, det);")


def test_roll_with_another_flag_test_is_kept():
    src = _source(_roll("a").replace("(Cdb.NO_RANDOM)", "(det && Cdb.NO_RANDOM)"))
    assert fold(src) == src


def test_length_held_in_a_register():
    src = _source("n = a.length;\n" + _roll("a").replace("a.length == 1", "n == 1"))
    assert fold(src) == _source("r = Cdb.rollRange(a);")


def test_length_read_again_is_kept():
    src = _source("n = a.length;\n" + _roll("a").replace("a.length == 1", "n == 1") + "\nuse(n);")
    assert fold(src) == src


_MEAN = "var x: Float = (a.length == 1 ? a[0] : (a[0] + a[1]) * {half});\nr = x;"


def test_average_is_a_deterministic_roll():
    assert fold(_source(_MEAN.format(half="0.5"))) == _source("r = Cdb.averageRange(a);")


def test_other_weighting_is_kept():
    src = _source(_MEAN.format(half="0.25"))
    assert fold(src) == src


def _branches(second):
    return f"""
if (a.length == 1) {{
    r = a[0];
}} else {{
    var x: Float;
    x = a[0];
    var k: Float = {second};
    var y: Float;
    y = x + k;
    k = 0.5;
    r = y * k;
}}
"""


def test_average_over_registers_is_a_deterministic_roll():
    assert fold(_source(_branches("a[1]"))) == _source("r = Cdb.averageRange(a);")


def test_sum_with_another_element_is_kept():
    src = _source(_branches("a[2]"))
    assert fold(src) == src


def _nested(fallback):
    arm = textwrap.indent(_roll("arr"), "                ")
    return f"""
var r: Float;
if (v == null) {{
    r = 0.0;
}} else {{
    switch (Type.typeof(v)) {{
        case TInt, TFloat:
            r = cast(v, Float);
        case TBool:
            r = (cast(v, Bool) == true ? 1.0 : 0.0);
        case TClass(c):
            if (c != hl.types.ArrayBase) {{
                if (c != String) {{
                    r = {fallback};
                }} else {{
                    var s: String = (v == null ? null : Std.string(v));
                    r = cast(Std.parseInt("0x" + s.substr(1, 999)), Int);
                }}
            }} else {{
                var arr: Array<Float>;
                arr = v;
{arm}
            }}
        default:
            r = 0.0;
    }}
}}
use(r);
"""


def test_conversion_with_nested_class_tests():
    assert fold(_source(_nested("0.0"))) == _source("var r: Float = Cdb.toFloat(v);\nuse(r);")


def test_nested_class_tests_with_another_value_are_kept():
    assert "switch (Type.typeof(v))" in fold(_source(_nested("fallback")))


def test_conversion_averaging_its_range():
    src = _source(_conversion("0.0").replace(textwrap.indent(_roll("arr"), "            "), _MEAN_ARM))
    assert fold(src) == _source("var r: Float = Cdb.averageFloat(v);\nuse(r);")


def test_averaging_conversion_with_another_default_keeps_its_switch():
    src = _source(_conversion("fallback").replace(textwrap.indent(_roll("arr"), "            "), _MEAN_ARM))
    assert "switch (Type.typeof(v))" in fold(src)


_MEAN_ARM = "            r = (arr.length == 1 ? arr[0] : (arr[0] + arr[1]) * 0.5);"
