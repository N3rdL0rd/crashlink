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
