from crashlink.pseudo.paired.reference_inputs import recover


def test_restores_only_the_constructor_argument_witnessed_by_the_ref():
    src = """function make() {
    var a = new Box(makeStyle("new Box(ignored)"));
    // new Box(comment)
    var b = new Box(makeStyle("b"));
}"""
    rebuilt = [
        "Null. r3",
        "Null. r4",
        "CallN. r5. widgets.$Box.__constructor__. [1, 2, 3, 4]",
        "Null. r3",
        "Null. r4",
        "CallN. r5. widgets.$Box.__constructor__. [1, 2, 3, 4]",
    ]
    original = rebuilt[:3] + ["Int. r7. 0", "Ref. r8. r7", rebuilt[4], rebuilt[5].replace("2, 3", "2, 8")]
    assert recover(src, original, rebuilt) == src.replace('makeStyle("b"))', 'makeStyle("b"), 0)')


def test_does_not_move_an_argument_past_a_populated_slot():
    src = "function make() { return new Box(style, listener); }"
    tail = ["GetThis. r4. 9", "CallN. r5. widgets.$Box.__constructor__. [1, 2, 3, 4]"]
    original = ["Int. r7. 0", "Ref. r3. r7", *tail]
    rebuilt = ["Null. r3", *tail]
    assert recover(src, original, rebuilt) == src


def test_omits_boxed_defaults_without_shifting_required_null_arguments():
    src = "function make() { return pool.take(false, null, null, 1.0); }"
    original = [
        "Null. r2",
        "Null. r3",
        "Null. r4",
        "Null. r5",
        "CallN. r9. widgets.Pool.take. [1, 2, 3, 4, 5]",
    ]
    rebuilt = [
        "Bool. r6. False",
        "Ref. r2. r6",
        "Null. r3",
        "Null. r4",
        "Float. r7. 1.0",
        "Ref. r5. r7",
        original[-1],
    ]
    signatures = {
        "widgets.Pool.take": (
            4,
            {0: "false", 3: "1.0"},
            ["Bool", "Widget", "{ var priority: Int; }", "Float"],
            False,
        )
    }
    assert recover(src, original, rebuilt, signatures=signatures) == (
        "function make() { return pool.take((null : Widget), (null : { var priority: Int; })); }"
    )


def test_retains_default_before_an_implicitly_convertible_argument():
    src = "function make() { return pool.take(1.0, 4); }"
    call = "Call3. r9. widgets.Pool.take. r1. r2. r3"
    common = ["Int. r5. 4", "Ref. r3. r5", call]
    original = ["Null. r2", *common]
    rebuilt = ["Float. r4. 1.0", "Ref. r2. r4", *common]
    signatures = {"widgets.Pool.take": (2, {0: "1.0", 1: "4"}, ["Float", "Int"], False)}
    assert recover(src, original, rebuilt, signatures=signatures) == src


def test_restores_explicit_virtual_default_for_an_unambiguous_receiver():
    src = "function move(actor: Actor) { actor.shift(4); }"
    call = "CallMethod. r9. 3. [1, 2, 3, 4]"
    original = ["Int. r6. 0", "Ref. r3. r6", "Null. r4", call]
    rebuilt = ["Null. r3", "Null. r4", call]
    signatures = {"Actor.shift": (3, {1: "0", 2: "false"}, ["Int", "Int", "Bool"], False)}
    assert (
        recover(src, original, rebuilt, signatures=signatures)
        == "function move(actor: Actor) { actor.shift(4, 0); }"
    )
    ambiguous = src.replace("actor.shift(4);", "actor.shift(4); actor.shift(5);")
    assert recover(ambiguous, original, rebuilt, signatures=signatures) == ambiguous


def test_hoists_a_receiver_binding_without_hoisting_its_field_access():
    src = """function buffers() {
    var atlas: Atlas = this.scene.atlas;
    var rows: Array<Row> = ([] : Array<Row>);
    for (id in atlas.ids) {
        var self: Scene = this;
        rows.push(self.scene.atlas.row(id));
    }
}"""
    setup = [
        "GetThis. r2. 17",
        "NullCheck. r2",
        "Field. r3. r2. 7",
        "Type. r4. Row",
        "Int. r5. 0",
        "Call2. r6. std.alloc_array. r4. r5",
        "Label",
    ]
    original = ["Mov. r9. r0", *setup, "NullCheck. r9", "Field. r2. r9. 17", "Ref. r10. r5"]
    rebuilt = [*setup, "NullCheck. r0", "Field. r2. r0. 17", "Ref. r10. r5"]
    assert recover(src, original, rebuilt) == src.replace("        var self: Scene = this;\n", "").replace(
        "    var atlas:", "    var self: Scene = this;\n    var atlas:"
    )


def test_localizes_iteration_value_only_when_it_does_not_escape():
    src = """function layout() {
    var offset: Float;
    var layer: Layer;
    for (i in 0...count) {
        offset = this.height - 48.0 + (i + 1) * 24;
        layer = create(offset);
    }
}"""
    arithmetic = [
        "Incr. r7",
        "GetThis. r31. 102",
        "Float. r32. 48.0",
        "Sub. r31. r31. r32",
        "Int. r33. 1",
        "Add. r30. r29. r33",
        "Int. r33. 24",
        "Mul. r30. r30. r33",
        "ToSFloat. r32. r30",
        "Add. r31. r31. r32",
    ]
    ending = ["GetGlobal. r35. global[$Const]", "Ref. r34. r31"]
    original = [*arithmetic, *ending]
    rebuilt = [*arithmetic, "Mov. r30. r31", *ending]
    assert recover(src, original, rebuilt) == src.replace("    var offset: Float;\n", "").replace(
        "        offset =", "        var offset: Float ="
    )
    escaped = src[:-1] + "    return offset;\n}"
    assert recover(escaped, original, rebuilt) == escaped
