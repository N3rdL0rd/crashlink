from textwrap import dedent

from crashlink.pseudo.paired.checked_reads import recover


def _ops(text):
    return dedent(text).strip().splitlines()


def test_pivot_predicate_reuses_only_the_checked_receiver():
    src = dedent("""\
        function place(s: HSprite): Void {
            if (!s.pivot.isUndefined && s.pivot.usingFactor) {
                s.x = s.pivot.centerFactorX;
            }
        }
        """)
    orig = _ops("""\
        Field. r1. r0. 32
        NullCheck. r1
        Field. r3. r1. 0
        JTrue. r3. 8
        Field. r3. r1. 1
        JFalse. r3. 6
        """)
    rebuilt = orig[:4] + orig[:2] + orig[4:]
    assert recover(src, orig, rebuilt, "") == dedent("""\
        function place(s: HSprite): Void {
            var checkedPivot = s.pivot;
            if (!checkedPivot.isUndefined && checkedPivot.usingFactor) {
                s.x = s.pivot.centerFactorX;
            }
        }
        """)


def test_pivot_predicate_rejects_a_different_second_field_load():
    src = "    if (!s.pivot.isUndefined && s.pivot.usingFactor) { return; }\n"
    orig = _ops("""\
        Field. r1. r0. 32
        NullCheck. r1
        Field. r3. r1. 0
        JTrue. r3. 8
        Field. r3. r1. 1
        JFalse. r3. 6
        """)
    rebuilt = orig[:4] + ["Field. r1. r0. 33", "NullCheck. r1"] + orig[4:]
    assert recover(src, orig, rebuilt, "") == src


def test_constructor_restores_map_argument_inside_allocation():
    src = dedent("""\
        function place(x: Int, y: Int, width: Int): Void {
            var map: LevelMap = (this._level == null ? null : this._level.map);
            this.edge = new Edge(map, x, y, width);
        }
        """)
    field = _ops("""\
        GetThis. r7. 25
        JNotNull. r7. 2
        Null. r8
        JAlways. 3
        GetThis. r7. 25
        NullCheck. r7
        Field. r8. r7. 16
        """)
    ctor = "CallN. r9. level.$Edge.__constructor__. [6, 8, 1, 2, 3]"
    orig = ["New. r6", *field, ctor]
    rebuilt = [*field, "New. r6", ctor]
    assert recover(src, orig, rebuilt, "") == dedent("""\
        function place(x: Int, y: Int, width: Int): Void {
            this.edge = new Edge((this._level == null ? null : this._level.map), x, y, width);
        }
        """)
    wrong = [*orig[:-1], ctor.replace(", 8,", ", 18,")]
    assert recover(src, wrong, rebuilt, "") == src
    changed = src.replace("this.edge", "sink(map);\n    this.edge")
    assert recover(changed, orig, rebuilt, "") == changed


def test_nullable_callback_is_staged_before_random_range_arithmetic():
    src = dedent("""\
        function nudge(p: Particle): Void {
            var sample: Float;
            if (null == null) {
                sample = Math.random();
            } else {
                sample = (null : () -> Dynamic)();
            }
            p.dx = -0.25 + (0.25 - -0.25) * sample;
        }
        """)
    orig = _ops("""\
        Null. r1
        Float. r2. -0.25
        Float. r3. 0.25
        Sub. r3. r3. r2
        JNotNull. r1. 2
        Call0. r4. $Math.random
        JAlways. 2
        NullCheck. r1
        CallClosure. r4. r1. []
        Mul. r3. r3. r4
        Add. r2. r2. r3
        SetField. r0. 30. r2
        """)
    rebuilt = [orig[5], *orig[1:4], *orig[-3:]]
    assert recover(src, orig, rebuilt, "") == dedent("""\
        function nudge(p: Particle): Void {
            var sample: Float;
            var checkedRandom: () -> Float = null;
            var randomMin: Float = -0.25;
            var randomSpan: Float = 0.25 - randomMin;
            p.dx = randomMin + randomSpan * (checkedRandom == null ? Math.random() : checkedRandom());
        }
        """)
    assert recover(src, orig, orig, "") == src
