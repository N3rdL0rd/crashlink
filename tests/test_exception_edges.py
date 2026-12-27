"""Regression checks for mixed catch/normal continuations and multi-entry cycles."""

from crashlink.core import Bytecode, Opcode
from crashlink.equivalence.names import Namer
from crashlink.opcodes import opcodes
from crashlink.core import Dyn, Fun, Function, Type, tIndex
from crashlink.equivalence.build import build
from crashlink.equivalence.lift import lift
from crashlink.equivalence.digest import digest


def op(code, **fields):
    op = Opcode(code)
    for key, value in fields.items():
        operand = Opcode.TYPE_MAP[opcodes[code][key]]()
        operand.value = value
        op.df[key] = operand
    return op


def graph(ops):
    code = Bytecode.create_empty()
    dynamic = Type()
    dynamic.kind.value = 9
    dynamic.definition = Dyn()
    code.types.append(dynamic)
    regs = [3, 4, 4, 4]
    func = Function()
    func.regs = [tIndex(r) for r in regs]
    fun = Fun()
    fun.args = list(func.regs)
    fun.ret = tIndex(4)
    typ = Type()
    typ.kind.value = 10
    typ.definition = fun
    func.type = tIndex(len(code.types))
    code.types.append(typ)
    namer = Namer(code, lambda _: "")
    cfg = lift(ops, regs, namer)
    return build(code, func, cfg, namer, True)


def shared(returned=3, normal=2):
    return graph(
        [
            op("Trap", exc=3, offset=3),
            op("NullCheck", reg=1),
            op("Mov", dst=3, src=normal),
            op("EndTrap", exc=1),
            op("Ret", ret=returned),
        ]
    )


def test_only_exceptional_edge_injects_caught_value():
    built = shared()
    normal, pad = built.lifted.blocks[0].term.succs
    (join,) = built.lifted.blocks[pad].term.succs
    assert built.lifted.preds[pad] == [0]
    assert set(built.lifted.preds[join]) == {normal, pad}
    find = built.graph.find
    result = find(built.term_nodes[join][0])
    assert result.kind == "phi"
    assert {find(v).kind for v in result.args} == {"exc", "param"}
    assert digest(built, ()) != digest(shared(normal=1), ())
    assert digest(built, ()) != digest(shared(returned=2), ())


def test_shared_catches_keep_separate_exception_histories():
    built = graph(
        [
            op("Trap", exc=3, offset=5),
            op("NullCheck", reg=1),
            op("EndTrap", exc=1),
            op("Trap", exc=3, offset=2),
            op("NullCheck", reg=2),
            op("EndTrap", exc=1),
            op("Ret", ret=3),
        ]
    )
    cfg = built.lifted
    pads = {cfg.blocks[t].term.succs[1] for t in cfg.traps}
    assert len(pads) == 2
    (join,) = {cfg.blocks[p].term.succs[0] for p in pads}
    assert len(cfg.preds[join]) == 3
    find = built.graph.find
    result = find(built.term_nodes[join][0])
    assert {find(v).attrs[0] for v in result.args if find(v).kind == "exc"} == set(cfg.traps)
    assert all(find(built.exit_mem[p]).kind == "catchmem" for p in pads)


def test_irreducible_loop_keeps_check_when_other_entry_allows_null():
    # Both entries share the same pure null node. If the first path's
    # null check is assumed to dominate the join, the other path can
    # incorrectly return r2 instead of raising an exception.
    def loop(guard):
        return graph(
            [
                op("JFalse", cond=0, offset=3),
                op("Null", dst=1),
                op("NullCheck", reg=1),
                op("JAlways", offset=2),
                op("Mov", src=2, dst=3),
                op("JAlways", offset=0),
                op("Null", dst=1),
                op("NullCheck", reg=1) if guard else op("Nop"),
                op("JTrue", cond=0, offset=-5),
                op("Ret", ret=3),
            ]
        )

    assert digest(loop(True), ()) != digest(loop(False), ())
