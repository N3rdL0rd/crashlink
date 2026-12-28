"""Small IR cases where apparently identical inline copies differ in observable effects."""

from types import SimpleNamespace

import pytest

from crashlink.core import Bytecode, Function, Obj, tIndex
from crashlink.decomp.inline_calls import InlineIndex, InlineTemplate, IRInlineCallRecovery, _Match
from crashlink.decomp.ir import (
    IRArithmetic,
    IRArrayAccess,
    IRAssign,
    IRBlock,
    IRBoolExpr,
    IRCall,
    IRConditional,
    IRConst,
    IRField,
    IRLocal,
    IRRef,
    IRReturn,
    IRStoreExpr,
    IRTernary,
    IRThrow,
)
from crashlink.decomp.opt.inliner import IRConditionInliner, IRRecomputeUseFolder
from crashlink.decomp.opt.postinc import IRIncrementAssignRecovery


def _block(code, *statements):
    block = IRBlock(code)
    block.statements = list(statements)
    return block


def _function(code, *statements):
    return SimpleNamespace(code=code, block=_block(code, *statements), func=Function(), ops=[])


def _int(code, value):
    return IRConst(code, IRConst.ConstType.INT, value=value)


def _call(code, *args):
    return IRCall(code, IRCall.CallType.NATIVE, None, list(args))


def _template(code, *statements):
    fun = Function()
    code.functions.append(fun)
    return InlineTemplate(fun, Obj(), "helper", False, [], {}, None, list(statements), None, weight=2)


def test_inline_copy_cannot_swallow_extra_branch_effects():
    code = Bytecode.create_empty()
    flag = IRLocal("flag", tIndex(3), code, reg_idx=0)
    template = _template(code, IRConditional(code, flag, _block(code, _call(code)), _block(code)))
    template.param_types = [flag.get_type()]
    template.param_regs = {0: 0}
    candidate = IRConditional(code, flag, _block(code, _call(code), _call(code)), _block(code))
    assert not _Match(code, template).seq(template.statements, [candidate])


def test_inline_guard_preserves_polarity_and_distinguishes_throw_from_return():
    code = Bytecode.create_empty()
    a, b = _int(code, 1), _int(code, 2)
    lt = IRBoolExpr(code, IRBoolExpr.CompareType.LT, a, b)
    guard = IRConditional(code, lt, _block(code, IRReturn(code)), _block(code))
    template = _template(code, guard, _call(code))
    rest, empty = _block(code, _call(code)), _block(code)
    opposite = IRBoolExpr(code, IRBoolExpr.CompareType.GTE, a, b)
    assert _Match(code, template).seq(template.statements, [IRConditional(code, opposite, rest, empty)])
    assert not _Match(code, template).seq(template.statements, [IRConditional(code, opposite, empty, rest)])
    guard.true_block.statements = [IRThrow(code, a)]
    assert not _Match(code, template).seq(template.statements, [IRConditional(code, lt, empty, rest)])


def test_inline_call_does_not_eagerly_evaluate_conditional_argument():
    code = Bytecode.create_empty()
    param = IRLocal("p", tIndex(1), code, reg_idx=0)
    flag = IRConst(code, IRConst.ConstType.BOOL, value=False)
    zero = _int(code, 0)
    template = _template(code)
    template.param_types = [param.get_type()]
    template.param_regs = {0: 0}
    template.uses[0] = 1
    pattern = IRTernary(code, flag, param, zero, tIndex(1))
    read = IRField(code, IRLocal("nullable", tIndex(1), code), "n", tIndex(1))
    match = _Match(code, template)
    assert match.node(pattern, IRTernary(code, flag, read, zero, tIndex(1)))
    assert not match.valid()


def test_inline_scratch_is_live_after_the_candidate():
    code = Bytecode.create_empty()
    scratch = IRLocal("tmp", tIndex(1), code, reg_idx=1)
    value = IRLocal("value", tIndex(1), code, reg_idx=3)
    template = _template(code, IRAssign(code, scratch, _int(code, 5)), _call(code, scratch))
    store = IRAssign(code, value, _int(code, 5))
    use = _call(code, value)
    result = IRReturn(code, value)
    function = _function(code, store, use, result)
    recovery = IRInlineCallRecovery(function)
    recovery.index = InlineIndex([template])
    recovery.own = -1
    recovery.visit_block(function.block)
    assert function.block.statements == [store, use, result]


def test_temp_read_after_call_survives_the_enclosing_join():
    code = Bytecode.create_empty()
    local = IRLocal("var1", tIndex(1), code, reg_idx=1)
    assign = IRAssign(code, local, _int(code, 42))
    call = _call(code, local)
    yes = _block(code, assign, call)
    no = _block(code, IRAssign(code, local, _int(code, 7)))
    branch = IRConditional(code, IRLocal("flag", tIndex(3), code), yes, no)
    function = _function(code, branch, IRReturn(code, local))
    IRConditionInliner(function).optimize()
    assert yes.statements == [assign, call]


def test_condition_inliner_keeps_a_read_before_short_circuit():
    code = Bytecode.create_empty()
    temp = IRLocal("var1", tIndex(1), code, reg_idx=1)
    obj = IRLocal("nullable", tIndex(1), code, reg_idx=2)
    read = IRAssign(code, temp, IRField(code, obj, "n", tIndex(1)))
    test = IRBoolExpr(code, IRBoolExpr.CompareType.LT, temp, _int(code, 5))
    flag = IRLocal("flag", tIndex(3), code, reg_idx=3)
    condition = IRBoolExpr(code, IRBoolExpr.CompareType.AND, flag, test)
    branch = IRConditional(code, condition, _block(code, _call(code)), _block(code))
    function = _function(code, read, branch)
    IRConditionInliner(function).optimize()
    assert function.block.statements == [read, branch]
    assert test.left is temp


@pytest.mark.parametrize("by_reference", [True, False])
def test_recompute_sees_writes_inside_call_arguments(by_reference):
    code = Bytecode.create_empty()
    operand = IRLocal("x", tIndex(1), code, reg_idx=0)
    temp = IRLocal("t", tIndex(1), code, reg_idx=1)

    def add():
        return IRArithmetic(code, operand, _int(code, 1), IRArithmetic.ArithmeticType.ADD)

    update = (
        IRRef(code, operand) if by_reference else IRStoreExpr(code, IRAssign(code, operand, _int(code, 8)))
    )
    result = _call(code, add())
    function = _function(code, IRAssign(code, temp, add()), _call(code, update), result)
    IRRecomputeUseFolder(function).optimize()
    assert isinstance(result.args[0], IRArithmetic)


@pytest.mark.parametrize("rebind_index", [True, False])
def test_increment_must_address_the_same_element_twice(rebind_index):
    code = Bytecode.create_empty()
    arr = IRLocal("items", tIndex(1), code, reg_idx=0)
    local = IRLocal("index", tIndex(1), code, reg_idx=1)
    index = local if rebind_index else _call(code)
    place = IRArrayAccess(code, arr, index, tIndex(1))
    step = IRArithmetic(code, local, _int(code, 1), IRArithmetic.ArithmeticType.ADD)
    step.step = True
    read = IRAssign(code, local, place)
    store = IRAssign(code, place, step)
    function = _function(code, read, store)
    IRIncrementAssignRecovery(function).optimize()
    assert function.block.statements == [read, store]
    assert read.expr is place
