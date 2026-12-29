"""Folding expanded sprite library bodies back into calls."""

import textwrap

from crashlink.pseudo.paired.sprite_calls import fold, recover


def _source(body):
    return "function f(): Void {\n" + textwrap.indent(textwrap.dedent(body).strip("\n"), "    ") + "\n}"


def _ratio(x="0.5", after=""):
    return f"""
var pivot2: SpritePivot = spr.pivot;
pivot2.centerFactorX = {x};
pivot2.centerFactorY = 1.0;
pivot2.usingFactor = true;
pivot2.isUndefined = false;
{after}
""".strip("\n")


def _tile(store="o.x = 1.0;", extra=""):
    return f"""
var p: h2d.col.IPoint;
if (!spr.destroyed && spr.lib != null && spr.groupName != null && spr.frameData != null) {{
    p = new h2d.col.IPoint();
    if (!spr.pivot.isUndefined && !spr.pivot.usingFactor) {{
        p.x = -Std.int(spr.pivot.coordX);
        p.y = -Std.int(spr.pivot.coordY);
    }}
    spr.rawTile.setPosition(spr.frameData, spr.frameData);{extra}
}} else {{
    p = new h2d.col.IPoint();
}}
spr.rawTile.dx = p.x;
spr.rawTile.dy = p.y;
{store}
""".strip("\n")


def test_pivot_ratio_stores_become_a_call():
    assert fold(_source(_ratio())) == _source("spr.pivot.setCenterRatio(0.5, 1.0);")


def test_pivot_ratio_keeps_a_local_that_is_read_again():
    source = _source(_ratio(after="var v: Float = pivot2.centerFactorX;"))
    assert fold(source) == source


def test_pivot_ratio_keeps_a_value_that_reads_the_pivot():
    source = _source(_ratio(x="pivot2.coordX"))
    assert fold(source) == source


def test_pivot_tests_become_calls():
    source = _source("""
    if (!spr.pivot.isUndefined && !spr.pivot.usingFactor) {
    }
    if (!pv.isUndefined && pv.usingFactor) {
    }
    """)
    assert fold(source) == _source("""
    if (spr.pivot.isUsingCoord()) {
    }
    if (pv.isUsingFactor()) {
    }
    """)


def test_pivot_test_of_two_pivots_is_kept():
    source = _source("""
    if (!a.pivot.isUndefined && b.pivot.usingFactor) {
    }
    """)
    assert fold(source) == source


def _group(name="g", length="g", frame="f"):
    return f"""
if ({name} == null || {frame} < 0 || !lib.groups.exists({name}) || (lib.groups.get({length}) : LibGroup).frames.length <= {frame}) {{
    throw "Unknown group " + {name};
}}
""".strip("\n")


def test_group_tests_become_calls():
    assert fold(_source(_group())) == _source("""
    if (!lib.exists(g, f)) {
        throw "Unknown group " + g;
    }
    """)
    source = _source("""
    var a: Bool = k != null && 0 >= 0 && lib.groups.exists(k) && (lib.groups.get(k) : LibGroup).frames.length > 0;
    var b: Bool = 0 >= 0 && lib.groups.exists("idle") && (lib.groups.get("idle") : LibGroup).frames.length > 0;
    """)
    assert fold(source) == _source("""
    var a: Bool = lib.exists(k);
    var b: Bool = lib.exists("idle");
    """)


def test_group_test_of_two_groups_is_kept():
    source = _source(_group(length="other"))
    assert fold(source) == source


def test_group_test_of_a_field_name_is_kept():
    source = _source(_group(name="t.anim", length="t.anim"))
    assert fold(source) == source


def test_draw_tile_block_becomes_a_call():
    assert fold(_source(_tile())) == _source("spr.syncTile();\no.x = 1.0;")


def test_draw_tile_block_whose_offset_is_read_later_is_kept():
    assert "spr.syncTile()" not in fold(_source(_tile(store="o.x = p.x;")))


def test_draw_tile_block_with_another_statement_is_kept():
    source = _source(_tile(extra="\n    this.ready = true;"))
    assert "spr.syncTile()" not in fold(source)


def test_recover_leaves_a_matching_method_alone():
    source = _source(_ratio())
    assert recover(source, {"ops": [1]}, {"ops": [1]}, "") == source
    assert recover(source, {"ops": [1]}, {"ops": [2]}, "") == fold(source)
