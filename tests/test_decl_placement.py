"""Regression tests for sunk local declarations: a local that cannot be declared
inline at its defining assignment is emitted just before the first statement
that mentions it, inside the smallest braced scope holding all of its uses —
not hoisted to the top of the method (which shifts every later register)."""

import shutil

import pytest

from crashlink import Bytecode
from crashlink.core import Fun
from crashlink.decomp import IRFunction
from crashlink.pseudo import pseudo
from crashtest.behavior import compile_haxe

# `tmp` is written before every read inside one loop, so its declaration
# can stay in the loop body instead of being hoisted above `acc`.
# `inner` is only used inside the `if` body, so its declaration sinks into that
# block.
SOURCE = """
class Probe {
    static function work(flag:Bool):Int {
        var acc:Int = 0;
        var tmp:Int;
        for (i in 0...4) {
            tmp = i * 3;
            if (flag) {
                var inner:Int = tmp + 1;
                acc += inner;
            } else {
                acc -= tmp;
            }
        }
        return acc;
    }

    static function main() {
        Sys.println(work(true));
    }
}
"""


@pytest.fixture(scope="module")
def program(tmp_path_factory: pytest.TempPathFactory) -> Bytecode:
    if not shutil.which("haxe"):
        pytest.skip("requires Haxe")
    path, error = compile_haxe(SOURCE, "Probe", tmp_path_factory.mktemp("decl") / "build")
    assert error is None, error
    return Bytecode.from_path(str(path))


def render(code: Bytecode, name: str) -> str:
    (func,) = [f for f in code.functions if code.full_func_name(f).lstrip("$") == f"Probe.{name}"]
    return pseudo(IRFunction(code, func))


def test_local_declared_at_first_use_not_hoisted(program: Bytecode) -> None:
    text = render(program, "work")
    body = text[text.index("{") :]
    # `acc` keeps its initialiser at the top; `tmp` and `inner` must not be
    # declared in a hoisted block above the loop — each sits just before its
    # first use, inside the smallest scope holding all of its uses.
    assert body.index("var acc: Int = 0;") < body.index("for (")
    for_pos = body.index("for (")
    tmp_decl = body.index("var tmp: Int;")
    tmp_assign = body.index("tmp = ")
    # `tmp` is only used inside this loop: declared inside the body, before
    # the assignment that first mentions it.
    assert for_pos < tmp_decl < tmp_assign
    # No stray hoisted declarations for `tmp`/`inner` above the loop.
    assert "var tmp" not in body[:for_pos]
    assert "var inner" not in body[: body.index("if (flag) {")]


def test_branch_local_declared_inside_if_body(program: Bytecode) -> None:
    text = render(program, "work")
    if_pos = text.index("if (flag) {")
    inner_decl = text.index("var inner: Int")
    else_pos = text.index("} else {")
    # `inner` is only read inside the true branch: its declaration must be
    # inside that block, not hoisted above the `if`.
    assert if_pos < inner_decl < else_pos


def test_do_while_test_can_see_body_result(program: Bytecode) -> None:
    from crashlink.decomp.ir import (
        IRAssign,
        IRBlock,
        IRBoolExpr,
        IRBreak,
        IRConditional,
        IRConst,
        IRLocal,
        IRReturn,
        IRWhileLoop,
    )

    func = next(f for f in program.functions if program.full_func_name(f).endswith("Probe.work"))
    ir = IRFunction(program, func)
    signature = func.type.resolve(program).definition
    assert isinstance(signature, Fun)
    value = IRLocal("result", signature.ret, program)
    one = IRConst(program, IRConst.ConstType.INT, value=1)
    body = IRBlock(program)
    exit_block = IRBlock(program)
    exit_block.statements = [IRBreak(program)]
    check = IRBoolExpr(program, IRBoolExpr.CompareType.EQ, value, one)
    body.statements = [
        IRAssign(program, value, one),
        IRConditional(program, check, exit_block, IRBlock(program)),
    ]
    loop = IRWhileLoop(program, IRBoolExpr(program, IRBoolExpr.CompareType.TRUE), body)
    ir.block.statements = [loop, IRReturn(program, one)]
    text = pseudo(ir)
    assert text.index("var result: Int;") < text.index("do {") < text.index("result = 1;")
    assert "} while (result != 1);" in text


def test_loop_carried_default_is_not_reinitialized(program: Bytecode) -> None:
    from crashlink.decomp.ir import IRArithmetic, IRAssign, IRBlock, IRConst, IRLocal, IRReturn, IRWhileLoop

    func = next(f for f in program.functions if program.full_func_name(f).endswith("Probe.work"))
    ir = IRFunction(program, func)
    signature = func.type.resolve(program).definition
    assert isinstance(signature, Fun)
    value = IRLocal("total", signature.ret, program)
    one = IRConst(program, IRConst.ConstType.INT, value=1)
    body = IRBlock(program)
    increment = IRArithmetic(program, value, one, IRArithmetic.ArithmeticType.ADD)
    body.statements = [IRAssign(program, value, increment)]
    ir.block.statements = [IRWhileLoop(program, ir.locals[0], body), IRReturn(program, one)]
    text = pseudo(ir)
    assert text.index("var total: Int = 0;") < text.index("while (flag)")


def test_sunk_decl_with_initialiser_in_try_has_single_equals(tmp_path_factory) -> None:
    """A local whose declaration carries an initialiser and sinks into a scope
    must render `var x: T = init;` — never `= = init`."""
    if not shutil.which("haxe"):
        pytest.skip("requires Haxe")
    src = """
class TryInit {
    static function fail(x:Dynamic):Void throw x;
    static function main() {
        try {
            TryInit.fail(1);
        } catch (e:Dynamic) {
            Sys.println("caught");
        }
    }
}
"""
    path, error = compile_haxe(src, "TryInit", tmp_path_factory.mktemp("tryinit") / "build")
    assert error is None, error
    code = Bytecode.from_path(str(path))
    (func,) = [f for f in code.functions if code.full_func_name(f).lstrip("$") == "TryInit.main"]
    text = pseudo(IRFunction(code, func))
    assert "=  =" not in text
    import re

    for m in re.finditer(r"var (\w+): [^;=]+ = [^;]+;", text):
        assert " =  =" not in m.group(0)
