"""Behavior of recovered statement callbacks on normalized HL fixtures."""

import unittest

from crashlink.pseudo.paired.void_callbacks import recover

SRC = "q.__add(() -> this.done = true, 0, null);"
TAIL = ["Int. r4. 0", "Null. r5", "Call4. r1. Queue.__add. r0. r3. r4. r5"]
DIRECT = ["InstanceClosure. r3. <none>. r0", *TAIL]
ADAPTER = [
    "InstanceClosure. r2. <none>. r0",
    "JNotNull. r2. 2",
    "Null. r3",
    "JAlways. 1",
    "InstanceClosure. r3. <none>. r2",
    *TAIL,
]


class TestVoidCallbacks(unittest.TestCase):
    def test_recover_statement(self):
        self.assertEqual(
            recover(SRC, DIRECT, ADAPTER, ""),
            "q.__add(function(): Void { this.done = true; }, 0, null);",
        )

    def test_preserve_expected_adapters(self):
        self.assertEqual(recover(SRC, ADAPTER, ADAPTER, ""), SRC)
        self.assertEqual(recover(SRC, DIRECT, DIRECT, ""), SRC)

    def test_wrong_argument_kept(self):
        wrong = [*ADAPTER[:-1], ADAPTER[-1].replace("r3. r4", "r4. r3")]
        self.assertEqual(recover(SRC, DIRECT, wrong, ""), SRC)
        self.assertEqual(recover(SRC + SRC, DIRECT, ADAPTER, ""), SRC + SRC)


if __name__ == "__main__":
    unittest.main()
