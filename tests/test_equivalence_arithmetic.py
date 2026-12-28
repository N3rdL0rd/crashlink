"""Arithmetic signatures for exact HashLink opcodes, without Haxe constant folding."""

from textwrap import dedent, indent

from crashlink.asm import AsmFile
from crashlink.equivalence import signature


def _sig(ops: str, regs: str, returns: int) -> str:
    source = f""".version 5
.types
    I64
    F32
    F64
.f@0
    .returns t@{returns}
    .args 0
    .regs {regs}
    .ops
{indent(dedent(ops).strip(), "        ")}
.entrypoint f@0
"""
    code = AsmFile(source).assemble()
    result = signature(code, code.functions[0])
    assert result.digest is not None, result.reason
    return result.digest


def test_i64_to_f32_rounds_directly() -> None:
    actual = _sig(
        """
        Int reg0, 1
        Int reg1, 62
        Shl reg0, reg0, reg1
        Int reg2, 1
        Int reg1, 38
        Shl reg2, reg2, reg1
        Add reg0, reg0, reg2
        Int reg2, 1
        Add reg0, reg0, reg2
        ToSFloat reg3, reg0
        Ret reg3
        """,
        "t@1 t@1 t@1 t@2",
        2,
    )
    right = float((1 << 62) + (1 << 39))
    wrong = float(1 << 62)
    assert actual == _sig(f"Float reg0, {right:.1f}\nRet reg0", "t@2", 2)
    assert actual != _sig(f"Float reg0, {wrong:.1f}\nRet reg0", "t@2", 2)


def test_float_negation_of_zero_does_not_merge_with_negative_zero() -> None:
    neg = _sig("Float reg0, 0.0\nNeg reg0, reg0\nRet reg0", "t@3", 3)
    mul = _sig(
        """
        Float reg0, 0.0
        Float reg1, -1.0
        Mul reg0, reg0, reg1
        Ret reg0
        """,
        "t@3 t@3",
        3,
    )
    assert neg != mul


def test_float_to_i64_does_not_fold_negative_results_as_signed_i64() -> None:
    convert = _sig("Float reg0, -1.5\nToInt reg1, reg0\nRet reg1", "t@3 t@1", 1)
    negative = _sig("Int reg0, 1\nNeg reg0, reg0\nRet reg0", "t@1", 1)
    assert convert != negative
