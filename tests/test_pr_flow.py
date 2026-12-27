from types import SimpleNamespace
from typing import cast

import pytest

from crashlink.asm import AsmFile
from crashlink.core import Bytecode, Function, tIndex
from crashlink.decomp.function import IRFunction
from crashlink.decomp.ir import (
    IRArithmetic,
    IRAssign,
    IRBlock,
    IRBoolExpr,
    IRCall,
    IRCast,
    IRConditional,
    IRConst,
    IRField,
    IRLocal,
    IRReturn,
    IRTernary,
)
from crashlink.decomp.opt.clean import IRBranchValueRecovery, IRShortCircuitValueRecovery

cmp = IRBoolExpr.CompareType


def _block(code, *statements):
    block = IRBlock(code)
    block.statements = list(statements)
    return block


def test_shared_comparison_still_needs_the_call_result_on_its_second_use():
    code = Bytecode.create_empty()
    temp = IRLocal("var1", tIndex(2), code, reg_idx=1)
    bound = IRLocal("bound", tIndex(2), code, reg_idx=2)
    ok = IRLocal("ok", tIndex(3), code, reg_idx=3)
    call = IRAssign(code, temp, IRCall(code, IRCall.CallType.THIS, None, []))
    limit = IRArithmetic(code, bound, bound, IRArithmetic.ArithmeticType.ADD)
    comparison = IRBoolExpr(code, cmp.GTE, limit, temp)
    guard = IRBoolExpr(code, cmp.AND, IRBoolExpr(code, cmp.ISTRUE, ok), IRBoolExpr(code, cmp.TRUE))
    branch = IRConditional(
        code,
        guard,
        _block(code, call, IRAssign(code, ok, comparison)),
        _block(code, IRAssign(code, ok, IRConst(code, IRConst.ConstType.BOOL, value=False))),
    )
    block = _block(code, branch, IRReturn(code, comparison))
    IRShortCircuitValueRecovery(cast(IRFunction, SimpleNamespace(code=code, block=block))).optimize()
    assert block.statements[0] is branch
    assert branch.true_block.statements[0] is call


@pytest.mark.parametrize("alias", [True, False])
def test_numeric_join_keeps_stores_visible_through_another_name(alias):
    code = Bytecode.create_empty()
    temp = IRLocal("var1", tIndex(2), code, reg_idx=1)
    source = IRLocal("source", tIndex(1), code, reg_idx=2)
    dest = IRLocal("dest", tIndex(2), code, reg_idx=3)
    previous = IRLocal("previous", tIndex(2), code, reg_idx=4)
    flag = IRLocal("flag", tIndex(3), code, reg_idx=5)
    condition = IRBoolExpr(code, cmp.ISTRUE, flag)
    converted = IRCast(code, tIndex(2), source)
    branch = IRConditional(
        code,
        condition,
        _block(code, IRAssign(code, temp, converted)),
        _block(code, IRAssign(code, temp, previous)),
    )
    copy = IRAssign(code, dest, temp)
    result = IRLocal("observed", tIndex(2), code, reg_idx=1) if alias else dest
    block = _block(code, branch, copy, IRReturn(code, result))
    IRBranchValueRecovery(cast(IRFunction, SimpleNamespace(code=code, block=block))).optimize()
    if alias:
        assert block.statements[:2] == [branch, copy]
        assert copy.expr is temp
    else:
        assert block.statements[0] is copy
        assert isinstance(copy.expr, IRTernary)
        assert copy.expr.condition is condition
        assert copy.expr.then_expr is converted and copy.expr.else_expr is previous


@pytest.mark.parametrize("escaped", [True, False])
def test_guarded_receiver_keeps_field_store_observed_through_ref(escaped):
    # Both exits kill reg2 or never read it directly. Only the pointer sees
    # the write to reg2 in the middle of the short-circuit test.
    source = f""".version 5
.types
    I32
    Bool
    Ref t@1
    .obj "Node"
        .fields
            "value" t@1
            "child" t@4
        .protos
            "read" f@1 -1
    Fun (t@4) -> t@1
    Fun (t@4, t@2) -> t@1
.f@1
    .type t@5
    .regs t@4 t@1
    .ops
        Field reg1, reg0, 0
        Ret reg1
.f@0
    .type t@6
    .regs t@4 t@2 t@1 t@3 t@4 t@4 t@1
    .ops
        {"Ref reg3, reg2" if escaped else "Nop"}
        JFalse reg1, miss
        Field reg2, reg0, 0
        Field reg4, reg0, 1
        JNotNull reg4, nonnull
        Null reg5
        JAlways join
        .label nonnull
        Field reg4, reg0, 1
        NullCheck reg4
        Field reg5, reg4, 1
        .label join
        NullCheck reg5
        Call1 reg6, f@1, reg5
        JSLt reg2, reg6, miss
        {"Unref reg6, reg3" if escaped else "Int reg6, 1"}
        Ret reg6
        .label miss
        Int reg6, 0
        Ret reg6
.entrypoint f@0
"""
    code = AsmFile(source).assemble()
    fn = code.fn(0)
    assert isinstance(fn, Function)
    ir = IRFunction(code, fn, do_optimize=False)
    guard = next(stmt for stmt in ir.block.statements if isinstance(stmt, IRConditional))
    if escaped:
        assert any(
            isinstance(stmt, IRAssign) and isinstance(stmt.expr, IRField) and stmt.expr.field_name == "value"
            for stmt in guard.true_block.statements
        )
    else:
        assert isinstance(guard.condition, IRBoolExpr) and guard.condition.op == cmp.AND
        test = guard.condition.right
        assert isinstance(test, IRBoolExpr) and test.op == cmp.GTE
        assert isinstance(test.right, IRCall) and isinstance(test.right.args[0], IRTernary)
