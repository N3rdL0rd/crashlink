from textwrap import dedent

from crashlink.pseudo.paired.sequence_inputs import recover


def test_value_is_read_before_the_array_receiver_is_checked():
    src = dedent("""\
        function collect(values: Array<Int>, it: Iterator<Int>): Void {
            while (it.hasNext()) {
                values.push(it.next());
            }
        }
        """)
    head = ["Label", "NullCheck. r9", "CallMethod. r4. 0. [9]", "JFalse. r4. 4"]
    check = ["NullCheck. r3"]
    value = ["CallMethod. r7. 1. [9]"]
    tail = ["Call2. r8. hl.types.ArrayBytes_Int.push. r3. r7", "JAlways. -8"]
    staged, inline = head + value + check + tail, head + check + value + tail
    expected = src.replace(
        "values.push(it.next());", "var sequenceValue = it.next();\n        values.push(sequenceValue);"
    )
    assert recover(src, staged, inline, "") == expected
    assert recover(src, staged, head + check + ["CallMethod. r7. 1. [2]"] + tail, "") == src
    assert recover(src, inline, staged, "") == src


def test_coordinate_read_moves_before_random_without_reversing_product_operands():
    src = dedent("""\
        function sample(e: Entity, other: Float): Void {
            var sequenceHeight = 10.0;
            emit(other, (e.cy + e.yr) * 24.0 - Math.random() * e.hei);
        }
        """)
    height = ["Field. r2. r1. 13"]
    position = [
        "Field. r3. r1. 7",
        "ToSFloat. r4. r3",
        "Field. r5. r1. 9",
        "Add. r4. r4. r5",
        "Float. r5. 24.0",
        "Mul. r4. r4. r5",
        "Call0. r5. $Math.random",
    ]
    tail = ["Mul. r5. r5. r2", "Sub. r4. r4. r5"]
    staged, inline = height + position + tail, position + height + tail
    expected = src.replace(
        "(e.cy + e.yr) * 24.0 - Math.random() * e.hei",
        "{ var sequenceHeight1 = e.hei; (e.cy + e.yr) * 24.0 - Math.random() * sequenceHeight1; }",
    )
    assert recover(src, staged, inline, "") == expected
    assert recover(src, ["Field. r2. r8. 13"] + position + tail, inline, "") == src
    assert recover(src, staged, position + ["Field. r2. r1. 14"] + tail, "") == src


def test_string_comparison_is_reordered_only_for_the_following_store():
    src = dedent("""\
        function update(tile: Tile): Void {
            if (tile.label != "ready") {
                tile.label = "ready";
            }
        }
        """)
    literal = ["GetGlobal. r2. global[String]"]
    field = ["NullCheck. r1", "Field. r3. r1. 9"]
    store = ["GetGlobal. r4. global[String]", "SetField. r1. 9. r4"]
    staged = literal + field + ["JEq. r2. r3. 2"] + store
    inline = field + literal + ["JEq. r3. r2. 2"] + store
    assert recover(src, staged, inline, "") == src.replace('tile.label != "ready"', '"ready" != tile.label')
    assert recover(src, staged, inline[:-1] + ["SetField. r1. 10. r4"], "") == src
    variant = src.replace('tile.label = "ready"', 'tile.label = "pending"')
    assert recover(variant, staged, inline, "") == variant


def test_reading_boolean_before_record_allocation_preserves_cursor_increment():
    src = dedent("""\
        function read(ctx: Serializer, entry: String): Void {
            result = { tag: entry, trigger: ctx.input.get(ctx.inPos++) != 0 };
        }
        """)
    read = [
        "Field. r2. r1. 4",
        "NullCheck. r2",
        "Field. r3. r1. 5",
        "Mov. r4. r3",
        "Incr. r3",
        "SetField. r1. 5. r3",
        "Call2. r5. haxe.io.Bytes.get. r2. r4",
        "Int. r4. 0",
        "JNotEq. r5. r4. 2",
        "Bool. r6. False",
        "JAlways. 1",
        "Bool. r6. True",
    ]
    alloc = ["New. r7", "SetField. r7. 0. r8"]
    store = ["SetField. r7. 1. r6"]
    staged, inline = read + alloc + store, alloc + read + store
    expected = dedent("""\
        function read(ctx: Serializer, entry: String): Void {
            var sequenceTrigger: Bool = ctx.input.get(ctx.inPos++) != 0;
            result = { tag: entry, trigger: sequenceTrigger };
        }
        """)
    assert recover(src, staged, inline, "") == expected
    assert recover(src, staged, alloc + read + ["SetField. r7. 1. r5"], "") == src


def test_restores_constant_range_limit_only_when_the_original_defines_it():
    src = dedent("""\
        function new(size: Int) {
            var outer: Array<Array<Int>> = [];
            for (i in 0...size) {
                var cell: Array<Int>;
                cell = ([] : Array<Int>);
                outer[i] = cell;
            }
            this.cells = outer;
        }
        """)
    prelude = [
        "Int. r2. 0",
        "Type. r3. hl.types.ArrayBytes_Int",
        "Int. r4. 0",
        "Call2. r5. std.alloc_array. r3. r4",
        "Call1. r6. <none>. r5",
        "Mov. r7. r6",
    ]
    loop = ["Int. r3. 0", "Mov. r4. r2", "Label", "JSGte. r3. r4. 15", "Mov. r5. r3", "Incr. r3"]
    staged = prelude + loop
    inline = prelude + [loop[0], "Mov. r4. r1", *loop[2:]]
    expected = src.replace(
        "for (i in 0...size)", "var sequenceLimit: Int = 0;\n    for (i in 0...sequenceLimit)"
    )
    assert recover(src, staged, inline, "") == expected
    assert recover(src, prelude + ["Mov. r2. r1"] + loop, inline, "") == src
