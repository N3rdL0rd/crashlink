"""Regression tests for sunk local declarations: a local that cannot be declared
inline at its defining assignment is emitted just before the first statement
that mentions it, inside the smallest braced scope holding all of its uses —
not hoisted to the top of the method (which shifts every later register)."""

import shutil
from pathlib import Path

import pytest

from crashlink import Bytecode
from crashlink.decomp import IRFunction
from crashlink.pseudo import pseudo
from crashtest.behavior import compile_haxe

# `tmp` is used in two separate loops, so its declaration must sit at function
# scope but *after* `acc`'s initializer and before the first loop — the position
# the original source declared it at — not in the hoisted block above `acc`.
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
