"""Synthetic checks for opt-in closure recovery. No project files required."""

from copy import deepcopy
import pytest
from crashlink.pseudo.retry import anonymous as anon


def pair() -> tuple[dict, dict]:
    x: dict = {
        "ops": ["StaticClosure. r0. <none>"],
        "regs": ["virt{a:I32,b:Bool,items:obj:hl.types.ArrayObj}"],
        "digest": "left",
        "children": {"0": {"digest": "sub"}},
    }
    y = deepcopy(x)
    y["digest"] = "right"
    y["regs"] = [x["regs"][0].replace("ArrayObj", "ArrayDyn")]
    y["children"]["0"]["digest"] = "other"
    return x, y


def test_supported_child_difference_required():
    a, b = pair()
    assert anon.eligible(a, b)
    for value in (None, "", "sub"):
        b["children"]["0"]["digest"] = value
        assert not anon.eligible(a, b)
        assert anon.propose("unchanged", a, b, {}) == ("unchanged", [])
    a, b = pair()
    b["digest"] = None
    assert not anon.eligible(a, b)


def test_reallocated_parent_needs_matching_operands_and_child_proof():
    a, b = pair()
    a["regs"] = ["fun()->Void", "I32"]
    b["regs"] = ["I32", "fun()->Void"]
    a["ops"] += ["CallClosure. r1. r0. [1]", "JTrue. r1. 3"]
    b["ops"] = ["StaticClosure. r1. <none>", "CallClosure. r0. r1. [0]", "JTrue. r0. 3"]
    assert anon.eligible(a, b)
    b["ops"][-1] = "JTrue. r0. 2"
    assert not anon.eligible(a, b)
    b["ops"][-1] = "JTrue. r0. 3"
    b["regs"][0] = "F64"
    assert not anon.eligible(a, b)
    b["regs"][0] = "I32"
    b["digest"] = a["digest"]
    assert not anon.accepted({"X.f": a}, {"X.f": b})
    b["children"] = a["children"]
    assert anon.accepted({"X.f": a}, {"X.f": b}) == {"X.f"}


def test_shifted_site_rejected():
    a, b = pair()
    b["children"]["1"] = b["children"].pop("0")
    assert not anon.eligible(a, b)
    a, b = pair()
    b["ops"].append("Ret. r0")
    assert not anon.eligible(a, b)


MODULE = """class Example {
    public var record: { var b: Bool; var items: Array<Dynamic>; var a: Int; };
    public function save() {
        var names: Array<String>;
        this.record = { a: count, items: names, b: visible };
    }
    public function read() {
        var buffer: Array<String>;
        buffer = cast record.items;
    }
}
"""


def test_agreeing_producer_and_consumer():
    fields = anon.erased_fields([pair()])
    assert fields == {("a", "b", "items"): "items"}
    change = anon.infer_arrays([MODULE], fields)
    assert change and anon.declarations(MODULE, change, set()) == MODULE.replace(
        "Array<Dynamic>", "Array<String>"
    )


@pytest.mark.parametrize("edit", ["buffer: Array<Int>", "buffer: Array<Dynamic>", "unused: Array<String>"])
def test_conflict_or_missing_witness(edit):
    assert not anon.infer_arrays(
        [MODULE.replace("buffer: Array<String>", edit)], anon.erased_fields([pair()])
    )


def test_contradictory_record_shapes():
    a, b = pair()
    y = deepcopy(b)
    y["regs"] = a["regs"]
    assert not anon.erased_fields([(a, b), (a, y)])


def test_parent_and_child_must_both_match():
    x, y = pair()
    z = deepcopy(x)
    assert anon.accepted({"X.f": x}, {"X.f": z}) == {"X.f"}
    z["children"] = y["children"]
    assert not anon.accepted({"X.f": x}, {"X.f": z})
    z = deepcopy(x)
    x["digest"] = z["digest"] = None
    assert not anon.accepted({"X.f": x}, {"X.f": z})
    with pytest.raises(ValueError):
        anon.accepted({"X.f": x}, {})


def test_reject_output_inside_source(tmp_path):
    path = tmp_path / "scratch"
    path.mkdir()
    with pytest.raises(ValueError, match="outside"):
        anon.prepare(tmp_path, path, path / "build", {}, {}, (), ())
    assert not (path / "build").exists()


def test_verified_branch_fusion_requires_matching_outcomes():
    from crashlink.pseudo.retry.nested import _merge_false

    body = """    var t: Widget;
    if (r.parent != null) {
        if (r.parent == null) {
            t = null;
        } else {
            t = r.parent.child;
        }
        if (t != null) {
            ok = check();
        } else {
            ok = false;
        }
    } else {
        ok = false;
    }
    if (ok && enabled) {
        invoke();
    }"""
    updated = _merge_false(body)
    assert updated.count("ok = false;") == 1 and "r.parent != null && " in updated
    other = body.replace("ok = false;", "ok = true;", 1)
    assert _merge_false(other) == other
    assert _merge_false(body + "\n    use(t);") == body + "\n    use(t);"


def test_order_numeric_offsets_after_json_sort():
    data = {"children": {"10": {"children": {}}, "2": {"children": {}}}}
    assert list(anon._ordered(data)["children"]) == ["2", "10"]


def test_manifest_rejected_before_loading():
    for values in ([], ["A.b", "A.b"]):
        with pytest.raises(ValueError):
            anon.capture(None, values, None)


def test_narrow_grid_skips_escaped_coordinate():
    from crashlink.pseudo.retry.nested import _narrow_grid

    before = """    target.step = (arg) -> {
    var x: Int;
    var y: Int;
    if (level != null && (allowed)) {
        x = pos.x;
        y = pos.y + 1;
        if (x >= 0 && x < level.width && y >= 0 && y < level.height) {
            visit();
        }
    }
};"""
    assert "var y: Int = pos.y + 1;" in _narrow_grid(before)
    escaped = before.replace("\n};", "\n    visit(y);\n};")
    assert _narrow_grid(escaped) == escaped
