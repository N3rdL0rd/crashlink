"""Batch decompilation, cache invalidation and independent bytecode edits."""

from io import BytesIO
from pathlib import Path

import pytest

from crashlink import Bytecode
from crashlink.decomp import IRClass, IRFunction
from crashlink.pseudo import function_pseudo, pseudo

ARITH = Path(__file__).parent / "haxe" / "Arithmetic.hl"
CLAZZ = Path(__file__).parent / "haxe" / "Clazz.hl"


def _image(path: Path) -> Bytecode:
    if not path.exists():
        pytest.skip("fixture image not built")
    return Bytecode.from_path(str(path))


def test_function_pseudo_never_raises_on_garbage():
    """A function object with a broken type must yield a stub, not raise."""
    code = _image(ARITH)
    func = next(f for f in code.functions if f.ops)
    # Corrupt the function's type index so IR/signature resolution fails.
    func.type.value = 10**9
    out = function_pseudo(code, func)
    assert "decompilation failed" in out


def test_pseudo_returns_stub_when_render_fails(monkeypatch):
    code = _image(ARITH)
    func = next(f for f in code.functions if f.ops)
    ir = IRFunction(code, func)
    # Sabotage the IR tree so rendering raises.
    monkeypatch.setattr(ir.block, "statements", None)
    out = pseudo(ir)
    assert "decompilation failed" in out


def test_class_body_survives_a_failing_method(monkeypatch):
    """One method whose render raises must not lose the class."""
    code = _image(CLAZZ)
    from crashlink.core import Obj
    from crashlink.pseudo import classes as pseudo_classes

    target = None
    for typ in code.types:
        d = typ.definition
        if isinstance(d, Obj) and d.name.resolve(code) == "Clazz":
            target = d
            break
    assert target is not None
    ir_class = IRClass(code, target)
    victim = ir_class.methods[0] if ir_class.methods else ir_class.static_methods[0]
    real = pseudo_classes._generate_function_pseudo
    calls = {"n": 0}

    def flaky(ir_func):
        calls["n"] += 1
        if ir_func is victim:
            raise ValueError("boom")
        return real(ir_func)

    monkeypatch.setattr(pseudo_classes, "_generate_function_pseudo", flaky)
    text, _, _ = pseudo_classes._class_body(ir_class)
    assert "decompilation failed: ValueError: boom" in text
    # The other methods still rendered normally.
    assert calls["n"] > 1


def test_class_body_survives_ir_construction_failure(monkeypatch):
    """A method whose IRFunction cannot be built becomes a stub, class survives."""
    import crashlink.decomp.function as decomp_function
    from crashlink.core import Obj
    from crashlink.pseudo.classes import _class_body

    code = _image(CLAZZ)
    target = None
    for typ in code.types:
        d = typ.definition
        if isinstance(d, Obj) and d.name.resolve(code) == "Clazz":
            target = d
            break
    assert target is not None
    # Peek at the first method findex before building, then explode it.
    victim_findex = target.protos[0].findex.value if target.protos else None
    if victim_findex is None:
        pytest.skip("Clazz has no protos")
    real = decomp_function.IRFunction

    def fake_ir_function(code, func, **kw):
        if func.findex.value == victim_findex:
            raise RuntimeError("ir exploded")
        return real(code, func, **kw)

    monkeypatch.setattr(decomp_function, "IRFunction", fake_ir_function)
    ir_class = IRClass(code, target)
    assert ir_class.failed_methods, "expected at least one failed method"
    text, _, _ = _class_body(ir_class)
    assert "decompilation failed" in text
    assert "function" in text


def test_bytecode_close_frees_indexes():
    code = _image(ARITH)
    _ = code.search_index()
    _ = code.xref_index()
    assert code._search_index is not None and code._xref_index is not None
    code.close()
    assert code._search_index is None and code._xref_index is None and code._source_map is None
    # Indexes rebuild lazily after close.
    assert code.search_index() is not None


def test_bytecode_context_manager():
    with _image(ARITH) as code:
        _ = code.search_index()
        assert code._search_index is not None
    assert code._search_index is None


def test_opcode_edits_are_local_to_one_operand():
    from crashlink.core import Opcode, Reg

    mov = Opcode("Mov")
    mov.df = {"dst": Reg(2), "src": Reg(2)}
    raw = mov.serialise()
    a = Opcode().deserialise(BytesIO(raw))
    b = Opcode().deserialise(BytesIO(raw))
    a.df["dst"].value = 7
    assert a.df["src"].value == 2
    assert b.serialise() == raw
    assert Opcode().deserialise(BytesIO(raw)).df["dst"].value == 2


def test_invalidating_code_recomputes_strict_signature():
    from crashlink.equivalence import signature

    code = _image(CLAZZ)
    func = next(f for f in code.functions if code.full_func_name(f) == "Clazz.method")
    before = signature(code, func)
    assert before
    func.ops = [func.ops[-1]]
    code.invalidate_code_caches()
    assert not before.matches(signature(code, func))
