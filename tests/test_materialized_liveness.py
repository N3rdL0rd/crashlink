"""Synthetic HashLink control flow, independent of any game image."""

import pytest

from crashlink.core import Bytecode, Opcode
from crashlink.equivalence.lift import lift
from crashlink.equivalence.names import Namer
from crashlink.opcodes import opcodes


def op(code, **fields):
    op = Opcode(code)
    for key, value in fields.items():
        operand = Opcode.TYPE_MAP[opcodes[code][key]]()
        operand.value = value
        op.df[key] = operand
    return op


def ret(r):
    return op("Ret", ret=r)


def diamond(tail, negate=False, trapped=False):
    ops = [
        op("JTrue", cond=0, offset=2),
        op("Bool", dst=1, value=False),
        op("JAlways", offset=1),
        op("Bool", dst=1, value=True),
    ]
    if negate:
        ops.append(op("Not", dst=1, src=1))
    ops += [op("JFalse", cond=1, offset=1), *tail]
    if trapped:
        ops = [op("Trap", exc=3, offset=len(ops)), *ops, ret(1)]
    cfg = lift(ops, [3] * 4, Namer(Bytecode.create_empty(), lambda _: ""))
    return sum(i.op == "Bool" for b in cfg.blocks for i in b.ops)


@pytest.mark.parametrize("negate", [False, True])
@pytest.mark.parametrize(
    "tail",
    [
        [ret(1), ret(2)],
        [ret(0), ret(1)],
        [ret(0), op("Not", dst=1, src=1), ret(1)],
        [ret(0), op("JTrue", cond=2, offset=1), ret(1), ret(2)],
        [ret(0), op("JTrue", cond=2, offset=-1), ret(1)],
    ],
)
def test_later_read_keeps_both_stores(tail, negate):
    assert diamond(tail, negate) == 2


@pytest.mark.parametrize("negate", [False, True])
def test_dead_or_redefined_boolean_can_fold(negate):
    assert diamond([ret(0), ret(2)], negate) == 0
    assert diamond([ret(0), op("Mov", dst=1, src=2), ret(1)], negate) == 0


def test_handler_may_observe_value():
    assert diamond([ret(0), ret(2)], trapped=True) == 2


def test_loop_join_at_entry_still_tests_the_incoming_argument():
    ops = [
        op("JFalse", cond=1, offset=1),
        ret(2),
        op("JTrue", cond=0, offset=2),
        op("Bool", dst=1, value=False),
        op("JAlways", offset=-5),
        op("Bool", dst=1, value=True),
        op("JAlways", offset=-7),
    ]
    cfg = lift(ops, [3] * 3, Namer(Bytecode.create_empty(), lambda _: ""))
    assert cfg.blocks[0].term.regs == (1,)
    assert cfg.blocks[cfg.blocks[0].term.succs[0]].term.kind == "ret"


def test_inverting_stores_and_branch_changes_return_value():
    # Both versions reach the first return when r0 is true. One returns true
    # there and the other returns false. Erasing the stores loses that fact.
    def shape(invert):
        ops = [
            op("JTrue", cond=0, offset=2),
            op("Bool", dst=1, value=invert),
            op("JAlways", offset=1),
            op("Bool", dst=1, value=not invert),
            op("JTrue" if invert else "JFalse", cond=1, offset=1),
            ret(1),
            ret(2),
        ]
        blocks = lift(ops, [3] * 3, Namer(Bytecode.create_empty(), lambda _: "")).blocks
        return [(tuple(i.serialise() for i in b.ops), b.term) for b in blocks]

    assert shape(False) != shape(True)
