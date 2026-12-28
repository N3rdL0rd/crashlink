from crashlink.pseudo.paired.callback_types import recover, recover_record


_ORIGINAL = "virt{first:#0=fun(Dyn,rec^1)->Void,second:#0,total:I32}"
_REBUILT = "virt{first:#0=fun(Dyn,rec^1)->Void,second:#1=fun(Dyn,rec^1)->Void,total:I32}"
_SOURCE = (
    "typedef Node = { function first(x: Dynamic, self: Node): Void; "
    "var second: ((Dynamic, Node) -> Void); var total: Int; };\n"
)


def test_recursive_callback_uses_same_field_syntax():
    assert recover_record(_SOURCE, _ORIGINAL, _REBUILT) == (
        "typedef Node = { var first: ((Dynamic, Node) -> Void); "
        "var second: ((Dynamic, Node) -> Void); var total: Int; };\n"
    )


def test_recursive_callback_layout_requires_a_unique_source_and_shape(tmp_path):
    from crashlink.pseudo.refine.records import callbacks

    first = ("first", "#0=fun(Dyn,rec^1)->Void")
    total = ("total", "I32")
    original = [[first, ("second", "#0"), total]]
    rebuilt = [[first, ("second", "#1=fun(Dyn,rec^1)->Void"), total]]
    path = tmp_path / "Nodes.hx"
    path.write_text(_SOURCE)
    assert callbacks(tmp_path, original + rebuilt, rebuilt) == []
    other = tmp_path / "Other.hx"
    other.write_text(_SOURCE.replace("Node", "Other"))
    assert callbacks(tmp_path, original, rebuilt) == []
    assert path.read_text() == _SOURCE
    other.unlink()
    assert callbacks(tmp_path, original, rebuilt) == ["Nodes.hx"]
    assert "var first: ((Dynamic, Node) -> Void)" in path.read_text()


def test_recursive_callback_rejects_actual_abi_difference():
    different_parameter = _REBUILT.replace("second:#1=fun(Dyn,", "second:#1=fun(I32,")
    assert recover_record(_SOURCE, _ORIGINAL, different_parameter) == _SOURCE


def test_recursive_callback_rejects_ambiguous_record():
    same_fields = _SOURCE + _SOURCE.replace("Node", "Other")
    assert recover_record(same_fields, _ORIGINAL, _REBUILT) == same_fields


def test_recursive_callback_rejects_mismatched_source_arrows():
    source = _SOURCE.replace("(Dynamic, Node) -> Void", "(Int, Node) -> Void")
    assert recover_record(source, _ORIGINAL, _REBUILT) == source


_STAGED = """\
    function report(req: Request) {
        var message: String;
        if (!req.cancelled) {
            var callback: (Error -> Void) = req.onError;
            var code: Null<Int> = req.code;
            if (code == null) {
                message = null;
            } else {
                message = Std.string(code);
            }
            callback(Error.Server("Status: " + message));
        }
        req.cancelled = true;
    }"""

_DIRECT = """\
Field. r3. r0. 40
NullCheck. r3
GetGlobal. r5. global[String]
Field. r6. r0. 7
JNotNull. r6. 2
Null. r7
JAlways. 1
Call1. r7. $Std.string. r6
Call2. r5. $String.__add__. r5. r7
MakeEnum. r4. 2. [5]
CallClosure. r1. r3. [4]"""

_TEMPORARY = """\
Field. r3. r0. 40
Field. r4. r0. 7
JNotNull. r4. 3
Null. r6
Mov. r5. r6
JAlways. 2
Call1. r6. $Std.string. r4
Mov. r5. r6
NullCheck. r3
GetGlobal. r6. global[String]
Call2. r6. $String.__add__. r6. r5
MakeEnum. r7. 2. [6]
CallClosure. r1. r3. [7]"""


def test_preserves_nullable_callback_concatenation_order():
    assert (
        recover(_STAGED, _DIRECT.splitlines(), _TEMPORARY.splitlines(), "")
        == """\
    function report(req: Request) {
        if (!req.cancelled) {
            req.onError(Error.Server("Status: " + req.code));
        }
        req.cancelled = true;
    }"""
    )


def test_does_not_inline_nullable_text_with_another_consumer():
    src = _STAGED.replace("        req.cancelled", "        trace(message);\n        req.cancelled")
    assert recover(src, _DIRECT.splitlines(), _TEMPORARY.splitlines(), "") == src


def test_does_not_reorder_a_different_field_load():
    rebuilt = _TEMPORARY.replace("Field. r4. r0. 7", "Field. r4. r0. 8")
    assert recover(_STAGED, _DIRECT.splitlines(), rebuilt.splitlines(), "") == _STAGED
