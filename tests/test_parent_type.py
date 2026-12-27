from crashlink.pseudo.refine import parent_type


def test_require_multiple_parent_types(tmp_path):
    base = tmp_path / "Wrapper.hx"
    base.write_text("""package example;
class Wrapper implements SomeInterface {
    public var parent: Root;

    public function new(parent: Root) {
        this.parent = parent;
    }
}""")

    def subclass(typ):
        path = tmp_path / (typ + ".hx")
        path.write_text(
            """class Derived extends example.Wrapper {
    public function new(parent: CLASS) {
        super(parent);
        (cast this.parent : CLASS).ping();
    }
}""".replace("CLASS", typ)
        )
        return path

    one = subclass("First")
    assert not parent_type.apply(tmp_path)
    two = subclass("Second")
    assert len(parent_type.apply(tmp_path)) == 3
    assert "Wrapper<RtChild:Root>" in base.read_text()
    assert "Wrapper<First>" in one.read_text()
    assert "Wrapper<Second>" in two.read_text()
    assert not parent_type.apply(tmp_path)
