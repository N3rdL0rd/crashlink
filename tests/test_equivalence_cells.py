"""Signature regressions for exact register aliases and dispatch slots in HashLink bytecode."""

from textwrap import dedent, indent

from crashlink.asm import AsmFile
from crashlink.equivalence import signature


def _sig(ops: str, regs: str, nargs: int = 0, functions: str = "", types: str = "") -> str:
    source = f""".version 5
.types
    I32
    Ref t@1
    Dyn
    Null t@1
{types}
.f@0
    .returns t@1
    .args {nargs}
    .regs {regs}
    .ops
{indent(dedent(ops).strip(), "        ")}
{functions}
.entrypoint f@0
"""
    code = AsmFile(source).assemble()
    result = signature(code, code.functions[0])
    assert result.digest is not None, result.reason
    return result.digest


_DEFAULT = """
.f@1
    .returns t@1
    .args 1
    .regs t@2 t@1 t@1
    .ops
        JNotNull reg0, 2
        Int reg1, 7
        JAlways 1
        Unref reg1, reg0
"""


def test_runtime_comparison_preserves_operand_order_and_effects() -> None:
    regs = "t@3 t@3 t@1"
    end = "Int reg2, 0\nRet reg2"
    first = _sig("JEq reg0, reg1, 0\n" + end, regs, 2)
    assert first != _sig("JEq reg1, reg0, 0\n" + end, regs, 2)
    assert first != _sig(end, regs, 2)


def test_reading_a_type_id_requires_a_non_null_type() -> None:
    args = ("t@5 t@1", 1, "", "    Type")
    end = "Int reg1, 0\nRet reg1"
    assert _sig("GetTID reg1, reg0\n" + end, *args) != _sig(end, *args)


def test_i64_increment_is_not_full_width_addition() -> None:
    args = ("t@5 t@5 t@6 t@1", 1, "", "    I64\n    F64")
    end = "\nToSFloat reg2, reg0\nToInt reg3, reg2\nRet reg3"
    assert _sig("Incr reg0" + end, *args) != _sig("Int reg1, 1\nAdd reg0, reg0, reg1" + end, *args)


def test_f32_literals_round_before_arithmetic() -> None:
    ops = """
        Float reg0, 16777217.0
        Float reg1, 16777216.0
        Sub reg0, reg0, reg1
        ToInt reg2, reg0
        Ret reg2
    """
    zero = _sig("Int reg0, 0\nRet reg0", "t@1")
    one = _sig("Int reg0, 1\nRet reg0", "t@1")
    assert _sig(ops, "t@5 t@5 t@1", types="    F32") == zero
    assert _sig(ops, "t@5 t@5 t@1", types="    F64") == one


def test_default_key_uses_the_float_register_precision() -> None:
    callee = """
.f@1
    .returns t@1
    .args 1
    .regs t@6 t@5 t@1
    .ops
        JNotNull reg0, 2
        Float reg1, 16777217.0
        JAlways 1
        Unref reg1, reg0
        ToInt reg2, reg1
        Ret reg2
"""
    args = ("t@5 t@6 t@1", 0, callee, "    F32\n    Ref t@5")
    ops = "Float reg0, {}\nRef reg1, reg0\nCall1 reg2, f@1, reg1\nRet reg2"
    omitted = _sig("Null reg1\nCall1 reg2, f@1, reg1\nRet reg2", *args)
    assert _sig(ops.format("16777216.0"), *args) == omitted
    assert _sig(ops.format("16777218.0"), *args) != omitted


def test_ref_observes_writes_between_address_and_call() -> None:
    def caller(arg: str, value: int) -> str:
        return _sig(
            f"""
            Int reg0, 7
            {arg}
            Int reg0, {value}
            Call1 reg2, f@1, reg1
            Ret reg2
            """,
            "t@1 t@2 t@1",
            functions=_DEFAULT + "        Ret reg1\n",
        )

    omitted = caller("Null reg1", 8)
    assert caller("Ref reg1, reg0", 7) == omitted
    assert caller("Ref reg1, reg0", 8) != omitted


def test_cell_writes_before_a_call_do_not_depend_on_register_numbers() -> None:
    def caller(first: str, second: str, values: tuple[int, int] = (8, 9)) -> str:
        return _sig(
            f"""
            Int {first}, {values[0]}
            Int {second}, {values[1]}
            Ref reg2, {first}
            Ref reg3, {second}
            Call1 reg4, f@1, reg2
            Call1 reg4, f@1, reg3
            Ret reg4
            """,
            "t@1 t@1 t@2 t@2 t@1",
            functions=_DEFAULT + "        Ret reg1\n",
        )

    assert caller("reg0", "reg1") == caller("reg1", "reg0")
    assert caller("reg0", "reg1") != caller("reg1", "reg0", (9, 8))


def test_default_guard_does_not_hide_a_conditional_reuse_of_the_ref() -> None:
    # The branch skips the overwrite for 7. The second null test therefore
    # distinguishes omission from an explicit reference to the default.
    callee = (
        _DEFAULT
        + """        Int reg2, 7
        JEq reg1, reg2, 1
        Null reg0
        JNull reg0, 1
        Int reg1, 9
        Ret reg1
"""
    )
    ops = "Int reg0, 7\n{}\nCall1 reg2, f@1, reg1\nRet reg2"
    regs = "t@1 t@2 t@1"
    assert _sig(ops.format("Ref reg1, reg0"), regs, functions=callee) != _sig(
        ops.format("Null reg1"), regs, functions=callee
    )


def test_phi_does_not_recover_a_constant_overwritten_by_arithmetic() -> None:
    def caller(arg: str) -> str:
        return _sig(
            f"""
            Int reg1, 0
            JSLt reg0, reg1, negative
            Int reg1, 7
            Incr reg1
            JAlways join
            .label negative
            Int reg1, 7
            .label join
            Mov reg2, reg1
            {arg}
            Call1 reg4, f@1, reg3
            Add reg4, reg4, reg1
            Ret reg4
            """,
            "t@1 t@1 t@1 t@2 t@1",
            1,
            _DEFAULT + "        Ret reg1\n",
        )

    assert caller("Ref reg3, reg2") != caller("Null reg3")


def test_pre_address_temporary_is_private_until_first_ref() -> None:
    def run(before: int, passed: int, after: int) -> str:
        return _sig(
            f"""
            Int reg0, {before}
            Null reg1
            Call1 reg2, f@1, reg1
            Int reg0, {passed}
            Ref reg1, reg0
            Call1 reg2, f@1, reg1
            Int reg0, {after}
            Call1 reg2, f@1, reg1
            Ret reg2
            """,
            "t@1 t@2 t@1",
            functions=_DEFAULT + "        Ret reg1\n",
        )

    original = run(1, 8, 9)
    assert original == run(2, 8, 9)
    assert original != run(1, 3, 9)
    assert original != run(1, 8, 4)


def test_effectful_equality_can_invert_edges_but_not_arguments() -> None:
    def run(condition: str, on_false: int, on_true: int) -> str:
        return _sig(
            f"""
            {condition}, 2
            Int reg2, {on_false}
            Ret reg2
            Int reg2, {on_true}
            Ret reg2
            """,
            "t@3 t@3 t@1",
            2,
        )

    original = run("JEq reg0, reg1", 0, 1)
    assert original == run("JNotEq reg0, reg1", 1, 0)
    assert original != run("JNotEq reg0, reg1", 0, 1)
    assert original != run("JNotEq reg1, reg0", 1, 0)


def test_a_call_can_write_through_its_ref() -> None:
    callee = """
.f@1
    .returns t@1
    .args 1
    .regs t@2 t@1
    .ops
        Int reg1, 8
        Setref reg0, reg1
        Ret reg1
"""
    ops = """
        Int reg0, 7
        Ref reg1, reg0
        Call1 reg2, f@1, reg1
        Int reg3, 7
        Ret {}
    """
    regs = "t@1 t@2 t@1 t@1"
    assert _sig(ops.format("reg0"), regs, functions=callee) != _sig(
        ops.format("reg3"), regs, functions=callee
    )


def test_indirect_unref_observes_a_pending_write() -> None:
    ops = """
        Int reg1, 7
        Int reg2, 9
        JSLt reg0, reg1, other
        Ref reg3, reg1
        JAlways join
        .label other
        Ref reg3, reg2
        .label join
        Int reg1, {}
        Unref reg4, reg3
        Ret reg4
    """
    regs = "t@1 t@1 t@1 t@2 t@1"
    assert _sig(ops.format(8), regs, 1) != _sig(ops.format(7), regs, 1)


def test_a_catch_observes_which_check_failed() -> None:
    ops = """
        Int reg2, 0
        Trap reg3, handler
        NullCheck {}
        Int reg2, 1
        NullCheck {}
        EndTrap reg3
        Ret reg2
        .label handler
        Ret reg2
    """
    regs = "t@3 t@3 t@1 t@3"
    assert _sig(ops.format("reg0", "reg1"), regs, 2) != _sig(ops.format("reg1", "reg0"), regs, 2)


def test_pure_numeric_cast_does_not_make_a_checked_cast_pure() -> None:
    # Both casts share a node kind. The first one is an effect whose memory
    # input must retain the possibly throwing check of reg0.
    ops = "SafeCast reg3, reg1\nSafeCast reg4, reg2\nRet reg4"
    regs = "t@3 t@3 t@4 t@1 t@1"
    assert _sig("NullCheck reg0\n" + ops, regs, 3) != _sig(ops, regs, 3)


def test_an_override_with_a_different_name_still_replaces_the_slot() -> None:
    types = """    .obj "Base"
        .protos
            "read" f@1 0
    .obj "Sub"
        .super t@5
        .protos
            "readSub" f@2 0"""
    methods = """
.f@1
    .returns t@1
    .args 1
    .regs t@5 t@1
    .ops
        Int reg1, 1
        Ret reg1
.f@2
    .returns t@1
    .args 1
    .regs t@6 t@1
    .ops
        Int reg1, 2
        Ret reg1
"""
    args = ("t@5 t@1", 1, methods, types)
    assert _sig("CallMethod reg1, 0, [reg0]\nRet reg1", *args) != _sig(
        "NullCheck reg0\nCall1 reg1, f@1, reg0\nRet reg1", *args
    )
