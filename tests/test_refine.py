"""Guard new source proposals with synthetic paired traces."""

from crashlink.pseudo.refine import layout, order, records


def test_shapes_must_be_unambiguous():
    fields = [("f" + str(i), "I32") for i in range(14)]
    obj = fields + [("list", "obj:hl.types.ArrayObj")]
    dyn = fields + [("list", "obj:hl.types.ArrayDyn")]
    assert records.schemas([obj, dyn], [dyn]) == {}
    assert records.schemas([obj], [obj]) == {}
    assert records.schemas([obj], [dyn])
    assert not records.schemas([obj], [dyn[:-1]])


def test_nested_records_and_typed_arrays():
    schemas = {("list", "x"): {"list"}}
    text = "var item: { var x: { var x: Float; var list: Array<Dynamic>; }; var list: Array<Int>; };"
    out = records.revise(text, schemas)
    assert out == text.replace("Array<Dynamic>", "RtObjectArray")
    assert records.revise(out, schemas) == out
    assert records.revise(text, {("list", "y"): {"list"}}) == text


def test_decl_order_preserves_initializers_and_rejects_metadata():
    x = "    public static var x: Int = a();"
    y = "    public static var y: Int = b();"
    f = "    public static function f(): Int {\n        return x;\n    }"

    def wrap(*xs):
        return "\n".join(("class Demo {", *xs, "}"))

    def test(text, names):
        return layout.reorder(text, "Demo", list(names), list("xyf"))

    src = wrap(x, y, f)
    assert test(src, "xfy") == wrap(x, f, y, "")
    assert test(src, "fyx") == src
    assert test(src, "xfx") == src
    annotated = wrap(x, y, "    @:keep", f)
    assert test(annotated, "xfy") == annotated


def test_restore_interface_without_slot(tmp_path):
    proto = "    var flag(get, never): Bool;"
    stub = '    function get_flag(): Bool { throw "get_flag: inline, not in the bytecode"; }'
    i = tmp_path / "I.hx"
    impl = tmp_path / "A.hx"
    i.write_text("interface I {\n" + proto + "\n}")
    impl.write_text("class A implements I {\n    public " + proto.strip() + "\n" + stub + "\n}")
    expected = [[("flag", "Bool")]]
    actual = [[("flag", "Bool"), ("get_flag", "fun")]]
    other = tmp_path / "Read.hx"
    other.write_text("return a.flag;")
    assert not layout.interfaces(tmp_path, expected, actual)
    other.unlink()
    assert len(layout.interfaces(tmp_path, expected, actual)) == 2
    assert "flag(default, never)" in i.read_text()
    assert "extern public var flag(default, never)" in impl.read_text()


def test_comparison_order_is_trace_gated():
    s = "if ((e.cx + e.xr) * 24.0 < (this.cx + this.xr) * 24.0) {"
    x = "GetThis ToSFloat GetThis Add Float Mul"
    y = "NullCheck Field ToSFloat Field Add Float Mul"
    a = (x + " " + y + " JNotLt").split()
    b = (y + " " + x + " JNotLt").split()
    assert order.recover(s, a, b, "") == "if ((this.cx + this.xr) * 24.0 > (e.cx + e.xr) * 24.0) {"
    assert order.recover(s, b, a, "") == s
    assert order.recover(s, a, a, "") == s


def test_nan_guard():
    s = "if (cd == null || v >= cd.frames) {"
    a, b = ["JSLt. r2. r3. 4"], ["JNotGte. r2. r3. 4"]
    assert order.recover(s, a, b, "") == "if (!(cd != null && v < cd.frames)) {"
    assert order.recover(s, a, a, "") == s


def test_override_only_moves_complete_sets():
    def fn(x):
        return f"    public override dynamic function {x}(): Void {{\n    }}"

    def installed(x):
        return "InstanceClosure. r2. T." + x + ". r0"

    text = fn("a") + "\n" + fn("b")
    b = list(map(installed, "ab"))
    assert order.overrides(text, b[::-1], b) == fn("b") + "\n" + fn("a")
    assert order.overrides(text, b[:1], b) == text
    assert order.overrides(text, b[::-1], b[:1]) == text


def test_forwarded_record_storage():
    s = "    public function new(p: P, data_: Array<Dynamic>) {\n        super(p, cast data_);\n    }"
    assert records.forwarded(s, {"data"}) == s.replace("Array<Dynamic>", "RtObjectArray")
    assert records.forwarded(s, {"other"}) == s
    s = s.replace("super", "data_.pop();\n        super")
    assert records.forwarded(s, {"data"}) == s
