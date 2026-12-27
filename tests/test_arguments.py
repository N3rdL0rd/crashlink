"""Synthetic paired disassembly covering Haxe loop recovery."""

import unittest

from crashlink.pseudo.paired.arguments import recover

SOURCE = """    var limit: Int = this.entries.length;
    for (j in 0...limit) {
        visit(j);
    }"""

DIRECT = """Int. r1. 0
GetThis. r3. 2
NullCheck. r3
Field. r2. r3. 0
Label
JSGte. r1. r2. 6
Mov. r4. r1
Incr. r1""".splitlines()

STAGED = """GetThis. r2. 2
NullCheck. r2
Field. r1. r2. 0
Int. r3. 0
Mov. r4. r1
Label
JSGte. r3. r4. 6
Mov. r5. r3
Incr. r3""".splitlines()

ITERABLE = """    for (item in (cast (cast (Repo.users.table)) : Array<{ var n: String; }>)) {
        if (item.n == key) {
            return item;
        }
    }"""
POSTFIX = """Int. r5. 0
Label
NullCheck. r4
Field. r7. r4. 0
JSGte. r5. r7. 14
Mov. r6. r5
Incr. r5
Field. r7. r4. 0
JULt. r6. r7. 2"""
FOREACH = """Label
NullCheck. r5
Field. r6. r5. 0
JSGte. r1. r6. 13
Field. r6. r5. 0
JULt. r1. r6. 2"""


class TestArguments(unittest.TestCase):
    def test_range(self):
        expected = """    for (j in 0...this.entries.length) {
        visit(j);
    }"""
        self.assertEqual(recover(SOURCE, DIRECT, STAGED, ""), expected)
        self.assertEqual(recover(expected, DIRECT, STAGED, ""), expected)

    def test_declaration_outside_loop(self):
        source = "    var limit: Int;\n" + SOURCE.replace("var limit: Int =", "limit =")
        result = recover(source, DIRECT, STAGED, "")
        self.assertIn("0...this.entries.length", result)
        self.assertNotIn("limit =", result)

    def test_preserve_other_references(self):
        for source in [
            SOURCE + "\n    use(limit);",
            SOURCE.replace("visit(j)", "visit(limit)"),
            SOURCE.replace("0...limit", "1...limit"),
        ]:
            self.assertEqual(recover(source, DIRECT, STAGED, ""), source)

    def test_missing_or_ambiguous_evidence(self):
        for orig, rebuilt in [
            (DIRECT, []),
            (DIRECT, DIRECT),
            (DIRECT[:-1], STAGED),
            (STAGED, DIRECT),
        ]:
            self.assertEqual(recover(SOURCE, orig, rebuilt, ""), SOURCE)
        source = SOURCE + "\n" + SOURCE.replace("limit", "limit2")
        self.assertEqual(recover(source, DIRECT, STAGED, ""), source)

    def test_iterator(self):
        result = recover(ITERABLE, POSTFIX.splitlines(), FOREACH.splitlines(), "")
        self.assertIn("var rtIterator0Rows = (cast (cast (Repo.users.table))", result)
        self.assertIn("while (rtIterator0Index < rtIterator0Rows.length)", result)
        self.assertIn("var item = rtIterator0Rows[rtIterator0Index++];", result)
        self.assertEqual(result.count("Repo.users.table"), 1)
        self.assertEqual(recover(result, POSTFIX.splitlines(), FOREACH.splitlines(), ""), result)

    def test_postfix_register_is_required(self):
        bad = POSTFIX.replace("JULt. r6.", "JULt. r5.")
        self.assertEqual(recover(ITERABLE, bad.splitlines(), FOREACH.splitlines(), ""), ITERABLE)


if __name__ == "__main__":
    unittest.main()
