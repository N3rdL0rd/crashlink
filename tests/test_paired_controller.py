import re

from crashlink.pseudo.paired.controller import recover


_SOURCE = """public function read(access: tool.Controller.ControllerAccess): Bool {
    var result: Bool;
    var parent: tool.Controller;
    var key: Int;
    if (!access.manualLock && !access.parent.isLocked && (access.parent.exclusiveId == null || access.parent.exclusiveId == access.id) && !(Sys.time() < access.parent.suspendTimer)) {
        parent = access.parent;
        if (!parent.padIsDown(parent.get_bindings().padA[1]) && !parent.padIsDown(parent.get_bindings().padB[1]) && !parent.padIsDown(parent.get_bindings().padC[1])) {
            key = parent.get_bindings().primary[1];
            var fallback = parent.get_bindings().secondary[1];
            var last = parent.get_bindings().third[1];
            var pressed: Bool;
            if (parent.mode & tool.Controller.ENABLE_KEY != 0 && key >= 0) {
                pressed = hxd.Key.isDown(key);
            } else {
                pressed = false;
            }
            result = pressed;
        } else {
            result = true;
        }
    } else {
        result = false;
    }
    return result;
}"""

_LOCK_OPS = """Int. r4. 1
NullCheck. r2
Field. r1. r2. 2
JTrue. r1. 143
Field. r5. r2. 0
NullCheck. r5
Field. r1. r5. 7
JTrue. r1. 139
Field. r5. r2. 0
NullCheck. r5
Field. r6. r5. 2
JNull. r6. 5
Field. r5. r2. 0
NullCheck. r5
Field. r6. r5. 2
Field. r7. r2. 1
JNotEq. r6. r7. 130
Call0. r8. std.sys_time
Field. r5. r2. 0
NullCheck. r5
Field. r9. r5. 6
JSLt. r8. r9. 125
Field. r5. r2. 0
NullCheck. r5
Call1. r11. tool.Controller.get_bindings. r5
NullCheck. r11
Field. r10. r11. 0
NullCheck. r10
Field. r13. r10. 0
JULt. r4. r13. 2""".splitlines()

_GATE_OPS = """GetGlobal. r16. global[tool.$Controller]
Field. r15. r16. 6
And. r13. r13. r15
Int. r15. 0""".splitlines()

_DISABLED_FIRST = (
    _GATE_OPS
    + """JEq. r13. r15. 2
Int. r15. 0
JSGte. r12. r15. 2
Bool. r1. False
JAlways. 1
Call1. r1. hxd.$Key.isDown. r12
Mov. r17. r1
JAlways. 2""".splitlines()
)

_ENABLED_FIRST = (
    _GATE_OPS
    + """JEq. r13. r15. 4
Int. r15. 0
JSLt. r12. r15. 2
Call1. r1. hxd.$Key.isDown. r12
JAlways. 1
Bool. r1. False""".splitlines()
)


def test_hoists_shared_action_and_restores_false_first_result_copy():
    original = _LOCK_OPS + _DISABLED_FIRST
    rebuilt = _LOCK_OPS[1:-2] + [_LOCK_OPS[0]] + _LOCK_OPS[-2:] + _ENABLED_FIRST
    replacement = recover(_SOURCE, original, rebuilt, "")
    action = re.search(r"    var (\w+): Int = 1;\n    if \(!access.manualLock", replacement)
    assert action is not None
    for field in ("padA", "padB", "padC", "primary", "secondary", "third"):
        assert f".{field}[{action[1]}]" in replacement
    assert "var parent: tool.Controller = access.parent;" in replacement
    assert f"var key: Int = parent.get_bindings().primary[{action[1]}];" in replacement
    assert (
        "result = (parent.mode & tool.Controller.ENABLE_KEY == 0 || key < 0 ? false : hxd.Key.isDown(key));"
        in replacement
    )
    assert "pressed" not in replacement


def test_does_not_assume_a_literal_is_the_index_used_by_the_original():
    unrelated = _LOCK_OPS[:-1] + ["JULt. r10. r13. 2"]
    assert recover(_SOURCE, unrelated + _ENABLED_FIRST, _ENABLED_FIRST, "") == _SOURCE


def test_does_not_reorder_guards_when_bytecode_call_order_differs():
    pressed = [op.replace("isDown", "isPressed") for op in _ENABLED_FIRST]
    assert recover(_SOURCE, _DISABLED_FIRST, pressed, "") == _SOURCE


def test_binds_primary_key_result_at_its_only_decision():
    src = (
        _SOURCE.replace("            key = parent.get_bindings().primary[1];\n", "")
        .replace(
            "            var pressed: Bool;",
            "            var pressed: Bool;\n            key = parent.get_bindings().primary[1];",
        )
        .replace(
            "            result = pressed;",
            "            if (!pressed) {\n                result = false;\n            } else {\n                result = true;\n            }",
        )
    )
    replacement = recover(src, _DISABLED_FIRST, _ENABLED_FIRST, "")
    assert (
        "var pressed: Bool = (parent.mode & tool.Controller.ENABLE_KEY == 0 || key < 0 ? false : hxd.Key.isDown(key));\n            if (!pressed)"
        in replacement
    )
    assert "var pressed: Bool;" not in replacement


def test_scopes_secondary_temporary_only_when_the_original_reuses_it():
    src = """public function read(parent: tool.Controller, first: Bool): Bool {
    var decision: Bool;
    var result: Bool;
    if (!first) {
        var code: Int = parent.get_bindings().secondary[1];
        if (parent.mode & tool.Controller.ENABLE_KEY != 0 && code >= 0) {
            decision = hxd.Key.isDown(code);
        } else {
            decision = false;
        }
    } else {
        decision = true;
    }
    if (!decision) {
        var code: Int = parent.get_bindings().third[1];
        result = (parent.mode & tool.Controller.ENABLE_KEY != 0 && code >= 0 ? hxd.Key.isDown(code) : false);
    } else {
        result = true;
    }
    return result;
}"""
    original = _DISABLED_FIRST[:-2] + _DISABLED_FIRST
    rebuilt = _ENABLED_FIRST * 2
    replacement = recover(src, original, rebuilt, "")
    assert "var decision: Bool;\n    if (!first)" in replacement
    assert "var decision: Bool;\n    var result: Bool;" not in replacement

    original[-2] = "Mov. r1. r1"
    replacement = recover(src, original, rebuilt, "")
    assert "var decision: Bool;\n    var result: Bool;" in replacement


def test_leaves_receiver_binding_in_its_original_scope_when_it_escapes():
    src = _SOURCE.replace("    return result;", "    return result && parent != null;")
    replacement = recover(src, _DISABLED_FIRST, _ENABLED_FIRST, "")
    assert "    var parent: tool.Controller;\n" in replacement
    assert "        parent = access.parent;\n" in replacement
    assert "return result && parent != null;" in replacement
