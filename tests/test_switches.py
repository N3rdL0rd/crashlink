"""Synthetic checks for superfluous enum payload accumulator initialization."""

import unittest
from textwrap import indent

from crashlink.pseudo.paired.switches import recover

SOURCE = """function label(kind: Token) {
    var s: String = "";
    switch (kind) {
        case Text(value):
            s = value;
        case Empty:
            s = null;
    }
    return s;
}"""
BYTES = ["EnumIndex. r2. r1", "EnumField. r3. r1. 0. 0"]
GENERATED = ["GetGlobal. r3. global[String]", *BYTES]


class TestSwitches(unittest.TestCase):
    def test_extra_leading_string(self):
        self.assertEqual(recover(SOURCE, BYTES, GENERATED, ""), SOURCE.replace(' = ""', ""))

    def test_need_both_forms_of_evidence(self):
        self.assertEqual(recover(SOURCE, BYTES, BYTES, ""), SOURCE)
        self.assertEqual(recover(SOURCE, ["Ret. r3"], GENERATED, ""), SOURCE)

    def test_preserve_partial_or_early_use(self):
        for s in (
            SOURCE.replace("s = null;", "log(s);"),
            SOURCE.replace("switch (kind)", "use(s);\n    switch (kind)"),
            SOURCE.replace("s = value;", "other = value;"),
        ):
            self.assertEqual(recover(s, BYTES, GENERATED, ""), s)

    def test_read_outside_dispatch_block(self):
        pre, body = SOURCE.split("    switch")
        branch, rest = body.split("    return s;")
        s = pre + "    if (ok) {\n" + indent("    switch" + branch, "    ") + "    }\n    return s;" + rest
        self.assertEqual(recover(s, BYTES, GENERATED, ""), s)


if __name__ == "__main__":
    unittest.main()
