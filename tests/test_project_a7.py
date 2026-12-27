"""Exporter fixes from the Dead Cells regeneration audit (A7):

- `dynamic function` members are declared in the order the constructor binds them
  (`GetThis f; JNotNull; InstanceClosure Cls.f; SetThis f`), not binding order.
- Abstracts are never emitted `private`: an abstract's `_Impl_` class is named
  `pkg._Module.Name_Impl_` whether or not the source declared it private, so the
  marker cannot be read back, and a private abstract cannot be named from other
  modules (`Data.Item`).
- `exclude_packages`/`libs` leave library-provided packages out of the project and
  link them in `build.hxml` instead.
"""

import re
import shutil
import subprocess
from pathlib import Path
from typing import List

import pytest

from crashlink import Bytecode, project
from crashlink.core import Obj

MAIN = """
class Main {
    static function main() {
        var d = new pk.Dyn.Dyn();
        d.a(); d.b(); d.c();
        Sys.println(new pk.Mod.Sub().v);
        Sys.println(pk.Mod.Mod.use() + pk.Other.Other.get());
    }
}
"""

DYN = """
package pk;

// module pk.Dyn: Dyn's dynamic functions bind in declaration order a, b, c.
interface HasDyn {
    dynamic function a():Void;
    dynamic function b():Void;
    dynamic function c():Void;
}

class Dyn implements HasDyn {
    public dynamic function a():Void { Sys.println("a"); }
    public dynamic function b():Void { Sys.println("b"); }
    public dynamic function c():Void { Sys.println("c"); }
    public function new() {}
}
"""

MOD = """
package pk;

class Mod {
    public static function use():Int {
        var x:Abs = 3;
        return x.double() + Abs.fromInt(1).double();
    }
}

// A secondary type: bytecode names it `pk.Sub`, source `pk.Mod.Sub` — the shape
// `steam.ugc.Result` has for `steam.ugc.Query.Result` in the hlsteam library.
class Sub {
    public var v:Int;
    public function new() { v = 1; }
}

abstract Abs(Int) from Int to Int {
    public function double():Int return this * 2;
    public static function fromInt(v:Int):Abs return v + 1;
}
"""

OTHER = """
// A second module naming the abstract across modules, as `Data.Item` does.
package pk;

class Other {
    public static function get():Int {
        var x:pk.Mod.Abs = 4;
        return (cast x : pk.Mod.Abs).double();
    }
}
"""


@pytest.fixture
def original(tmp_path: Path) -> Path:
    if not shutil.which("haxe"):
        pytest.skip("building the fixture needs Haxe")
    (tmp_path / "src" / "pk").mkdir(parents=True)
    (tmp_path / "src" / "Main.hx").write_text(MAIN, encoding="utf-8")
    (tmp_path / "src" / "pk" / "Dyn.hx").write_text(DYN, encoding="utf-8")
    (tmp_path / "src" / "pk" / "Mod.hx").write_text(MOD, encoding="utf-8")
    (tmp_path / "src" / "pk" / "Other.hx").write_text(OTHER, encoding="utf-8")
    target = tmp_path / "original.hl"
    result = subprocess.run(
        ["haxe", "-cp", str(tmp_path / "src"), "-main", "Main", "-hl", str(target)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return target


def _dynamic_order(text: str) -> List[str]:
    start = text.index("class Dyn implements")
    end = text.index("\n}\n", start)
    return re.findall(r"dynamic function (\w+)", text[start:end])


def test_dynamic_functions_follow_constructor_init_order(original: Path) -> None:
    code = Bytecode.from_path(str(original))
    files = project.export(code, stubs=True)
    # The constructor binds the fields in declaration order a, b, c; the renderer
    # emits the methods in reverse binding order without the fix.
    assert _dynamic_order(files["src/pk/Dyn.hx"]) == ["a", "b", "c"]


def test_dynamic_function_order_helper(original: Path) -> None:
    code = Bytecode.from_path(str(original))
    dyn = next(
        typ.definition
        for typ in code.types
        if isinstance(typ.definition, Obj) and typ.definition.name.resolve(code) == "pk.Dyn"
    )
    assert project._dynamic_function_order(code, dyn) == ["a", "b", "c"]


def test_public_abstract_is_not_private(original: Path) -> None:
    code = Bytecode.from_path(str(original))
    files = project.export(code, stubs=True)
    text = files["src/pk/Mod.hx"]
    assert "private abstract Abs" not in text
    assert re.search(r"^abstract Abs\(Int\)", text, re.M)


def test_exclude_packages_and_libs(original: Path) -> None:
    code = Bytecode.from_path(str(original))
    files = project.export(code, stubs=True, exclude_packages=["pk"], libs=["somelib"])
    assert not any(path.startswith("src/pk/") for path in files)
    assert "-lib somelib" in files["build.hxml"]
    # Other packages are untouched.
    assert "src/Main.hx" in files


def test_excluded_secondary_type_keeps_module_path(original: Path) -> None:
    code = Bytecode.from_path(str(original))
    plan = project.layout(code, exclude_packages=["pk"])
    # `pk.Sub`'s functions live in Mod.hx, so references rewrite to `pk.Mod.Sub`.
    assert plan.paths.get("pk.Sub") == "pk.Mod.Sub"


def test_exclude_package_keeps_references_compilable(original: Path) -> None:
    # A project type using an excluded package's type still renders its name; the
    # library resolves it. Here `pk` is excluded, so only Main remains and it names
    # `pk.Dyn`/`pk.Mod` — compiling needs the library, so just check the text.
    code = Bytecode.from_path(str(original))
    files = project.export(code, exclude_packages=["pk"])
    main = files["src/Main.hx"]
    assert "pk.Dyn" in main and "pk.Mod" in main
    assert "new pk.Mod.Sub()" in main
