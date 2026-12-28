from crashlink.pseudo.paired import level_inputs


def test_element_pick_indexes_the_concrete_array_only_when_the_locals_are_single_use():
    body = (
        "        var var1: Array<Dynamic> = tiles._smoke;\n"
        "        var var2: Array<Dynamic> = tiles._smoke;\n"
        "        var random2: Int = Std.random(tiles._smoke.length);\n"
        "        this.alloc(var1[random2], x);\n"
    )
    original = ["JULt. r1. r2. 2"]
    rebuilt = ["CallMethod. r1. 0. [2, 3]"]

    assert level_inputs.recover(body, original, rebuilt) == (
        "        this.alloc(tiles._smoke[Std.random(tiles._smoke.length)], x);\n"
    )
    reused = body + "        this.keep(var1);\n"
    assert level_inputs.recover(reused, original, rebuilt) == reused


def test_constant_stays_behind_the_draw_unless_the_original_loads_it_first():
    body = "        var var1: Float = Math.random() * 0.4;\n        p.scale = 0.35 + var1;\n"
    drawn = ["Float. r1. 0.35", "Call0. r2. $Math.random", "Float. r3. 0.4"]
    staged = ["Call0. r2. $Math.random", "Float. r3. 0.4", "Float. r1. 0.35"]

    assert level_inputs.recover(body, drawn, staged) == "        p.scale = 0.35 + Math.random() * 0.4;\n"
    assert level_inputs.recover(body, staged, drawn) == body


def test_comparator_is_passed_directly_when_the_receiver_is_checked_first():
    body = (
        "        var var40: ((Dynamic, Dynamic) -> Int);\n"
        "        var list: Array<Item> = cast this.items;\n"
        "        if (((a, b) -> a.id - b.id) == null) {\n"
        "            var40 = null;\n"
        "        } else {\n"
        "            var40 = (a, b) -> a.id - b.id;\n"
        "        }\n"
        "        list.sort(var40);\n"
    )
    original = ["NullCheck. r1", "StaticClosure. r2. <none>"]
    rebuilt = ["StaticClosure. r2. <none>", "NullCheck. r1"]

    assert (
        level_inputs.recover(body, original, rebuilt) == "        this.items.sort((a, b) -> a.id - b.id);\n"
    )
    escaped = body + "        this.sorter = var40;\n"
    assert level_inputs.recover(escaped, original, rebuilt) == escaped


def test_dead_field_copies_go_and_a_shared_one_stays():
    body = (
        "        var game: pr.Game;\n"
        "        game = this.level.game;\n"
        "        var hero: en.Hero;\n"
        "        hero = game.hero;\n"
        "        var cy: Int;\n"
        "        cy = game.hero.cy - 20;\n"
        "        use(cy);\n"
    )
    original = ["GetThis. r1. 0"]
    rebuilt = ["GetThis. r1. 0", "Field. r2. r1. 3"]

    assert level_inputs.recover(body, original, rebuilt) == (
        "        var cy: Int;\n        cy = this.level.game.hero.cy - 20;\n        use(cy);\n"
    )
    shared = body + "        use(game, hero);\n"
    assert level_inputs.recover(shared, original, rebuilt) == shared


def test_negated_alternatives_are_inverted_only_with_the_original_jumps():
    body = "        var v: Int = (side % 2 != 1 && side != 0 ? Kind.Right : Kind.Left);\n"
    original = ["JEq. r1. r2. 4", "JNotEq. r1. r3. 2"]
    rebuilt = ["JEq. r1. r2. 2", "JEq. r1. r3. 1"]

    assert level_inputs.recover(body, original, rebuilt) == (
        "        var v: Int = (side % 2 == 1 || side == 0 ? Kind.Left : Kind.Right);\n"
    )
    assert level_inputs.recover(body, rebuilt, original) == body


def test_nullable_selection_is_split_when_each_arm_moves_its_value():
    body = "        var a: Null<Int> = (key < 0 ? null : key);\n"
    original = ["Null. r2", "Mov. r3. r2"]
    rebuilt = ["Null. r2", "JAlways. 1"]

    assert level_inputs.recover(body, original, rebuilt) == (
        "        var a: Null<Int>;\n"
        "        if (key < 0) {\n"
        "            a = null;\n"
        "        } else {\n"
        "            a = key;\n"
        "        }\n"
    )
    other = "        var a: Null<Int> = (key > 0 ? null : key);\n"
    assert level_inputs.recover(other, original, rebuilt) == other


def test_dynamic_literal_is_rebuilt_only_when_every_slot_is_filled():
    staged = (
        "        var var1: hl.NativeArray<Dynamic> = new hl.NativeArray<Dynamic>(2);\n"
        "        var var2: Null<Int> = (k < 0 ? null : k);\n"
        "        var1[0] = var2;\n"
        "        var1[1] = null;\n"
        "        set(name, cast hl.types.ArrayDyn.alloc((@:privateAccess (cast cast hl.types.ArrayObj.alloc(var1)"
        " : hl.types.ArrayDyn).array), true));\n"
    )
    original = ["Call1. r1. <none>. r2"]
    rebuilt = ["Call1. r1. <none>. r2", "SafeCast. r3. r1"]

    assert level_inputs.recover(staged, original, rebuilt) == (
        "        set(name, ([(k < 0 ? null : k : Null<Int>), null] : Array<Dynamic>));\n"
    )
    sparse = staged.replace("var1[1] = null;\n        ", "")
    assert level_inputs.recover(sparse, original, rebuilt) == sparse


def test_list_node_walk_becomes_iteration_when_the_build_reads_nodes_dynamically():
    walk = (
        "        var n: Dynamic;\n"
        "        n = (@:privateAccess this.rects.h);\n"
        "        while (n != null) {\n"
        "            var item: Dynamic;\n"
        "            item = n.item;\n"
        "            var r: Rect;\n"
        "            r = n.item;\n"
        "            var next: Dynamic;\n"
        "            next = n.next;\n"
        "            n = n.next;\n"
        "            use(r);\n"
        "        }\n"
    )
    original = ["Field. r1. r2. 0"]
    rebuilt = ["DynGet. r1. r2. 'item'"]

    assert level_inputs.recover(walk, original, rebuilt) == (
        "        for (r in this.rects) {\n            use(r);\n        }\n"
    )
    assert level_inputs.recover(walk, rebuilt, ["DynGet. r3. r4. 'item'"]) == walk


def test_agreeing_instructions_leave_the_source_alone():
    body = "        var a: Null<Int> = (key < 0 ? null : key);\n"
    ops = ["Null. r2", "Mov. r3. r2"]

    assert level_inputs.recover(body, ops, ops) == body


def test_dead_single_line_copy_goes_but_a_read_one_stays():
    body = "        var tile: h2d.Tile = p.t;\n        p.scaleX = w / p.t.width;\n"
    original = ["Field. r1. r2. 9"]
    rebuilt = ["Field. r1. r2. 9", "Field. r3. r2. 9"]

    assert level_inputs.recover(body, original, rebuilt) == "        p.scaleX = w / p.t.width;\n"
    read = body + "        use(tile);\n"
    assert level_inputs.recover(read, original, rebuilt) == read


def test_stored_factors_are_inlined_when_the_target_is_checked_first():
    body = (
        "            var a: Float;\n"
        "            a = 0.25 + Math.random();\n"
        "            var b: Float;\n"
        "            b = Std.random(2) - 1;\n"
        "            p.scaleX = p.scaleY = a * b * s;\n"
    )
    original = ["CallN. r1. Pool.alloc. [2]", "NullCheck. r1", "Float. r3. 0.25"]
    rebuilt = ["CallN. r1. Pool.alloc. [2]", "Float. r3. 0.25", "NullCheck. r1"]

    assert level_inputs.recover(body, original, rebuilt) == (
        "            p.scaleX = p.scaleY = (0.25 + Math.random()) * (Std.random(2) - 1) * s;\n"
    )
    kept = body + "            use(a);\n"
    assert level_inputs.recover(kept, original, rebuilt) == kept
