"""The final inliner pass folds effect-free single-use temps of debug-info functions.

The IR here is built by hand so each case isolates one ordering rule: a folded
read must run at the same point, the same number of times, and see the same
memory as before.
"""

import itertools
from types import SimpleNamespace
from typing import List, cast

from crashlink.core import Bytecode, Function, tIndex
from crashlink.decomp.ir import (
    IRArithmetic,
    IRAssign,
    IRBlock,
    IRBoolExpr,
    IRCall,
    IRConditional,
    IRConst,
    IRField,
    IRLocal,
    IRReturn,
    IRStatement,
    IRTernary,
    IRWhileLoop,
)
from crashlink.decomp.opt.inliner import IRTempAssignmentInliner

INT, BOOL = tIndex(1), tIndex(3)
ADD, LT = IRArithmetic.ArithmeticType.ADD, IRBoolExpr.CompareType.LT


def _function(code: Bytecode, statements: List[IRStatement], debug: bool = True):
    block = IRBlock(code)
    block.statements = statements
    func = Function()
    func.has_debug = debug
    return SimpleNamespace(code=code, func=func, ops=[], block=block, locals=[])


_registers = itertools.count(1)


def _local(code: Bytecode, name: str, type: tIndex) -> IRLocal:
    """A local with its own register: sharing one is read as the same storage."""
    return IRLocal(name, type, code, reg_idx=next(_registers))


def _int(code: Bytecode, value: int) -> IRConst:
    return IRConst(code, IRConst.ConstType.INT, value=value)


def _block(code: Bytecode, *statements: IRStatement) -> IRBlock:
    block = IRBlock(code)
    block.statements = list(statements)
    return block


def _final(function) -> None:
    IRTempAssignmentInliner(function, aggressive=False, move_into_reads=True, final=True).optimize()


def _plain(function) -> None:
    IRTempAssignmentInliner(function, aggressive=False, move_into_reads=True).optimize()


def _pos_plus_four(code: Bytecode):
    obj = _local(code, "obj", INT)
    return obj, IRArithmetic(code, IRField(code, obj, "pos", INT), _int(code, 4), ADD)


def test_field_arithmetic_folds_into_the_next_condition():
    code = Bytecode.create_empty()
    obj, offset = _pos_plus_four(code)
    temp = _local(code, "var1", INT)
    condition = IRBoolExpr(code, LT, IRField(code, obj, "size", INT), temp)
    guard = IRConditional(code, condition, _block(code, IRReturn(code, _int(code, 1))), IRBlock(code))
    function = _function(code, [IRAssign(code, temp, offset), guard])
    _final(function)
    assert function.block.statements == [guard]
    assert cast(IRBoolExpr, guard.condition).right is offset


def test_only_the_final_pass_folds_field_arithmetic():
    # The earlier passes feed pattern recovery that matches the unfolded statements.
    code = Bytecode.create_empty()
    obj, offset = _pos_plus_four(code)
    temp = _local(code, "var1", INT)
    condition = IRBoolExpr(code, LT, IRField(code, obj, "size", INT), temp)
    guard = IRConditional(code, condition, _block(code, IRReturn(code, _int(code, 1))), IRBlock(code))
    function = _function(code, [IRAssign(code, temp, offset), guard])
    _plain(function)
    assert len(function.block.statements) == 2


def test_functions_without_debug_info_are_left_alone():
    code = Bytecode.create_empty()
    obj, offset = _pos_plus_four(code)
    temp = _local(code, "var1", INT)
    condition = IRBoolExpr(code, LT, IRField(code, obj, "size", INT), temp)
    guard = IRConditional(code, condition, _block(code, IRReturn(code, _int(code, 1))), IRBlock(code))
    function = _function(code, [IRAssign(code, temp, offset), guard], debug=False)
    _final(function)
    assert len(function.block.statements) == 2


def test_field_read_is_not_moved_behind_a_call():
    # `t = obj.pos + 4; f(); r = t + 1`: the call may write `obj.pos`, so the read stays first.
    code = Bytecode.create_empty()
    obj, offset = _pos_plus_four(code)
    temp, result = _local(code, "var1", INT), _local(code, "result", INT)
    call = IRCall(code, IRCall.CallType.NATIVE, None, [])
    use = IRAssign(code, result, IRArithmetic(code, temp, _int(code, 1), ADD))
    function = _function(code, [IRAssign(code, temp, offset), call, use])
    _final(function)
    assert len(function.block.statements) == 3


def test_field_read_is_not_moved_behind_an_argument_call():
    # `r = g(f(), t)`: the arguments run left to right, so `f()` runs before `t` is read.
    code = Bytecode.create_empty()
    obj, offset = _pos_plus_four(code)
    temp = _local(code, "var1", INT)
    inner = IRCall(code, IRCall.CallType.NATIVE, None, [])
    outer = IRCall(code, IRCall.CallType.NATIVE, None, [inner, temp])
    function = _function(code, [IRAssign(code, temp, offset), outer])
    _final(function)
    assert len(function.block.statements) == 2


def test_field_read_is_not_moved_into_a_branch():
    # The read would run only when the branch does, and throw (or not) differently.
    code = Bytecode.create_empty()
    obj, offset = _pos_plus_four(code)
    temp, flag = _local(code, "var1", INT), _local(code, "flag", BOOL)
    guard = IRConditional(code, flag, _block(code, IRReturn(code, temp)), IRBlock(code))
    function = _function(code, [IRAssign(code, temp, offset), guard])
    _final(function)
    assert len(function.block.statements) == 2


def test_field_read_is_not_moved_across_a_store_to_that_field():
    code = Bytecode.create_empty()
    obj = _local(code, "obj", INT)
    temp, result = _local(code, "var1", INT), _local(code, "result", INT)
    store = IRAssign(code, IRField(code, obj, "pos", INT), _int(code, 9))
    use = IRAssign(code, result, IRArithmetic(code, temp, _int(code, 1), ADD))
    function = _function(code, [IRAssign(code, temp, IRField(code, obj, "pos", INT)), store, use])
    _final(function)
    assert len(function.block.statements) == 3


def test_ternary_that_joined_into_a_returned_temp_keeps_its_temp():
    # `return c ? a : b` compiles to a different CFG than `t = c ? a : b; return t`.
    code = Bytecode.create_empty()
    temp, flag = _local(code, "var1", INT), _local(code, "flag", BOOL)
    join = IRTernary(code, flag, _int(code, 1), _int(code, 2), INT)
    function = _function(code, [IRAssign(code, temp, join), IRReturn(code, temp)])
    _final(function)
    assert len(function.block.statements) == 2


def _loop(code: Bytecode, trailing: List[IRStatement]):
    obj = _local(code, "obj", INT)
    temp, other, result, copy = (_local(code, name, INT) for name in ("var1", "other", "result", "copy"))
    flag = _local(code, "flag", BOOL)
    body = _block(
        code,
        IRAssign(code, temp, IRField(code, obj, "pos", INT)),
        IRAssign(code, other, IRField(code, obj, "size", INT)),
        IRAssign(code, result, IRArithmetic(code, temp, other, ADD)),
        IRAssign(code, copy, other),
    )
    return _function(code, [IRWhileLoop(code, flag, body), *trailing]), body, temp


def test_single_use_temp_in_a_loop_folds_across_local_assignments_only_in_the_final_pass():
    code = Bytecode.create_empty()
    function, body, _ = _loop(code, [])
    _plain(function)
    assert len(body.statements) == 4
    function, body, _ = _loop(code, [])
    _final(function)
    assert len(body.statements) == 3
    folded = body.statements[1]
    assert isinstance(folded, IRAssign) and isinstance(folded.expr, IRArithmetic)
    assert isinstance(folded.expr.left, IRField)


def test_loop_temp_that_is_read_again_elsewhere_stays():
    code = Bytecode.create_empty()
    function, body, temp = _loop(code, [])
    function.block.statements.append(IRAssign(code, _local(code, "later", INT), temp))
    _final(function)
    assert len(body.statements) == 4
