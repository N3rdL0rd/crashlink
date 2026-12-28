from textwrap import dedent

from crashlink.pseudo.paired.sprite_inputs import recover


SOURCE = dedent("""\
    function draw(atlas: SpriteLib): HSprite {
        var frame: Null<Int> = 0;
        if (frame == null) {
            frame = 0;
        }
        var sprite: HSprite = new HSprite(atlas, "leaf", frame);
        if (null != null) {
            null.addChild(sprite);
        }
        var pivot: SpritePivot = sprite.pivot;
        pivot.centerFactorX = 0.0;
        pivot.centerFactorY = 0.0;
        pivot.usingFactor = true;
        pivot.isUndefined = false;
        if (null != null) {
            sprite.smooth = null;
        }
        return sprite;
    }
    """)


def _operations(options: bool) -> list[str]:
    return [
        "Int. r12. 0",
        "ToDyn. r2. r12",
        *(["Null. r4", "Null. r3"] if options else []),
        "JNotNull. r2. 3",
        "Int. r12. 0",
        "ToDyn. r5. r12",
        "Mov. r2. r5",
        "New. r6",
        "GetGlobal. r7. global[String]",
        "JNotNull. r2. 2",
        "Null. r8",
        "JAlways. 2",
        "SafeCast. r12. r2",
        "Ref. r8. r12",
        "Null. r9",
        "CallN. r0. libs.heaps.slib.$HSprite.__constructor__. [6, 1, 7, 8, 9]",
        *(["JNull. r4. 2", "NullCheck. r4", "CallMethod. r0. 1. [4, 6]"] if options else []),
        "Field. r10. r6. 32",
        "NullCheck. r10",
        "Float. r11. 0.0",
        "SetField. r10. 4. r11",
        "Float. r11. 0.0",
        "SetField. r10. 5. r11",
        "Bool. r14. True",
        "SetField. r10. 1. r14",
        "Bool. r14. False",
        "SetField. r10. 0. r14",
        *(["JNull. r3. 1", "SetField. r6. 23. r3"] if options else []),
        "Ret. r6",
    ]


def test_sprite_inputs_follow_original_option_order_before_frame_default():
    result = recover(SOURCE, _operations(True), _operations(False), "")
    assert result == SOURCE.replace(
        "    if (frame == null)",
        "    var rtSpriteParent5: h2d.Object<Dynamic> = null;\n"
        "    var rtSpriteSmooth5: Null<Bool> = null;\n"
        "    if (frame == null)",
    ).replace(
        "if (null != null) {\n        null.addChild(sprite);",
        "if (rtSpriteParent5 != null) {\n        rtSpriteParent5.addChild(sprite);",
    ).replace(
        "if (null != null) {\n        sprite.smooth = null;",
        "if (rtSpriteSmooth5 != null) {\n        sprite.smooth = rtSpriteSmooth5;",
    )


def test_sprite_inputs_recover_explicit_frame_zero_and_keep_live_parent():
    source = (
        SOURCE.replace("atlas: SpriteLib", "atlas: SpriteLib, parent: h2d.Object<Dynamic>")
        .replace("    var frame: Null<Int> = 0;\n    if (frame == null) {\n        frame = 0;\n    }\n", "")
        .replace('"leaf", frame', '"leaf"')
        .replace(
            "if (null != null) {\n        null.addChild(sprite);",
            "if (parent != null) {\n        parent.addChild(sprite);",
        )
    )
    tail = _operations(True)[17:30]
    prefix = ["Null. r3", "New. r6", "GetGlobal. r7. global[String]"]
    suffix = ["Null. r9", "CallN. r0. libs.heaps.slib.$HSprite.__constructor__. [6, 1, 7, 8, 9]", *tail]
    orig = [
        *prefix,
        "Int. r12. 0",
        "Ref. r8. r12",
        *suffix,
        "JNull. r3. 1",
        "SetField. r6. 23. r3",
        "Ret. r6",
    ]
    rebuilt = [*prefix[1:], "Null. r8", *suffix, "Ret. r6"]
    # The live parent was established outside the sprite expression.
    orig.insert(0, "Mov. r4. r15")
    rebuilt.insert(0, "Mov. r4. r15")
    result = recover(source, orig, rebuilt, "")
    assert 'new HSprite(atlas, "leaf", 0);' in result
    assert "parent.addChild(sprite);" in result
    assert "Null<Bool> = null;" in result
    assert "rtSpriteParent" not in result


def test_random_sprite_factory_keeps_selector_before_validation_and_smooth_after_roll():
    body = dedent("""\
        if (0 < 0 || !atlas.groups.exists("leaf") || (atlas.groups.get("leaf") : LibGroup).frames.length <= 0) {
            throw "Unknown group " + "leaf";
        }
        var frame: Null<Int> = (null == null ? Std.random : null)(length);
        """)
    source = SOURCE.replace(
        "    var frame: Null<Int> = 0;\n", "".join("    " + line for line in body.splitlines(True))
    )
    prelude = [
        "Null. r16",
        "Null. r4",
        "Int. r17. 0",
        "Int. r18. 0",
        "JSLt. r17. r18. 2",
        "JSLt. r17. r20. 3",
        "GetGlobal. r7. global[String]",
        "Call2. r7. $String.__add__. r7. r7",
        "Throw. r7",
        "JNotNull. r16. 2",
        "StaticClosure. r19. $Std.random",
        "JAlways. 1",
        "Mov. r19. r16",
        "NullCheck. r19",
        "CallClosure. r20. r19. [20]",
        "ToDyn. r2. r20",
        "Null. r3",
    ]
    result = recover(source, prelude + _operations(True)[4:], _operations(False), "")
    assert (
        result.index("var rtSpriteRandom")
        < result.index("var rtSpriteParent")
        < result.index("atlas.groups.exists")
    )
    assert "(rtSpriteRandom1 == null ? Std.random : rtSpriteRandom1)(length)" in result
    assert "rtSpriteZero1 >= (atlas.groups.get" in result
    assert result.index(")(length)") < result.index("var rtSpriteSmooth") < result.index("if (frame == null)")


def test_sprite_label_checks_receiver_after_string_conversion_only_when_proven():
    source = SOURCE.replace(
        "    return sprite;", "    this.caption.set_text(Std.string(Std.string(value)));\n    return sprite;"
    )
    conversion = ["ToDyn. r18. r17", "Call1. r19. $Std.string. r18", "Call1. r19. $Std.string. r19"]
    get = "GetThis. r16. 105"
    check = "NullCheck. r16"
    setter = "Call2. r0. ui.Text.set_text. r16. r19"
    orig = _operations(True)[:-1] + [get, *conversion, check, setter, "Ret. r6"]
    rebuilt = _operations(False)[:-1] + [get, check, *conversion, setter, "Ret. r6"]

    result = recover(source, orig, rebuilt, "")
    receiver, value, call = [line.strip() for line in result.splitlines() if "rtSpriteText" in line]
    target = receiver.split()[1]
    argument = value.split()[1]
    assert receiver == f"var {target} = this.caption;"
    assert value == f"var {argument} = Std.string(Std.string(value));"
    assert call == f"{target}.set_text({argument});"

    mismatched = [op if op != get else "GetThis. r16. 106" for op in rebuilt]
    assert "this.caption.set_text(Std.string(Std.string(value)));" in recover(source, orig, mismatched, "")


def test_sprite_inputs_reject_mismatching_receiver_and_misaligned_constructors():
    orig, rebuilt = _operations(True), _operations(False)
    other_sprite = SOURCE.replace("null.addChild(sprite)", "null.addChild(other)")
    assert recover(other_sprite, orig, rebuilt, "") == other_sprite
    wrong_register = [op if op != "SetField. r6. 23. r3" else "SetField. r15. 23. r3" for op in orig]
    assert recover(SOURCE, wrong_register, rebuilt, "") == SOURCE
    assert recover(SOURCE, orig + [orig[16]], rebuilt, "") == SOURCE
    assert recover(SOURCE, orig, orig, "") == SOURCE
