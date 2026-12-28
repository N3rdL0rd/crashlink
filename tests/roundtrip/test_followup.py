from crashlink.pseudo.roundtrip import refine, relocate, validate
import pytest


def test_direction_literal_is_shared():
    src = """    if (this.onDirChange != null && this.dir != 2) {
        this.onDirChange(2);
    }
    this.dir = 2;"""
    out = refine(src, "", [])
    assert out.count("rtDirection") == 4
    assert refine(out, "", []) == out
    other = src.replace("Change(2)", "Change(3)")
    assert refine(other, "", []) == other


def test_hoist_dominance():
    src = """    var above: Bool;
    var outside: Int;
    if (toggle) {
        above = a > b;
        outside = 1;
        if (above) {
            ping();
        }
    } else {
        outside = 2;
    }
    return outside;"""
    result = relocate(src)
    assert "var above: Bool = a > b;" in result
    assert "var outside: Int;" in result
    assert "var outside: Int =" not in result


def test_cell_must_be_supported():
    src = """    var data: hl.NativeArray<Int> = untyped cast [this.val];
    var alias: hl.NativeArray<Int> = data;
    alias[0] = i;
    trace(data[0]);"""
    proof = "var data: Array<Int> = [this.val];"
    assert refine(src, "", []) == src
    assert "var data: Int = this.val;" in refine(src, proof, [])
    for escape in ["send(data);", "trace(data[1]);"]:
        assert refine(src + escape, proof, []) == src + escape


def test_malformed_conversion():
    src = "    var t = Type.typeof(x); // hl.types.ArrayBase"
    assert refine(src, src + " case TClass(Array)", []) == src


def test_split_conversion_defaults_preserve_shared_result():
    source = """function convert(input: Dynamic) {
    var value: Float;
    if (input == null) {
        value = 0.0;
    } else {
        var tag = Type.typeof(input);
        if (tag == TClass(hl.types.ArrayBase)) {
            value = null.seed;
        }
    }
    consume(value);
}"""
    rendered = """function convert(input: Dynamic) {
    var rng: libs.Rand;
    rng = null;
    var average: Bool;
    average = false;
    var value: Float;
    if (input == null) {
        value = 0.0;
    } else {
        var tag = Type.typeof(input);
        switch (tag) {
            case TClass(Array):
                if (average || Settings.fixed) {
                    value = input[0];
                } else {
                    value = rng == null ? Math.random() : rng.seed;
                }
            default:
                value = 0.0;
        }
    }
    unrelated();
}"""
    recovered = refine(source, rendered, [])
    assert recovered.count("var value: Float;") == 1
    assert recovered.index("rng = null;") < recovered.index("if (input == null)")
    assert "case TClass(Array):" in recovered and "consume(value);" in recovered
    assert "unrelated()" not in recovered
    for invalid in (
        rendered.replace("input", "other"),
        rendered.replace("average = false", "average = true"),
    ):
        assert refine(source, invalid, []) == source


def test_must_verify():
    with pytest.raises(ValueError):
        validate({"abc": ("orig", 10)}, {"abc": ("wrong", 10)})
