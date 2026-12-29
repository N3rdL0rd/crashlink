from textwrap import dedent

from crashlink.pseudo.paired.capture_cells import cells, declarations, recover


def test_single_element_array_becomes_a_captured_scalar():
    source = dedent("""\
        function run() {
            var speed: Array<Float> = [0.5];
            this.onStep = function() {
                speed[0] += 1.0;
                this.move(speed[0]);
            };
        }""")
    assert cells(source) == source.replace("Array<Float> = [0.5]", "Float = 0.5").replace("speed[0]", "speed")


def test_empty_array_of_a_basic_type_starts_at_its_default():
    source = dedent("""\
        function run() {
            var hit: Array<Bool> = ([] : Array<Bool>);
            this.onHit = () -> hit[0] = true;
        }""")
    assert "var hit: Bool = false;" in cells(source)
    assert "() -> hit = true;" in cells(source)


def test_real_arrays_and_uncaptured_cells_are_kept():
    escaping = dedent("""\
        function run() {
            var speed: Array<Float> = [0.5];
            this.onStep = () -> speed[0] = 1.0;
            this.store(speed);
        }""")
    assert cells(escaping) == escaping
    local = dedent("""\
        function run() {
            var speed: Array<Float> = [0.5];
            this.move(speed[0]);
        }""")
    assert cells(local) == local
    pair = escaping.replace("[0.5]", "[0.5, 1.0]").replace("    this.store(speed);\n", "")
    assert cells(pair) == pair


def test_disjoint_branches_each_declare_their_captured_variable():
    source = dedent("""\
        function run() {
            var scene: Scene;
            if (first) {
                scene = new Scene();
                scene.add(() -> scene.stop());
            } else {
                scene = new Scene();
                scene.add(() -> scene.leave());
            }
        }""")
    expected = source.replace("    var scene: Scene;\n", "").replace("scene = new", "var scene: Scene = new")
    assert declarations(source) == expected


def test_variables_read_past_the_branch_or_reassigned_stay_shared():
    merged = dedent("""\
        function run() {
            var scene: Scene;
            if (first) {
                scene = new Scene();
            } else {
                scene = old;
            }
            scene.add(() -> scene.stop());
        }""")
    assert declarations(merged) == merged
    counted = dedent("""\
        function run() {
            var n: Int;
            n = 0;
            this.onStep = () -> n++;
        }""")
    assert declarations(counted) == counted


def test_member_names_and_strings_are_not_uses():
    source = dedent("""\
        function run() {
            var gc: Scene;
            this.gc = null;
            log("gc");
            gc = new Scene();
            gc.add(() -> gc.stop());
        }""")
    assert "var gc: Scene = new Scene();" in declarations(source)


def test_matching_methods_are_not_rewritten():
    source = "function run() {\n    var a: Array<Int> = [1];\n    f(() -> a[0]);\n}"
    assert recover(source, ["Ret. r0"], ["Ret. r0"], "") == source
    assert recover(source, ["Ret. r0"], ["Null. r0", "Ret. r0"], "") != source
