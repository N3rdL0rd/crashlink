"""A CallMethod on a subclass-typed receiver renders the receiver as the declaring class.

Haxe devirtualises `sub.method()` into a direct `Call` when `sub`'s static type
does not override `method`. When the bytecode has `CallMethod` (virtual dispatch
through the declaring class), the decompiled receiver must be typed as that
declaring class — `(recv : Entity).bump(..)` — or the recompile loses the
virtual dispatch.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from crashlink import Bytecode, SearchIndex
from crashlink.core import Function
from crashlink.decomp import IRFunction
from crashlink.pseudo import pseudo


@pytest.fixture(autouse=True)
def _tools() -> None:
    if not shutil.which("haxe"):
        pytest.skip("receiver-type round trips require Haxe")


def _compile(directory: Path, name: str) -> Path:
    target = directory / f"{name}.hl"
    result = subprocess.run(
        ["haxe", "-hl", str(target), "-main", name, "-cp", str(directory), "-dce", "no"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return target


def test_virtual_call_on_subclass_typed_receiver(tmp_path: Path) -> None:
    (tmp_path / "V.hx").write_text(
        """
class Entity { public function bump(x:Int):Void {} }
class Hero extends Entity { }
class Other extends Entity { public override function bump(x:Int):Void {} }
class V {
    static function main() {}
    static function f(h:Hero) { (h : Entity).bump(1); }
}
"""
    )
    original = _compile(tmp_path, "V")
    code = Bytecode.from_path(str(original))
    idx = SearchIndex.build(code)
    func = idx._full["$V.f"][0]
    assert isinstance(func, Function)
    decompiled = pseudo(IRFunction(code, func))
    # The receiver must be typed as the declaring class, not left as `h.bump`.
    assert "(h : Entity).bump(1)" in decompiled, decompiled

    # Recompile the decompiled class and check the opcodes still dispatch virtually.
    (tmp_path / "V.hx").write_text(
        "class Entity { public function bump(x:Int):Void {} }\n"
        "class Hero extends Entity { }\n"
        "class Other extends Entity { public override function bump(x:Int):Void {} }\n"
        + decompiled.replace("class V {", "class V {\n    static function main() {}", 1)
    )
    recompiled = _compile(tmp_path, "V")
    code2 = Bytecode.from_path(str(recompiled))
    idx2 = SearchIndex.build(code2)
    func2 = idx2._full["$V.f"][0]
    assert isinstance(func2, Function)
    ops = [op.op for op in func2.ops]
    assert "CallMethod" in ops, ops


def test_direct_call_on_subclass_typed_receiver_untouched(tmp_path: Path) -> None:
    # Nobody overrides `bump`: Haxe emits a direct Call to Entity.bump even for
    # a Hero-typed receiver. The decompiler must not widen it.
    (tmp_path / "D.hx").write_text(
        """
class Entity { public function bump(x:Int):Void {} }
class Hero extends Entity { }
class D {
    static function main() {}
    static function f(h:Hero) { h.bump(1); }
}
"""
    )
    original = _compile(tmp_path, "D")
    code = Bytecode.from_path(str(original))
    idx = SearchIndex.build(code)
    func = idx._full["$D.f"][0]
    assert isinstance(func, Function)
    decompiled = pseudo(IRFunction(code, func))
    assert "(h : Entity)" not in decompiled, decompiled
