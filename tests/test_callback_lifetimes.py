"""Check lexical scope proposals for temporaries in generated callbacks."""

from crashlink.pseudo.retry.nested import _branch_locals


def test_sibling_flags():
    body = """run = () -> {
    var ready: Bool;
    var live: Bool;
    var inner = function() { trace("}"); };
    if (active) {
        if (test) {
            ready = check();
        } else {
            ready = false;
        }
        if (ready) {
            work();
        }
    } else {
        if (test) {
            live = check();
        } else {
            live = false;
        }
        if (live) {
            work();
        }
    }
};"""
    got = _branch_locals(body)
    assert got.count("var ") == 3
    assert "if (active) {\n        var ready: Bool;" in got
    assert "} else {\n        var live: Bool;" in got
    assert _branch_locals(got) == got
    escaped = body.replace("\n};", "\n    log(ready, live);\n};")
    assert _branch_locals(escaped) == escaped


def test_rounded_value():
    body = """run = () -> {
    var rounded: Float;
    if (enabled) {
        rounded = Math.ffloor(seconds * 100.0);
        rounded /= 100.0;
        use(rounded);
    }
};"""
    got = _branch_locals(body)
    assert "        var rounded: Float = Math.ffloor(" in got
    assert "var rounded: Float;" not in got
    assert _branch_locals(got) == got
    for extra in ("\n    use(rounded);", "\n    rounded = 0.0;"):
        escaped = body.replace("\n};", extra + "\n};")
        assert _branch_locals(escaped) == escaped


def test_uncertain_scope():
    body = """run = () -> {
    var flag: Bool;
    if (enabled) {
        if (test) {
            flag = check();
        } else {
            flag = true;
        }
        if (flag) {
            work();
        }
    }
};"""
    assert _branch_locals(body) == body
    assert _branch_locals(body.replace("true", "false")[:-2]) == body.replace("true", "false")[:-2]
