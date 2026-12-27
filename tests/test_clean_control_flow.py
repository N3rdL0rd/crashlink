"""IR-level regressions for optimizations that remove or move executable code."""

import pytest

from crashlink import Bytecode
from crashlink.core import (
    DebugInfo,
    Dyn,
    Function,
    Obj,
    Opcode,
    Proto,
    Reg,
    StringsBlock,
    Type,
    fIndex,
    fileRef,
    strRef,
    tIndex,
)
from crashlink.decomp.cfg import CFNode
from crashlink.decomp.function import IRFunction
from crashlink.decomp.ir import (
    IRAssign,
    IRBlock,
    IRBoolExpr,
    IRCall,
    IRConditional,
    IRConst,
    IRContinue,
    IREnumConstruct,
    IRField,
    IRLocal,
    IRReturn,
    IRSwitch,
    IRTryCatch,
)
from crashlink.decomp.opt.clean import (
    IRDefaultArgumentRecovery,
    IRNullableDefaultRecovery,
    IRShortCircuitValueRecovery,
    IRTypedCatchOptimizer,
)


def _block(code, *statements):
    block = IRBlock(code)
    block.statements = list(statements)
    return block


@pytest.mark.parametrize("op", [IRBoolExpr.CompareType.AND, IRBoolExpr.CompareType.OR])
def test_bool_phi_cannot_delay_a_call_until_a_short_circuit_read(op):
    code = Bytecode.create_empty()
    func = IRFunction(code, Function(), do_optimize=False, no_lift=True)
    temp = IRLocal("var2", tIndex(3), code, 2)
    flag = IRLocal("flag", tIndex(3), code, 0)
    call = IRCall(code, IRCall.CallType.CLOSURE, IRLocal("tick", tIndex(3), code), [])
    store = IRAssign(code, temp, call)
    early = IRReturn(code, IRConst(code, IRConst.ConstType.BOOL, value=False))
    branch = IRConditional(code, flag, _block(code, store), _block(code, early))
    # On the live path tick() must run even when the left operand decides the result.
    left = IRConst(code, IRConst.ConstType.BOOL, value=op == IRBoolExpr.CompareType.OR)
    result = IRReturn(code, IRBoolExpr(code, op, left, temp))
    func.block = _block(code, branch, result)
    IRShortCircuitValueRecovery(func).optimize()
    assert func.block.statements == [branch, result]
    assert branch.true_block.statements == [store]


def test_enum_default_cannot_absorb_an_argument_or_an_unrelated_store():
    code = Bytecode.create_empty()
    param = IRLocal("param", tIndex(1), code, 0)
    cond = IRBoolExpr(code, IRBoolExpr.CompareType.NULL, param)
    call = IRCall(code, IRCall.CallType.CLOSURE, IRLocal("next", tIndex(1), code), [])
    construct = IREnumConstruct(code, "Item", [call], param.type)
    body = _block(code, IRAssign(code, param, construct))
    branch = IRConditional(code, cond, body, IRBlock(code))
    assert IRNullableDefaultRecovery._prologue_entry(branch, 1) is None
    assert IRDefaultArgumentRecovery._in_place_default_entry(branch, {0}) is None

    empty = IREnumConstruct(code, "Empty", [], param.type)
    write = IRAssign(code, IRField(code, IRLocal("obj", tIndex(1), code), "count", tIndex(1)), call)
    body.statements = [write, IRAssign(code, param, empty)]
    assert IRDefaultArgumentRecovery._in_place_default_entry(branch, {0}) is None
    body.statements = [IRAssign(code, param, empty)]
    cond.op = IRBoolExpr.CompareType.NOT_NULL
    assert IRDefaultArgumentRecovery._in_place_default_entry(branch, {0}) is None


def test_switch_with_one_live_case_stops_at_outer_loop_continuation():
    code = Bytecode.create_empty()
    fn = Function()
    fn.regs = [tIndex(1)]
    func = IRFunction(code, fn, do_optimize=False, no_lift=True)
    header = CFNode([])
    switch = CFNode([Opcode("Switch", {"reg": Reg(0)})])
    tail = CFNode([Opcode("Incr", {"dst": Reg(0)})])
    header.branches = [(switch, "false"), (tail, "true")]
    switch.branches = [(header, "switch: case:0"), (tail, "switch: default")]
    tail.branches = [(header, "jump")]
    loop = func._LoopContext(header, {header, switch, tail}, None)

    # The enclosing branch owns the increment. The default must reach it
    # without inlining the increment or jumping directly to the header.
    block = func._lift_block(switch, {header}, stop_at=tail, loop_ctx=loop)
    (dispatch,) = block.statements
    assert isinstance(dispatch, IRSwitch)
    assert dispatch.default.statements == []
    (skip,) = dispatch.cases.values()
    assert isinstance(skip.statements[0], IRContinue)


def _direct_catch(terminating):
    code = Bytecode.create_empty()
    dyn = Type()
    dyn.kind.value = Type.Kind.DYN.value
    dyn.definition = Dyn()
    code.types.append(dyn)
    code.strings.value.extend(["hl.BaseType", "check"])
    base = Type()
    base.kind.value = Type.Kind.OBJ.value
    base.definition = Obj()
    base.definition.super = tIndex(-1)
    proto = Proto()
    proto.name = strRef(1)
    base.definition.protos.append(proto)
    code.types.append(base)
    code.debugfiles = StringsBlock()
    code.debugfiles.value.append("/std/hl/BaseType.hx")
    check = Function()
    check.has_debug = True
    check.debuginfo = DebugInfo()
    check.debuginfo.value.append(fileRef(0))
    code.functions.append(check)
    caller = Function()
    caller.findex = fIndex(1)
    func = IRFunction(code, caller, do_optimize=False, no_lift=True)
    caught = IRLocal("var1", tIndex(4), code, 1)
    result = IRLocal("ok", tIndex(3), code, 2)
    func.all_locals.extend([caught, result])
    target = IRConst(code, IRConst.ConstType.FUN, idx=check.findex)
    typ = IRConst(code, IRConst.ConstType.GLOBAL_OBJ, idx=tIndex(1))
    test = IRAssign(code, result, IRCall(code, IRCall.CallType.FUNC, target, [typ, caught]))
    arm = _block(code, IRReturn(code)) if terminating else IRBlock(code)
    branch = IRConditional(code, IRBoolExpr(code, IRBoolExpr.CompareType.ISTRUE, result), arm, IRBlock(code))
    tail = IRReturn(code, caught)
    trap = IRTryCatch(code, IRBlock(code), _block(code, test, branch, tail), caught)
    func.block.statements.append(trap)
    return func, trap, tail


def test_flat_dynamic_catch_keeps_its_binding_and_does_not_run_after_the_try():
    func, trap, tail = _direct_catch(terminating=True)
    IRTypedCatchOptimizer(func).optimize()
    assert func.block.statements == [trap]
    ((binding, handler),) = trap.extra_catches
    assert handler.statements == [tail]
    assert tail.value is binding


def test_fallthrough_check_does_not_make_the_rest_of_a_handler_exclusive():
    func, trap, tail = _direct_catch(terminating=False)
    IRTypedCatchOptimizer(func).optimize()
    assert not trap.extra_catches
    assert trap.catch_block.statements[-1] is tail
