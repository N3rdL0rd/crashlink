"""A project's layout keeps the image's orders: static slots interleave variables and
functions as declared, and private types of a module stay private in that module."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from crashlink import Bytecode, project
from crashlink.core import Obj

MAIN = """
class Main {
    static function main() {
        Sys.println(pk.Mod.run());
    }
}
"""

MOD = """
package pk;

class Mod {
    public static function run():Int {
        var h = new Hidden();
        var k:Kind = Kind.B;
        var m:Meter2 = new Meter2(3);
        var keeper = new Keeper();
        var extra:Int = k.getIndex();
        var shape:Shape2 = new ImplShape();
        return h.v + Keeper.sm1() + Keeper.s2 + m.get() + extra + shape.f() + keeper.a;
    }
}

private class Hidden {
    public var v:Int = 7;
    public function new() {}
}

private enum Kind {
    A;
    B;
}

private abstract Meter2(Int) {
    public inline function new(v:Int) this = v;
    public function get():Int return this;
}

private interface Shape2 {
    function f():Int;
}

class ImplShape implements Shape2 {
    public function new() {}
    public function f():Int return 1;
}

class Keeper {
    public static var s1:Int = 1;
    public static function sm1():Int return s1;
    public static var s2:Int = 2;
    public static function sm2():Int return s2;
    public var a:Int;
    public function new() { a = 3; }
    public function m1():Int return a;
}
"""


@pytest.fixture
def original(tmp_path: Path) -> Path:
    if not shutil.which("haxe"):
        pytest.skip("building the fixture needs Haxe")
    (tmp_path / "src" / "pk").mkdir(parents=True)
    (tmp_path / "src" / "Main.hx").write_text(MAIN)
    (tmp_path / "src" / "pk" / "Mod.hx").write_text(MOD)
    target = tmp_path / "original.hl"
    result = subprocess.run(
        ["haxe", "-cp", str(tmp_path / "src"), "-main", "Main", "-hl", str(target)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return target


def _fields(code: Bytecode, obj_name: str) -> list:
    for typ in code.types:
        definition = typ.definition
        if isinstance(definition, Obj) and definition.name.resolve(code) == obj_name:
            return [field.name.resolve(code) for field in definition.fields]
    raise AssertionError(f"no Obj named {obj_name}")


def _pk_names(code: Bytecode) -> set:
    return {
        typ.definition.name.resolve(code)
        for typ in code.types
        if isinstance(typ.definition, Obj) and typ.definition.name.resolve(code).startswith("pk.")
    }


def _keeper_static_order(text: str) -> list:
    start = text.index("class Keeper {")
    end = text.index("\n}\n", start)
    return re.findall(r"public static (?:inline )?(?:var|function) (\w+)", text[start:end])


def test_private_module_types_stay_private_in_their_module(original: Path) -> None:
    code = Bytecode.from_path(str(original))
    layout = project.layout(code)
    by_name = {d.name: d for d in layout.modules["pk.Mod"].declarations}
    # The `_Mod` types bytecode names keep their privacy; an abstract's `_Impl_`
    # name carries the module prefix whether it was declared private or not, so it
    # is always emitted public (same bytecode name, and other modules may name it).
    for name in ("Hidden", "Kind", "Shape2"):
        assert by_name[name].private, name
    assert not by_name["Meter2"].private
    # A public secondary type of the module stays in it, reached through the module.
    assert not by_name["Keeper"].private
    assert layout.paths["pk.Keeper"] == "pk.Mod.Keeper"
    text = project.export(code, stubs=True)["src/pk/Mod.hx"]
    assert "private class Hidden {" in text
    assert "private enum Kind {" in text
    assert "abstract Meter2(Int)" in text
    assert "private abstract Meter2" not in text
    assert "private interface Shape2 {" in text


def test_static_members_keep_their_slot_order(original: Path) -> None:
    code = Bytecode.from_path(str(original))
    slots = _fields(code, "pk.$Keeper")
    assert slots == ["s1", "sm1", "s2", "sm2"]
    for stubs in (True, False):
        files = project.export(Bytecode.from_path(str(original)), stubs=stubs)
        assert _keeper_static_order(files["src/pk/Mod.hx"]) == slots, stubs


def test_stubbed_project_compiles_to_the_same_slots_and_names(original: Path, tmp_path: Path) -> None:
    code = Bytecode.from_path(str(original))
    folder = tmp_path / "project"
    project.write(str(folder), project.export(code, stubs=True))
    result = subprocess.run(["haxe", "build.hxml"], cwd=folder, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    recompiled = Bytecode.from_path(str(folder / "out.hl"))
    assert _pk_names(recompiled) == _pk_names(code)
    assert _fields(recompiled, "pk.$Keeper") == _fields(code, "pk.$Keeper")


def test_parallel_export_writes_the_same_project(original: Path) -> None:
    serial = project.export(Bytecode.from_path(str(original)), stubs=True)
    parallel = project.export(Bytecode.from_path(str(original)), stubs=True, jobs=2)
    assert parallel == serial
