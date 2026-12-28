"""Paired evidence for concrete array containers and iterator rows."""

from crashlink.pseudo.paired.array_storage import recover


MAP_GET = "Call2. r3. haxe.ds.StringMap.get. r4. r1"
CAST = "SafeCast. r5. r3"


def test_storage_moves_the_type_to_the_map_receiver():
    src = "    var events = (cast this.events.get(id) : Array<Event>);"
    result = recover(src, [MAP_GET, CAST], [MAP_GET, CAST, "SafeCast. r6. r5"])
    assert result == "    var events = (cast this.events : haxe.ds.StringMap<Array<Event>>).get(id);"


def test_storage_rejects_casts_on_unrelated_results():
    src = "    var rows: Array<Row> = cast this.rows.get(id);"
    assert recover(src, [MAP_GET, CAST], [MAP_GET, CAST, "SafeCast. r6. r1"]) == src
    assert recover(src, [MAP_GET, CAST], [MAP_GET, CAST, "SafeCast. r6. r5"]) == (
        "    var rows: Array<Row> = (cast this.rows : haxe.ds.StringMap<Array<Row>>).get(id);"
    )


def test_storage_does_not_guess_between_map_receivers():
    src = "    var rows: Array<Row> = cast first.get(id);\n    var other: Array<Row> = cast second.get(id);"
    assert recover(src, [MAP_GET, CAST], [MAP_GET, CAST, "SafeCast. r6. r5"]) == src


def test_storage_shares_a_typed_map_between_a_local_and_an_index_read():
    src = (
        "    var rows: Array<Row>;\n"
        "    rows = cast this.rows.get(id);\n"
        "    return (this.rows.get(defaultId) : Array<Dynamic>)[0];"
    )
    original = [
        MAP_GET,
        CAST,
        "Ret. r5",
        MAP_GET,
        CAST,
        "NullCheck. r5",
        "Int. r7. 0",
        "Field. r8. r5. 0",
        "JULt. r7. r8. 2",
        "Null. r9",
        "JAlways. 3",
        "Field. r10. r5. 1",
        "GetArray. r3. r10. r7",
    ]
    rebuilt = [
        MAP_GET,
        CAST,
        "SafeCast. r6. r5",
        "Ret. r6",
        MAP_GET,
        CAST,
        "NullCheck. r5",
        "Int. r7. 0",
        "CallMethod. r3. 0. [5, 7]",
        "SafeCast. r9. r3",
    ]
    assert recover(src, original, rebuilt) == (
        "    var rows: Array<Row>;\n"
        "    rows = (cast this.rows : haxe.ds.StringMap<Array<Row>>).get(id);\n"
        "    return (cast this.rows : haxe.ds.StringMap<Array<Row>>).get(defaultId)[0];"
    )


def test_iterator_recovers_a_concrete_virtual_next_result():
    src = (
        "    var buckets: { function hasNext(): Bool; function next(): std.Array<Dynamic>; } = this.iterator();\n"
        "    while (buckets.hasNext()) {\n"
        "        var rows: std.Array<Row<String>> = cast buckets.next();\n"
        "        for (row in rows) {\n"
        "            collect(row);\n"
        "        }\n"
        "    }"
    )
    prefix = [
        "Call1. r1. haxe.ds.IntMap.iterator. r0",
        "ToVirtual. r2. r1",
        "Label",
        "NullCheck. r2",
        "CallMethod. r3. 0. [2]",
        "JFalse. r3. 19",
        "CallMethod. r4. 1. [2]",
    ]
    original = prefix + ["Int. r5. 0", "Mov. r6. r4", "Label", "NullCheck. r6"]
    rebuilt = prefix + ["SafeCast. r6. r4", "Int. r5. 0", "Label", "NullCheck. r6"]
    assert recover(src, original, rebuilt) == (
        "    var buckets: { function hasNext(): Bool; function next(): std.Array<Row<String>>; } = "
        "(cast this : haxe.ds.IntMap<std.Array<Row<String>>>).iterator();\n"
        "    while (buckets.hasNext()) {\n"
        "        var rows: std.Array<Row<String>> = buckets.next();\n"
        "        for (row in rows) {\n"
        "            collect(row);\n"
        "        }\n"
        "    }"
    )


def test_field_storage_does_not_remove_a_live_length_read():
    src = "    var rows: Array<Dynamic> = bag.rows;\n    var size: Int = rows.length;\n    return rows[0];"
    original = [
        "Field. r3. r0. 2",
        "NullCheck. r3",
        "Int. r1. 0",
        "Field. r4. r3. 0",
        "JULt. r1. r4. 2",
        "Null. r5",
        "JAlways. 3",
        "Field. r6. r3. 1",
        "GetArray. r5. r6. r1",
    ]
    rebuilt = [
        "Field. r3. r0. 2",
        "SafeCast. r4. r3",
        "NullCheck. r4",
        "Call1. r5. hl.types.ArrayDyn.get_length. r4",
        "Int. r1. 0",
        "CallMethod. r5. 0. [4, 1]",
        "SafeCast. r6. r5",
    ]
    assert recover(src, original, rebuilt) == "    var rows = bag.rows;\n    return rows[0];"
    live = src.replace("return rows[0]", "return rows[size - 1]")
    assert recover(live, original, rebuilt) == live


def test_forwarded_parameter_inherits_the_parent_type_only_for_the_proven_argument():
    src = (
        "    public override function attach(node: Node, left: Array<Dynamic>, right: Array<Dynamic>): Void {\n"
        "        super.attach(node, cast left, cast right);\n"
        "    }"
    )
    original = ["CallN. r4. Parent.attach. [0, 1, 2, 3]"]
    rebuilt = ["SafeCast. r4. r3", "SafeCast. r5. r4", "CallN. r6. Parent.attach. [0, 1, 2, 5]"]
    assert recover(src, original, rebuilt) == (
        "    public override function attach(node: Node, left: Array<Dynamic>, right): Void {\n"
        "        super.attach(node, cast left, right);\n"
        "    }"
    )


def test_splice_preserves_the_generic_result_forwarded_to_the_callback():
    src = (
        "    public function append<T>(left: Array<Row>, right: Array<T>, "
        "merge: ((Array<Dynamic>, Array<Dynamic>) -> Void)): Void {\n"
        "        var rows: Array<String> = cast right.splice(0, 2);\n"
        "        merge(left, rows);\n"
        "    }"
    )
    splice = "Call3. r7. hl.types.ArrayDyn.splice. r2. r4. r5"
    original = [splice, "NullCheck. r3", "CallClosure. r6. r3. [1, 7]"]
    rebuilt = [
        splice,
        "SafeCast. r8. r7",
        "NullCheck. r3",
        "SafeCast. r9. r1",
        "SafeCast. r10. r8",
        "CallClosure. r6. r3. [9, 10]",
    ]
    assert recover(src, original, rebuilt) == (
        "    public function append<T>(left: Array<Row>, right: Array<T>, "
        "merge: ((Array<Row>, Array<T>) -> Void)): Void {\n"
        "        var rows = right.splice(0, 2);\n"
        "        merge(left, rows);\n"
        "    }"
    )


def test_constructor_infers_array_parameter_from_the_field_store():
    src = (
        "    public function new(rows: Array<Dynamic>) {\n"
        "        this.rows = cast rows;\n"
        "        var sampled: Float = Math.random() * 0.5;\n"
        "        this.scale = 1.0 + sampled;\n"
        "    }"
    )
    draw = ["Call0. r3. $Math.random", "Float. r4. 0.5", "Mul. r5. r3. r4"]
    offset = "Float. r2. 1.0"
    store = ["Add. r6. r2. r5", "SetThis. 3. r6"]
    original = ["SetThis. 2. r1", offset, *draw, *store]
    rebuilt = ["SafeCast. r7. r1", "SetThis. 2. r7", *draw, offset, *store]
    assert recover(src, original, rebuilt) == (
        "    public function new(rows) {\n"
        "        this.rows = rows;\n"
        "        this.scale = 1.0 + Math.random() * 0.5;\n"
        "    }"
    )
