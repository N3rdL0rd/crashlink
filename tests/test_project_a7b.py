"""Exporter fixes from the Dead Cells regeneration audit (A7b).

- `_unshadow_captures` must not rename structure-type member names: renaming a lambda
  local that shadows a captured variable used to rewrite `duration` inside
  `{ var duration: Null<Float>; }` type annotations too, emitting `duration_` members.
"""

import re
import shutil
from pathlib import Path

import pytest

from crashlink.pseudo.closures import _sub_outside_struct_types, _unshadow_captures
from crashtest.behavior import resolve_hl_runtime
from .test_arrays2 import roundtrip


def test_sub_outside_struct_types_leaves_members_alone() -> None:
    text = (
        "var x: { var duration: Null<Float>; var other: Int; } = {};"
        " duration = 1; obj.duration = 2;"
    )
    out = _sub_outside_struct_types(text, re.compile(r"(?<![\w.])duration(?!\w)"), "duration_")
    assert "var duration: Null<Float>" in out
    assert "duration_ = 1" in out
    assert "obj.duration" in out  # member access untouched by the lookbehind anyway


def test_sub_outside_struct_types_still_renames_literals() -> None:
    # A `{` after `:` that is an object literal (fields are `name: value`, not `var`) is code.
    text = "var o = c ? a : { duration: duration };"
    out = _sub_outside_struct_types(text, re.compile(r"(?<![\w.])duration(?!\w)"), "duration_")
    assert out == "var o = c ? a : { duration_: duration_ };"


def test_unshadow_captures_keeps_type_annotation_names() -> None:
    body = (
        "var props2: { var duration: Null<Float>; var duration2: Null<Float>; } = {};\n"
        "var duration:Int = 0;\n"
        "return duration + props2.duration;"
    )
    out = _unshadow_captures(body, ["duration"])
    assert "var duration_: Null<Float>" not in out
    assert "var duration: Null<Float>" in out
    # The shadowing local and its reads are renamed; the member access is not.
    assert "var duration_:Int" in out or "var duration_ :Int" in out or "duration_" in out


def test_unshadow_keeps_generic_structure_and_literal_field_names() -> None:
    body = (
        "var rows: Array<{ var duration: Int; }> = [];\n"
        "var duration: Int = 3;\n"
        "rows.push({ duration: duration });\n"
        "consume(rows, duration);"
    )
    assert _unshadow_captures(body, ["duration"]) == (
        "var rows: Array<{ var duration: Int; }> = [];\n"
        "var duration_: Int = 3;\n"
        "rows.push({ duration: duration_ });\n"
        "consume(rows, duration_);"
    )


def test_unshadow_preserves_local_symbol_boundaries() -> None:
    from crashlink.pseudo.doc import mark, marked, render_marked
    from crashlink.pseudo.symbols import SymbolRef

    ref = SymbolRef.local(1, "x")
    with marked() as table:
        body = f"var {mark('x', ref, True)}: Int = 1; return {mark('x', ref)} + 1;"
        rendered = render_marked(_unshadow_captures(body, ["x"]), table)
    assert rendered.text == "var x_: Int = 1; return x_ + 1;"
    spans = rendered.spans_of(ref)
    assert [(rendered.text[s.start:s.end], s.is_def) for s in spans] == [("x_", True), ("x_", False)]


# --- empty-array literal ascription -------------------------------------------


def _program_output(text: str) -> str:
    """Program output without the hlmod runtime's plumbing lines (timings, hashes)."""
    return "\n".join(
        line for line in text.splitlines() if not line.startswith("[hlmod]") and "SHA256:" not in line
    )


@pytest.fixture
def tools() -> None:
    if not shutil.which("haxe") or resolve_hl_runtime() is None:
        pytest.skip("project round trips require Haxe and HashLink")


def test_alloc_array_type_argument_is_the_declared_element_type(tmp_path: Path, tools) -> None:
    """`var a:Array<Base> = []; a.push(new Sub())`: the `alloc_array(Base, 0)` names the
    declared element type; the pushes only prove subtypes, so the declaration (and the
    `[]` ascription) must say `Base`, not `Sub`."""
    sources, original, rebuilt = roundtrip(
        tmp_path,
        """
class Base { public function new() {} }
class Sub extends Base { public function new() { super(); } }
class Main {
    static function main() {
        var a:Array<Base> = [];
        a.push(new Sub());
        a.push(new Base());
        Sys.println(a.length);
    }
}
""",
    )
    assert _program_output(original) == _program_output(rebuilt)
    text = "\n".join(sources.values())
    assert "Array<Base>" in text
    # The allocation's own type must survive: the recompiled image allocates `Base` too.
    folder = tmp_path / "project"
    rebuilt_image = folder / "out.hl"
    from crashlink import Bytecode as _BC

    code = _BC.from_path(str(rebuilt_image))
    code.map_statics()
    found = False
    for func in code.functions:
        for op in func.ops:
            if op.op == "Call2" and "fun" in op.df:
                try:
                    fun = op.df["fun"].resolve(code)
                except Exception:
                    continue
                if type(fun).__name__ == "Native" and fun.name.resolve(code) == "alloc_array":
                    for earlier in reversed(func.ops[: func.ops.index(op)]):
                        d = earlier.df.get("dst")
                        if d is not None and d.value == op.df["arg0"].value and earlier.op == "Type":
                            ty = earlier.df["ty"].resolve(code)
                            name = getattr(ty.definition, "name", None)
                            if name is not None and name.value and name.resolve(code) == "Base":
                                found = True
    assert found


def test_sub_typed_array_keeps_sub_element_type(tmp_path: Path, tools) -> None:
    """`var a:Array<Sub> = []` with only `Sub` evidence stays `Array<Sub>`: the alloc
    argument is `Sub` itself, not a supertype."""
    sources, original, rebuilt = roundtrip(
        tmp_path,
        """
class Base { public function new() {} }
class Sub extends Base { public function new() { super(); } }
class Main {
    static function main() {
        var a:Array<Sub> = [];
        a.push(new Sub());
        Sys.println(a.length);
    }
}
""",
    )
    assert _program_output(original) == _program_output(rebuilt)
    text = "\n".join(sources.values())
    assert "Array<Sub>" in text
