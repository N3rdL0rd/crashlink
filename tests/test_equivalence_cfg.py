"""`crashlink.equivalence.sccp`: canonicalisation is confluent and sound.

Sparse conditional constant propagation folds branches whose condition is a constant SSA value
or is decided identically on every predecessor edge, then drops the dead edges and blocks and
renumbers canonically. These tests pin the two properties the design rests on:

- canonicalising an already canonical graph changes nothing (idempotence), and
- the signature is invariant under meaning-preserving CFG edits: jump-polarity flips, block
  reordering produced by differently-spelled but equivalent source, and bool materialisation
  versus a fused branch.

They also pin the soundness boundary: folds only happen for values that are provably constant,
so a near-identical pair that differs in behaviour must keep different signatures.
"""

import itertools
import shutil
import subprocess
from pathlib import Path
import pytest

from crashlink import Bytecode
from crashlink.equivalence import _signer, signature
from crashlink.equivalence.build import Builder
from crashlink.equivalence.lift import lift
from crashlink.equivalence.names import Namer
from crashlink.equivalence.sccp import canonicalise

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


def build_hl(tmp_path: Path, name: str, body: str) -> Bytecode:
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


def _builder(code: Bytecode, func_name: str = "$Main.f") -> Builder:
    """A Builder driven exactly as `build()` drives it, so tests can re-run canonicalise."""
    func = next(f for f in code.functions if code.full_func_name(f) == func_name)
    signer = _signer(code, True, True)
    namer = Namer(code, signer._anon_digest)
    lifted = lift(func.ops, [t.value for t in func.regs], namer)
    builder = Builder(code, func, lifted, namer, True, True)
    g = builder.g
    start = builder.cur[-1]
    from crashlink.core import Fun
    from crashlink.equivalence.build import MEM, START, rpo, processing_order, check_reducible

    signature_ty = func.type.resolve(code).definition
    nparams = len(signature_ty.args) if isinstance(signature_ty, Fun) else 0
    for i in range(nparams):
        start[i] = g.pure("param", (i, builder.reg_desc[i]), ty=builder.reg_desc[i])
    start[MEM] = g.pure("entrymem", ())
    builder.unprocessed_preds[0] -= 1
    builder.facts_out[START] = set()
    if builder.unprocessed_preds[0] == 0:
        builder.seal(0)
    order = rpo(lifted)
    check_reducible(lifted, order)
    for b in processing_order(lifted, order):
        builder.process(b)
    return builder


def f(body: str) -> str:
    return f"    @:keep static function f(p:Int, q:Int, o:Box):Int {{\n{body}\n    }}\n"


def sig(code: Bytecode) -> str:
    result = signature(code, next(f for f in code.functions if code.full_func_name(f) == "$Main.f"))
    assert result.digest is not None, result.reason
    return result.digest


def _snapshot(builder: Builder):
    lifted = builder.lifted
    shape = [
        (b.term.kind, b.term.pred, b.term.succs, b.term.regs, tuple(o.op for o in b.ops), b.ends_trap)
        for b in lifted.blocks
    ]
    phis = {n.id: (n.block, n.var, list(n.args)) for n in builder.g.nodes if n.kind == "phi"}
    return shape, phis, [list(p) for p in builder.preds]


def test_canonicalise_is_idempotent(tmp_path: Path) -> None:
    # `build` runs canonicalise to a fixpoint; running it again on the same builder must be a
    # no-op — the same blocks, terminators, predecessors and phi operands.
    bodies = [
        "var r = 0; if (p < q) { r = a(1); } else { r = a(2); } return r + o.v;",
        "var s = 0; var i = 0; while (i < p) { s += i * q; i++; } return s;",
        "var z = 1; if (z == 1) return a(p); return b(q);",
        "var n:Box = p > 3 ? null : o; if (n == null) return a(1); return n.v;",
        "var b = p < q; if (b) return a(1); return a(2);",
        # tail-duplication: the same tail spelled once vs copied per arm
        "var r = p < q ? a(1) : a(2); a(r); return r;",
        "var r:Int; if (p < q) { r = a(1); } else { r = a(2); } a(r); return r;",
        # bool materialisation feeding a branch (predbool fusion)
        "var b = p < q && q < p + 10; if (b) return a(p); return a(q);",
        "if (p < q && q < p + 10) return a(p); return a(q);",
        # nested materialised bools
        "var b1 = p < q; var b2 = q < p + 10; var d = b1 && b2; if (d) return a(1); return a(2);",
        "if (p < q && q < p + 10) return a(1); return a(2);",
        # ternary vs if/else phi
        "var r = p > q ? a(1) : a(2); return r + o.v;",
        "var r:Int; if (p > q) { r = a(1); } else { r = a(2); } return r + o.v;",
    ]
    for body in bodies:
        code = build_hl(tmp_path, "i", f(body))
        builder = _builder(code)
        # Drive the same tail `build()` does so canonicalise has run once already.
        builder.g.simplify_phis()
        builder.finish_optional_args()
        builder.normalise_dead_cells()
        builder.g.strip_nullchecks_from_pure()
        builder.merge_nullcheck_runs()
        canonicalise(builder)
        first = _snapshot(builder)
        canonicalise(builder)
        assert _snapshot(builder) == first


# -- meaning-preserving CFG edits -----------------------------------------------------


def test_jump_polarity_and_block_order_do_not_change_signature(tmp_path: Path) -> None:
    a = build_hl(tmp_path, "a", f("if (p < q) return a(1); else return a(2);"))
    b = build_hl(tmp_path, "b", f("if (p >= q) return a(2); else return a(1);"))
    assert sig(a) == sig(b)


def test_constant_guard_spelled_two_ways(tmp_path: Path) -> None:
    # A local that is provably null on every path makes the null guard constant; both
    # spellings of the guard must canonicalise to the same signature.
    a = build_hl(tmp_path, "a", f("var n:Null<Box> = null; if (n == null) return a(1); return a(2);"))
    b = build_hl(tmp_path, "b", f("var n:Null<Box> = null; if (n != null) return a(2); return a(1);"))
    assert sig(a) == sig(b)


def sig_named(code: Bytecode, func_name: str) -> str:
    func = next(f for f in code.functions if code.full_func_name(f) == func_name)
    result = signature(code, func)
    assert result.digest is not None, result.reason
    return result.digest


def test_bool_materialised_vs_fused_branch(tmp_path: Path) -> None:
    # `var b = p < q; if (b) ...` and the fused `if (p < q) ...` are one behaviour.
    a = build_hl(tmp_path, "a", f("var b = p < q; if (b) return a(1); return a(2);"))
    b = build_hl(tmp_path, "b", f("if (p < q) return a(1); return a(2);"))
    assert sig(a) == sig(b)


def test_ternary_vs_if_phi_shape(tmp_path: Path) -> None:
    # A value chosen by a ternary and one chosen by if/else assign the same phi.
    a = build_hl(tmp_path, "a", f("var r = p > q ? a(1) : a(2); return r + o.v;"))
    b = build_hl(
        tmp_path,
        "b",
        f("var r:Int; if (p > q) { r = a(1); } else { r = a(2); } return r + o.v;"),
    )
    assert sig(a) == sig(b)


def test_materialised_bool_chain_matches_fused(tmp_path: Path) -> None:
    # `var d = b1 && b2; if (d)` is the same behaviour as the fused condition;
    # the materialised `predbool` chain must canonicalise to the fused branch.
    a = build_hl(
        tmp_path,
        "a",
        f("var b1 = p < q; var b2 = q < p + 10; var d = b1 && b2; if (d) return a(p); return a(q);"),
    )
    b = build_hl(tmp_path, "b", f("if (p < q && q < p + 10) return a(p); return a(q);"))
    assert sig(a) == sig(b)


def test_predbool_fusion_negated(tmp_path: Path) -> None:
    # The negated materialisation must swap successors, not keep them.
    a = build_hl(tmp_path, "a", f("var b = !(p < q); if (b) return a(1); return a(2);"))
    b = build_hl(tmp_path, "b", f("if (p >= q) return a(1); return a(2);"))
    assert sig(a) == sig(b)


def test_tail_duplicated_tail_merges(tmp_path: Path) -> None:
    # Both arms calling the same tail function then returning: the duplicated
    # call/return blocks must canonicalise identically.
    a = build_hl(tmp_path, "a", f("var r = p < q ? a(1) : a(2); a(r); return r;"))
    b = build_hl(
        tmp_path,
        "b",
        f("var r:Int; if (p < q) { r = a(1); } else { r = a(2); } a(r); return r;"),
    )
    assert sig(a) == sig(b)


# -- soundness negatives ----------------------------------------------------------------


def test_a_changed_constant_still_differs(tmp_path: Path) -> None:
    a = build_hl(tmp_path, "a", f("var z = 1; if (z == 1) return a(p); return b(q);"))
    b = build_hl(tmp_path, "b", f("var z = 1; if (z == 2) return a(p); return b(q);"))
    assert sig(a) != sig(b)


def test_a_nullable_value_may_be_null(tmp_path: Path) -> None:
    # `n` can be null on one path; folding it away would be unsound and the signatures must differ.
    a = build_hl(tmp_path, "a", f("var n:Box = p > 3 ? null : o; if (n == null) return a(1); return n.v;"))
    b = build_hl(tmp_path, "b", f("var n:Box = p > 3 ? null : o; return n.v;"))
    assert sig(a) != sig(b)
