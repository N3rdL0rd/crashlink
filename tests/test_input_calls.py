from textwrap import dedent, indent

from crashlink.pseudo.paired.input_calls import fold, recover

LOCK = (
    "if (!c.manualLock && !c.parent.isLocked && (c.parent.exclusiveId == null || "
    "c.parent.exclusiveId == c.id) && !(Sys.time() < c.parent.suspendTimer)) {\n"
)


def _held(result: str, key: str, test: str = "Down") -> str:
    pads = " && ".join(f"!p.padIs{test}(p.get_bindings().pad{x}[{key}])" for x in "ABC")
    keys = " || ".join(
        f"p.mode & KEY != 0 && hxd.Key.is{test}(p.get_bindings().{x}[{key}])"
        for x in ("primary", "secondary", "third")
    )
    return f"if ({pads}) {{\n    {result} = {keys};\n}} else {{\n    {result} = true;\n}}\n"


def _method(body: str, locked: str, head: str = "") -> str:
    text = (
        head
        + LOCK
        + indent("var p: Controller = c.parent;\n" + body, "    ")
        + f"}} else {{\n    {locked};\n}}\nuse(r);\n"
    )
    return "function update() {\n" + indent(text, "    ") + "}"


def test_button_query_takes_the_constant_action():
    body = "var action: Int = 20;\n" + _held("r", "action", "Pressed")
    source = _method(body, "r = false", "var r: Bool;\n")
    assert fold(source) == "function update() {\n    var r: Bool = c.isPressed(20);\n    use(r);\n}"


def test_direction_defaults_select_the_wider_query():
    body = (
        _held("q", "13")
        + "r = q || p.padIsDown(p.defaultInputsForDir(13)[0]) || p.padIsDown(p.defaultInputsForDir(13)[1]);\n"
    )
    assert "r = c.isDownDir(13);" in fold(_method(body, "r = false"))
    once = body.replace(" || p.padIsDown(p.defaultInputsForDir(13)[1])", "")
    assert "isDown" + "Dir" not in fold(_method(once, "r = false"))


def test_mixed_queries_are_kept():
    actions = _held("r", "13").replace("padB[13]", "padB[14]")
    missing = _held("r", "13").replace("!p.padIsDown(p.get_bindings().padC[13])", "ready")
    kinds = _held("r", "13").replace(
        "hxd.Key.isDown(p.get_bindings().third", "hxd.Key.isPressed(p.get_bindings().third"
    )
    for body in (actions, missing, kinds):
        source = _method(body, "r = false")
        assert fold(source) == source


def test_a_read_before_the_query_keeps_the_declaration():
    source = _method(_held("r", "13"), "r = false", "var r: Bool;\nreset(() -> r);\n")
    result = fold(source)
    assert "var r: Bool;\n" in result and "    r = c.isDown(13);" in result


AXIS = (
    _held("left", "11")
    + "if (left) {\n    r = -1.0 * scale;\n} else {\n"
    + indent(
        _held("right", "13")
        + dedent("""\
            if (right) {
                r = 1.0 * scale;
            } else {
                var total: Float = 0.0;
                for (stick in sticks) {
                    var limit: Float;
                    if (zone == null) {
                        limit = -1.0;
                    } else {
                        limit = zone;
                    }
                    total += p.gc.read(stick, limit);
                }
                r = total * scale;
            }
            """),
        "    ",
    )
    + "}\n"
)


def test_axis_query_collects_both_directions():
    assert "    r = c.axisValue(11, 13, sticks, zone, scale);\n" in fold(_method(AXIS, "r = 0.0"))
    uneven = AXIS.replace("r = 1.0 * scale", "r = 1.0 * other")
    source = _method(uneven, "r = 0.0")
    assert fold(source) == source


def test_matching_methods_are_not_rewritten():
    source = _method(_held("r", "13"), "r = false")
    assert recover(source, ["Ret. r0"], ["Ret. r0"], "") == source
    assert recover(source, ["Ret. r0"], ["Null. r0", "Ret. r0"], "") != source


FREE = (
    "!c.manualLock && !c.parent.isLocked && (c.parent.exclusiveId == null || c.parent.exclusiveId == c.id) "
    "&& !(Sys.time() < c.parent.suspendTimer)"
)
TAKEN = (
    "c.manualLock || c.parent.isLocked || c.parent.exclusiveId != null && c.parent.exclusiveId != c.id "
    "|| Sys.time() < c.parent.suspendTimer"
)


def _update(body: str) -> str:
    return "function update() {\n" + indent(body, "    ") + "}"


def test_lock_test_alone_is_the_lock_query():
    assert fold(_update(f"var r: Bool = {TAKEN};\nuse(r);\n")) == _update(
        "var r: Bool = c.isInputLocked();\nuse(r);\n"
    )
    other = _update(f"var r: Bool = {TAKEN.replace('c.parent.isLocked', 'd.parent.isLocked')};\nuse(r);\n")
    assert fold(other) == other


def test_condition_of_an_effectful_if_is_folded_alone():
    source = _update(f"if ({FREE}) {{\n    jump();\n}}\n")
    assert fold(source) == _update("if (!c.isInputLocked()) {\n    jump();\n}\n")
    keys = _update(f"if ({FREE}) {{\n    if (c.parent.padIsDown(1)) {{\n        jump();\n    }}\n}}\n")
    assert fold(keys) == keys


def test_keyboard_query():
    body = f"var r: Bool = {FREE} && c.parent.mode & KEY != 0 && hxd.Key.isPressed(k);\nuse(r);\n"
    assert fold(_update(body)) == _update("var r: Bool = c.isKeyboardPressed(k);\nuse(r);\n")
    other = _update(body.replace("c.parent.mode", "d.mode"))
    assert fold(other) == other


def _pressed(result: str) -> str:
    pads = [f"p.padIsDown(p.get_bindings().pad{x}[3])" for x in "ABC"]
    keys = [
        f"p.mode & KEY != 0 && p.get_bindings().{x}[3] >= 0 && hxd.Key.isDown(p.get_bindings().{x}[3])"
        for x in ("primary", "secondary", "third")
    ]
    return f"var {result}: Bool = {' || '.join(pads + keys)};\n"


def test_unlocked_query_is_marked_by_the_guarded_keys():
    assert fold(_update(_pressed("r") + "use(r);\n")) == _update("var r: Bool = p.isDown(3);\nuse(r);\n")
    other = _update(
        _pressed("r").replace("p.padIsDown(p.get_bindings().padB", "q.padIsDown(p.get_bindings().padB")
    )
    assert fold(other) == other


def test_parent_alias_goes_with_the_query():
    alias = "var p: Controller = c.parent;\n"
    query = f"var r: Bool = {FREE} && ({_pressed('x').split(' = ', 1)[1].rstrip().rstrip(';')});\n"
    assert fold(_update(alias + query + "use(r);\n")) == _update("var r: Bool = c.isDown(3);\nuse(r);\n")
    assert alias in fold(_update(alias + query + "use(r);\nuse(p.mode);\n"))
    other = _update(alias.replace("c.parent", "d.parent") + query + "use(r);\n")
    assert "c.isDown(3)" not in fold(other)


def _ratio(parent: str, result: str, head: str = "var ") -> str:
    held = f"{parent}.pressTimers[6]"
    return (
        f"if ({parent}.framePresses[6] > 0 || {held} < 0.0) {{\n    {result} = 0.0;\n}} else {{\n"
        f"    {head}t: Float = (Sys.time() - {held} - tool.Controller.SHORT_PRESS) / "
        "(tool.Controller.LONG_PRESS - tool.Controller.SHORT_PRESS);\n"
        f"    {result} = t < 0.0 ? 0.0 : (t > 1.0 ? 1.0 : t);\n}}\n"
    )


def test_unlocked_long_press_ratio():
    source = _update("var r: Float;\n" + _ratio("p", "r") + "use(r);\n")
    folded = _update("var r: Float = p.getLongPressRatio(6);\nuse(r);\n")
    assert fold(source) == folded
    assert recover(source, ["Ret. r0"], ["Null. r0", "Ret. r0"], "") == folded
    effect = source.replace("r = 0.0;", "r = 0.0;\n        reset();")
    assert fold(effect) == effect
    read = source.replace("use(r);", "use(r);\n    use(t);")
    assert fold(read) == read


def _guarded(body: str, locked: str) -> str:
    return _update(
        f"if ({FREE}) {{\n" + indent(body, "    ") + f"}} else {{\n    r = {locked};\n}}\nuse(r);\n"
    )


def test_locked_long_press_ratio():
    source = _guarded(_ratio("c.parent", "r"), "0.0")
    assert "r = c.getLongPressRatio(6);" in fold(source)
    other = _guarded(_ratio("d.parent", "r"), "0.0")
    assert "c.getLongPressRatio" not in fold(other)
    wrong = _guarded(_ratio("c.parent", "r"), "1.0")
    assert "c.getLongPressRatio" not in fold(wrong)


def test_long_pressing():
    body = "var v: Float;\n" + _ratio("c.parent", "v") + "r = v > 0.0;\n"
    assert "r = c.isLongPressing(6);" in fold(_guarded(body, "false"))
    read = _guarded(body, "false").replace("use(r);", "use(r);\n    use(v);")
    assert "isLongPressing" not in fold(read)


def test_long_pressed():
    source = _update(f"var r: Bool = {FREE} && c.parent.framePresses[6] == 2;\nuse(r);\n")
    assert fold(source) == _update("var r: Bool = c.isLongPressed(6);\nuse(r);\n")
    other = source.replace("c.parent.framePresses", "d.parent.framePresses")
    assert "isLongPressed" not in fold(other)


DIGITAL = AXIS[: AXIS.index("        var total")] + "        r = 0.0;\n    }\n}\n"


def test_digital_axis_has_no_stick_sum():
    assert "    r = c.digitalAxis(11, 13, scale);\n" in fold(_method(DIGITAL, "r = 0.0"))
    source = _method(DIGITAL.replace("r = 0.0;", "r = 0.5;"), "r = 0.0")
    assert fold(source) == source


def test_axis_query_reads_a_counted_loop_as_for():
    loop = "for (stick in sticks) {\n"
    counted = "var i: Int = 0;\n{0}while (i < sticks.length) {{\n{0}    stick = sticks[i];\n{0}    i++;\n"
    pad = AXIS[: AXIS.index(loop)].rsplit("\n", 1)[1]
    body = AXIS.replace(loop, counted.format(pad))
    assert "r = c.axisValue(11, 13, sticks, zone, scale);" in fold(_method(body, "r = 0.0"))
    source = _method(body.replace("i++;", "i++;\n" + pad + "    seen(stick);"), "r = 0.0")
    assert fold(source) == source


def test_axis_query_with_the_stick_read_expanded():
    start, end = AXIS.index("for (stick in sticks)"), AXIS.index("r = total * scale;")
    pad = AXIS[:start].rsplit("\n", 1)[1]
    loop = dedent("""\
        for (stick in sticks) {
            var limit: Float = zone == null ? -1.0 : (zone < 0.0 ? 0.0 : (zone > 1.0 ? 1.0 : zone));
            var v: Float = 0.0;
            if (p.gc.device != null) {
                var n: Int = GamePad.MAPPING[stick];
                var raw: Float = n > -1 && n < p.gc.device.values.length ? p.gc.device.values[n] : 0.0;
                var dead: Float = limit < 0.0 ? p.gc.deadZone : limit;
                v = raw > -dead && raw < dead ? 0.0 : raw;
            }
            total += v;
        }
        """)
    body = AXIS[:start] + indent(loop, pad).lstrip() + pad + AXIS[end:]
    assert "r = c.axisValue(11, 13, sticks, zone, scale);" in fold(_method(body, "r = 0.0"))
    source = _method(body.replace("raw < dead ? 0.0", "raw <= dead ? 0.0"), "r = 0.0")
    assert fold(source) == source
