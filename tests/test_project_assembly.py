"""Rewrites `crashlink.project` applies to the rendered files of a whole image."""

from typing import Dict, List, cast

from crashlink.core import Obj
from crashlink.project import (
    Declaration,
    Module,
    _PathIndex,
    _alias_shadowed_packages,
    _qualify_shadowed_std,
)


def _module(package: str, name: str, *types: str) -> Module:
    module = Module(package, name)
    for type_name in types:
        module.declarations.append(Declaration("class", type_name, False, cast(Obj, None)))
    return module


def test_path_index_finds_the_longest_dotted_prefix() -> None:
    index = _PathIndex(["a.b.C", "a.b.C.D", "x.Y"])
    assert index.longest("a.b.C.D.field") == "a.b.C.D"
    assert index.longest("a.b.C.field") == "a.b.C"
    assert index.longest("a.b.Cd") is None
    assert index.longest("other.Y") is None


def test_top_level_type_shadowed_by_the_package_is_written_with_std() -> None:
    modules = [
        _module("", "Options", "Options"),
        _module("libs", "Options", "Options"),
        _module("libs", "User", "User"),
    ]
    files: Dict[str, str] = {
        "src/libs/Options.hx": "package libs;\n\nclass Options {}\n",
        "src/libs/User.hx": "package libs;\n\nclass User {\n    var o: Options = null;\n    var p: libs.Options;\n}\n",
    }
    _qualify_shadowed_std(modules, files)
    assert "var o: std.Options" in files["src/libs/User.hx"]
    assert "var p: libs.Options" in files["src/libs/User.hx"]


def test_enum_constructor_named_like_a_top_level_type_is_left_alone() -> None:
    modules: List[Module] = [
        _module("", "Weapon", "Weapon"),
        _module("tool", "Kind", "Kind"),
        _module("tool", "Weapon", "Weapon"),
    ]
    text = (
        "package tool;\n\nenum Kind {\n    Weapon(arg0: String);\n    None;\n}\n\n"
        "class Use {\n    function f(k: Kind) {\n        switch (k) {\n            case Weapon(s): return s;\n"
        "            default:\n        }\n        return null;\n    }\n}\n"
    )
    files = {"src/tool/Kind.hx": text, "src/tool/Weapon.hx": "package tool;\n\nclass Weapon {}\n"}
    _qualify_shadowed_std(modules, files)
    assert "    Weapon(arg0: String);" in files["src/tool/Kind.hx"]
    assert "case Weapon(s)" in files["src/tool/Kind.hx"]


def test_package_hidden_by_an_inherited_name_is_imported_under_an_alias() -> None:
    modules = [_module("level", "LoreEvent", "LoreEvent"), _module("pr", "Man", "Man")]
    files = {
        "src/pr/Man.hx": "package pr;\n\nclass Man {\n    var level: pr.Level;\n"
        "    function f() { return level.LoreEvent.LE_X; }\n}\n",
        "src/level/LoreEvent.hx": "package level;\n\nenum LoreEvent {\n    LE_X;\n}\n",
    }
    _alias_shadowed_packages(modules, files)
    assert "import level.LoreEvent as Pkg_level_LoreEvent;" in files["src/pr/Man.hx"]
    assert "return Pkg_level_LoreEvent.LE_X;" in files["src/pr/Man.hx"]
