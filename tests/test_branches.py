"""Branch-join recovery on synthetic Haxe and resolved HL snippets."""

import unittest

from crashlink.pseudo.paired.branches import recover


class BranchCases(unittest.TestCase):
    def test_short_lived_difference(self):
        a = [
            "JNotLt. r5. r9. 2",
            "Neg. r6. r5",
            "JAlways. 1",
            "Mov. r6. r5",
            "Mov. r1. r6",
        ]
        b = ["JNotLt. r5. r9. 1", "Neg. r5. r5", "Mov. r1. r5"]
        src = """function distance() {
    var d: Float;
    if (ok) {
        d = x - y;
        out = (d < 0.0 ? -d : d);
    }
}"""
        self.assertIn("var d: Float = x - y;", recover(src, a, b, ""))
        self.assertEqual(recover(src, a, a, ""), src)
        read = src[:-1] + "    use(d);\n}"
        self.assertEqual(recover(read, a, b, ""), read)

    def test_receiver_at_call(self):
        a = ["Call1. r2. Base.get_pf. r1", "CallMethod. r3. 7. [1, 2, 5, 6]"]
        b = ["Call1. r2. Base.get_pf. r1", "Call4. r3. Derived.bump. r1. r2. r5. r6"]
        src = """function advance() {
    var obj: Derived = child;
    if (obj.get_pf() != null) {
        obj.bump(speed, 0.0, true);
    }
}"""
        self.assertIn("(obj : Base).bump(", recover(src, a, b, ""))
        self.assertEqual(recover(src, a + a, b, ""), src)
        self.assertEqual(recover(src, a[1:], b, ""), src)

    def test_enum_input(self):
        src = """function check() {
    if (dirty) {
        refresh = false;
        Cache.pending = false;
    }
    var idx: Int = Type.enumIndex(Mode.Fast);
    switch (idx) {
        case 0:
            refresh = a;
        case 1:
            refresh = b;
    }
}"""
        a = [
            "SetField. r7. 2. r8",
            "GetGlobal. r2. global[Mode]",
            "NullCheck. r2",
            "EnumIndex. r3. r2",
            "Switch. r3. [1, 4]. 7",
        ]
        b = [
            "Bool. r4. False",
            "Mov. r5. r4",
            "Bool. r4. False",
            "GetGlobal. r7. global[$Cache]",
            a[0],
            "Int. r3. 1",
            a[-1],
        ]
        y = recover(src, a, b, "")
        self.assertNotIn("refresh = false;", y)
        self.assertIn("var rtEnumInputidx = Mode.Fast;", y)
        self.assertIn("Type.enumIndex(rtEnumInputidx)", y)
        self.assertEqual(recover(y, a, b, ""), y)
        self.assertEqual(recover(src, a[:-1], b, ""), src)
        bad = src.replace("case 1:", "case 4:")
        self.assertEqual(recover(bad, a, b, ""), bad)

    def test_typed_shift_guard(self):
        s = "return flags & 1 << 3 != 0;"
        a = [
            "Int. r2. 1",
            "Int. r3. 3",
            "Shl. r2. r2. r3",
            "And. r1. r1. r2",
            "Ret. r1",
        ]
        b = ["Int. r2. 8", "And. r1. r1. r2", "Ret. r1"]
        self.assertIn("1 << (3 : Int)", recover(s, a, b, ""))
        self.assertEqual(recover(s, b, b, ""), s)
        other = s.replace("<< 3", "<< 2")
        self.assertEqual(recover(other, a, b, ""), other)

    def test_grid_guard(self):
        s = "if (x < 0 || x >= g.w || y < 0 || y >= g.h || g.bits[x + y * g.w] & 2 != 0) {"
        a = [
            "And. r1. r1. r2",
            "Int. r2. 0",
            "JNotEq. r1. r2. 2",
            "Bool. r3. False",
            "JAlways. 1",
            "Bool. r3. True",
            "JAlways. 1",
            "Bool. r3. True",
            "JFalse. r3. 1",
        ]
        b = a[:2] + ["JEq. r1. r2. 1"]
        self.assertEqual(
            recover(s, a, b, ""),
            "if (x >= 0 && x < g.w && y >= 0 && y < g.h ? g.bits[x + y * g.w] & 2 != 0 : true) {",
        )
        self.assertEqual(recover(s, a, a, ""), s)


if __name__ == "__main__":
    unittest.main()
