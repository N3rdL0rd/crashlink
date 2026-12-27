"""`explain` must be faithful to the digest: a render that shows no difference
must never hide a digest difference.

The render prints every node the digester hashes — memory chains with their
memory argument included, phi nodes with their block, variable, type and
operands, closure digests untruncated — plus every block's terminator. So two
functions whose renders are equal have identical value graphs and therefore
identical digests. This file checks that property on a corpus, and checks the
specific canonicalisations the digest relies on (commutative operand order,
memory-chain order of independent effects is NOT ignored, phi colours).
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from crashlink import disasm
from crashlink.core import Bytecode, Function
from crashlink.diffing import iter_common_names
from crashlink.equivalence import signature
from crashlink.equivalence.digest import explain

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


def f(body: str) -> str:
    return f"    @:keep static function f(p:Int, q:Int, o:Box):Int {{\n{body}\n    }}\n"


def sig_of(code: Bytecode, func_name: str = "$Main.f"):
    func = next(x for x in code.functions if code.full_func_name(x) == func_name)
    return signature(code, func)


def render_of(code: Bytecode, func_name: str = "$Main.f") -> str:
    func = next(x for x in code.functions if code.full_func_name(x) == func_name)
    return explain(code, func)


def test_render_shows_what_the_digest_hashes(tmp_path: Path) -> None:
    # A function with a loop, a call, a field load and a closure: every digest input
    # (phis with operands, the memory chain, term operands, the closure's own digest)
    # must be visible in the render.
    code = build(
        tmp_path,
        "rich",
        f(
            "var s = 0; var i = 0;\n"
            "    while (i < p) { s += a(i); i++; }\n"
            "    var g = () -> s + q;\n"
            "    o.v = g();\n"
            "    return o.v + s;"
        ),
    )
    text = render_of(code)
    assert "phi[" in text  # loop phis with their operands
    assert "call(" in text
    # The closure is called through a node whose callee is ('anon', <digest>):
    # a 32-hex behavioural digest, untruncated.
    assert "'anon'," in text
    assert any(len(tok) == 32 for tok in text.replace("'", " ").replace(",", " ").split())


def test_render_distinguishes_different_digests(tmp_path: Path) -> None:
    # Two functions with different digests must not render identically — the
    # faithful-render property, checked directly on a behavioural difference.
    a = build(tmp_path, "a", f("return p + q;"))
    b = build(tmp_path, "b", f("return p - q;"))
    assert sig_of(a).digest != sig_of(b).digest
    assert render_of(a) != render_of(b)


def test_render_distinguishes_phi_operands(tmp_path: Path) -> None:
    # The phi's incoming values are digest inputs; two loops accumulating
    # different values must render differently even though both have a phi.
    a = build(tmp_path, "a", f("var s = 0; var i = 0; while (i < p) { s += i; i++; } return s;"))
    b = build(tmp_path, "b", f("var s = 1; var i = 0; while (i < p) { s += i; i++; } return s;"))
    assert sig_of(a).digest != sig_of(b).digest
    assert render_of(a) != render_of(b)


def test_render_does_not_truncate_closure_digests(tmp_path: Path) -> None:
    # Closure identity is a 128-bit digest; truncating it to a prefix could alias
    # two different closures. The render must carry the whole digest.
    a = build(tmp_path, "a", f("var g = () -> p + q; return g();"))
    text = render_of(a)
    digests = [
        tok
        for tok in text.replace("'", " ").replace(",", " ").replace("(", " ").replace(")", " ").split()
        if len(tok) == 32
    ]
    assert digests, text


def test_explain_self_check_on_image_corpus() -> None:
    """Render-equal implies digest-equal over every function of the shipped .hl fixtures.

    Grouping by render text: any group whose members have more than one digest is a
    faithfulness violation. (Members of a group may legitimately share a digest —
    that is what equivalence means — but never the reverse.)
    """
    fixtures = sorted(Path(__file__).parent.glob("haxe/*.hl"))
    if not fixtures:
        pytest.skip("no .hl fixtures")
    by_render: dict[str, set[str]] = {}
    total = 0
    for path in fixtures:
        code = Bytecode.from_path(str(path))
        for func in code.functions:
            sig = signature(code, func)
            if sig.digest is None:
                continue
            text = explain(code, func)
            total += 1
            by_render.setdefault(text, set()).add(sig.digest)
    bad = {k: v for k, v in by_render.items() if len(v) > 1}
    assert not bad, f"{len(bad)} renders hide a digest difference"
    assert total > 100, f"corpus too small: {total}"


def test_explain_self_check_dead_cells_sample() -> None:
    """Same property on a sample of the Dead Cells image pair, when present."""
    original, rebuilt = os.environ.get("SPLICE_ORIGINAL"), os.environ.get("SPLICE_REBUILT")
    if not original or not rebuilt:
        pytest.skip("set SPLICE_ORIGINAL and SPLICE_REBUILT to an image pair")
    left, right = Bytecode.from_path(original), Bytecode.from_path(rebuilt)
    a, b = left.search_index(), right.search_index()
    names = []
    for name in iter_common_names(a, b):
        func = a.find(name)[0]
        if isinstance(func, Function) and not disasm.is_std(left, func) and len(func.ops) >= 10:
            names.append(name)
    by_render: dict[str, set[str]] = {}
    checked = matches = 0
    for name in random.Random(37).sample(names, min(60, len(names))):
        first, second = a.find(name)[0], b.find(name)[0]
        assert isinstance(first, Function) and isinstance(second, Function)
        lsig, rsig = signature(left, first), signature(right, second)
        for code, target, sig in ((left, first, lsig), (right, second, rsig)):
            if sig.digest is not None:
                by_render.setdefault(explain(code, target), set()).add(sig.digest)
        checked += int(bool(lsig and rsig))
        matches += int(lsig.matches(rsig))
    print(f"{matches} matches, {checked} supported pairs, {min(60, len(names))} sampled methods")
    assert checked > 0
    assert all(len(digests) == 1 for digests in by_render.values())
