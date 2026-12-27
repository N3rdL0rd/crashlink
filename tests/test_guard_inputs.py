from crashlink.core import Bytecode, Type, tIndex
from crashlink.decomp.ir import IRAssign, IRBlock, IRBoolExpr, IRConditional, IRConst, IRLocal
from crashlink.decomp.opt.inliner import _guard_input

cmp = IRBoolExpr.CompareType


def test_zero_index_is_kept_only_for_matching_lower_and_upper_bounds():
    code = Bytecode.create_empty()
    index, size = [IRLocal(name, tIndex(1), code, reg_idx=i) for i, name in enumerate(("index", "size"))]

    def integer(value: int) -> IRConst:
        return IRConst(code, IRConst.ConstType.INT, value=value)

    def check(op=cmp.AND, value=0, upper=index, lower=0, length=size):
        stmt = IRAssign(code, index, integer(value))
        condition = IRBoolExpr(
            code,
            op,
            IRBoolExpr(code, cmp.GTE, index, integer(lower)),
            IRBoolExpr(code, cmp.LT, upper, length),
        )
        return _guard_input(stmt, [IRConditional(code, condition, IRBlock(code), IRBlock(code))])

    assert check()
    assert not check(op=cmp.OR)
    assert not check(value=1)
    assert not check(upper=size)
    assert not check(lower=1)
    assert not check(length=integer(5))


def test_null_callback_is_kept_when_forwarded_in_the_non_null_arm():
    code = Bytecode.create_empty()
    input_type = Type()
    input_type.kind.value = Type.Kind.FUN.value
    type_index = tIndex(len(code.types))
    code.types.append(input_type)
    callback, dest = [
        IRLocal(name, type_index, code, reg_idx=i) for i, name in enumerate(("callback", "dest"))
    ]

    def assign() -> IRAssign:
        return IRAssign(code, callback, IRConst(code, IRConst.ConstType.NULL))

    arm = IRBlock(code)
    arm.statements.append(IRAssign(code, dest, callback))
    cond = IRConditional(code, IRBoolExpr(code, cmp.NULL, callback), arm, IRBlock(code))
    assert not _guard_input(assign(), [cond])
    cond.true_block, cond.false_block = cond.false_block, cond.true_block
    stmt = assign()
    assert _guard_input(stmt, [cond])
    assert _guard_input(stmt, [])  # Later passes may no longer see the conditional.
    assert not _guard_input(assign(), [])
    input_type.kind.value = Type.Kind.OBJ.value
    assert not _guard_input(assign(), [cond])  # An object must be forwarded to a field.
