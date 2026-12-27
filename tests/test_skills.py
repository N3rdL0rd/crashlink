"""Synthetic unit checks for source-level callback reconstruction."""

import unittest

from crashlink.pseudo.paired.skills import recover

EXAMPLE = """function setup() {
    button.invoke = (__anon_17).bind(__ClosureCtx_4.Ctx(label, this), _);
}"""
MODULE = """class Panel {
    public static function __anon_17(env: __ClosureCtx_4, label: Float): Void {
        trace("label");
        (switch (env) { case __ClosureCtx_4.Ctx(_, __param): __param; }).paint((switch (env) { case __ClosureCtx_4.Ctx(__param, _): __param; }), label);
    }
}"""
OLD = [
    "EnumAlloc. r7. 0",
    "SetEnumField. r7. 0. r1",
    "SetEnumField. r7. 1. r0",
    "InstanceClosure. r2. <none>. r7",
    "SetField. r1. 2. r2",
]
NEW = ["MakeEnum. r7. 0. [1, 0]", *OLD[-2:]]
PLAIN = ["InstanceClosure. r2. <none>. r0", "SetField. r1. 2. r2"]
WRAPPER = [
    PLAIN[0],
    "JNotNull. r2. 2",
    "Null. r5",
    "JAlways. 1",
    "InstanceClosure. r5. <none>. r2",
    "SetField. r1. 2. r5",
]


class TestCallbackLifting(unittest.TestCase):
    def test_unbind_and_rename(self):
        out = recover(EXAMPLE, OLD, NEW, "", MODULE)
        self.assertIn("function(rtLiftedArg0: Float): Void", out)
        self.assertIn("this.paint(label, rtLiftedArg0);", out)
        self.assertIn('trace("label");', out)
        self.assertNotIn("__ClosureCtx_", out)
        self.assertEqual(out, recover(out, OLD, NEW, "", MODULE))

    def test_refuse_unknown_slots_and_missing_module(self):
        for module in [
            "",
            MODULE.replace("Ctx(_, __param)", "Ctx(_, __param, _)"),
            MODULE.replace('trace("label");', "trace(env);"),
            MODULE + MODULE,
        ]:
            self.assertEqual(recover(EXAMPLE, OLD, NEW, "", module), EXAMPLE)
        self.assertEqual(recover(EXAMPLE, NEW, NEW, "", MODULE), EXAMPLE)

    def test_wrap_only_field_with_discard_adapter(self):
        src = """function setup() {
    row.a = () -> this.count();
    row.b = (t) -> this.record(t);
}"""
        out = recover(src, PLAIN + PLAIN, PLAIN + WRAPPER, "")
        self.assertIn("row.a = () -> this.count();", out)
        self.assertIn("row.b = function(t): Void { this.record(t); };", out)
        self.assertEqual(recover(src, PLAIN, WRAPPER, ""), src)

    def test_nested_guard(self):
        src = """function setup() {
    row.a = () -> {
        if (v == null || time >= v.frames || !false) {
            sink();
        }
    };
}"""
        out = recover(src, PLAIN, PLAIN, "")
        self.assertIn("if (!(v != null && time < v.frames && false))", out)

    def test_numeric_promotion(self):
        orig = [
            "Int. r2. 13",
            "ToSFloat. r1. r2",
            "GetThis. r3. 0",
            "JFalse. r3. 2",
            "Int. r2. 4",
            "JAlways. 1",
            "Int. r2. 1",
            "ToSFloat. r4. r2",
            "Mul. r1. r1. r4",
        ] + PLAIN
        src = "    foo((cast 13) * (this.flag ? 4 : 1));"
        self.assertIn("(13:Float)", recover(src, orig, PLAIN, ""))
        self.assertEqual(recover(src, orig, orig, ""), src)


if __name__ == "__main__":
    unittest.main()
