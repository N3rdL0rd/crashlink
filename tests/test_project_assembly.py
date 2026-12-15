"""Rewrites `crashlink.project` applies to the rendered files of a whole image."""

from typing import Dict, List, cast

from crashlink.core import Obj
from crashlink.project import (
    Declaration,
    Module,
    _PathIndex,
    _alias_shadowed_packages,
    _declaration_order,
    _order_static_members,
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


GROUPED = """class Keeper {
    public static var s1: Int;

    public static var s2: Int;
    public var a: Int;

    @:native("sm2")
    public static function sm2(): Int {
        return "}";
    }

    public static function sm1(): Int {
        // a } in a comment
        return s1;
    }

    public function m1(): Int {
        return a;
    }
}
"""


def test_static_members_are_interleaved_in_slot_order() -> None:
    ordered = _order_static_members(GROUPED, "Keeper", ["s1", "sm1", "s2", "sm2"])
    positions = [
        ordered.index(f"static {kind} {name}")
        for kind, name in (("var", "s1"), ("function", "sm1"), ("var", "s2"), ("function", "sm2"))
    ]
    assert positions == sorted(positions)
    # Instance members stay declared, in their own order.
    assert ordered.index("public var a: Int;") != -1
    assert ordered.index("function m1(") == max(positions + [ordered.index("function m1(")])


def test_static_members_already_in_slot_order_are_left_alone() -> None:
    ordered = _order_static_members(GROUPED, "Keeper", ["s1", "s2", "sm2", "sm1"])
    # Grouped by kind is the slot order here, but the functions sit after an instance
    # field, so they are gathered to the first static's place, still in slot order.
    positions = [
        ordered.index(f"static {kind} {name}")
        for kind, name in (("var", "s1"), ("var", "s2"), ("function", "sm2"), ("function", "sm1"))
    ]
    assert positions == sorted(positions)
    done = _order_static_members(ordered, "Keeper", ["s1", "s2", "sm2", "sm1"])
    assert done == ordered


def test_static_ordering_leaves_other_shapes_alone() -> None:
    broken = "class Keeper {\n    public static var s1: Int;\n"
    assert _order_static_members(broken, "Keeper", ["s1", "sm1"]) == broken
    assert _order_static_members(GROUPED, "Other", ["s1", "sm1", "s2", "sm2"]) == GROUPED
    assert _order_static_members(GROUPED, "Keeper", []) == GROUPED


def test_declaration_order_ties_break_by_type_index() -> None:
    module = Module("pk", "Mod")
    for name, index in (("Kind", 7), ("Shape2", 3), ("Mod", 9)):
        module.declarations.append(Declaration("class", name, False, cast(Obj, None), 0, index))
    ordered = sorted(module.declarations, key=_declaration_order(module))
    assert [d.name for d in ordered] == ["Mod", "Shape2", "Kind"]
