import pytest

from crashlink.pseudo.retry.anonymous import propose
from crashlink.pseudo.retry.child_values import recover


def _method(fallback_copy: str | None = None, tail: str = "return grounded;") -> str:
    def indent(text, count):
        return "\n".join(" " * count + line for line in text.splitlines())

    fallback = """if (!entity.sticky && Math.abs(entity.dy) < 0.1) {
    if (entity.world == null) {
        maskMap = null;
    } else {
        maskMap = entity.world.grid;
    }
    maskX = entity.cx;
    maskY = entity.cy;
    grounded = maskX >= 0 && maskX < maskMap.width && maskY >= 0 && maskY < maskMap.height && maskMap.flags[maskX + maskY * maskMap.width] & 8 != 0;
} else {
    grounded = false;
}"""
    return f"""function callbacks() {{
    var predicate = function(): Bool {{
        var checkMap: Grid;
        var cellMap: Grid;
        var heightMap: Grid;
        var cellX: Int;
        var cellY: Int;
        var fracY: Float;
        var groundY: Float;
        var maskMap: Grid;
        var maskX: Int;
        var maskY: Int;
        var grounded: Bool;
        var onLadder: Bool;
        if (entity.world != null) {{
            if (entity.world == null) {{
                checkMap = null;
            }} else {{
                checkMap = entity.world.grid;
            }}
            if (checkMap != null) {{
                if (entity.world == null) {{
                    cellMap = null;
                }} else {{
                    cellMap = entity.world.grid;
                }}
                cellX = entity.cx;
                cellY = entity.cy + 1;
                if (cellMap.hasColl(cellX, cellY)) {{
                    fracY = entity.yr;
                    if (entity.world == null) {{
                        heightMap = null;
                    }} else {{
                        heightMap = entity.world.grid;
                    }}
                    groundY = heightMap.getGroundYr(entity.cx, entity.cy, entity.xr, entity.yr);
                    if (fracY >= groundY && entity.dy == 0.0) {{
                        grounded = true;
                    }} else {{
{indent(fallback, 24)}
                    }}
                }} else {{
{indent(fallback if fallback_copy is None else fallback_copy, 20)}
                }}
            }} else {{
                grounded = false;
            }}
        }} else {{
            grounded = false;
        }}
        {tail}
    }};
    use(predicate);
}}"""


def _snapshots():
    def node(ops, children=None, typ="fun(obj:Entity)->Bool"):
        regs = [
            "obj:Entity",
            "Bool",
            "I32",
            "I32",
            "I32",
            "I32",
            "Bytes",
            "I32",
            "obj:level.LevelMap",
            "F64",
            "Ref(F64)",
            "Ref(F64)",
            "I32",
        ]
        return {"ops": ops, "children": children or {}, "type": typ, "regs": regs}

    guard = ["JSLt. r2. r3. 30", "JSLt. r4. r3. 26", "GetMem. r5. r6. r7"]
    ground = ["CallN. r9. level.LevelMap.getGroundYr. [8, 2, 4, 10, 11]"]
    parent = ["InstanceClosure. r1. <none>. r0", "Ret. r1"]
    old = node([*guard, *ground, *guard])
    new = node([*old["ops"], "Mov. r12. r2", *guard])
    return node(parent, {"0": old}), node(parent, {"0": new})


def test_folds_identical_callback_fallback_without_moving_probe_before_guards():
    a, b = _snapshots()
    tail = (
        "if (!grounded) {\n            onLadder = entity.ladder;\n        } else {\n"
        "            return false;\n        }\n        return !onLadder;"
    )
    source = _method(tail=tail)
    result = recover(source, a, b)
    read = "(entity.world == null ? null : entity.world.grid)"
    assert (
        f"grounded = entity.world != null && {read} != null && ({read}.hasColl(entity.cx, entity.cy + 1)"
        in result
    )
    assert (
        f"entity.yr >= {read}.getGroundYr(entity.cx, entity.cy, entity.xr, entity.yr) && entity.dy == 0.0 || "
        in result
    )
    assert f"!entity.sticky && Math.abs(entity.dy) < 0.1 && {{ var maskMap = {read};" in result
    assert result.count("maskMap.flags[") == 1
    assert "if (grounded) {\n            return false;\n        }\n        return !(entity.ladder);" in result


@pytest.mark.parametrize(
    "source",
    [
        _method(fallback_copy="grounded = true;"),
        _method(tail="return grounded && cellX != 0;"),
        _method().replace("var cellX: Int;", ""),
    ],
)
def test_preserves_callback_with_independent_branch_or_live_temporary(source):
    a, b = _snapshots()
    assert recover(source, a, b) == source


def test_requires_aligned_closure_sites():
    a, b = _snapshots()
    b["ops"] = ["InstanceClosure. r1. <none>. r0", "Ret. r0"]
    source = _method()
    assert recover(source, a, b) == source


def _optional_pair():
    tail = ["Null. r4", "Call4. r5. Controller.start. r0. r1. r3. r4", "Ret. r5"]
    regs = ["obj:Controller", "I32", "F64", "Ref(F64)", "fun()->Void", "Void"]

    def body(values):
        return {"ops": values + tail, "regs": regs, "type": "fun(obj:Controller)->Void", "children": {}}

    def outer(child):
        return {
            "ops": ["InstanceClosure. r1. <none>. r0", "Ret. r1"],
            "regs": ["obj:Controller", "fun()->Void"],
            "type": "fun(obj:Controller)->fun()->Void",
            "children": {"0": child},
        }

    return outer(body(["Null. r3"])), outer(body(["Float. r2. 0.25", "Ref. r3. r2"]))


def test_parent_proposal_requires_independent_child_proof():
    original, trial = _optional_pair()
    for index, parent in enumerate((original, trial)):
        parent["digest"] = str(index)
        parent["children"]["0"]["digest"] = "callback" + str(index)
    source = "function build() { return () -> controller.start(1, 0.25, null); }"
    assert propose(source, original, trial, {}) == (
        "function build() { return () -> controller.start(1, (null : (Void -> Void))); }",
        ["child_values"],
    )
    trial["children"]["0"]["digest"] = None
    assert propose(source, original, trial, {}) == (source, [])


def test_removes_boxed_default_from_callback_and_keeps_following_callback_slot():
    a, b = _optional_pair()
    src = """function build() {
    trace("controller.start(1, 0.25, null)");
    return () -> controller.start(1, 0.25, null);
}"""
    assert recover(src, a, b) == src.replace(
        "\n    return () -> controller.start(1, 0.25, null);",
        "\n    return () -> controller.start(1, (null : (Void -> Void)));",
    )


@pytest.mark.parametrize(
    "call",
    [
        "controller.start(1, 0.5, null)",
        "controller.start(1, 0.25, onDone)",
        "controller.start(1, 0.25, null) + other.start(1, 0.25, null)",
    ],
)
def test_preserves_calls_without_unique_matching_optional_producer(call):
    a, b = _optional_pair()
    source = f"function build() {{ return () -> {call}; }}"
    assert recover(source, a, b) == source


def test_leaves_null_argument_that_could_bind_to_the_omitted_slot():
    a, b = _optional_pair()
    for parent in (a, b):
        parent["children"]["0"]["regs"] = ["obj:Controller", "I32", "F64", "Ref(F64)", "Null(I32)", "Void"]
    source = "function build() { return () -> controller.start(1, 0.25, null); }"
    assert recover(source, a, b) == source
