from pathlib import Path

from crashlink.core import Bytecode, SourceKind, XrefIndex

CLAZZ = str(Path(__file__).parent / "haxe" / "Clazz.hl")


def test_streamed_load_visits_every_function_and_drops_bodies():
    full = Bytecode.from_path(CLAZZ)
    seen = []
    ops_when_seen = []

    def visit(code, func):
        seen.append(func.findex.value)
        ops_when_seen.append(len(func.ops))
        assert code.types and len(code.functions) < len(full.functions)

    streamed = Bytecode.from_path(CLAZZ, function_visitor=visit)
    assert seen == [f.findex.value for f in full.functions]
    assert ops_when_seen == [len(f.ops) for f in full.functions]
    assert [f.findex.value for f in streamed.functions] == seen
    assert all(not f.ops and not f.regs and f.debuginfo is None for f in streamed.functions)
    assert [f.nops.value for f in streamed.functions] == [f.nops.value for f in full.functions]


def test_per_function_refs_add_up_to_the_whole_program_index():
    code = Bytecode.from_path(CLAZZ)
    whole = code.xref_index()
    piecewise = XrefIndex()
    owners = {id(t.definition): i for i, t in enumerate(code.types)}
    cache = {}
    for func in code.functions:
        XrefIndex.add_function_refs(piecewise, code, func, owners, cache)
    for func in code.functions:
        fi = func.findex.value
        assert piecewise.refs_from(SourceKind.FUNCTION, fi) == whole.refs_from(SourceKind.FUNCTION, fi)
