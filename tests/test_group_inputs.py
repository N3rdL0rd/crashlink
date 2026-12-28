from textwrap import dedent

from crashlink.pseudo.paired.group_inputs import recover


def test_sprite_store_keeps_old_receiver_across_a_second_read():
    source = dedent("""\
        function moveSprite() {
            var sprite: HSprite;
            sprite = this.sprite;
            sprite.posChanged = true;
            var prior: Float;
            prior = sprite.rotation;
            var offset: Float;
            offset = this.sprite.rotation + 0.5;
            sprite.rotation = prior + offset;
        }""")
    setup = ["GetThis. r3. 2", "NullCheck. r3", "Bool. r5. True", "SetField. r3. 8. r5"]
    body = [
        "Field. r6. r3. 9",
        "GetThis. r7. 2",
        "NullCheck. r7",
        "Field. r8. r7. 9",
        "Float. r9. 0.5",
        "Add. r8. r8. r9",
        "Add. r6. r6. r8",
    ]
    original = [*setup, "Mov. r10. r3", *body, "SetField. r10. 9. r6"]
    rebuilt = [*setup, *body, "SetField. r3. 9. r6"]
    assert recover(source, original, rebuilt, "") == dedent("""\
        function moveSprite() {
            var sprite: HSprite;
            sprite = this.sprite;
            sprite.posChanged = true;
            var spriteReceiver: h2d.Object<Dynamic> = sprite;
            var prior: Float = sprite.rotation;
            sprite = this.sprite;
            var offset: Float = sprite.rotation + 0.5;
            spriteReceiver.rotation = prior + offset;
        }""")
    # A lookalike which writes a different field does not establish the alias.
    original[-1] = "SetField. r10. 10. r6"
    assert recover(source, original, rebuilt, "") == source


def test_rotation_update_preserves_wrapped_angle_and_captured_owner():
    def wrap(name):
        return [
            f"    while ({name} < -3.141592653589793) {{",
            f"        {name} += 6.283185307179586;",
            "    }",
            f"    while ({name} > 3.141592653589793) {{",
            f"        {name} -= 6.283185307179586;",
            "    }",
        ]

    wrapped = [
        *wrap("expected"),
        "    var cameraAngle: Float = angle;",
        *wrap("cameraAngle"),
    ]
    tail = ["    var delta: Float = expected - cameraAngle;", *wrap("delta")]
    source = "\n".join(
        [
            "function spin() {",
            "    var previous: Float = this.spinRate;",
            "    var angle: Float = this.camera.rotation;",
            "    var expected: Float = 0.0;",
            *wrapped,
            *tail,
            "    this.spinRate = previous + delta * 0.5 * super.get_tmod();",
            "}",
        ]
    )
    load = ["GetThis. r3. 9", "NullCheck. r3", "Field. r4. r3. 5"]
    calc = [
        "Label",
        "Float. r6. -3.141592653589793",
        "Float. r7. 0.5",
        "Mul. r8. r5. r7",
        "Call1. r9. Entity.get_tmod. r0",
        "Mul. r8. r8. r9",
        "Add. r10. r2. r8",
    ]
    original = [
        "Mov. r1. r0",
        "NullCheck. r0",
        "Field. r2. r0. 8",
        "Float. r11. 0.0",
        *load,
        "Mov. r5. r11",
        *calc,
        "SetField. r1. 8. r10",
    ]
    rebuilt = ["GetThis. r2. 8", *load, "Float. r5. 0.0", *calc, "SetThis. 8. r10"]
    assert recover(source, original, rebuilt, "") == "\n".join(
        [
            "function spin() {",
            "    var rotationOwner = this;",
            "    var previous: Float = rotationOwner.spinRate;",
            "    var initialAngle: Float = 0.0;",
            "    var angle: Float = this.camera.rotation;",
            "    var expected: Float = initialAngle;",
            *wrap("expected"),
            "    initialAngle = expected;",
            "    var cameraAngle: Float = angle;",
            *wrap("cameraAngle"),
            "    var delta: Float = initialAngle - cameraAngle;",
            *wrap("delta"),
            "    rotationOwner.spinRate = previous + delta * 0.5 * super.get_tmod();",
            "}",
        ]
    )
