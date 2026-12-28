from crashlink.pseudo.paired.layout_values import recover


def test_reuse_of_a_lookup_key_across_scopes_preserves_existing_destinations():
    def site(name, key):
        return f'''        {name} = (cast Data.gui.byId.get("{key}") : Entry).v0;
        if ({name} == null) {{
            throw "missing " + "{key}";
        }}
'''

    source = (
        "function read(a: Bool) {\n    var value: Null<Float>;\n    if (a) {\n"
        + site("value", "left")
        + "    } else {\n"
        + site("value", "right")
        + "    }\n}"
    )
    load = ["GetGlobal. r0. global[$Data]", *["Field. r0. r0. 1", "NullCheck. r0"] * 2]
    key = ["GetGlobal. r1. global[String]"]
    read = [
        "Call2. r2. haxe.ds.StringMap.get. r0. r1",
        "ToVirtual. r3. r2",
        "NullCheck. r3",
        "Field. r4. r3. 0",
    ]
    message = ["GetGlobal. r5. global[String]"]
    original = (
        key
        + load
        + read
        + ["JNotNull. r4. 3"]
        + message
        + ["Call2. r6. $String.__add__. r5. r1", "Throw. r6"]
    )
    rebuilt = (
        load
        + key
        + read
        + ["JNotNull. r4. 4"]
        + message
        + [
            "GetGlobal. r7. global[String]",
            "Call2. r6. $String.__add__. r5. r7",
            "Throw. r6",
        ]
    )
    result = recover(source, original * 2, rebuilt * 2)
    assert result.startswith("function read(a: Bool) {\n    var layoutKey: String;\n")
    for literal in ("left", "right"):
        assert f'layoutKey = "{literal}";\n        value = (cast Data.gui.byId.get(layoutKey)' in result
    assert result.count('throw "missing " + layoutKey;') == 2
    assert recover(source, original, rebuilt * 2) == source


def test_scale_division_is_evaluated_before_setter_receiver_check():
    source = """    var zoom: Float = this.get_pixelScale();
    panel.set_height(Std.int((content + padding) / zoom + 2.0));"""
    shared = ["CallClosure. r2. r1. []"]
    conversion = ["SDiv. r4. r3. r2", "Float. r5. 2.0", "Add. r4. r4. r5"]
    check = ["NullCheck. r6"]
    setter = ["ToInt. r7. r4", "Call2. r7. Scene.set_height. r6. r7"]
    original = shared + conversion + check + setter
    rebuilt = shared + check + conversion + setter
    assert (
        recover(source, original, rebuilt)
        == """    var zoom: Float = (content + padding) / this.get_pixelScale() + 2.0;
    panel.set_height(Std.int(zoom));"""
    )
    assert recover(source + "\n    trace(zoom);", original, rebuilt) == source + "\n    trace(zoom);"


def test_chained_scale_checks_receivers_before_writing_any_scale():
    source = """    stack.top.scaleY = zoom;
    middle.scaleY = zoom;
    bottom.scaleY = zoom;
"""
    original = [
        "GetThis. r1. 3",
        "NullCheck. r1",
        "GetThis. r2. 4",
        "NullCheck. r2",
        "GetThis. r3. 5",
        "NullCheck. r3",
        "SetField. r3. 0. r4",
        "SetField. r2. 0. r4",
        "SetField. r1. 0. r4",
    ]
    rebuilt = [
        "GetThis. r1. 3",
        "GetThis. r2. 4",
        "GetThis. r3. 5",
        "NullCheck. r3",
        "SetField. r3. 0. r4",
        "NullCheck. r2",
        "SetField. r2. 0. r4",
        "NullCheck. r1",
        "SetField. r1. 0. r4",
    ]
    assert (
        recover(source, original, rebuilt) == "    bottom.scaleY = middle.scaleY = stack.top.scaleY = zoom;\n"
    )
    original[-1] = "SetField. r1. 0. r5"
    assert recover(source, original, rebuilt) == source


def test_text_width_witness_checks_the_actual_field_receiver():
    source = "    label.maxWidthWanted = this.get_span() * 0.8;"
    receiver = ["GetThis. r1. 3"]
    check = ["NullCheck. r1"]
    expression = ["Call1. r2. Widget.get_span. r0", "ToSFloat. r3. r2", "Float. r4. 0.8", "Mul. r3. r3. r4"]
    store = ["SetField. r1. 2. r3"]
    before = receiver + expression + check + store
    after = receiver + check + expression + store
    assert (
        recover(source, before, after)
        == """    var layoutWidth: Float = this.get_span() * 0.8;
    label.maxWidthWanted = layoutWidth;"""
    )
    assert recover(source, receiver + expression + ["NullCheck. r2"] + store, after) == source


def test_reconstructs_viewport_arguments_at_the_receiver_check():
    viewport = (
        "(Process.CUSTOM_STAGE_WIDTH > 0 ? Process.CUSTOM_STAGE_WIDTH : hxd.Window.getInstance().get_width())"
    )
    source = f"""    var width: Int = {viewport};
    var widthFloat: Float = width;
    mask.drawRect(0.0, 0.0, widthFloat, y);
"""
    load = ["GetThis. r1. 0"]
    measure = ["Call0. r2. hxd.$Window.getInstance", "NullCheck. r2", "Call1. r3. hxd.Window.get_width. r2"]
    check = ["NullCheck. r1"]
    draw = ["CallN. r0. h2d.Graphics.drawRect. [1, 4, 4, 5, 6]"]
    original = load + check + measure + draw
    rebuilt = load + measure + check + draw
    assert recover(source, original, rebuilt) == f"    mask.drawRect(0.0, 0.0, ({viewport} : Int), y);\n"
    uses_width = source + "    resize(width);\n"
    assert recover(uses_width, original, rebuilt) == uses_width


def test_layout_loop_short_circuits_second_measurement_and_preserves_first_read_order():
    viewport = (
        "(Process.CUSTOM_STAGE_WIDTH > 0 ? Process.CUSTOM_STAGE_WIDTH : hxd.Window.getInstance().get_width())"
    )
    source = f"""    while (true) {{
        var bottom: Float = measureBottom();
        if (!(cursorY() < bottom)) {{
            break;
        }}
        var boxWidth: Float = measureBox();
        var extent: Int = {viewport};
        var limit: Float;
        limit = extent;
        limit *= 0.4;
        if (!(boxWidth < limit)) {{
            break;
        }}
        expandBox();
    }}
"""
    original = [
        "Label",
        "Call0. r1. measureBottom",
        "Call0. r2. cursorY",
        "JNotLt. r2. r1. 5",
        "Call0. r3. measureBox",
        "Call0. r4. viewportWidth",
        "JNotLt. r3. r4. 2",
        "Call0. r5. expandBox",
        "JAlways. -9",
        "Ret. r0",
    ]
    rebuilt = [
        "Label",
        "Bool. r1. True",
        "JFalse. r1. 10",
        "Call0. r2. measureBottom",
        "Call0. r3. cursorY",
        "JSLt. r3. r2. 1",
        "JAlways. 6",
        "Call0. r4. measureBox",
        "Call0. r5. viewportWidth",
        "JSLt. r4. r5. 1",
        "JAlways. 2",
        "Call0. r6. expandBox",
        "JAlways. -13",
        "Ret. r0",
    ]
    expected = (
        f"    while (measureBottom() > cursorY() && measureBox() < ({viewport} : Int) * 0.4) {{\n"
        "        expandBox();\n"
        "    }\n"
    )
    assert recover(source, original, rebuilt) == expected
    original[6] = "JNotLt. r3. r4. 3"
    assert recover(source, original, rebuilt) == source


def test_preserves_exact_integer_rounding_for_both_inner_size_inputs():
    source = """    var width: Int = nominal;
    var height: Int = nominal;
    bar.padX = Std.int(bar.get_pixelScale() * 3.0);
    bar.padY = Std.int(bar.get_pixelScale() * 3.0);
    bar.setInnerSize(width - bar.padX * 2, height - bar.padY * 2);"""
    setup = ["GetThis. r1. 1"]
    pad = [
        "NullCheck. r1",
        "Call1. r2. Widget.get_pixelScale. r1",
        "Float. r3. 3.0",
        "Mul. r2. r2. r3",
        "ToInt. r4. r2",
        "SetField. r1. 7. r4",
        "Call1. r2. Widget.get_pixelScale. r1",
        "Float. r3. 3.0",
        "Mul. r2. r2. r3",
        "ToInt. r4. r2",
        "SetField. r1. 8. r4",
        "Field. r5. r1. 7",
        "Int. r6. 2",
        "Mul. r5. r5. r6",
        "Sub. r7. r7. r5",
        "Field. r5. r1. 8",
        "Int. r6. 2",
        "Mul. r5. r5. r6",
        "Sub. r8. r8. r5",
        "Call3. r0. Widget.setInnerSize. r1. r7. r8",
    ]
    conversions = ["ToInt. r7. r9", "ToInt. r8. r9"]
    assert recover(source, setup + conversions + pad, setup + pad) == source.replace(
        "= nominal;", "= untyped $int(nominal);"
    )
