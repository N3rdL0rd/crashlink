"""Synthetic tests for the byte-stream and array-literal recovery pass."""

import unittest

from crashlink.pseudo.paired.serialization import recover

BYTE_OPS = [
    "Field. r1. r2. 3",
    "Mov. r4. r1",
    "Incr. r1",
    "SetField. r2. 3. r1",
    "Call2. r1. haxe.io.Bytes.get. r5. r4",
]

READ = """    var data: haxe.io.Bytes = stream.contents;
    var at: Int = stream.cursor;
    var copy: Int = at;
    stream.cursor = at + 1;
    var amount: Int = data.get(at);"""

SCHEMA_OPS = [
    "NullCheck. r3",
    "Type. r6. Virtual[name, opt, type]",
    "Int. r2. 1",
    "Call2. r5. std.alloc_array. r6. r2",
]

ITEM = "{ var name: String; var opt: Bool; var type: hxbit.PropTypeDesc; }"
SCHEMA = f"""    var dst: Array<hxbit.PropTypeDesc> = cast spec.fieldsTypes;
    var cells: hl.NativeArray<{ITEM}> = new hl.NativeArray<{ITEM}>(1);
    cells[0] = cast {{ name: "active", opt: true, type: hxbit.PropTypeDesc.PBool }};
    dst.push(hxbit.PropTypeDesc.PObj(cast hl.types.ArrayObj.alloc(cells)));"""


def candidate(src, ops=BYTE_OPS):
    return recover(src, ops, ["Ret. r0"], src)


class TestSerialization(unittest.TestCase):
    def test_postfix_and_idempotence(self):
        out = candidate(READ)
        self.assertEqual(out, "    var amount: Int = stream.contents.get(stream.cursor++);")
        self.assertEqual(candidate(out), out)

    def test_negative_evidence(self):
        self.assertEqual(candidate(READ, BYTE_OPS[:-1]), READ)
        self.assertEqual(
            candidate(READ, [*BYTE_OPS[:-1], "Call2. r1. haxe.io.Bytes.get. r5. r1"]),
            READ,
        )
        self.assertEqual(recover(READ, BYTE_OPS, [], READ), READ)
        self.assertEqual(recover(READ, BYTE_OPS, BYTE_OPS, READ), READ)

    def test_preserve_live_locals(self):
        for alias in ["copy", "at", "data"]:
            source = READ + "\n    use(" + alias + ");"
            self.assertEqual(candidate(source), source)

    def test_reject_crossed_receivers(self):
        src = READ.replace("stream.cursor =", "other.cursor =")
        self.assertEqual(candidate(src), src)

    def test_null_length(self):
        source = (
            READ
            + """
    if (amount == 0) {
        value = null;
    } else {
        value = stream.contents.getString(stream.cursor, amount - 1, null);
        stream.cursor += amount - 1;
    }"""
        )
        output = candidate(
            source,
            BYTE_OPS + ["Decr. r7", "Call4. r8. haxe.io.Bytes.getString. r5. r6. r7. r9"],
        )
        self.assertIn("var _byteLength_amount: Int = amount;", output)
        self.assertIn("if (amount == 0)", output)
        self.assertIn("_byteLength_amount--;", output)
        self.assertNotIn("amount - 1", output)

    def test_nullable_collection(self):
        source = (
            "    var result: Array<Int>;\n"
            + READ
            + """
    if (amount == 0) {
        result = null;
    } else {
        result = ([] : Array<Int>);
        var size: Int = amount - 1;
        for (j in 0...size) {
            result[j] = j;
        }
    }
    this.values = result;"""
        )
        result = candidate(source, BYTE_OPS + ["Decr. r3"])
        self.assertIn("this.values = if (amount == 0) null else {", result)
        self.assertIn("for (j in 0..._itemCount_amount)", result)

    def test_schema_array(self):
        out = candidate(SCHEMA, SCHEMA_OPS)
        self.assertEqual(
            out,
            '    spec.fieldsTypes.push(hxbit.PropTypeDesc.PObj([{ name: "active", opt: true, type: hxbit.PropTypeDesc.PBool }]));',
        )
        self.assertEqual(candidate(out, SCHEMA_OPS), out)

    def test_incomplete_schema(self):
        for source in [
            SCHEMA.replace("[0]", "[1]"),
            SCHEMA.replace(">(1)", ">(2)"),
            SCHEMA + "\n    extra(dst);",
            SCHEMA + "\n    extra(cells);",
        ]:
            self.assertEqual(candidate(source, SCHEMA_OPS), source)
        self.assertEqual(candidate(SCHEMA), SCHEMA)


if __name__ == "__main__":
    unittest.main()
