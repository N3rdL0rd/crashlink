"""Small synthetic resolved-HL fixtures. No application bytecode is needed."""

import tempfile
import unittest
from pathlib import Path

from crashlink.pseudo.paired import index, propose_local
from crashlink.pseudo.paired.call_sites import recover

SITE = "super.setValue(3, (x) -> Config.value = x);"
CALL = "CallN. r9. Form.setValue. [0, 5, 3]"
LEFT = ["StaticClosure. r3. <none>", CALL]
RIGHT = [
    "StaticClosure. r2. <none>",
    "JNotNull. r2. 2",
    "Null. r3",
    "JAlways. 1",
    "InstanceClosure. r3. <none>. r2",
    CALL,
]


class LocalProposals(unittest.TestCase):
    def test_argument(self):
        s, r = propose_local(SITE, LEFT, RIGHT, {})
        self.assertEqual(s, "super.setValue(3, function(x): Void { Config.value = x; });")
        self.assertEqual(r, ["call_sites"])
        self.assertEqual(propose_local(s, LEFT, RIGHT, {}), (s, []))

    def test_wrong_slot_or_receiver(self):
        for args in ["0, 3, 5", "4, 5, 3", "0, 5", ""]:
            self.assertEqual(recover(SITE, LEFT, [*RIGHT[:-1], CALL.replace("0, 5, 3", args)]), SITE)

    def test_ambiguity(self):
        for s in (
            SITE * 2,
            "// " + SITE,
            "/* " + SITE + " */",
            '"' + SITE + '"',
            SITE.replace(" = x", " = 0"),
        ):
            self.assertEqual(recover(s, LEFT, RIGHT), s)
        for b in (LEFT, RIGHT[1:], [*RIGHT[:-1], "Mov. r3. r5", CALL], RIGHT * 2):
            self.assertEqual(recover(SITE, LEFT, b), SITE)
        self.assertEqual(recover(SITE, RIGHT, RIGHT), SITE)

    def test_toggle(self):
        helper = """    public static function __anon_8(): Bool {
        var c: Settings = Config.current;
        var old: Bool = Config.current.enabled;
        c.enabled = !old;
        return !old;
    }"""
        s = "this.add(__anon_8); " + SITE
        call = "CallN. r9. Form.add. [0, 8]"
        a = ["StaticClosure. r8. <none>", call, *LEFT]
        b = ["StaticClosure. r8. form.$Screen.__anon_8", call, *RIGHT]
        self.assertIn("return Config.current.enabled = !Config.current.enabled;", recover(s, a, b, helper))
        self.assertIn("__anon_8", recover(s, a, b, helper.replace("return !old", "return old")))
        self.assertIn("__anon_8", recover(s, a, b, helper + "\n" + helper))

    def test_receiver(self):
        s = "    this.label.set_text(key.upper());"
        first = "GetThis. r1. 42"
        check = "NullCheck. r1"
        arg = ["NullCheck. r2", "Call1. r3. String.upper. r2"]
        call = "Call2. r4. Label.set_text. r1. r3"
        a, b = [first, *arg, check, call], [first, check, *arg, call]
        self.assertIn("var rtArgument = key.upper();", recover(s, a, b))
        self.assertEqual(recover(s, b, a), s)
        self.assertEqual(recover(s, a, b[:-1]), s)
        self.assertEqual(recover(s + "\n    var rtReceiver = 2;", a, b), s + "\n    var rtReceiver = 2;")

    def test_scale(self):
        s = "    lo.set_min(hi.set_max(Std.int(width * 0.5)));"
        checks = ["NullCheck. r1", "NullCheck. r2"]
        math = ["ToSFloat. r3. r4", "Float. r5. 0.5", "Mul. r3. r3. r5"]
        calls = [
            "ToInt. r4. r3",
            "ToDyn. r5. r4",
            "Call2. r6. Box.set_max. r2. r5",
            "Call2. r6. Box.set_min. r1. r6",
        ]
        a, b = math + checks + calls, checks + math + calls
        self.assertIn("var rtScale = width * 0.5;", recover(s, a, b))
        self.assertEqual(recover(s, a, a), s)
        self.assertEqual(recover(s, a, [k.replace("0.5", "0.4") for k in b]), s)

    def test_compound(self):
        s = "    var x: Float = this.xPos;\n    var y: Float = a + b;\n    this.xPos = x + y;"
        a = ["Field. r1. r0. 42", "SetField. r0. 42. r2"]
        b = ["GetThis. r1. 42", "SetThis. 42. r2"]
        self.assertEqual(propose_local(s, a, b, {}), ("    this.xPos += a + b;", ["field_writes"]))
        for v in (s + "\n    trace(x);", "/*\n" + s + "\n*/", s + "\n    trace(y);"):
            self.assertEqual(propose_local(v, a, b, {}), (v, []))
        self.assertEqual(propose_local(s, [a[0], a[1].replace("42", "41")], b, {}), (s, []))

    def test_end_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "View.hx"
            text = 'class View {\n    public function run() {\n\tvar f = function() { return "}"; };\n}\n    public function next() {\n    }\n}'
            file.write_text(text)
            path, i, j = index(Path(tmp), {"View.run"})["View.run"]
            self.assertEqual(path, "View.hx")
            self.assertTrue(text[i:j].endswith("\n}"))
            self.assertNotIn("next()", text[i:j])
            file.write_text(text.replace("\n}\n", "\n"))
            with self.assertRaises(ValueError):
                index(Path(tmp), {"View.run"})


class DefaultTests(unittest.TestCase):
    def test_displaced_default(self):
        s = """public function f(mode: api.Mode, flag: Bool = true): Void {
    if (mode == null) {
        mode = api.Mode.Normal;
    }
    use(mode);
}"""
        global_default = ["JNotNull. r1. 2", "GetGlobal. r3. global[api.Mode]", "Mov. r1. r3"]
        scalar = ["JNotNull. r2. 2", "Bool. r4. True", "JAlways. 1", "Unref. r4. r2"]
        a = global_default + scalar
        b = scalar + global_default
        result, rules = propose_local(s, a, b, {})
        self.assertIn("mode: api.Mode = api.Mode.Normal, flag", result)
        self.assertIn("use(mode)", result)
        self.assertNotIn("if (mode", result)
        self.assertEqual(rules, ["parameter_defaults"])
        for wrong in (
            b[:-1],
            [v.replace("True", "False") for v in b],
            [v.replace("api.Mode", "api.Type") for v in b],
        ):
            self.assertEqual(propose_local(s, a, wrong, {}), (s, []))
        self.assertEqual(propose_local(s.replace("api.Mode.Normal", "getMode()"), a, b, {})[1], [])


class MapTests(unittest.TestCase):
    def test_boxed_result_and_next_order(self):
        src = """    var table: haxe.Constraints.IMap<Dynamic, Dynamic> = this.flags;
    if (table != null) {
        var it: { function hasNext(): Bool; function next(): String; } = table.keys();
        while (it.hasNext()) {
            a.push(it.next());
        }
        for (key in a) {
            var v: Dynamic;
            v = table.get(key);
            var flag: Int;
            flag = (cast(v, Bool) ? 1 : 0);
            write(flag);
        }
    }"""
        next_key = "CallMethod. r17. 1. [15]"
        check = "NullCheck. r12"
        push = "Call2. r7. hl.types.ArrayObj.push. r12. r17"
        get = "CallMethod. r20. 5. [38, 17]"
        test = ["JFalse. r16. 2", "Int. r8. 1"]
        a = [next_key, check, push, get, "UnsafeCast. r40. r20", "SafeCast. r16. r40", *test]
        b = [check, next_key, push, get, "SafeCast. r16. r20", *test]
        result, rules = propose_local(src, a, b, {})
        self.assertEqual(rules, ["map_reads"])
        self.assertIn("var rtNextit = it.next();", result)
        self.assertIn("IMap<String, Bool> = cast this.flags;", result)
        self.assertIn("var v: Null<Bool>;", result)
        self.assertIn("flag = (v ? 1 : 0);", result)
        for wrong in (
            src + "\n    log(v);",
            src.replace("String", "Int"),
            src.replace("table.get", "other.get"),
        ):
            self.assertEqual(propose_local(wrong, a, b, {}), (wrong, []))
        self.assertEqual(propose_local(src, a, b[:-1], {}), (src, []))
        self.assertEqual(propose_local(src, a, [next_key, check, *b[2:]], {}), (src, []))
