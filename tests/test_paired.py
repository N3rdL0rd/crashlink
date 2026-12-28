import unittest

import pytest

from crashlink.pseudo.paired import locations, prepare
from crashlink.pseudo.paired import paired as p


def test_candidate_keeps_bin_package_and_skips_unselected_native_method(tmp_path):
    base, out = tmp_path / "base", tmp_path / "out"
    module = base / "src/game/bin/Primary.hx"
    module.parent.mkdir(parents=True)
    source = 'class Secondary {\n    public function run(): String {\n        return "café";\n    }\n}\n'
    module.write_text(source, encoding="utf-8")
    (base / "bin").mkdir()
    (base / "bin/old.dat").write_bytes(b"stale")
    targets = {"bin._Primary.Secondary.run": [1, None], "Missing.alreadyPassed": [1, 1]}
    passed = {"Missing.alreadyPassed"}
    report = prepare(base, out, targets, base, base, {}, {}, passed, include=passed)
    assert (out / "src/game/bin/Primary.hx").read_text(encoding="utf-8") == source
    assert not any((out / "bin").iterdir())
    assert report["shared"] == []


def test_method_includes_tail_after_outdented_callback(tmp_path):
    method = """    public function run(): Void {
        var cb = () -> {
    if (a) {
        trace("}"); // }
    }
    /* } */ test(~/}/);
};
        cb();
    }"""
    source = "class Demo {\n" + method + "\n    function other() {}\n}\n"
    (tmp_path / "Demo.hx").write_text(source)
    _, start, end = locations.index(tmp_path, {"Demo.run"})["Demo.run"]
    assert source[start:end] == method


def test_single_line_method_does_not_consume_following_block(tmp_path):
    (tmp_path / "Demo.hx").write_text(
        "class Demo {\n    public function run(): Void {}\n    var settings = {\n        id: 1\n    }\n}\n"
    )
    with pytest.raises(ValueError, match="Method boundary"):
        locations.index(tmp_path, {"Demo.run"})


class Recovery(unittest.TestCase):
    def test_guard(self):
        a = "JNotLt. r1. r2. 2\nBool. r3. False\nJTrue. r3. 7"
        b = "JSGte. r1. r2. 2"
        s = "if (x == null || t >= x.limit || !false) {"
        self.assertEqual(p.guards(s, a, b), "if (!(x != null && t < x.limit && false)) {")
        self.assertEqual(p.guards(s, a.replace("False", "True"), b), s)
        self.assertEqual(
            p.guards(s.replace("x.limit", "y.limit"), a, b),
            s.replace("x.limit", "y.limit"),
        )

    def test_loader(self):
        s = "public function loadCache(path: String, c: Class<Dynamic>): Asset {\n        var v = Type.createInstance(c, [path]);\n        return v;\n    }"
        self.assertIn("loadCache<T:Asset>", p.generic_loader(s))
        self.assertIn("return cast v;", p.generic_loader(s))
        self.assertEqual(p.generic_loader(p.generic_loader(s)), p.generic_loader(s))

    def test_receiver(self):
        s = '    obj.emit((cast F.get_loader().loadCache("a", Clip) : Clip));'
        v = p.receivers(s, "Call0. r1. F.get_loader\nNullCheck. r3", "")
        self.assertLess(v.index(" = obj;"), v.index(" = F.get_loader();"))
        self.assertEqual(v.count("F.get_loader()"), 1)
        self.assertEqual(p.receivers(s, "", ""), s)

    def test_names(self):
        m = "class Secondary {\n}"
        v = p.qualify(m, "a._Primary.Secondary")
        self.assertEqual(v, '@:native("a._Primary.Secondary")\n' + m)
        self.assertEqual(p.qualify(v, "a._Primary.Secondary"), v)
        with self.assertRaises(ValueError):
            p.qualify(m, 'a._Primary."')

    def test_slots(self):
        m = "class C {\n    public var x: Int;\n    public var y: Int;\n    public dynamic function call(): Void {\n    }\n}"
        out = p.dynamic_layout(m, "C", ["x", "call", "y"], ["x", "y", "call"])
        self.assertLess(out.index("call"), out.index("var y"))
        self.assertEqual(p.dynamic_layout(m, "C", ["y", "call", "x"], ["x", "y", "call"]), m)
        m = m.replace("public var", "public static var").replace("public dynamic", "public static")
        self.assertLess(
            p.static_layout(m, ["x", "call", "y"], ["x", "y", "call"]).index("call"),
            m.index("var y") + 20,
        )

    def test_bad_pair(self):
        src = "    tw.create_(a, b, 2);"
        self.assertEqual(p.adapters(src, "", "InstanceClosure."), src)


class ChannelCases(unittest.TestCase):
    def test_channels(self):
        a = "Float. r1. 1.0\nInt. r2. 16777215\nInt. r3. 16\nUShr. r2. r2. r3\n" + "ToUFloat. r4. r2\n" * 6
        s = "\n".join(
            f"""    var bg{c}: Float = 16777215{op};
    var mixed{c}: Float = bg{c} + ((col{op}) - bg{c}) * 1.0;
    pixel.{c} = Std.int(mixed{c}) / 255.0;"""
            for c, op in zip("rgb", (" >>> 16", " >>> 8 & 255", " & 255"))
        )
        x = p.channels(s, a, "")
        self.assertEqual(x.count(" * rtRgbMix"), 3)
        self.assertIn("((col >>> 16) : UInt)", x)
        self.assertEqual(p.channels(s, a, a), s)
        self.assertEqual(p.channels(s[:-1], a, ""), s[:-1])

    def test_nested_accessor(self):
        source = """    public var rows: Array<Dynamic>;
    var data: Array<Array<Dynamic>> = [];
    this.rows = data;
    var tmp: Array<Dynamic> = this.rows;
    var row: Array<{ var id: Int; }> = [];
    tmp[i] = row;
    public function all(): Array<Dynamic> {
        return this.rows;
    }"""
        self.assertIn("function all(): Array<Array<{ var id: Int; }>>", p.nested_arrays(source))


class LifetimeCases(unittest.TestCase):
    def test_receiver(self):
        s = "    super.createNode(null).set_parent(owner);"
        a = "Call2. r3. Box.set_parent. r2. r1"
        b = "Call2. r2. Box.set_parent. r2. r1"
        self.assertIn("var rtPairedNode", p.lifetimes(s, a, b))
        self.assertEqual(s, p.lifetimes(s, b, b))

    def test_coordinates(self):
        s = """    var a: Float;
    var b: Float;
    if (this.spr != null) {
        a = this.spr.x;
    } else {
        a = (this.x + this.dx) * 1.0;
    }
    if (this.spr != null) {
        b = this.spr.y;
    } else {
        b = (this.y + this.dy) * 1.0;
    }
    sink.accept(a, b);"""
        self.assertEqual(p.lifetimes(s, "", "Mov.").count(" ? "), 2)
        self.assertEqual(p.lifetimes(s, "", ""), s)
