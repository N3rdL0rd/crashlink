"""Generated callback fixtures with reordered receiver and coordinate reads."""

from crashlink.pseudo.retry.loopclosures import recover

_BODY = """    while (true) {
        var first: Screen = this;
        var temp: Frame = first.current;
        var buf: Image = first.current.target;
        var value: Float = i;
        var second: Screen = this;
        var row: Int = second.line;
        buf.put((value + 0.5) * 10.0, (second.line + 1) * 10, 7, random());
        i += this.delta;
    }"""


def pair() -> tuple[dict, dict]:
    def node(order):
        return {
            "ops": ["InstanceClosure. r1. <none>. r0"],
            "children": {
                "0": {"digest": order, "ops": order.split() + ["CallN. r5. Image.put. [0, 1, 2, 3, 4]"]}
            },
        }

    return node(
        "EnumField NullCheck Field NullCheck Field NullCheck ToSFloat Float Add Float Mul "
        "EnumField NullCheck Field Int Add Int Mul ToSFloat"
    ), node("EnumField NullCheck Field Field NullCheck Field ToSFloat EnumField NullCheck Field")


def test_move_receiver_check_ahead_of_arguments():
    out = recover(_BODY, *pair())
    assert "this.current.target.put((i + 0.5) * 10.0, (this.line + 1) * 10, 7, random());" in out
    assert "var " not in out


def test_remove_duplicate_hoisted_read():
    text = _BODY.replace(
        "buf.put(",
        "var y: Float = (second.line + 1) * 10;\n"
        "        var options: { var fade: Float; } = settings;\n"
        "        var old: Float = options.fade;\n"
        "        buf.put(",
    ).replace(", (second.line + 1) * 10, 7, random()", ", y, 7, 0, options.fade")
    out = recover(text, *pair())
    assert "this.current.target.put((i + 0.5) * 10.0, (this.line + 1) * 10, 7, 0, settings.fade);" in out
    assert "var " not in out


def test_used_temporary_is_preserved():
    for name in ("first", "temp", "buf", "value", "second", "row"):
        text = _BODY.replace("i += this.delta;", f"i += this.delta;\n        use({name});")
        assert recover(text, *pair()) == text


def test_no_witness_from_separate_siblings_or_duplicates():
    a, b = pair()
    b["children"]["1"] = b["children"].pop("0")
    assert recover(_BODY, a, b) == _BODY
    a, b = pair()
    b["children"]["0"]["ops"] *= 2
    assert recover(_BODY, a, b) == _BODY
    a, b = pair()
    b["children"]["0"]["digest"] = None
    assert recover(_BODY, a, b) == _BODY
