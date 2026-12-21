"""Runtime oracle for the equivalence engine (doc section D2).

Each case is a pair of small Haxe programs sharing one harness (`crashtest.oracle`):
`f` is called on hundreds of deterministic pseudo-random inputs covering ints,
floats (NaN, +-inf, -0.0, subnormals), nulls, strings, arrays, dynamics and
exceptions, and every observable — return value, exception, call log, mutated
fields, array contents — is compared.

- `equiv` pairs differ only by meaning-preserving rewrites. The engine MUST call
  them equivalent and the runtime MUST agree; a divergence is an unsoundness.
- `diff` pairs are near-identical but wrong. The engine MUST distinguish them and
  they MUST diverge at runtime, so each one is a real negative.

Bounds: `ORACLE_SEEDS` sets the per-program input count (default 200),
`ORACLE_CASES` a comma-separated subset of case ids, `ORACLE_WORKERS` parallel
compile workers (default 4). Runtime needs `HL_RUNTIME` or `hl` on PATH; without
it the runtime half is skipped but signatures are still checked.
"""

import os
import shutil
from pathlib import Path

import pytest

from crashtest.oracle import Case, evaluate, program_source, report

pytestmark = pytest.mark.skipif(not shutil.which("haxe"), reason="Haxe is required")

G = "    @:keep static function g(x:Bool = false, y:Int = 7):Bool { return x || y != 7; }"
G_OLD = "    @:keep static function g(x:Bool = false, y:Int = 7):Bool { return x && y == 7; }"
B = "class B { public function new() {} @:keep public function g():Int { return 1; } }"
B_OPT = "class B { public function new() {} @:keep public function g(x:Bool = false):Bool { return x; } }"


def P(body: str, ret: str = "Int", **kw) -> str:
    return program_source(body, ret=ret, **kw)


CASES = [
    # -- meaning-preserving rewrites: engine equivalent AND runtime equal --------
    Case(
        "e-names",
        P("var t = p + q; var u = t * 2; return u - p;"),
        P("var first = p + q; var second = first * 2; var r = second; return r - p;"),
        "equiv",
    ),
    Case("e-const-fold", P("return p + (1 + 2) * 4;"), P("return p + 12;"), "equiv"),
    Case(
        "e-commutative",
        P("return (p + q) * (q + p) ^ (p & q);"),
        P("return (q & p) ^ (p + q) * (p + q);"),
        "equiv",
    ),
    Case(
        "e-branch-polarity",
        P("if (p < q) return a(1); else return a(2);"),
        P("if (p >= q) return a(2); else return a(1);"),
        "equiv",
    ),
    Case("e-linear-arith", P("return p + q + 1 + 1 - 1 - (p + 1) + 2 * q;"), P("return 3 * q;"), "equiv"),
    Case(
        "e-dead-code",
        P("var dead = p * 31 + q; var d2 = dead - 7; return p + q;"),
        P("return p + q;"),
        "equiv",
    ),
    Case(
        "e-itos",
        P("return ('' + p).length + s.length;"),
        P("return Std.string(p).length + s.length;"),
        "equiv",
    ),
    Case(
        "e-loop-rename",
        P("var s = 0; var i = 0; while (i < p) { s += i * q; i++; } return s;"),
        P("var acc = 0; var k = 0; while (k < p) { acc += k * q; k++; } return acc;"),
        "equiv",
    ),
    Case(
        "e-for-while",
        P("var s = 0; for (i in 0...p) s += i * q; return s;"),
        P("var s4 = 0; var j = 0; while (j < p) { s4 += j * q; j++; } return s4;"),
        "equiv",
    ),
    Case("e-float-const", P("return Std.int(x * 2 + 1.5 * 2);"), P("return Std.int(x * 2 + 3.0);"), "equiv"),
    Case(
        "e-float-neg-bool",
        P("var b = ! (x < y); return b ? 1 : 2;"),
        P("var b = false; if (x < y) b = false; else b = true; return b ? 1 : 2;"),
        "equiv",
    ),
    Case(
        "e-strcat",
        P("return (s + p).length + (p + s).length;"),
        P("return (p + s).length + (s + p).length;"),
        "equiv",
    ),
    Case(
        "e-try-catch",
        P("var t = 0; try { t = a(p); b(q); t = 5; } catch (e:Dynamic) { return t; } return t + 1;"),
        P("var t2 = 0; try { t2 = a(p); b(q); t2 = 5; } catch (err:Dynamic) { return t2; } return t2 + 1;"),
        "equiv",
    ),
    Case(
        "e-arrset",
        P("var arr2 = [p, q, 3]; arr2[1] = p + q; return arr2[0] + arr2[1] + arr2[2];"),
        P("var arr3 = [p, p + q, 3]; return arr3[0] + arr3[1] + arr3[2];"),
        "equiv",
    ),
    Case(
        "e-closure-same",
        P("var f2 = () -> p + q; return f2();"),
        P("var f3 = () -> q + p; return f3();"),
        "equiv",
    ),
    Case(
        "e-closure-capture",
        P("var t = p; var f = () -> t; a(1); t = q; return f() + t;"),
        P("var t2 = p; var f2 = () -> t2; a(1); t2 = q; return f2() + t2;"),
        "equiv",
    ),
    Case(
        "e-bool-phi",
        P("var r7:Bool; if (p > q) r7 = true; else r7 = false; return r7 ? p : q;"),
        P("return p > q ? p : q;"),
        "equiv",
    ),
    Case(
        "e-nested-if",
        P("if (p > 0) { if (q > 0) return 1; else return 2; } else return 3;"),
        P("if (p <= 0) return 3; if (q <= 0) return 2; return 1;"),
        "equiv",
    ),
    Case("e-ternary", P("var t8 = p > q ? p : q; return t8 + 1;"), P("return (p > q ? p : q) + 1;"), "equiv"),
    Case(
        "e-incr",
        P("var c11 = p; c11++; c11++; return c11 + q;"),
        P("var c12 = p + 2; return c12 + q;"),
        "equiv",
    ),
    Case("e-neg", P("return -p + q;"), P("return q - p;"), "equiv"),
    Case("e-not", P("return (! (p > q)) ? 1 : 2;"), P("return p <= q ? 1 : 2;"), "equiv"),
    Case("e-strlit", P('return ("ab" + "cd").length + s.length;'), P("return 4 + s.length;"), "equiv"),
    Case(
        "e-optarg-omit", P("return g() ? 1 : 2;", extra=G), P("return g(false, 7) ? 1 : 2;", extra=G), "equiv"
    ),
    Case(
        "e-optarg-partial", P("return g(false) ? 1 : 2;", extra=G), P("return g() ? 1 : 2;", extra=G), "equiv"
    ),
    Case(
        "e-optarg-phi",
        P(
            "var q10:Int; if (p > 0) { q10 = 7; a(1); } else { q10 = 7; a(2); } return g(false, q10) ? 1 : 2;",
            extra=G,
        ),
        P("var q11:Int; if (p > 0) { q11 = 7; a(1); } else { q11 = 7; a(2); } return g() ? 1 : 2;", extra=G),
        "equiv",
    ),
    Case(
        "e-cast-null",
        P("var e2:Array<Dynamic> = cast (p > 100 ? null : null); return e2 == null ? a(1) : a(2);"),
        P(
            "var s3:Array<Box> = p > 100 ? null : null; var e3:Array<Dynamic> = cast s3; return e3 == null ? a(1) : a(2);"
        ),
        "equiv",
    ),
    Case(
        "e-cast-null2",
        P("var e5:Array<Dynamic> = cast null; return e5 == null ? a(1) : a(2);"),
        P("var s6:Array<Box> = null; var e6:Array<Dynamic> = cast s6; return e6 == null ? a(1) : a(2);"),
        "equiv",
    ),
    Case(
        "e-cell-dead",
        P("var t13 = p + q; var f4 = () -> t13; return t13 * 2;"),
        P("return (p + q) * 2;"),
        "equiv",
    ),
    Case(
        "e-devirt",
        P("var bb:B = new B(); return bb.g() + p;", extra_top=B + " class BSub extends B {}"),
        P("var bb:B = new B(); return bb.g() + p;", extra_top=B),
        "equiv",
    ),
    Case(
        "e-devirt-optarg",
        P("var bb:B = new B(); return bb.g(false) ? 1 : 2;", extra_top=B_OPT + " class BSub extends B {}"),
        P("var bb:B = new B(); return bb.g() ? 1 : 2;", extra_top=B_OPT),
        "equiv",
    ),
    Case("e-int-overflow", P("return (p * 2) + q;"), P("return (q + p * 2);"), "equiv"),
    Case(
        "e-int-wrap",
        P("var big = 2147483647 + 1; return p + big;"),
        P("var big2 = -2147483648; return p + big2;"),
        "equiv",
    ),
    Case("e-int-neg-div", P("return Std.int(-7 / 2.0) + p;"), P("return -3 + p;"), "equiv"),
    Case("e-lin-wrap", P("return (p + 2147483647) - 2147483647 + q;"), P("return p + q;"), "equiv"),
    Case("e-field-commute", P("return o.v + p;"), P("return p + o.v;"), "equiv"),
    Case("e-it-neg", P("return Std.string(-p).length + q;"), P("return ('' + (-p)).length + q;"), "equiv"),
    Case("e-conv", P("return Std.int(x) + p;"), P("return Std.int(x + 0.0) + p;"), "equiv"),
    Case("e-float-cmp-neg", P("return x < y ? 1 : 2;"), P("return y > x ? 1 : 2;"), "equiv"),
    Case("e-float-cmp-neg2", P("return x > y ? 1 : 2;"), P("return y < x ? 1 : 2;"), "equiv"),
    Case("e-nan-eq", P("return x == y ? 1 : 2;"), P("return !(x != y) ? 1 : 2;"), "equiv"),
    Case("e-nan-ne", P("return x != y ? 1 : 2;"), P("return !(x == y) ? 1 : 2;"), "equiv"),
    Case("e-negzero-div", P("return Std.int(1.0 / x);"), P("return Std.int(1.0 / (x + 0.0));"), "equiv"),
    Case(
        "e-bool-arith",
        P("return (p < q ? 1 : 0) + (x < y ? 2 : 0) + p;"),
        P("return (p < q ? 1 : 0) + (x < y ? 2 : 0) + p;"),
        "equiv",
    ),
    Case("e-str-split", P('return s.split(",").length + p;'), P('return s.split(",").length + p;'), "equiv"),
    Case(
        "e-arr-indexof",
        P("return arr.indexOf(p) + arr.length;"),
        P("return arr.indexOf(p) + arr.length;"),
        "equiv",
    ),
    Case(
        "e-cmp-chain-eq",
        P("if (p < q && q < Std.int(x)) return 1; return 2;"),
        P("if (p < q) { if (q < Std.int(x)) return 1; } return 2;"),
        "equiv",
    ),
    Case(
        "e-trap-add",
        P(
            "var t = 0; try { var n:Box = p > 100 ? null : o; t = n.v + q; } catch (e:Dynamic) { return -1; } return t;"
        ),
        P(
            "var t2 = 0; try { var n2:Box = p > 100 ? null : o; t2 = q + n2.v; } catch (e2:Dynamic) { return -1; } return t2;"
        ),
        "equiv",
    ),
    Case(
        "e-nested-loop",
        P("var s = 0; for (i in 0...p) { for (j in 0...q) s += i * j; } return s;"),
        P("var s2 = 0; for (i in 0...p) { for (j in 0...q) s2 += j * i; } return s2;"),
        "equiv",
    ),
    # -- structural canonicalisation families (tailmerge) ----------------------
    Case(
        "e-bool-chain-materialised",
        P("var b1 = p < q; var b2 = q < p + 10; var d = b1 && b2; if (d) return a(p); return a(q);"),
        P("if (p < q && q < p + 10) return a(p); return a(q);"),
        "equiv",
    ),
    Case(
        "e-bool-neg-materialised",
        P("var b = !(p < q); if (b) return a(1); return a(2);"),
        P("if (p >= q) return a(1); return a(2);"),
        "equiv",
    ),
    Case(
        "e-tail-duplicated",
        P("var r = p < q ? a(1) : a(2); a(r); return r;"),
        P("var r:Int; if (p < q) { r = a(1); } else { r = a(2); } a(r); return r;"),
        "equiv",
    ),
    Case(
        "e-entry-jump-wrapper",
        P("var b = p < q; var c = q < p + 10; var d = b && c; if (d) return a(p); return a(q);"),
        P("if (p < q && q < p + 10) return a(p); return a(q);"),
        "equiv",
    ),
    # -- near-identical but WRONG: engine must distinguish AND runtime must diverge
    Case("d-const", P("return p + 12;"), P("return p + 13;"), "diff"),
    Case("d-sub", P("return p - q;"), P("return q - p;"), "diff"),
    Case(
        "d-cmp-int",
        P("var m = p % 5; return m < 2 ? 1 : 2;"),
        P("var m = p % 5; return m <= 2 ? 1 : 2;"),
        "diff",
    ),
    Case("d-nan-lt", P("return x < y ? 1 : 2;"), P("return !(x >= y) ? 1 : 2;"), "diff"),
    Case("d-nan-lte", P("return x <= y ? 1 : 2;"), P("return !(y < x) ? 1 : 2;"), "diff"),
    Case(
        "d-call-order",
        P("var t = a(p); var u = b(q); return t + u;"),
        P("var u = b(q); var t = a(p); return t + u;"),
        "diff",
    ),
    Case("d-drop-call", P("a(p); return q;"), P("return q;"), "diff"),
    Case("d-store", P("o.v = p; return q;"), P("return q;"), "diff"),
    Case(
        "d-branch-swap",
        P("if (p < q) return a(1); else return a(2);"),
        P("if (p < q) return a(2); else return a(1);"),
        "diff",
    ),
    Case(
        "d-loop-bound",
        P("var i = 0; var s5 = 0; while (i < 10) { s5 += i; i++; } return s5;"),
        P("var i = 0; var s6 = 0; while (i < 11) { s6 += i; i++; } return s6;"),
        "diff",
    ),
    Case("d-field", P("return o.v - p;"), P("return p - o.v;"), "diff"),
    Case("d-string", P("return s.length + p;"), P("return s.length + q;"), "diff"),
    Case("d-arr", P("return arr.length + p;"), P("return arr.length + q;"), "diff"),
    Case(
        "d-bool-arm",
        P("if (p > 0) return 1; else return 2;"),
        P("if (p > 0) return 2; else return 1;"),
        "diff",
    ),
    Case(
        "d-cast-int-float",
        P("var v:Int = cast d; return v + p;"),
        P("var v:Float = cast d; return Std.int(v) + p;"),
        "diff",
    ),
    Case(
        "d-cast-arr",
        P("var a2:Array<Box> = cast d; return a2.length + p;"),
        P("var a3:Array<Dynamic> = cast d; var a4:Array<Box> = cast a3; return a4.length + p;"),
        "diff",
    ),
    Case(
        "d-optarg-nondef",
        P("return g(false, 8) ? 1 : 2;", extra=G),
        P("return g() ? 1 : 2;", extra=G),
        "diff",
    ),
    Case(
        "d-bool-chain-wrong",
        P("var b1 = p < q; var b2 = q < p + 10; var d = b1 && b2; if (d) return a(p); return a(q);"),
        P("var b1 = p < q; var b2 = q < p + 10; var d = b1 || b2; if (d) return a(p); return a(q);"),
        "diff",
    ),
    Case(
        "d-bool-neg-wrong",
        P("var b = !(p < q); if (b) return a(1); return a(2);"),
        P("var b = p < q; if (b) return a(1); return a(2);"),
        "diff",
    ),
    Case(
        "d-tail-dup-wrong",
        P("var r = p < q ? a(1) : a(2); a(r); return r;"),
        P("var r = p < q ? a(1) : a(3); a(r); return r;"),
        "diff",
    ),
    Case(
        "d-optarg-dyn",
        P("return g(p > 0) ? 1 : 2;", extra=G_OLD),
        P("return g() ? 1 : 2;", extra=G_OLD),
        "diff",
    ),
    Case(
        "d-optarg-phi",
        P(
            "var q8:Int; if (p > 0) { q8 = 8; a(1); } else { q8 = 8; a(2); } return g(false, q8) ? 1 : 2;",
            extra=G,
        ),
        P("var q9:Int; if (p > 0) { q9 = 8; a(1); } else { q9 = 8; a(2); } return g() ? 1 : 2;", extra=G),
        "diff",
    ),
    Case(
        "d-nulldrop",
        P("var n:Box = p > 100 ? null : o; return n.v + q;"),
        P("var n:Box = p > 100 ? null : o; if (n == null) return -1; return n.v + q;"),
        "diff",
    ),
    Case(
        "d-nc-order",
        P("o.v = q; var n:Box = p > 100 ? null : o; return n.v;"),
        P("var n:Box = p > 100 ? null : o; var t = n.v; o.v = q; return t;"),
        "diff",
    ),
    Case(
        "d-nc-order2",
        P("var n:Box = p > 100 ? null : o; o.v = q; return n.v;"),
        P("var n:Box = p > 100 ? null : o; var t = n.v; o.v = q; return t;"),
        "diff",
    ),
    Case("d-cell-live", P("var t14 = p; var f5 = () -> t14; t14 = q; return f5();"), P("return p;"), "diff"),
    Case(
        "d-boolconst-swap",
        P("var bb3:Bool = true; if (p > q) bb3 = false; else bb3 = true; return bb3 ? 1 : 2;"),
        P("return (p > q) ? 1 : 2;"),
        "diff",
    ),
    Case(
        "d-try-val",
        P("var t = 0; try { t = a(p); b(q); t = 5; } catch (e:Dynamic) { return t; } return t + 1;"),
        P("var t2 = 0; try { t2 = a(p); b(q); t2 = 6; } catch (e:Dynamic) { return t2; } return t2 + 1;"),
        "diff",
    ),
    Case(
        "d-closure-mutate",
        P("var t = p; var f = () -> t; a(1); t = q; return f() + t;"),
        P("var t3 = p; var f3 = () -> t3; a(1); t3 = p; return f3() + t3;"),
        "diff",
    ),
    Case("d-shift", P("return (p >>> 1) + q;"), P("return (p >> 1) + q;"), "diff"),
    Case("d-mod", P("return p % 7 + q;"), P("return ((p % 7) + 7) % 7 + q;"), "diff"),
    Case("d-intfloat-cmp", P("return p < Std.int(x) ? 1 : 2;"), P("return p < x ? 1 : 2;"), "diff"),
    Case("d-lin-nonlin", P("return p * q + p;"), P("return p * q + q;"), "diff"),
    Case("d-float-trunc", P("return Std.int(7 / 2) + p;"), P("return 4 + p;"), "diff"),
    Case(
        "d-cmp-chain",
        P("var m = p % 5; var n = q % 5; if (m < n && n < m + 2) return 1; return 2;"),
        P("var m = p % 5; var n = q % 5; if (m < n && n < m + 3) return 1; return 2;"),
        "diff",
    ),
    Case(
        "d-bool-arith",
        P("return (p < q ? 1 : 0) + (x <= y ? 2 : 0) + p;"),
        P("return (p < q ? 1 : 0) + (x < y ? 2 : 0) + p;"),
        "diff",
    ),
    Case(
        "d-loop-callee",
        P("var s = 0; var i = 0; while (i < 5) { s += a(i); i++; } return s + p;"),
        P("var s3 = 0; for (i in 0...5) { s3 += b(i); } return s3 + p;"),
        "diff",
    ),
    Case(
        "d-ncr-order",
        P(
            "var n:Box = p > 100 ? null : o; var m:Box = q > 100 ? null : o; var t = n.v; o.v = 99; return t + m.v + o.v;"
        ),
        P(
            "var n2:Box = p > 100 ? null : o; var m2:Box = q > 100 ? null : o; o.v = 99; var t2 = n2.v; return t2 + m2.v + o.v;"
        ),
        "diff",
    ),
    Case(
        "d-trap-add",
        P(
            "var t = 0; try { var n:Box = p > 100 ? null : o; t = n.v + q; } catch (e:Dynamic) { return -1; } return t;"
        ),
        P(
            "var t3 = 0; try { var n3:Box = p > 100 ? null : o; t3 = n3.v + q + 1; } catch (e2:Dynamic) { return -1; } return t3;"
        ),
        "diff",
    ),
    Case(
        "d-catchval",
        P(
            "var t = 0; try { t = p; var n:Box = p > 100 ? null : o; t = n.v; } catch (e:Dynamic) { return t; } return t;"
        ),
        P(
            "var t2 = 0; try { t2 = p; var n2:Box = p > 100 ? null : o; t2 = n2.v + 1; } catch (e:Dynamic) { return t2; } return t2;"
        ),
        "diff",
    ),
    Case(
        "d-throw-msg",
        P('try { if (p > q) throw "aa"; return 1; } catch (e:Dynamic) { return Std.string(e).length; }'),
        P('try { if (p > q) throw "b"; return 1; } catch (e:Dynamic) { return Std.string(e).length; }'),
        "diff",
    ),
    Case(
        "d-throw-val",
        P("try { if (p > q) throw p; return 1; } catch (e:Dynamic) { return Std.int(e); }"),
        P("try { if (p > q) throw q; return 1; } catch (e:Dynamic) { return Std.int(e); }"),
        "diff",
    ),
    Case(
        "d-enum-field-order",
        P(
            "var e:E = B(p, q); return switch e { case A(v): v; case B(u, w): u - w; };",
            extra_top="enum E { A(x:Int); B(y:Int, z:Int); }",
        ),
        P(
            "var e2:E = B(q, p); return switch e2 { case A(v): v; case B(u, w): u - w; };",
            extra_top="enum E { A(x:Int); B(y:Int, z:Int); }",
        ),
        "diff",
    ),
]


def _selected() -> list[Case]:
    only = os.environ.get("ORACLE_CASES")
    if not only:
        return CASES
    wanted = set(only.split(","))
    return [c for c in CASES if c.id in wanted]


def test_oracle(tmp_path: Path) -> None:
    cases = _selected()
    if not cases:
        pytest.skip("no cases selected")
    workers = int(os.environ.get("ORACLE_WORKERS", "4"))
    runtime = os.environ.get("HL_RUNTIME") or shutil.which("hl")
    if runtime is None:
        pytest.skip("no HashLink runtime (HL_RUNTIME unset, no hl on PATH)")
    results = []
    if workers > 1 and len(cases) > 1:
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(lambda c: evaluate(c, tmp_path / c.id), cases))
    else:
        results = [evaluate(c, tmp_path / c.id) for c in cases]
    text = report(results)
    print("\n" + text)
    failures = [r for r in results if r.verdict in ("UNSOUND", "engine-miss")]
    assert not failures, "\n".join(
        f"{r.case.id}: {r.verdict} engine_equal={r.engine_equal} runtime_differs={r.runtime_differs} {r.runtime_detail}"
        for r in failures
    )
    # Every diff pair must actually diverge at runtime to be a meaningful negative.
    weak = [r for r in results if r.verdict == "weak-negative"]
    assert not weak, "\n".join(f"{r.case.id}: no runtime divergence" for r in weak)
    unproven = [r for r in results if r.verdict == "unproven"]
    if unproven:
        print(
            "unproven (engine equivalent, runtime agrees on samples): "
            + ", ".join(r.case.id for r in unproven)
        )
