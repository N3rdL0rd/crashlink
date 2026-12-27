"""Synthetic generated-Haxe trees for subtype signature recovery."""

from crashlink.pseudo.refine.castshape import apply

BASE = """class Pool {
    public var values: Array<Base>;

    public function lookup(ty: Class<Dynamic>): Base {
        for (item in this.values) {
            if (Std.is(item, ty)) {
                return item;
            }
        }
        return null;
    }

    public function add(x: Base): Base {
        this.values.push(x);
        return x;
    }
}
"""

OVERRIDE = """class Child extends Pool {
    public override function add(x: Base): Base {
        return super.add(x);
    }
}
"""

CALLER = """class Tmp {
    static function main(): Void {}
    static function lookup(p: Pool): Sub {
        return (cast p.lookup(Sub) : Sub);
    }
    static function add(p: Pool, x: Sub): Void {
        (cast p.add(x) : Sub);
    }
}
"""


def fixture(root, getter=BASE, child=OVERRIDE, sub="class Sub extends Base {}\n", caller=CALLER):
    game, vendor = root / "game", root / "vendor"
    game.mkdir()
    vendor.mkdir()
    (game / "Tmp.hx").write_text(caller)
    (game / "Child.hx").write_text(child)
    (game / "Sub.hx").write_text(sub)
    (vendor / "Base.hx").write_text("class Base {}\n")
    (vendor / "Pool.hx").write_text(getter)
    return game, vendor


def test_constrained_lookup_and_identity_overrides(tmp_path):
    game, vendor = fixture(tmp_path)
    assert apply(game, vendor) == ["Child.add", "Pool.add", "Pool.lookup"]
    pool = (vendor / "Pool.hx").read_text()
    assert "lookup<RtSubtype:Base>(ty: Class<RtSubtype>): RtSubtype" in pool
    assert "return cast item;" in pool
    assert "override function add<RtSubtype:Base>" in (game / "Child.hx").read_text()
    assert (game / "Tmp.hx").read_text() == CALLER
    assert apply(game, vendor) == []


def test_unsupported_override_skips_identity_group(tmp_path):
    game, vendor = fixture(tmp_path, child=OVERRIDE.replace("super.add(x)", "x"))
    assert apply(game, vendor) == ["Pool.lookup"]


def test_unknown_inheritance_is_not_proof(tmp_path):
    game, vendor = fixture(tmp_path, sub="class Sub {}\n")
    assert apply(game, vendor) == []


def test_rejected_lookup_and_unmatched_call(tmp_path):
    for i, kwargs in enumerate(
        [
            {"getter": BASE.replace("if (Std.is", "if (!Std.is")},
            {"caller": CALLER.replace("lookup(Sub)", "lookup(Base)")},
        ]
    ):
        path = tmp_path / str(i)
        path.mkdir()
        assert apply(*fixture(path, **kwargs)) == []


def test_nested_map_requires_matching_call_and_cast_registers():
    from crashlink.pseudo.refine.castshape import recover

    src = '    return (this.items.get(key) : haxe.ds.StringMap<Dynamic>).get("label");'
    a = [
        "Call2. r2. haxe.ds.StringMap.get. r1. r3",
        "UnsafeCast. r1. r2",
        "NullCheck. r1",
    ]
    b = [a[0], "SafeCast. r1. r2", a[2]]
    expected = (
        '    return (cast this.items : haxe.ds.StringMap<haxe.ds.StringMap<Dynamic>>).get(key).get("label");'
    )
    assert recover(src, a, b, "") == expected
    assert recover(src, a, a, "") == src
    assert recover(src, a, b[:-1] + ["NullCheck. r3"], "") == src
    assert recover(src, a + a, b + b, "") == src


def test_missing_value_fallback_uses_the_same_token(tmp_path):
    source = BASE.replace(
        "        return null;",
        """        item = (cast Type.createInstance(ty, []) : Base);
        this.values.push(item);
        return item;""",
    ).replace(
        "        for (item in this.values) {",
        """        var item: Base;
        for (candidate in this.values) {
            item = candidate;""",
    )
    for i, token in enumerate(["ty", "another"]):
        root = tmp_path / str(i)
        root.mkdir()
        game, vendor = fixture(
            root,
            getter=source.replace("createInstance(ty,", f"createInstance({token},"),
        )
        changed = apply(game, vendor)
        assert bool(changed) == (token == "ty")


def test_filtered_lookup_with_aliased_class(tmp_path):
    filtered = BASE.replace(
        "            if (Std.is(item, ty)) {",
        """            var check = Std.is(item, ty);
            if (!check) {
                item = null;
            }
            if (item != null) {""",
    )
    caller = "import Sub as Alias;\n" + CALLER.replace("p.lookup(Sub) : Sub", "p.lookup(Alias) : Alias")
    game, vendor = fixture(tmp_path, getter=filtered, caller=caller)
    assert "Pool.lookup" in apply(game, vendor)
