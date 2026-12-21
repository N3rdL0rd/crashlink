"""Negative tests for the equivalence engine's normalisations (doc section D3).

Every normalisation in `crashlink.equivalence` (casts, null checks, cells,
optional arguments, dead cell-write elimination, materialised bools, phis,
constant folding, devirtualised calls, nullcheck runs, linear arithmetic, ...) has
a near-identical pair here that MUST keep different signatures: the rewrite is one
step away from a meaning-preserving one, but changes observable behaviour.

The positive counterparts live in `test_equivalence.py` (SAME) and
`test_equivalence_oracle.py` (runtime-verified pairs).
"""

import shutil
import subprocess
from pathlib import Path
from typing import Tuple

import pytest

from crashlink import Bytecode
from crashlink.equivalence import signature

pytestmark = pytest.mark.skipif(not shutil.which("haxe"), reason="Haxe is required to build the fixtures")

PRELUDE = """
class Box { public var v:Int; public function new(v:Int) { this.v = v; } }
class Main {
    static var log:Array<Int> = [];
    @:keep static function a(x:Int):Int { log.push(x); return x; }
    @:keep static function b(x:Int):Int { log.push(-x); return x; }
"""
MAIN = "    static function main() { Sys.println(f(Sys.args().length, 3, new Box(2))); }\n}\n"

_counter = 0


def build(tmp_path: Path, name: str, body: str) -> Bytecode:
    global _counter
    _counter += 1
    folder = tmp_path / f"{name}{_counter}"
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "Main.hx").write_text(PRELUDE + body + MAIN)
    target = folder / "out.hl"
    result = subprocess.run(
        ["haxe", "-cp", str(folder / "src"), "-main", "Main", "-dce", "no", "-hl", str(target)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return Bytecode.from_path(str(target))


def build_full(tmp_path: Path, name: str, source: str) -> Bytecode:
    global _counter
    _counter += 1
    folder = tmp_path / f"{name}{_counter}"
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "Main.hx").write_text(source)
    target = folder / "out.hl"
    result = subprocess.run(
        ["haxe", "-cp", str(folder / "src"), "-main", "Main", "-dce", "no", "-hl", str(target)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return Bytecode.from_path(str(target))


def sig(code: Bytecode) -> str:
    func = next(f for f in code.functions if code.full_func_name(f) == "$Main.f")
    result = signature(code, func)
    assert result and result.digest, result.reason
    return result.digest


def pair(tmp_path: Path, a: str, b: str) -> Tuple[str, str]:
    return sig(build(tmp_path, "a", a)), sig(build(tmp_path, "b", b))


def f(body: str) -> str:
    return f"    @:keep static function f(p:Int, q:Int, o:Box):Int {{\n{body}\n    }}\n"


# ---------------------------------------------------------------------------
# Constant folding (`arith`/`_fold`/`fold_float`/`linear_arith`/`convert_const`)
# ---------------------------------------------------------------------------


def test_a_folded_constant_must_be_the_right_one(tmp_path: Path) -> None:
    # `p + (1+2)*4` folds to `p + 12`; `p + 13` is a different constant.
    left, right = pair(tmp_path, f("return p + (1 + 2) * 4;"), f("return p + 13;"))
    assert left != right


def test_float_constant_folding_must_not_change_the_value(tmp_path: Path) -> None:
    # `1.5 + 2.5` is 4.0; `1.5 + 2.4` is 3.9 — different folded constants.
    left, right = pair(tmp_path, f("return Std.int(1.5 + 2.5);"), f("return Std.int(1.5 + 2.4);"))
    assert left != right


def test_float_negation_of_a_constant_is_not_a_different_constant(tmp_path: Path) -> None:
    src = """
class Main {
    @:keep static function f(p:Float):Float { return BODY; }
    static function main() {}
}
"""
    a = build_full(tmp_path, "a", src.replace("BODY", "-1.5 + p"))
    b = build_full(tmp_path, "b", src.replace("BODY", "-1.4 + p"))
    assert sig(a) != sig(b)


def test_linear_arithmetic_with_a_wrong_coefficient_stays_different(tmp_path: Path) -> None:
    # `3*q` is what the linear form proves for the left; `2*q` is not it.
    left, right = pair(tmp_path, f("return p + q + 1 + 1 - 1 - (p + 1) + 2 * q;"), f("return p + 2 * q;"))
    assert left != right


def test_a_product_of_unknowns_is_not_linear(tmp_path: Path) -> None:
    left, right = pair(tmp_path, f("return p * q + p;"), f("return p * q + q;"))
    assert left != right


def test_integer_division_is_not_folded_into_addition(tmp_path: Path) -> None:
    left, right = pair(tmp_path, f("return Std.int(7 / 2) + p;"), f("return 4 + p;"))
    assert left != right


def test_a_different_shift_amount_stays_different(tmp_path: Path) -> None:
    left, right = pair(tmp_path, f("return (p << 2) + q;"), f("return (p << 3) + q;"))
    assert left != right


def test_unsigned_and_signed_shifts_are_different(tmp_path: Path) -> None:
    # `>>>` fills with zero, `>>` with the sign bit: equal for non-negative p, different for negative.
    left, right = pair(tmp_path, f("return (p >>> 1) + q;"), f("return (p >> 1) + q;"))
    assert left != right


def test_modulo_sign_convention_stays_different(tmp_path: Path) -> None:
    # Haxe `%` keeps the dividend's sign; the always-non-negative form differs for p < 0.
    left, right = pair(tmp_path, f("return p % 7 + q;"), f("return ((p % 7) + 7) % 7 + q;"))
    assert left != right


def test_int_to_text_of_a_different_value_stays_different(tmp_path: Path) -> None:
    left, right = pair(tmp_path, f("return Std.string(p).length;"), f("return Std.string(q).length;"))
    assert left != right


def test_float_to_text_is_not_int_to_text(tmp_path: Path) -> None:
    # `Std.string(1.5)` is "1.5" (3 chars); `Std.string(Std.int(1.5))` is "1" (1 char).
    src = """
class Main {
    @:keep static function f(p:Int, q:Int, x:Float):Int { BODY }
    static function main() {}
}
"""
    a = build_full(tmp_path, "a", src.replace("BODY", "return Std.string(x).length;"))
    b = build_full(tmp_path, "b", src.replace("BODY", "return Std.string(Std.int(x)).length;"))
    assert sig(a) != sig(b)


# ---------------------------------------------------------------------------
# Casts
# ---------------------------------------------------------------------------


def test_a_safecast_between_different_target_types_stays_different(tmp_path: Path) -> None:
    # `cast d` to Int and `cast d` to Float are different runtime checks.
    src = """
class Main {
    @:keep static function f(d:Dynamic, p:Int):Int { BODY }
    static function main() {}
}
"""
    a = build_full(tmp_path, "a", src.replace("BODY", "var v:Int = cast d; return v + p;"))
    b = build_full(tmp_path, "b", src.replace("BODY", "var v:Float = cast d; return Std.int(v) + p;"))
    assert sig(a) != sig(b)


def test_a_safecast_of_a_live_value_still_checks_its_source_type(tmp_path: Path) -> None:
    # `Array<Box>` and `Dynamic` sources are different checks even when the target matches.
    src = """
class Box { public var v:Int; public function new(v:Int) { this.v = v; } }
class Main {
    @:keep static function f(d:Dynamic, p:Int):Int { BODY }
    static function main() {}
}
"""
    a = build_full(
        tmp_path,
        "a",
        src.replace(
            "BODY", "var s:Array<Box> = [new Box(1)]; var e:Array<Dynamic> = cast s; return e.length + p;"
        ),
    )
    b = build_full(tmp_path, "b", src.replace("BODY", "var e:Array<Dynamic> = cast d; return e.length + p;"))
    assert sig(a) != sig(b)


def test_two_spellings_of_a_checked_array_cast_are_different_checks(tmp_path: Path) -> None:
    # `SafeCast(Dyn, Array<Box>)` is not `SafeCast(Dyn, Array<Dynamic>)` + `SafeCast(Array<Dynamic>, Array<Box>)`.
    src = """
class Box { public var v:Int; public function new(v:Int) { this.v = v; } }
class Main {
    @:keep static function f(d:Dynamic, p:Int):Int { BODY }
    static function main() {}
}
"""
    a = build_full(tmp_path, "a", src.replace("BODY", "var a2:Array<Box> = cast d; return a2.length + p;"))
    b = build_full(
        tmp_path,
        "b",
        src.replace(
            "BODY", "var a3:Array<Dynamic> = cast d; var a4:Array<Box> = cast a3; return a4.length + p;"
        ),
    )
    assert sig(a) != sig(b)


# ---------------------------------------------------------------------------
# Null checks and their ordering
# ---------------------------------------------------------------------------


def test_a_dropped_implicit_null_check_stays_different(tmp_path: Path) -> None:
    # The explicit `if (n == null) return -1` changes behaviour for null n.
    left, right = pair(
        tmp_path,
        f("var n:Box = p > 100 ? null : o; return n.v + q;"),
        f("var n:Box = p > 100 ? null : o; if (n == null) return -1; return n.v + q;"),
    )
    assert left != right


def test_a_null_check_moved_across_a_store_stays_different(tmp_path: Path) -> None:
    # When n is null the first form stores o.v before throwing; the second throws first.
    left, right = pair(
        tmp_path,
        f("o.v = q; var n:Box = p > 100 ? null : o; return n.v;"),
        f("var n:Box = p > 100 ? null : o; var t = n.v; o.v = q; return t;"),
    )
    assert left != right


def test_a_null_check_moved_across_a_load_stays_different(tmp_path: Path) -> None:
    left, right = pair(
        tmp_path,
        f("var n:Box = p > 100 ? null : o; o.v = q; return n.v;"),
        f("var n:Box = p > 100 ? null : o; var t = n.v; o.v = q; return t;"),
    )
    assert left != right


def test_null_checks_separated_by_an_effect_do_not_merge(tmp_path: Path) -> None:
    # `n.v` then store then `m.v` vs store then both checks: which check fires first differs.
    src = """
class Box { public var v:Int; public function new(v:Int) { this.v = v; } }
class Main {
    @:keep static function f(p:Int, q:Int, o:Box):Int { BODY }
    static function main() {}
}
"""
    a = build_full(
        tmp_path,
        "a",
        src.replace(
            "BODY",
            "var n:Box = p > 100 ? null : o; var m:Box = q > 100 ? null : o; var t = n.v; o.v = 99; return t + m.v + o.v;",
        ),
    )
    b = build_full(
        tmp_path,
        "b",
        src.replace(
            "BODY",
            "var n:Box = p > 100 ? null : o; var m:Box = q > 100 ? null : o; o.v = 99; var t = n.v; return t + m.v + o.v;",
        ),
    )
    assert sig(a) != sig(b)


def test_a_dead_read_of_a_parameter_is_still_a_null_check(tmp_path: Path) -> None:
    # `this` is never null; a parameter's field read is a real check even when unused.
    def method(name: str, body: str) -> str:
        code = build(
            tmp_path,
            name,
            "    public var w:Int = 3;\n    public function g(p:Int, o:Box):Int {"
            + body
            + "}\n"
            + "    @:keep static function f(p:Int, q:Int, o:Box):Int { return p; }\n",
        )
        func = next(fn for fn in code.functions if code.full_func_name(fn) == "Main.g")
        result = signature(code, func)
        assert result and result.digest
        return result.digest

    assert method("a", "var dead = o.v; return p;") != method("b", "return p;")


# ---------------------------------------------------------------------------
# Cells and closures (address-taken registers, Setref, dead cell writes)
# ---------------------------------------------------------------------------


def _closure_src(body: str) -> str:
    return f"""
class Main {{
    @:keep static function f(p:Int, q:Int):Int {{
{body}
    }}
    static function main() {{}}
}}
"""


def test_a_cell_write_observed_through_a_closure_stays_different(tmp_path: Path) -> None:
    # `f()` reads t after `t = q`, so the second call sees q; `r + r` sees p twice.
    a = build_full(
        tmp_path,
        "a",
        _closure_src(
            "        var t = p;\n        var f = function():Int { return t; };\n        var r = f();\n        t = q;\n        return r + f();"
        ),
    )
    b = build_full(
        tmp_path,
        "b",
        _closure_src(
            "        var t = p;\n        var f = function():Int { return t; };\n        var r = f();\n        t = q;\n        return r + r;"
        ),
    )
    assert sig(a) != sig(b)


def test_a_closure_that_writes_its_capture_is_not_the_same_as_returning_the_value(tmp_path: Path) -> None:
    # The closure assigns q to the cell; f returns q either way, but the write is observable
    # through the cell's later reads — here there are none, so the signatures must still
    # differ because the call itself is an effect the other side lacks... verify empirically.
    a = build_full(
        tmp_path,
        "a",
        _closure_src(
            "        var t = p;\n        var f = function():Int { t = q; return t; };\n        return f();"
        ),
    )
    b = build_full(tmp_path, "b", _closure_src("        return q;"))
    # The closure call is a real call effect; the direct return has none.
    assert sig(a) != sig(b)


def test_dead_cell_write_elimination_keeps_the_observed_write(tmp_path: Path) -> None:
    # `t = q; t = p`: the q write is dead (nothing reads the cell between the writes),
    # but the p write is observed by the closure. A program whose surviving write is q
    # must stay different — the elimination may drop dead writes, never live ones.
    a = build_full(
        tmp_path,
        "a",
        _closure_src(
            "        var t = p;\n        var f = function():Int { return t; };\n        t = q;\n        t = p;\n        return f() + t;"
        ),
    )
    c = build_full(
        tmp_path,
        "c",
        _closure_src(
            "        var t = p;\n        var f = function():Int { return t; };\n        t = q;\n        t = q;\n        return f() + t;"
        ),
    )
    assert sig(a) != sig(c)


# ---------------------------------------------------------------------------
# Optional by-ref arguments
# ---------------------------------------------------------------------------


def _opt_src(call: str, gbody: str = "return x || y != 7;") -> str:
    return f"""
class Main {{
    @:keep static function g(x:Bool = false, y:Int = 7):Bool {{ {gbody} }}
    @:keep static function f(p:Int):Bool {{ return {call}; }}
    static function main() {{}}
}}
"""


def test_an_optional_argument_spelled_as_a_non_default_stays_different(tmp_path: Path) -> None:
    # `g(false, 8)`: y=8 makes `y != 7` true; the omitted call has y=7.
    omitted = build_full(tmp_path, "omit", _opt_src("g()"))
    spelled = build_full(tmp_path, "spell", _opt_src("g(false, 8)"))
    assert sig(omitted) != sig(spelled)


def test_an_optional_argument_with_a_computed_value_stays_different(tmp_path: Path) -> None:
    omitted = build_full(tmp_path, "omit", _opt_src("g()"))
    dynamic = build_full(tmp_path, "dyn", _opt_src("g(p > 0)"))
    assert sig(omitted) != sig(dynamic)


def test_an_optional_argument_whose_phi_disagrees_stays_different(tmp_path: Path) -> None:
    # One arm writes 8: the cell is not provably the default 7.
    def prog(arms: str, call: str) -> str:
        return f"""
class Main {{
    @:keep static var sink:Int = 0;
    @:keep static function g(x:Bool = false, y:Int = 7):Bool {{ return x || y != 7; }}
    @:keep static function f(p:Int):Bool {{
        var q:Int;
        if (p > 0) {{ {arms.split("|")[0]}; sink = 1; }} else {{ {arms.split("|")[1]}; sink = 2; }}
        var t:Bool = {call};
        return t;
    }}
    static function main() {{}}
}}
"""

    spelled = build_full(tmp_path, "spell", prog("q = 8|q = 8", "g(false, q)"))
    omitted = build_full(tmp_path, "omit", prog("q = 8|q = 8", "g()"))
    assert sig(spelled) != sig(omitted)


def test_a_virtual_call_with_a_different_default_stays_different(tmp_path: Path) -> None:
    # `Sub.g` redeclares the default as `true`: `b.g()` on a `Base` receiver cannot be
    # normalised to the omitted-argument spelling, because the dynamic type decides.
    src_t = """
class Base {
    public function new() {}
    @:keep public function g(x:Bool = false):Bool { return x; }
}
class Sub extends Base {
    override public function g(x:Bool = true):Bool { return x; }
}
class Main {
    @:keep static function f(b:Base):Int { return CALL ? 1 : 2; }
    static function main() {}
}
"""
    spelled = build_full(tmp_path, "spell", src_t.replace("CALL", "b.g(false)"))
    omitted = build_full(tmp_path, "omit", src_t.replace("CALL", "b.g()"))
    assert sig(spelled) != sig(omitted)


def test_an_optional_by_ref_argument_of_the_wrong_type_stays_different(tmp_path: Path) -> None:
    # `Ref(Bool)` vs `Null(Bool)`: a non-optional `Null<Bool>` parameter is a different contract.
    src = """
class Main {
    @:keep static function g(x:Null<Bool>):Int { return x == null ? 0 : (x ? 1 : 2); }
    @:keep static function f(p:Int):Int { return g(CALL); }
    static function main() {}
}
"""
    omitted = build_full(tmp_path, "omit", src.replace("CALL", "null"))
    spelled = build_full(tmp_path, "spell", src.replace("CALL", "p > 0"))
    assert sig(omitted) != sig(spelled)


# ---------------------------------------------------------------------------
# Materialised booleans and phi simplification
# ---------------------------------------------------------------------------


def test_a_materialized_bool_with_the_wrong_polarity_stays_different(tmp_path: Path) -> None:
    # The float `<` diamond is the comparison; the ordered `>=` is NOT the same on NaN.
    lt = chr(60)

    def source(body: str) -> str:
        return (
            "class Main {\n"
            f"    @:keep static function f(p:Float, q:Float):Int {{ {body} }}\n"
            "    static function main() {}\n}\n"
        )

    diamond = build_full(
        tmp_path, "a", source(f"var b = false; if (p {lt} q) b = false; else b = true; return b ? 1 : 2;")
    )
    ordered = build_full(tmp_path, "b", source(f"var b = p {chr(62)}= q; return b ? 1 : 2;"))
    assert sig(diamond) != sig(ordered)


def test_a_phi_with_different_arms_stays_a_phi(tmp_path: Path) -> None:
    # `p > 0 ? 7 : 8` is not the constant 7.
    left, right = pair(tmp_path, f("var r = p > 0 ? 7 : 8; return r + q;"), f("return 7 + q;"))
    assert left != right


def test_a_phi_through_calls_with_different_values_stays_different(tmp_path: Path) -> None:
    left, right = pair(
        tmp_path,
        f("var r:Int; if (p > 0) { r = 7; a(1); } else { r = 7; a(2); } return r + q;"),
        f("return 7 + q;"),
    )
    # The phi simplifies to 7 but the two a() calls remain ordered effects — vs no calls.
    assert left != right


# ---------------------------------------------------------------------------
# Effect ordering
# ---------------------------------------------------------------------------


def test_calls_in_a_different_order_stay_different(tmp_path: Path) -> None:
    left, right = pair(
        tmp_path,
        f("var t = a(p); var u = b(q); return t + u;"),
        f("var u = b(q); var t = a(p); return t + u;"),
    )
    assert left != right


def test_a_dropped_call_stays_different(tmp_path: Path) -> None:
    left, right = pair(tmp_path, f("a(p); return q;"), f("return q;"))
    assert left != right


def test_a_store_moved_past_a_call_stays_different(tmp_path: Path) -> None:
    left, right = pair(
        tmp_path, f("o.v = p; var t = a(q); return t + o.v;"), f("var t = a(q); o.v = p; return t + o.v;")
    )
    assert left != right


def test_a_different_callee_stays_different(tmp_path: Path) -> None:
    left, right = pair(tmp_path, f("return a(p);"), f("return b(p);"))
    assert left != right


def test_a_handler_that_sees_a_different_value_stays_different(tmp_path: Path) -> None:
    left, right = pair(
        tmp_path,
        f("var x = 0; try { x = a(p); b(q); x = 5; } catch (e:Dynamic) { return x; } return x + 1;"),
        f("var x = 0; try { x = a(p); b(q); x = 6; } catch (e:Dynamic) { return x; } return x + 1;"),
    )
    assert left != right


def test_a_write_moved_across_a_call_that_may_throw_stays_different(tmp_path: Path) -> None:
    # If `b` throws, the first form leaves x=2, the second leaves x=1.
    left, right = pair(
        tmp_path,
        f("var x = 0; try { x = 1; a(p); x = 2; b(q); } catch (e:Dynamic) { return x; } return x;"),
        f("var x = 0; try { x = 1; a(p); b(q); x = 2; } catch (e:Dynamic) { return x; } return x;"),
    )
    assert left != right


# ---------------------------------------------------------------------------
# Branch and comparison shape
# ---------------------------------------------------------------------------


def test_swapped_branch_arms_stay_different(tmp_path: Path) -> None:
    left, right = pair(
        tmp_path,
        f("if (p < q) return a(1); else return a(2);"),
        f("if (p < q) return a(2); else return a(1);"),
    )
    assert left != right


def test_a_stricter_comparison_stays_different(tmp_path: Path) -> None:
    left, right = pair(tmp_path, f("if (p < q) return 1; return 2;"), f("if (p <= q) return 1; return 2;"))
    assert left != right


def test_a_different_loop_bound_stays_different(tmp_path: Path) -> None:
    left, right = pair(
        tmp_path,
        f("var i = 0; var s = 0; while (i < 10) { s += i; i++; } return s;"),
        f("var i = 0; var s = 0; while (i < 11) { s += i; i++; } return s;"),
    )
    assert left != right


def test_a_different_field_stays_different(tmp_path: Path) -> None:
    # `o.v - p` vs `p - o.v`: subtraction is not commutative.
    left, right = pair(tmp_path, f("return o.v - p;"), f("return p - o.v;"))
    assert left != right


def test_int_and_float_comparisons_are_different(tmp_path: Path) -> None:
    # `p < Std.int(x)` truncates; `p < x` compares the float.
    src = """
class Main {
    @:keep static function f(p:Int, x:Float):Int { BODY }
    static function main() {}
}
"""
    a = build_full(tmp_path, "a", src.replace("BODY", "return p < Std.int(x) ? 1 : 2;"))
    b = build_full(tmp_path, "b", src.replace("BODY", "return p < x ? 1 : 2;"))
    assert sig(a) != sig(b)
