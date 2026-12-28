import json
import zlib
from textwrap import dedent

from crashlink.pseudo.paired import prepare
from crashlink.pseudo.paired.range_inputs import recover


def read(index, result, array="r5"):
    return [
        f"Int. r1. {index}",
        f"Field. r2. {array}. 0",
        "JULt. r1. r2. 2",
        f"Float. {result}. 0.0",
        "JAlways. 4",
        f"Field. r3. {array}. 1",
        "Int. r2. 3",
        "Shl. r2. r1. r2",
        f"GetMem. {result}. r3. r2",
    ]


def ops(staged, upper_array="r5"):
    lower = read(0, "r6")
    upper = read(1, "r7", upper_array)
    random = ["Call0. r8. $Math.random"]
    inputs = upper + random if staged else random + upper
    return lower + inputs + ["Sub. r10. r7. r6", "Mul. r8. r8. r10", "Add. r11. r6. r8"]


def test_stages_upper_array_input_in_original_order():
    src = dedent("""\
        function sample(bounds: Array<Float>): Void {
            var low: Float = bounds[0];
            var value = low + Math.random() * (bounds[1] - low);
        }
        """)
    staged = src.replace("    var value", "    var upper: Float;\n    upper = bounds[1];\n    var value")
    staged = staged.replace("(bounds[1] - low)", "(upper - low)")
    assert recover(src, ops(True), ops(False), staged) == staged
    assert recover(src, ops(True), ops(False, "r15"), staged) == src
    assert recover(src, ops(True), ops(True), staged) == src
    assert (
        recover(src, ops(True), ops(False), staged.replace("upper = bounds[1]", "upper = different[1]"))
        == src
    )


def test_paired_tree_stages_the_upper_endpoint_only_with_rendered_evidence(tmp_path):
    base = tmp_path / "base"
    path = base / "src/game/Demo.hx"
    path.parent.mkdir(parents=True)
    method = """    public function sample(bounds: Array<Float>): Float {
        var low: Float = bounds[0];
        var value = low + Math.random() * (bounds[1] - low);
        return value;
    }"""
    rendered = method.replace("var value", "var hi: Float = bounds[1];\n        var value").replace(
        "(bounds[1] - low)", "(hi - low)"
    )
    path.write_text("class Demo {\n" + method + "\n}\n")
    name = "Demo.sample"
    ref, trial = tmp_path / "ref", tmp_path / "trial"
    for folder, staged in ((ref, True), (trial, False)):
        folder.mkdir()
        (folder / name).write_bytes(zlib.compress(json.dumps(ops(staged)).encode()))
    for label, evidence, expected in (("old", {}, method), ("new", {name: rendered}, rendered)):
        out = tmp_path / label
        prepare(
            base, out, {name: [len(ops(True)), len(ops(False))]}, ref, trial, {}, {}, set(), pseudo=evidence
        )
        assert expected in (out / "src/game/Demo.hx").read_text()


def test_reinstates_null_rng_and_optional_bool_with_original_branch_polarity():
    src = dedent("""\
        function sample(bounds: Array<Float>): Void {
            var value: Float;
            if (bounds.length == 1) {
                if (!false && !Settings.noRandom) {
                    if (null == null) {
                        value = Math.random();
                    } else {
                        null.seed = next(null.seed);
                    }
                } else {
                    value = bounds[0];
                }
            } else {
                if (false) {
                    value = (bounds[0] + bounds[1]) * 0.5;
                } else {
                    if (null == null) {
                        var low: Float = bounds[0];
                        value = low + Math.random() * (bounds[1] - low);
                    } else {
                        null.seed = next(null.seed);
                    }
                }
            }
        }
        """)
    staged = dedent("""\
        function sample(bounds: Array<Float>): Void {
            var rng: RandomSource = null;
            var average: Bool = false;
            var value: Float;
            if (bounds.length == 1) {
                if (average || Settings.noRandom) {
                    value = bounds[0];
                } else {
                    if (rng == null) {
                        value = Math.random();
                    } else {
                        rng.seed = next(rng.seed);
                    }
                }
            } else {
                if (average) {
                    value = (bounds[0] + bounds[1]) * 0.5;
                } else {
                    if (rng == null) {
                        var low: Float = bounds[0];
                        var upper: Float = bounds[1];
                        value = low + Math.random() * (upper - low);
                    } else {
                        rng.seed = next(rng.seed);
                    }
                }
            }
        }
        """)
    simple_call = ["Call0. r12. $Math.random", "Mov. r13. r12"]
    assert recover(src, simple_call + ops(True), simple_call + ops(False), staged) == staged
    unrelated = src.replace("null.seed = next(null.seed)", "null.state = next(null.state)", 1)
    recovered = recover(unrelated, simple_call + ops(True), simple_call + ops(False), staged)
    assert recovered == unrelated.replace(
        "                value = low + Math.random() * (bounds[1] - low);",
        "                var upper: Float = bounds[1];\n                value = low + Math.random() * (upper - low);",
    )


def test_reinlines_direction_only_with_evidence_for_the_omitted_optional_argument():
    src = dedent("""\
        function sample(bounds: Array<Float>, other: Actor, ratio: Float): Void {
            var low: Float = bounds[0];
            var value = low + Math.random() * (bounds[1] - low);
            var side: Int = (other == null ? this.side : (other.x < this.x ? -1 : 1));
            other.move(0.3 * side * ratio, ratio * -0.3, null);
        }
        """)
    staged = src.replace("    var value", "    var upper: Float = bounds[1];\n    var value")
    staged = staged.replace("(bounds[1] - low)", "(upper - low)")
    pseudo = staged.replace(
        "    var side: Int = (other == null ? this.side : (other.x < this.x ? -1 : 1));\n"
        "    other.move(0.3 * side * ratio, ratio * -0.3, null);",
        "    var side: Int;\n"
        "    if (other == null) {\n"
        "        side = this.side;\n"
        "    } else {\n"
        "        side = (this.x > other.x ? -1 : 1);\n"
        "    }\n"
        "    other.move(0.3 * side * ratio, ratio * -0.3);",
    )
    method = """\
NullCheck. r12
Float. r13. 0.3
JNotNull. r12. 2
GetThis. r14. 47
JAlways. 6
GetThis. r15. 26
Field. r16. r12. 26
JNotLt. r16. r15. 2
Int. r14. 4294967295
JAlways. 1
Int. r14. 1
ToSFloat. r17. r14
Mul. r13. r13. r17
Mul. r13. r13. r18
Float. r19. -0.3
Mul. r19. r18. r19
Null. r20
CallMethod. r0. 53. [12, 13, 19, 20]""".splitlines()

    assert recover(src, ops(True) + method, ops(False), pseudo) == staged.replace(
        "    var side: Int = (other == null ? this.side : (other.x < this.x ? -1 : 1));\n"
        "    other.move(0.3 * side * ratio, ratio * -0.3, null);",
        "    other.move(0.3 * (other == null ? this.side : (this.x > other.x ? -1 : 1)) * ratio, ratio * -0.3);",
    )
    explicit = pseudo.replace("ratio * -0.3);", "ratio * -0.3, null);")
    assert recover(src, ops(True) + method, ops(False), explicit) == staged
    assert recover(src, ops(True) + method[1:], ops(False), pseudo) == staged
    live = src.replace("\n}", "\n    trace(side);\n}")
    assert recover(live, ops(True) + method, ops(False), pseudo) == staged.replace(
        "\n}", "\n    trace(side);\n}"
    )
