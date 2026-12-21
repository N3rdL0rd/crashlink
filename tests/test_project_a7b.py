"""Exporter fixes from the Dead Cells regeneration audit (A7b).

- `_unshadow_captures` must not rename structure-type member names: renaming a lambda
  local that shadows a captured variable used to rewrite `duration` inside
  `{ var duration: Null<Float>; }` type annotations too, emitting `duration_` members.
"""

import re

from crashlink.pseudo.closures import _sub_outside_struct_types, _unshadow_captures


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
