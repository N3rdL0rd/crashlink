"""Regression cases for temporary lifetimes and optional argument rendering."""

from types import SimpleNamespace

import pytest

from crashlink.core import Bytecode, Fun, Function, Null, Opcode, Ref, Reg, Type, VarInt, tIndex
from crashlink.decomp.ir import (
    IRArrayAccess,
    IRAssign,
    IRBlock,
    IRCall,
    IRConst,
    IRField,
    IRLocal,
    IRRef,
    IRReturn,
    IRStringConvert,
    IRSwitch,
)
from crashlink.decomp.opt.clean import IRDefaultArgumentRecovery
from crashlink.decomp.opt.inliner import IRTempAssignmentInliner
from crashlink.pseudo.render import _call_args


def _function(code, *statements):
    block = IRBlock(code)
    block.statements = list(statements)
    return SimpleNamespace(code=code, func=Function(), block=block, ops=[])


def test_array_snapshot_precedes_an_argument_that_can_change_it():
    code = Bytecode.create_empty()
    array = IRLocal("array", tIndex(1), code, reg_idx=0)
    temp = IRLocal("var1", tIndex(1), code, reg_idx=1)
    read = IRArrayAccess(code, array, IRConst(code, IRConst.ConstType.INT, value=0), tIndex(1))
    update = IRCall(code, IRCall.CallType.THIS, None, [array])
    consume = IRCall(code, IRCall.CallType.THIS, None, [update, temp])
    snapshot = IRAssign(code, temp, read)
    function = _function(code, snapshot, IRReturn(code, consume))
    IRTempAssignmentInliner(function).optimize()
    assert function.block.statements[0] is snapshot
    assert consume.args == [update, temp]


@pytest.mark.parametrize("store", [False, True])
def test_array_read_inlines_at_the_first_unconditional_use(store):
    code = Bytecode.create_empty()
    array = IRLocal("array", tIndex(1), code, reg_idx=0)
    temp = IRLocal("var1", tIndex(1), code, reg_idx=1)
    zero = IRConst(code, IRConst.ConstType.INT, value=0)
    read = IRArrayAccess(code, array, zero, tIndex(1))
    destination = IRField(code, temp, "value", tIndex(1))
    convert = IRStringConvert(code, temp)
    use = IRAssign(code, destination, zero) if store else IRReturn(code, convert)
    function = _function(code, IRAssign(code, temp, read), use)
    IRTempAssignmentInliner(function).optimize()
    assert function.block.statements == [use]
    assert (destination.target if store else convert.value) is read


@pytest.mark.parametrize("escaped", [False, True])
def test_switch_register_reuse_requires_no_earlier_escape(escaped):
    code = Bytecode.create_empty()
    obj = IRLocal("this", tIndex(1), code, reg_idx=0)
    temp = IRLocal("var1", tIndex(1), code, reg_idx=1)
    alias = IRLocal("cell", tIndex(1), code, reg_idx=1)
    alias.web = 2
    save = IRCall(code, IRCall.CallType.THIS, None, [IRRef(code, alias)])
    read = IRField(code, obj, "kind", tIndex(1))
    snapshot = IRAssign(code, temp, read)
    snapshot.src_op_idx = 0
    branch = IRBlock(code)
    branch.statements = [IRAssign(code, alias, IRField(code, obj, "count", tIndex(1))), save]
    switch = IRSwitch(code, temp, {IRConst(code, IRConst.ConstType.INT, value=0): branch}, IRBlock(code))
    function = _function(code, snapshot, switch)
    # A later case overwrites the register and then takes its address. That
    # says nothing about a reference already held by the default case.
    function.ops = [
        Opcode("GetThis", {"dst": Reg(1)}),
        Opcode("Switch", {"reg": Reg(1)}),
        Opcode("GetGlobal"),
        Opcode("GetThis", {"dst": Reg(1)}),
        Opcode("Ref", {"src": Reg(1)}),
    ]
    if escaped:
        function.block.statements.insert(0, IRCall(code, IRCall.CallType.THIS, None, [IRRef(code, alias)]))
        switch.default.statements.append(IRCall(code, IRCall.CallType.THIS, None, []))
    IRTempAssignmentInliner(function, aggressive=True).optimize()
    assert (snapshot in function.block.statements) == escaped
    assert switch.value is (temp if escaped else read)


def _bool_ref_call(optional):
    code = Bytecode.create_empty()
    ref, number, signature = Ref(), Null(), Fun()
    ref.type = tIndex(3)
    number.type = tIndex(1)
    signature.args = [tIndex(4), tIndex(5)] if optional else [tIndex(4)]
    for kind, definition in ((Type.Kind.REF, ref), (Type.Kind.NULL, number), (Type.Kind.FUN, signature)):
        typ = Type()
        typ.kind.value = kind.value
        typ.definition = definition
        code.types.append(typ)
    callee = Function()
    callee.type = tIndex(6)
    callee.regs = [*signature.args, tIndex(3)]
    if optional:
        callee.ops = [
            Opcode("JNotNull", {"reg": Reg(0), "offset": VarInt(2)}),
            Opcode("Bool", {"dst": Reg(2), "value": VarInt(0)}),
            Opcode("JAlways", {"offset": VarInt(1)}),
            Opcode("Unref", {"src": Reg(0), "dst": Reg(2)}),
        ]
    code.functions.append(callee)
    code.set_meta()
    target = IRConst(code, IRConst.ConstType.FUN, callee.findex)
    return code, IRCall(
        code, IRCall.CallType.FUNC, target, [IRConst(code, IRConst.ConstType.NULL) for _ in signature.args]
    )


def test_null_is_a_real_argument_for_a_required_reference():
    code, call = _bool_ref_call(optional=False)
    assert _call_args(call, code, None) == ["null"]


def test_explicit_typed_null_is_not_an_omitted_reference():
    code, call = _bool_ref_call(optional=True)
    call.typed_null_args = frozenset({0})
    assert _call_args(call, code, None) == ["(null : Null<Bool>)", "null"]


def test_omitted_bool_before_nullable_number_is_not_an_explicit_false():
    code, call = _bool_ref_call(optional=True)
    IRDefaultArgumentRecovery(_function(code, call)).optimize()
    assert _call_args(call, code, None) == ["(null : Null<Int>)"]
    call.args[0] = IRConst(code, IRConst.ConstType.BOOL, value=False)
    assert _call_args(call, code, None) == ["false", "null"]
