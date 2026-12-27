from crashlink.pseudo.roundtrip import (
    batch_forms,
    stage_rectangles,
    serialized_fields,
    provider_shapes,
    stage_records,
)


def test_preserve_row_and_element_types():
    src = '    var rtBatchList = (cast (cast Data.rows.byId.get("Row") : { var id: Int; var skills: Array<DynElem>; }).skills : Array<{ var id: Int; }>);'
    out = stage_records(src)
    assert "var rtBatchRecord: { var id: Int; var skills: Array<DynElem>; }" in out
    assert "cast rtBatchRecord.skills : Array<{ var id: Int; }>" in out
    assert out.count('.get("Row")') == 1
    assert stage_records(out) == out


def test_iterator_access():
    src = (
        "function serialize(c: hxbit.Serializer) {\n    var it = words2.keys();\n    dest.push(it.next());\n}"
    )
    out = serialized_fields(src)
    assert "var rtBatchKey = it.next();" in out and "dest.push(rtBatchKey)" in out
    assert serialized_fields(src.replace("words2", "other")) == src.replace("words2", "other")
    assert batch_forms(out, "", "") == out


def test_no_unrelated_provider_edits():
    src = "createSectionFunc: ((Array<Dynamic>, Array<Dynamic>) -> Void)"
    assert provider_shapes(src) == src
    src = "roomAfter: RoomNode, sizes: Array<Dynamic>, toLeft: Bool"
    assert provider_shapes(src) == src


def test_resize_preserves_unexpected_statements():
    src = (
        "function onResize() {\n"
        + (
            "    var x: h2d.Graphics = this.g;\n    var w: Int = Process.CUSTOM_STAGE_WIDTH;\n"
            "    other();\n    x.drawRect(0.0, 0.0, w, h);\n"
        )
        * 2
        + "}"
    )
    assert stage_rectangles(src) == src


def test_nullable_frame_choice():
    src = "    var rtChooser: Int -> Int;\n    var i: Int = pick(animation.frames.length);\n    var f: Null<Int> = i;"
    out = batch_forms(src, "", "")
    assert "var f: Null<Int> = pick(animation.frames.length);" in out
    assert batch_forms(out, "", "") == out


def test_timeline_requires_matching_loop_evidence():
    src = """public function new(frameCount: Int) {
    var n: Int = Std.int(frameCount);
    var frames: Array<Array<Int>> = ([] : Array<Array<Int>>);
    for (i in 0...frameCount) {
        var item: Array<Int>;
        item = ([] : Array<Int>);
        frames[i] = item;
    }
    this.drawOrders = frames;
}"""
    raw = src.replace("0...frameCount", "0...0").replace("        var item: Array<Int>;\n", "")
    for other in ("", src, raw.replace("drawOrders", "other")):
        assert batch_forms(src, other, "") == src
    assert "0...rtBatchZero" in batch_forms(src, raw, "")
