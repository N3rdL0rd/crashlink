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


def test_must_verify():
    with pytest.raises(ValueError):
        validate({"abc": ("orig", 10)}, {"abc": ("wrong", 10)})
