from crashlink.pseudo.retry.rows import replacements, update, witnesses


def test_row_uses_indexed_return_type():
    row = "{ var x: Int; }"
    body = "public function get(i: Int): " + row + " {\n    return this.info.items[i];\n}"
    trace = [
        "Null. r5",
        "JAlways. 3",
        "Field. r7. r1. 1",
        "GetArray. r6. r7. r3",
        "ToVirtual. r5. r6",
        "Ret. r5",
    ]
    types = ["Dyn"] * 5 + ["virt{x:I32}"]
    assert witnesses(body, trace, types) == ("items", row)
    assert not witnesses(body, trace[:-1] + ["Ret. r6"], types)
    assert not witnesses(body, trace, ["Dyn"] * 6)


def test_ambiguous_rows_or_returns_do_not_change():
    fields = [["id", "I32"], ["on", "Bool"]]
    left = fields + [["items", "obj:hl.types.ArrayObj"]]
    right = fields + [["items", "obj:hl.types.ArrayDyn"]]
    witness = ("items", "{ var x: Int; }")
    assert not replacements([left, right], [right], [witness])
    assert not replacements([left], [right], [witness, ("items", "{ var y: Int; }")])
    s = "{ var id: Int; var items: Array<Dynamic>; var on: Bool; }"
    edits = replacements([left], [right], [witness])
    assert update(s, edits) == s.replace("Dynamic", witness[1])
    assert update(s.replace("id:", "other:"), edits) == s.replace("id:", "other:")


def test_only_record_types_are_rewritten():
    row = "{ var id: Int; var items: Array<Dynamic>; var on: Bool; }"
    prefix = f'trace("{row}"); var info: '
    suffix = f"; // {row}"
    edits = {("id", "items", "on"): ("items", "String")}
    assert update(prefix + row + suffix, edits) == prefix + row.replace("Dynamic", "String") + suffix
