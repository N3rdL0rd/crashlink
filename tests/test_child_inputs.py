from textwrap import dedent

from crashlink.pseudo.retry.child_inputs import recover


def _method(body, *, digest):
    child = {
        "id": 5,
        "type": "fun(enum:__ClosureCtx)->Void",
        "regs": ["Void"] * 21 + ["F64"],
        "digest": digest,
        "reason": None,
        "ops": dedent(body).strip().splitlines(),
        "children": {},
    }
    return {
        "id": 4,
        "type": "fun(obj:Owner)->Void",
        "regs": ["obj:Owner"],
        "digest": digest + "-parent",
        "reason": None,
        "ops": ["InstanceClosure. r1. <none>. r0", "Ret. r0"],
        "children": {"0": child},
    }


def test_constructor_input_moves_before_allocation_without_moving_the_receiver_read():
    projection = "\n".join(
        (
            "ToVirtual. r10. r4",
            "NullCheck. r10",
            "Field. r5. r10. 11",
            "NullCheck. r5",
            "Field. r19. r5. 12",
            "SafeCast. r21. r19",
        )
    )
    allocate = "New. r17\nEnumField. r18. r0. 0. 2"
    call = "\nInt. r11. 123\nCallN. r16. demo.$Shot.__constructor__. [17, 2, 1, 18, 21, 11]"
    original = _method(projection + "\n" + allocate + call, digest="original")
    trial = _method(allocate + "\n" + projection + call, digest="trial")
    source = dedent(
        """\
        function fire() {
            var action = () -> {
                var shot: demo.Shot = new demo.Shot(this.owner, damage, angle, cast(lookup().props.speed, Float), 123);
                shot.start();
            };
        }
        """
    )
    constructor = (
        "        var shot: demo.Shot = new demo.Shot("
        "this.owner, damage, angle, cast(lookup().props.speed, Float), 123);"
    )
    expected = source.replace(
        constructor,
        "        var ctorReceiver = this.owner;\n"
        "        var ctorInput: Float = cast(lookup().props.speed, Float);\n"
        "        var shot: demo.Shot = new demo.Shot(ctorReceiver, damage, angle, ctorInput, 123);",
    )
    assert recover(source, original, trial) == expected
    ambiguous = source.replace("        shot.start();", constructor.replace("var shot:", "var second:"))
    assert recover(ambiguous, original, trial) == ambiguous


def test_repeated_switch_drops_only_dead_selectors_in_the_witnessed_scope():
    def switch(selector, error):
        return dedent(
            f"""\
            Field. r{selector}. r0. 2
            Switch. r{selector}. [0, 4, 6]. 8
            Field. r{error}. r0. 2
            ToDyn. r10. r{error}
            Throw. r10
            Int. r12. 1
            JAlways. 1
            Int. r12. 2
            """
        )

    original = _method(switch(7, 7) + switch(7, 7), digest="original")
    trial = _method(switch(7, 7) + switch(8, 9), digest="trial")
    source = dedent(
        """\
        function choose() {
            var primary = () -> {
                var first: Int = this.mode;
                switch (first) {
                    case 1: run();
                    default:
                        throw "Bad mode " + this.mode;
                }
                var second: Int = this.mode;
                switch (second) {
                    case 1: finish();
                    default:
                        throw "Bad mode " + this.mode;
                }
            };
            var unrelated = () -> {
                var third: Int = this.mode;
                switch (third) {
                    case 1: run();
                    default:
                        throw "Bad mode " + this.mode;
                }
            };
        }
        """
    )
    expected = source
    for name in ("first", "second"):
        expected = expected.replace(
            f"var {name}: Int = this.mode;\n        switch ({name})", "switch (this.mode)"
        )
    assert recover(source, original, trial) == expected
    live = source.replace("case 1: finish();", "case 1: finish(second);")
    assert recover(live, original, trial) == live


def test_swapped_magnitude_comparison_preserves_difference_read_order():
    def compare(first, second, lhs, rhs):
        return dedent(
            f"""\
            Sub. r6. r2. r3
            Sub. r8. r4. r5
            Int. r10. 0
            JSGte. r{first}. r10. 2
            Neg. r9. r{first}
            JAlways. 1
            Mov. r9. r{first}
            Int. r11. 0
            JSGte. r{second}. r11. 2
            Neg. r10. r{second}
            JAlways. 1
            Mov. r10. r{second}
            JSGte. r{lhs}. r{rhs}. 2
            """
        )

    original = _method(compare(6, 8, 10, 9), digest="original")
    trial = _method(compare(8, 6, 9, 10), digest="trial")
    source = dedent(
        """\
        function choose() {
            var action = () -> {
                var left: Int = this.target.x - this.left;
                var right: Int = this.target.x - this.right;
                if ((right < 0 ? -right : right) < (left < 0 ? -left : left)) {
                    goLeft();
                }
            };
        }
        """
    )
    assert recover(source, original, trial) == source.replace(
        "(right < 0 ? -right : right) < (left < 0 ? -left : left)",
        "(left < 0 ? -left : left) > (right < 0 ? -right : right)",
    )
    assert recover(source, trial, original) == source


def test_shared_lookup_temporaries_do_not_change_branch_keys_or_receiver_order():
    def lookup(record, value):
        return dedent(
            f"""\
            ToVirtual. r{record}. r4
            JNotNull. r{record}. 2
            Null. r{value}
            JAlways. 3
            NullCheck. r{record}
            Field. r4. r{record}. 2
            SafeCast. r{value}. r4
            Null. r20
            Call3. r2. demo.$Damage.create. r1. r{value}. r20
            """
        )

    select = dedent(
        """\
        Call2. r2. Owner.isOpponent. r0. r7
        JFalse. r2. 2
        Float. r11. 0.5
        JAlways. 1
        Float. r11. 1.5
        """
    )
    receiver = "NullCheck. r7\nInt. r15. 8\n"
    tail = "Null. r20\nCallMethod. r2. 4. [7, 15, 11, 20]\n"
    original = _method(lookup(10, 12) * 2 + receiver + select + tail, digest="original")
    trial = _method(lookup(10, 12) + lookup(13, 14) + select + receiver + tail, digest="trial")
    source = dedent(
        """\
        function setup() {
            var action = () -> {
                var first: { var value: Dynamic; };
                var left: Array<Float>;
                var second: { var value: Dynamic; };
                var right: Array<Float>;
                var seconds: Float;
                var damage: Damage;
                if (this.isOpponent(e)) {
                    if (Data.rows == null) {
                        first = null;
                    } else {
                        first = Data.rows.byId.get("hero");
                    }
                    if (first == null) {
                        left = null;
                    } else {
                        left = first.value;
                    }
                    damage = demo.Damage.create(this, left, null);
                } else {
                    if (Data.rows == null) {
                        second = null;
                    } else {
                        second = Data.rows.byId.get("mob");
                    }
                    if (second == null) {
                        right = null;
                    } else {
                        right = second.value;
                    }
                    damage = demo.Damage.create(this, right, null);
                }
                seconds = (this.isOpponent(e) ? 0.5 : 1.5);
                e.apply(8, seconds);
            };
        }
        """
    )
    expected = (
        source.replace("        var second: { var value: Dynamic; };\n", "")
        .replace("        var right: Array<Float>;\n", "")
        .replace("        var seconds: Float;\n", "")
        .replace("second = ", "first = ")
        .replace("second == ", "first == ")
        .replace("second.value", "first.value")
        .replace("right = ", "left = ")
        .replace("this, right, null", "this, left, null")
        .replace(
            "seconds = (this.isOpponent(e) ? 0.5 : 1.5);\n        e.apply(8, seconds);",
            "e.apply(8, this.isOpponent(e) ? 0.5 : 1.5);",
        )
    )
    assert recover(source, original, trial) == expected
    live = source.replace("e.apply(8, seconds);", "e.apply(8, seconds);\n        log(second);")
    assert recover(live, original, trial) == live
    initialized = source.replace("var seconds: Float;", "var seconds: Float = record();")
    assert recover(initialized, original, trial) == initialized
