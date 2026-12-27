"""Tests for reference-argument recovery using fabricated method and opcode inputs."""

import tempfile
import unittest
from pathlib import Path

from crashlink.pseudo.paired.construction import index, recover


class TestOmission(unittest.TestCase):
    def setUp(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Printer.hx").write_text("""class Printer {
    public function new(value: Int, scale: Float = 1.0, id: String) {}
    public function show(value: Int, extra: Bool = false, tag: String) {}
    public function same(scale: Float = 1.0, other: Null<Float>) {}
}
""")
            self.signatures = index(root)
        self.call = "Call4. r5. $Printer.__constructor__. r0. r1. r3. r4"
        self.raw = ["Null. r3", "Null. r4", self.call]
        self.generated = ["Float. r2. 1.0", "Ref. r3. r2", "Null. r4", self.call]

    def apply(self, s, x, y):
        return recover(s, x, y, "", self.signatures)

    def test_super_constructor(self):
        s = "super(sum(5, 6), 1.0, null);"
        self.assertEqual(
            self.apply(s, self.raw, self.generated),
            "super(sum(5, 6), (null : String));",
        )
        self.assertEqual(self.apply(s, self.generated, self.generated), s)

    def test_virtual_call(self):
        s = 'obj.show(count("a,b"), false, null);'
        call = "CallMethod. r5. 2. [0, 1, 3, 4]"
        a = ["Null. r3", "Null. r4", call]
        b = ["Bool. r2. False", "Ref. r3. r2", "Null. r4", call]
        self.assertEqual(self.apply(s, a, b), 'obj.show(count("a,b"), (null : String));')

    def test_mismatches_preserved(self):
        for s in ("super(x, 2.0, null);", "super(x, 1.0, null); super(y, 1.0, null);"):
            self.assertEqual(self.apply(s, self.raw, self.generated), s)
        s = "super(x, 1.0, null);"
        for code in (self.raw, [], ["Float. r2. 2.0", *self.generated[1:]]):
            self.assertEqual(self.apply(s, self.raw, code), s)

    def test_skip_same_type_consumption(self):
        s = "obj.same(1.0, null);"
        call = "Call3. r5. Printer.same. r0. r3. r4"
        self.assertEqual(self.apply(s, [*self.raw[:-1], call], [*self.generated[:-1], call]), s)


if __name__ == "__main__":
    unittest.main()
