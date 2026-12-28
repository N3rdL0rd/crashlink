"""Recovery of concrete array storage from paired HashLink instructions."""

import unittest

from crashlink.pseudo.paired.array_types import recover, recover_nested_literals


class TestArrayTypes(unittest.TestCase):
    original = ["SafeCast. r3. r1", "NullCheck. r3", "Call1. r3. hl.types.ArrayObj.copy. r3"]
    erased = [
        "ToVirtual. r3. r1",
        "NullCheck. r3",
        "Field. r4. r3. 0",
        "NullCheck. r4",
        "CallClosure. r5. r4. []",
        "SafeCast. r6. r5",
    ]

    def test_copy_calls_the_concrete_receiver_without_aliasing_it(self):
        src = "    var rows: Array<{ var key: String; }> = cast (cast (this.seen)).copy();"
        assert recover(src, self.original, self.erased, "") == (
            "    var rows: Array<{ var key: String; }> = (cast this.seen : Array<{ var key: String; }>).copy();"
        )

    def test_copy_preserves_dynamic_array_and_unmatched_dispatch(self):
        src = "    var rows: Array<Dynamic> = cast (cast (this.seen)).copy();"
        assert recover(src, self.original, self.erased, "") == src
        src = src.replace("Array<Dynamic>", "Array<Row>")
        wrong_receiver = [*self.erased[:2], "Field. r4. r2. 0", *self.erased[3:]]
        assert recover(src, self.original, wrong_receiver, "") == src
        assert recover(src, self.erased, self.erased, "") == src

    def test_sort_restores_receiver_evaluation_before_its_comparator(self):
        src = (
            "    var rows: Array<{ var key: Int; }> = cast (cast (this.seen)).copy();\n"
            "    var cmp: (({ var key: Int; }, { var key: Int; }) -> Int) = (a, b) -> a.key - b.key;\n"
            "    var compareDynamic: ((Dynamic, Dynamic) -> Int);\n"
            "    compareDynamic = cmp;\n"
            "    rows.sort(compareDynamic);\n"
            "    this.onDone = () -> new Result(rows);"
        )
        adapter = [
            "StaticClosure. r7. <none>",
            "JNotNull. r7. 2",
            "Null. r8",
            "JAlways. 1",
            "InstanceClosure. r8. <none>. r7",
        ]
        early = ["NullCheck. r3", *adapter, "Call2. r0. hl.types.ArrayObj.sort. r3. r8"]
        late = [*adapter, "NullCheck. r3", "Call2. r0. hl.types.ArrayObj.sort. r3. r8"]
        callback = ["InstanceClosure. r9. <none>. r3", "SetField. r6. 1. r9"]
        wrapped = [
            "InstanceClosure. r9. <none>. r3",
            "JNotNull. r9. 2",
            "Null. r10",
            "JAlways. 1",
            "InstanceClosure. r10. <none>. r9",
            "SetField. r6. 1. r10",
        ]
        assert recover(src, [*self.original, *early, *callback], [*self.erased, *late, *wrapped], "") == (
            "    var rows: Array<{ var key: Int; }> = (cast this.seen : Array<{ var key: Int; }>).copy();\n"
            "    rows.sort(function(a: { var key: Int; }, b: { var key: Int; }): Int {\n"
            "        return a.key - b.key;\n"
            "    });\n"
            "    this.onDone = function(): Void { new Result(rows); };"
        )

        retained = recover(src, [*self.original, *early, *wrapped], [*self.erased, *late, *wrapped], "")
        assert retained.splitlines()[-1] == "    this.onDone = () -> new Result(rows);"

        # The closure needs its own binding when another consumer observes it.
        shared = src + "\n    consume(cmp);"
        expected = shared.replace("cast (cast (this.seen))", "(cast this.seen : Array<{ var key: Int; }>)")
        assert (
            recover(shared, [*self.original, *early, *callback], [*self.erased, *late, *wrapped], "")
            == expected
        )

    def test_copy_does_not_guess_which_of_two_receivers_lost_its_type(self):
        src = (
            "    var rows: Array<Row> = cast (cast (this.seen)).copy();\n"
            "    var oldRows: Array<Row> = cast (cast (this.oldRows)).copy();"
        )
        assert recover(src, self.original, self.erased, "") == src


class TestNestedArrayLiterals(unittest.TestCase):
    src = (
        "    var batches: Array<Array<Dynamic>> = [this.first, this.second];\n"
        "    var combined: Array<{ var id: Int; }> = [];\n"
        "    combined[1] = null;\n"
        "    var size: Int = batches.length;\n"
        "    for (i in 0...size) {\n"
        "        combined.push(batches[i][0]);\n"
        "    }"
    )
    module = (
        "class Container {\n"
        "    public var first: Array<{ var id: Int; }>;\n"
        "    public var second: Array<{ var id: Int; }>;\n"
        "}"
    )
    original_alloc = ["Type. r1. hl.types.ArrayObj", "Int. r2. 2", "Call2. r3. std.alloc_array. r1. r2"]
    rebuilt_alloc = ["Type. r1. hl.types.ArrayDyn", *original_alloc[1:]]
    store_tail = [
        "Field. r6. r5. 0",
        "JULt. r2. r6. 1",
        "Call2. r0. hl.types.ArrayObj.__expand. r5. r2",
        "Field. r7. r5. 1",
        "SetArray. r7. r2. r8",
    ]
    direct_bound = ["Int. r2. 0", "Field. r9. r3. 0", "Label", "JSGte. r2. r9. 10"]
    cached_bound = ["Field. r4. r3. 0", "Int. r2. 0", "Mov. r9. r4", *direct_bound[2:]]

    def test_uses_concrete_storage_and_existing_range_bound_evaluation(self):
        original = [
            *self.original_alloc,
            "Null. r4",
            "ToVirtual. r8. r4",
            *self.store_tail,
            *self.direct_bound,
        ]
        rebuilt = [*self.rebuilt_alloc, "Null. r8", *self.store_tail, *self.cached_bound]
        assert recover_nested_literals(self.src, original, rebuilt, self.module) == (
            "    var batches: Array<Array<{ var id: Int; }>> = [this.first, this.second];\n"
            "    var combined: Array<{ var id: Int; }> = [];\n"
            "    combined[1] = (null : Dynamic);\n"
            "    for (i in 0...batches.length) {\n"
            "        combined.push(batches[i][0]);\n"
            "    }"
        )

    def test_preserves_heterogeneous_array_and_bound_used_after_loop(self):
        module = self.module.replace("second: Array<{ var id: Int; }>", "second: Array<String>")
        assert recover_nested_literals(self.src, self.original_alloc, self.rebuilt_alloc, module) == self.src
        original = [*self.original_alloc, *self.direct_bound]
        rebuilt = [*self.rebuilt_alloc, *self.cached_bound]
        src = self.src + "\n    report(size);"
        assert recover_nested_literals(src, original, rebuilt, self.module) == src.replace(
            "Array<Array<Dynamic>>", "Array<Array<{ var id: Int; }>>"
        )
