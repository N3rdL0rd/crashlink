from crashlink.pseudo.retry.null_initializers import recover

BODY = """public static function get(flag: Bool): example.Data {
    var item: example.Data = cast null;
    try {
        if (flag) item = load();
    } catch (e:Dynamic) {}
    return item;
}
"""
PAIR = ["Null. r2", "SafeCast. r3. r2"]


def test_preserve_typed_null_on_unassigned_paths():
    result = recover(BODY, [], PAIR)
    assert result == BODY.replace(" = cast null;", " = null;")
    assert recover(result, [], PAIR) == result


def test_refuse_unrelated_or_ambiguous_casts():
    assert recover(BODY, PAIR, PAIR) == BODY
    assert recover(BODY, [], ["Null. r1", "SafeCast. r3. r2"]) == BODY
    assert recover(BODY, [], PAIR * 2) == BODY


def test_leave_scalars_and_embedded_text_alone():
    for s in [
        BODY.replace(": example.Data =", ": Int ="),
        BODY.replace("    var item", "    /*\n    var item").replace("    try", "    */\n    try"),
        BODY.replace("    var item", "    doWork();\n    var item"),
    ]:
        assert recover(s, [], PAIR) == s
