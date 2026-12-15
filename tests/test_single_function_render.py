"""A function decompiled on its own reads like the same function inside its class."""

import shutil

import pytest

from crashlink import Bytecode
from crashlink.decomp import IRFunction
from crashlink.pseudo import pseudo
from crashtest.behavior import compile_haxe

SOURCE = """
class User {
    public var mods:Array<Int>;
    public function new() {}
}

class Probe {
    static var ME:Probe;
    public var user:User;
    public var status:Int;

    public function new() {}

    static function hook(callback:Int->Void):Void {
        callback(3);
    }

    public function register():Void {
        hook(r -> this.status = r);
    }

    static function guarded():Void {
        if (ME.user != null && ME.user.mods != null && ME.user.mods.length > 0) {
            return;
        }
        Sys.println("free");
    }

    static function main() {
        ME = new Probe();
        ME.register();
        guarded();
        Sys.println(ME.status);
    }
}
"""


@pytest.fixture(scope="module")
def program(tmp_path_factory: pytest.TempPathFactory) -> Bytecode:
    if not shutil.which("haxe"):
        pytest.skip("requires Haxe")
    path, error = compile_haxe(SOURCE, "Probe", tmp_path_factory.mktemp("single") / "build")
    assert error is None, error
    return Bytecode.from_path(str(path))


def render(code: Bytecode, name: str) -> str:
    (func,) = [f for f in code.functions if code.full_func_name(f).lstrip("$") == f"Probe.{name}"]
    return pseudo(IRFunction(code, func))


def test_closure_over_this_renders_as_lambda(program: Bytecode) -> None:
    rendered = render(program, "register")
    # `hook` takes an `Int -> Void` callback, so the discarded assignment renders
    # as a block lambda rather than an arrow typed by the assignment's value.
    assert "(r) -> { this.status = r; }" in rendered
    assert "__anon_" not in rendered


def test_first_static_read_in_a_condition_is_not_hoisted(program: Bytecode) -> None:
    rendered = render(program, "guarded")
    assert rendered.count("Probe.ME.user != null") == 1
    assert " var " not in rendered
