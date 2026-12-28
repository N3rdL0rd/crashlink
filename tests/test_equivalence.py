"""`crashlink.equivalence`: equal signatures must mean equal behaviour.

Each case compiles two Haxe functions and compares their signatures. The pairs that must match
differ only in ways that cannot change behaviour (names, temporaries, constant folding, operand
order of commutative operators, branch layout). The pairs that must not match differ in behaviour,
including the subtle ways: a different call order, a dropped null check, a changed constant.
"""

import gc
import itertools
import shutil
import subprocess
import weakref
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


_counter = itertools.count()


def build(tmp_path: Path, name: str, body: str) -> Bytecode:
    folder = tmp_path / f"{name}{next(_counter)}"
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
    folder = tmp_path / f"{name}{next(_counter)}"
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


def sig_named(code: Bytecode, func_name: str) -> str:
    func = next(f for f in code.functions if code.full_func_name(f) == func_name)
    result = signature(code, func)
    assert result.digest is not None, result.reason
    return result.digest


def sig(code: Bytecode, strict: bool = True) -> str:
    func = next(f for f in code.functions if code.full_func_name(f) == "$Main.f")
    result = signature(code, func, strict=strict)
    assert result, result.reason
    assert result.digest is not None
    return result.digest


def test_signing_an_image_does_not_keep_it_alive(tmp_path: Path) -> None:
    # A signer holds its image: a registry of signers keyed on the image kept every image ever signed
    # alive, so a process scoring many builds grew by one whole image each.
    code = build(tmp_path, "freed", f("return p + q;"))
    sig(code)
    sig(code, strict=False)
    alive = weakref.ref(code)
    del code
    gc.collect()
    assert alive() is None


def pair(tmp_path: Path, a: str, b: str, strict: bool = True) -> Tuple[str, str]:
    return sig(build(tmp_path, "a", a), strict), sig(build(tmp_path, "b", b), strict)


def f(body: str) -> str:
    return f"    @:keep static function f(p:Int, q:Int, o:Box):Int {{\n{body}\n    }}\n"


SAME = [
    (
        "names and temporaries",
        "var t = p + q; var u = t * 2; return u - p;",
        "var first = p + q; var second = first * 2; var r = second; return r - p;",
    ),
    ("constant folding", "return p + (1 + 2) * 4;", "return p + 12;"),
    ("commutative operands", "return (p + q) * (q + p) ^ (p & q);", "return (q & p) ^ (p + q) * (p + q);"),
    (
        "independent pure order",
        "var x = p * 3; var y = q * 5; return y - x;",
        "var y = q * 5; var x = p * 3; return y - x;",
    ),
    (
        "branch polarity",
        "if (p < q) return a(1); else return a(2);",
        "if (p >= q) return a(2); else return a(1);",
    ),
    (
        "branch laid out the other way",
        "var r = 0; if (p == q) { r = a(1); } else { r = a(2); } return r;",
        "var r; if (p != q) { r = a(2); } else { r = a(1); } return r;",
    ),
    (
        "loop with renamed counters",
        "var s = 0; var i = 0; while (i < p) { s += i * q; i++; } return s;",
        "var acc = 0; var k = 0; while (k < p) { acc += k * q; k++; } return acc;",
    ),
    (
        "copies through locals",
        "var x = a(p); var y = x; var z = y; return z + q;",
        "return a(p) + q;",
    ),
    (
        "field read order against pure code",
        "var m = o.v; var k = p * 2; return m + k;",
        "var k = p * 2; var m = o.v; return m + k;",
    ),
    ("identity arithmetic", "return (p + 0) * 1 - 0;", "return p;"),
    ("linear arithmetic", "return p + q + 1 + 1 - 1 - (p + 1) + 2 * q;", "return 3 * q;"),
    ("scaling by a shift", "return (p << 3) + p;", "return p * 9;"),
    ("dead values", "var dead = p * 31 + q; var d2 = dead - 7; return p + q;", "return p + q;"),
    (
        "number to string conversions through a reference",
        "var s = Std.string(p) + '-' + Std.string(q); return s.length;",
        "var a = Std.string(p); var b = Std.string(q); return (a + '-' + b).length;",
    ),
    (
        "integer division and modulo of constants",
        "var m = 7 + Sys.args().length * 0; return p + (m % 4) + (-7 >>> 28) + (13 % 5);",
        "var m = 7 + Sys.args().length * 0; return p + (m % 4) + 15 + 3;",
    ),
    (
        "conversion of a constant to text",
        "return (p + '' + 7).length + ('' + 12).length;",
        "return (p + '7').length + 2;",
    ),
    (
        "an int converted either way",
        "return Std.string(p).length + ('' + q).length;",
        "return ('' + p).length + Std.string(q).length;",
    ),
    (
        "a handler reads what the try block wrote",
        "var x = 0; try { x = a(p); b(q); x = 5; } catch (e:Dynamic) { return x; } return x + 1;",
        "var y = 0; try { y = a(p); b(q); y = 5; } catch (err:Dynamic) { return y; } return y + 1;",
    ),
    (
        "a boxed number is never null",
        "var d:Dynamic = p; if (d == null) return a(1); return a(2);",
        "var d:Dynamic = p; return a(2);",
    ),
    (
        "the position of a trace call",
        "trace(p); return a(q);",
        "\n\n\ntrace(p);\n\n return a(q);",
    ),
    ("float constants", "return Std.int(3 / 2) + p;", "return 1 + p;"),
    (
        "a condition decided by a constant",
        "var z = Sys.args().length * 0; var one = 1; if (one == 1) return a(p); return b(q);",
        "var z = Sys.args().length * 0; return a(p);",
    ),
]

DIFFERENT = [
    ("constant", "return p + 12;", "return p + 13;"),
    ("linear arithmetic that is not equal", "return p + q + 1 - (p + 1) + 2 * q;", "return 2 * q;"),
    ("a product of unknowns is not linear", "return p * q + p;", "return p * q + q;"),
    ("float truncation", "return Std.int(7 / 2) + p;", "return 4 + p;"),
    ("operator", "return p + q;", "return p - q;"),
    ("subtraction operand order", "return p - q;", "return q - p;"),
    ("call order", "var x = a(p); var y = b(q); return x + y;", "var y = b(q); var x = a(p); return x + y;"),
    ("callee", "return a(p);", "return b(p);"),
    ("a traced value", "trace(p); return a(q);", "trace(q); return a(q);"),
    (
        "a nullable value may be null",
        "var d:Null<Int> = p > 3 ? null : p; if (d == null) return a(1); return a(2);",
        "var d:Null<Int> = p > 3 ? null : p; return a(2);",
    ),
    (
        "a handler sees a different value written in the try block",
        "var x = 0; try { x = a(p); b(q); x = 5; } catch (e:Dynamic) { return x; } return x + 1;",
        "var x = 0; try { x = a(p); b(q); x = 6; } catch (e:Dynamic) { return x; } return x + 1;",
    ),
    (
        "the write moves across the call that may throw",
        "var x = 0; try { x = 1; a(p); x = 2; b(q); } catch (e:Dynamic) { return x; } return x;",
        "var x = 0; try { x = 1; a(p); b(q); x = 2; } catch (e:Dynamic) { return x; } return x;",
    ),
    ("converted constant", "return ('' + 12).length + p;", "return ('' + 123).length + p;"),
    ("modulo of constants", "return p + (13 % 5);", "return p + (13 % 6);"),
    ("converted value", "return Std.string(p).length;", "return Std.string(q).length;"),
    (
        "a constant condition that goes the other way",
        "var one = 1; if (one == 2) return a(p); return b(q);",
        "return a(p);",
    ),
    ("dropped call", "a(p); return q;", "return q;"),
    (
        "branch targets swapped",
        "if (p < q) return a(1); else return a(2);",
        "if (p < q) return a(2); else return a(1);",
    ),
    ("comparison", "if (p < q) return 1; return 2;", "if (p <= q) return 1; return 2;"),
    (
        "comparison with a constant",
        "if (p < 5) return a(1); return a(2);",
        "if (p < 6) return a(1); return a(2);",
    ),
    (
        "loop bound constant",
        "var i = 0; while (i < 10) { a(i); i++; } return i;",
        "var i = 0; while (i < 11) { a(i); i++; } return i;",
    ),
    (
        "store dropped",
        "o.v = p; return q;",
        "return q;",
    ),
    (
        "store moved past a call",
        "o.v = p; var x = a(q); return x + o.v;",
        "var x = a(q); o.v = p; return x + o.v;",
    ),
    (
        "loop bound",
        "var s = 0; var i = 0; while (i < p) { s += i; i++; } return s;",
        "var s = 0; var i = 0; while (i <= p) { s += i; i++; } return s;",
    ),
    (
        "loop step",
        "var s = 0; var i = 0; while (i < p) { s += i; i++; } return s;",
        "var s = 0; var i = 0; while (i < p) { s += i; i += 2; } return s;",
    ),
]


@pytest.mark.parametrize("name,a,b", SAME, ids=[c[0] for c in SAME])
def test_signatures_match_when_behaviour_cannot_differ(tmp_path: Path, name: str, a: str, b: str) -> None:
    left, right = pair(tmp_path, f(a), f(b))
    assert left == right


@pytest.mark.parametrize("name,a,b", DIFFERENT, ids=[c[0] for c in DIFFERENT])
def test_signatures_differ_when_behaviour_differs(tmp_path: Path, name: str, a: str, b: str) -> None:
    left, right = pair(tmp_path, f(a), f(b))
    assert left != right


def test_a_dropped_null_check_is_only_ignored_when_relaxed(tmp_path: Path) -> None:
    # Reading a field of a possibly-null object faults if it is null; an explicit check first is the same fault.
    checked = f("var n:Box = p > 100 ? null : o; return n.v;")
    unchecked = f("var n:Box = p > 100 ? null : o; if (n == null) throw 'x'; return n.v;")
    strict_a, strict_b = pair(tmp_path, checked, unchecked)
    assert strict_a != strict_b
    relaxed_a, relaxed_b = pair(tmp_path, checked, checked, strict=False)
    assert relaxed_a == relaxed_b


def test_signature_ignores_the_numbering_of_the_image(tmp_path: Path) -> None:
    # The same function in an image with extra functions in front of it has shifted function/type/global
    # indices; the signature must not notice.
    plain = build(tmp_path, "a", f("return a(p) + q;"))
    padded_source = "    static function pad1(x:String):String { return x + 'pad'; }\n    static function pad2(x:Int):Int { return x * 7; }\n"
    padded = build(tmp_path, "b", padded_source + f("return a(p) + q;"))
    assert sig(plain) == sig(padded)


def test_a_materialized_bool_is_its_comparison(tmp_path: Path) -> None:
    # A float comparison materialized through a Bool diamond is the comparison, whether
    # the diamond stores false on the true arm (JNotLt) or a Not negates the result.
    # The ordered comparison is NOT the same: with NaN it is false where the negation
    # of the less-than test is true, so the signatures must stay apart.
    lt = chr(60)
    ge = chr(62) + "="

    def source(cond: str, via_diamond: bool) -> str:
        if via_diamond:
            body = f"var b = false; if (p {lt} q) b = false; else b = true; return b ? 1 : 2;"
        else:
            body = f"var b = {cond}; if (b) return 1; return 2;"
        return (
            "class Main {\n"
            f"    @:keep static function f(p:Float, q:Float):Int {{ {body} }}\n"
            "    static function main() {}\n}\n"
        )

    negated = build_full(tmp_path, "a", source(f"! (p {lt} q)", False))
    diamond = build_full(tmp_path, "b", source("", True))
    ordered = build_full(tmp_path, "c", source(f"p {ge} q", False))
    direct = build_full(
        tmp_path,
        "d",
        "class Main {\n"
        f"    @:keep static function f(p:Float, q:Float):Int {{ if (! (p {lt} q)) return 1; return 2; }}\n"
        "    static function main() {}\n}\n",
    )
    assert sig_named(negated, "$Main.f") == sig_named(diamond, "$Main.f")
    assert sig_named(negated, "$Main.f") == sig_named(direct, "$Main.f")
    assert sig_named(negated, "$Main.f") != sig_named(ordered, "$Main.f")


def test_a_materialized_bool_value_is_its_comparison(tmp_path: Path) -> None:
    # The same diamond returned as a value (not branched on) is the comparison too.
    lt = chr(60)

    def source(body: str) -> str:
        return (
            "class Main {\n"
            f"    @:keep static function f(p:Float, q:Float):Bool {{ {body} }}\n"
            "    static function main() {}\n}\n"
        )

    negated = build_full(tmp_path, "a", source(f"var b = ! (p {lt} q); return b;"))
    diamond = build_full(
        tmp_path, "b", source(f"var b = false; if (p {lt} q) b = false; else b = true; return b;")
    )
    plain = build_full(tmp_path, "c", source(f"var b = p {lt} q; return b;"))
    assert sig_named(negated, "$Main.f") == sig_named(diamond, "$Main.f")
    assert sig_named(negated, "$Main.f") != sig_named(plain, "$Main.f")


def test_nonnull_facts_flow_through_a_join_per_predecessor(tmp_path: Path) -> None:
    # A value known non-null on every arm is known at the join, so the join's own
    # null check is redundant there; known on only one arm it is not, and the two
    # programs must not match. Checks made inside each arm count for that arm.
    def source(body: str) -> str:
        return (
            "class Box { public var v:Int; public function new(v:Int) { this.v = v; } "
            "public function m():Int { return v + 1; } }\n"
            "class Main {\n"
            f"    @:keep static function f(p:Int, o:Box, m:Box):Int {{ {body} }}\n"
            "    static function main() {}\n}\n"
        )

    both = build_full(
        tmp_path,
        "a",
        source(
            'var n:Box; if (p > 0) { if (o == null) throw "x"; n = o; } '
            'else { if (m == null) throw "x"; n = m; } return n.m();'
        ),
    )
    one_arm = build_full(
        tmp_path,
        "b",
        source('var n:Box; if (p > 0) { if (o == null) throw "x"; n = o; } else { n = m; } return n.m();'),
    )
    checked_before = build_full(
        tmp_path,
        "c",
        source('if (o == null) throw "x"; if (m == null) throw "x"; var n = p > 0 ? o : m; return n.m();'),
    )
    assert sig_named(both, "$Main.f") != sig_named(one_arm, "$Main.f")
    assert sig_named(checked_before, "$Main.f") != sig_named(one_arm, "$Main.f")


def test_array_length_spellings_are_one_load(tmp_path: Path) -> None:
    # ArrayDyn.get_length, the ArrayObj/ArrayBytes length fields and ArraySize all
    # read the backing array's size; a user field that happens to be named length
    # is a different load and stays one.
    from crashlink.equivalence.digest import explain

    lt, gt = chr(60), chr(62)

    def arr(elem: str) -> str:
        return f"Array{lt}{elem}{gt}"

    source = (
        "class Box { public var v:Int; public function new(v:Int) { this.v = v; } }\n"
        "class Foo { public var length:Int; public function new() { length = 0; } }\n"
        "class Main {\n"
        f"    @:keep static function dyn(a:{arr('Dynamic')}):Int {{ return a.length; }}\n"
        f"    @:keep static function objs(a:{arr('Box')}):Int {{ return a.length; }}\n"
        f"    @:keep static function ints(a:{arr('Int')}):Int {{ return a.length; }}\n"
        "    @:keep static function usr(f:Foo):Int { return f.length; }\n"
        "    static function main() {}\n}\n"
    )
    code = build_full(tmp_path, "a", source)

    def text(name: str) -> str:
        func = next(f for f in code.functions if code.full_func_name(f) == name)
        return explain(code, func)

    for name in ("$Main.dyn", "$Main.objs", "$Main.ints"):
        assert "load('ArraySize', 'I32')" in text(name), name
    assert "load('Field', 'length', 'obj:Foo', 'I32')" in text("$Main.usr")


def test_a_filled_enum_allocation_is_the_constructor(tmp_path: Path) -> None:
    # The compiler builds a closure context with EnumAlloc plus stores, and a written
    # enum value with MakeEnum. A fully filled allocation is the constructor applied
    # to its fields, so both spellings summarise as one makeenum; the fields keep
    # their order and identity through it.
    from crashlink.equivalence.digest import explain

    source = (
        "enum E { Some(x:Int); None; }\n"
        "class Main {\n"
        "    @:keep static function cap(p:Int, q:Int):Int { var f = () -> p + q; return f(); }\n"
        "    @:keep static function en(p:Int):Int { var e:E = Some(p); "
        "return switch e { case Some(x): x; case None: 0; } }\n"
        "    static function main() {}\n}\n"
    )
    code = build_full(tmp_path, "a", source)
    cap = next(f for f in code.functions if code.full_func_name(f) == "$Main.cap")
    en = next(f for f in code.functions if code.full_func_name(f) == "$Main.en")
    assert "makeenum" in explain(code, cap)
    assert "enumalloc" not in explain(code, cap)
    assert "makeenum" in explain(code, en)


def test_a_private_module_type_is_its_public_spelling(tmp_path: Path) -> None:
    # A private type is named for its module in the bytecode; declared public in
    # its own module it is the same type under the plain name. When only one of
    # the two exists in an image the names compare equal; a capture context is
    # one token either way, its index never part of the comparison.
    from crashlink.equivalence.digest import explain

    def source(private: bool) -> str:
        decl = "private class Hidden" if private else "class Hidden"
        return (
            f"{decl} {{ public var v:Int; public function new(v:Int) {{ this.v = v; }} }}\n"
            "class Main {\n"
            "    @:keep static function f(h:Hidden):Int { return h.v; }\n"
            "    @:keep static function cap(p:Int, q:Int):Int { var g = () -> p + q; return g(); }\n"
            "    static function main() {}\n}\n"
        )

    priv = build_full(tmp_path, "a", source(True))
    pub = build_full(tmp_path, "b", source(False))
    assert sig_named(priv, "$Main.f") == sig_named(pub, "$Main.f")
    cap = next(f for f in priv.functions if priv.full_func_name(f) == "$Main.cap")
    assert "'enum:__ClosureCtx', 'Ctx'" in explain(priv, cap)


def test_a_private_type_is_not_merged_with_a_public_one_of_the_same_name(tmp_path: Path) -> None:
    # An image holding both spellings as different types keeps them apart: the
    # private segment is dropped only when the stripped name is unused there.
    def build_pkg(name: str, param_type: str) -> Bytecode:
        folder = tmp_path / f"{name}{next(_counter)}"
        src = folder / "src"
        (src / "pkg").mkdir(parents=True)
        (src / "pkg" / "Hidden.hx").write_text(
            "package pkg;\nclass Hidden { public var v:Int; public function new(v:Int) { this.v = v; } }\n"
        )
        (src / "pkg" / "Mod.hx").write_text(
            "package pkg;\n"
            "private class Hidden { public var v:Int; public function new(v:Int) { this.v = v; } }\n"
            "class Mod {\n"
            "    @:keep public static function makeHidden(x:Int):Hidden { return new Hidden(x); }\n"
            f"    @:keep public static function f(h:{param_type}):Int {{ return h.v; }}\n"
            "}\n"
        )
        (src / "Main.hx").write_text(
            "class Main { static function main() { var x = new pkg.Hidden(1); "
            "var y = pkg.Mod.makeHidden(2); Sys.println(x.v + y.v); "
            "try Sys.println(pkg.Mod.f(null)) catch (e:Dynamic) {} } }\n"
        )
        target = folder / "out.hl"
        result = subprocess.run(
            ["haxe", "-cp", str(src), "-main", "Main", "-dce", "no", "-hl", str(target)],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        return Bytecode.from_path(str(target))

    priv = build_pkg("a", "Hidden")
    pub = build_pkg("b", "pkg.Hidden")
    assert sig_named(priv, "pkg.$Mod.f") != sig_named(pub, "pkg.$Mod.f")


def test_recursive_lifted_closure_cannot_hide_its_target(tmp_path: Path) -> None:
    code = build_full(
        tmp_path,
        "recursive",
        """class Main {
            @:keep static function __anon_1(i:Int):Int return i <= 0 ? 0 : __anon_1(i - 1);
            static function main() Sys.println(__anon_1(3));
        }""",
    )
    fn = next(f for f in code.functions if code.full_func_name(f) == "$Main.__anon_1")
    result = signature(code, fn)
    assert not result and result.reason and "recursive lifted closure" in result.reason


def test_a_function_without_a_signature_never_matches() -> None:
    from crashlink.equivalence import Signature

    none = Signature(None, "unsupported")
    assert not none
    assert not none.matches(none)
    assert not none.matches(Signature("00"))


def test_a_program_is_proven_only_when_every_function_is(tmp_path: Path) -> None:
    from crashtest.hxsmith.compare import prove

    base = build(tmp_path, "a", f("var t = p + q; return t * 2 - p;"))
    same = build(tmp_path, "b", f("var u = q + p; var w = u * 2; return w - p;"))
    other = build(tmp_path, "c", f("return (p + q) * 2 + p;"))
    assert prove(base, same, ["Main"])
    assert not prove(base, other, ["Main"])


def test_a_dead_read_of_this_is_not_an_observable_null_check(tmp_path: Path) -> None:
    # `this` of an instance method is never null (its callers checked the receiver), so a read of one
    # of its fields that nothing uses is not an effect; a dead read of a PARAMETER's field still is.
    def method(name: str, body: str) -> str:
        code = build(
            tmp_path,
            name,
            "    public var w:Int = 3;\n    public function g(p:Int, o:Box):Int {"
            + body
            + "}\n"
            + f("return p;"),
        )
        func = next(fn for fn in code.functions if code.full_func_name(fn) == "Main.g")
        result = signature(code, func)
        assert result and result.digest
        return result.digest

    assert method("a", "var dead = w; return p;") == method("b", "return p;")
    assert method("c", "var dead = o.v; return p;") != method("d", "return p;")


def _optional_arg_program(call: str) -> str:
    return f"""
class Main {{
    @:keep static function g(x:Bool = false, y:Int = 7):Bool {{ return x && y == 7; }}
    static function main() {{ Sys.println(f(1)); }}
    @:keep static function f(p:Int):Bool {{ return {call}; }}
}}
"""


def test_an_optional_by_ref_argument_spelled_as_its_default_is_the_omitted_one(tmp_path: Path) -> None:
    # A parameter with a default is passed as a Ref cell: omitting it passes Null, writing the
    # literal default passes a fresh cell holding the constant. Both leave the same value.
    omitted = build_full(tmp_path, "omit", _optional_arg_program("g()"))
    spelled = build_full(tmp_path, "spell", _optional_arg_program("g(false, 7)"))
    assert sig(omitted) == sig(spelled)


def test_an_optional_argument_spelled_as_another_constant_is_not_the_omitted_one(tmp_path: Path) -> None:
    omitted = build_full(tmp_path, "omit", _optional_arg_program("g()"))
    spelled = build_full(tmp_path, "spell", _optional_arg_program("g(true)"))
    assert sig(omitted) != sig(spelled)


def test_an_optional_argument_that_is_not_a_constant_is_not_the_omitted_one(tmp_path: Path) -> None:
    # The cell's content is computed, not the default constant: nothing proves it equals it.
    omitted = build_full(tmp_path, "omit", _optional_arg_program("g()"))
    dynamic = build_full(tmp_path, "dyn", _optional_arg_program("g(p > 0)"))
    assert sig(omitted) != sig(dynamic)


def _optional_arg_phi_program(arms: str, call: str) -> str:
    # Both arms write `q` and have an observable side effect, so the join is a real phi that
    # the compiler cannot fold away. `arms` holds the two assignments, `call` the g() spelling.
    return f"""
class Main {{
    @:keep static var sink:Int = 0;
    @:keep static function g(x:Bool = false, y:Int = 7):Bool {{ return x && y == 7; }}
    static function main() {{ Sys.println(f(1)); }}
    @:keep static function f(p:Int):Bool {{
        var q:Int;
        if (p > 0) {{ {arms.split("|")[0]}; sink = 1; }} else {{ {arms.split("|")[1]}; sink = 2; }}
        var t:Bool = {call};
        return t && q == 7;
    }}
}}
"""


def test_an_optional_argument_resolved_through_a_phi_is_the_omitted_one(tmp_path: Path) -> None:
    # `q` is 7 on every path, so the cell holds the default however the phi resolves.
    spelled = build_full(tmp_path, "spell", _optional_arg_phi_program("q = 7|q = 7", "g(false, q)"))
    omitted = build_full(tmp_path, "omit", _optional_arg_phi_program("q = 7|q = 7", "g()"))
    assert sig(spelled) == sig(omitted)


def test_an_optional_argument_whose_phi_disagrees_is_not_the_omitted_one(tmp_path: Path) -> None:
    # One arm writes 3: the phi is not provably the default, so nothing may be normalised.
    spelled = build_full(tmp_path, "spell", _optional_arg_phi_program("q = 7|q = 3", "g(false, q)"))
    omitted = build_full(tmp_path, "omit", _optional_arg_phi_program("q = 7|q = 3", "g()"))
    assert sig(spelled) != sig(omitted)


def _virtual_optional_arg_program(call: str) -> str:
    # `Sub` overrides `g`, so the call stays a CallMethod: the optional-argument
    # default must be proven against *every* implementation's prologue.
    return f"""
class Base {{
    public function new() {{}}
    @:keep public function g(x:Bool = false):Int {{ return x ? 1 : 0; }}
}}
class Sub extends Base {{
    override public function g(x:Bool = false):Int {{ return x ? 2 : 3; }}
}}
class Main {{
    static function main() {{ var b = new Base(); Sys.println(f(b)); }}
    @:keep static function f(b:Base):Int {{ return {call}; }}
}}
"""


_CASTS_PROGRAM = """
class Box {{ public var v:Int; public function new(v:Int) {{ this.v = v; }} }}
class Main {{
    static var log:Array<Int> = [];
    @:keep static function a(x:Int):Int {{ log.push(x); return x; }}
    @:keep static function {name}({params}):Int {{ {body} }}
    static function main() {{ Sys.println(1); }}
}}
"""


def test_a_virtual_optional_argument_spelled_as_its_default_is_the_omitted_one(tmp_path: Path) -> None:
    spelled = build_full(tmp_path, "spell", _virtual_optional_arg_program("b.g(false)"))
    omitted = build_full(tmp_path, "omit", _virtual_optional_arg_program("b.g()"))
    other = build_full(tmp_path, "other", _virtual_optional_arg_program("b.g(true)"))
    assert sig(spelled) == sig(omitted)
    assert sig(other) != sig(omitted)


def _casts_sig(tmp_path: Path, name: str, params: str, body: str) -> str:
    code = build_full(tmp_path, name, _CASTS_PROGRAM.format(name=name, params=params, body=body))
    return sig_named(code, f"$Main.{name}")


def test_a_safecast_of_null_ignores_the_static_source_type(tmp_path: Path) -> None:
    # `SafeCast` of the null constant is null for every (dynamic) source and
    # target type: `hl_dyn_cast*` returns the null result before any type
    # check, so spellings whose only difference is the cast's static source
    # type must agree.
    a = _casts_sig(
        tmp_path,
        "f",
        "p:Int",
        "var e:Array<Dynamic> = cast (p > 100 ? null : null); return e == null ? a(1) : a(2);",
    )
    b = _casts_sig(
        tmp_path,
        "g",
        "p:Int",
        "var s:Array<Box> = p > 100 ? null : null; var e:Array<Dynamic> = cast s;"
        " return e == null ? a(1) : a(2);",
    )
    assert a == b


def test_a_safecast_of_a_live_value_still_checks(tmp_path: Path) -> None:
    # The same normalisation must not fire for a non-null value: an
    # `Array<Box>` and a `Dynamic` source are different runtime checks.
    a = _casts_sig(
        tmp_path,
        "f",
        "b:Box",
        "var s:Array<Box> = [b]; var e:Array<Dynamic> = cast s; return e.length + a(1);",
    )
    b = _casts_sig(tmp_path, "g", "d:Dynamic", "var e:Array<Dynamic> = cast d; return e.length + a(1);")
    assert a != b


def test_consecutive_null_checks_commute(tmp_path: Path) -> None:
    # Each null check only throws the same null-access error and has no other
    # effect, so two field reads checked in the opposite order must agree.
    a = _casts_sig(tmp_path, "f", "x:Box,y:Box", "return x.v + y.v + a(0);")
    b = _casts_sig(tmp_path, "g", "x:Box,y:Box", "return y.v + x.v + a(0);")
    assert a == b
