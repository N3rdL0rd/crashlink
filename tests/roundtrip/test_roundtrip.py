"""Small independent tests for the source-assisted mode."""

import pytest

from crashlink.pseudo.roundtrip import (
    captured_callbacks,
    generate,
    guards,
    infer_provider,
    locals_and_literals,
    repeated_scale,
    validate,
)


def test_guard_duplicate_only():
    snippet = """    if (table.check(i, j)) {
        var rhs: Float;
        rhs = grid.bound(a, b);
        if (v >= rhs && dz == 0.0) {
            ok = true;
        } else {
            ok = retry();
        }
    } else {
        ok = retry();
    }"""
    rendered = "if ((i >= 0 ? cell : true) && v >= (g == null ? null : g.grid).bound(a, b) && dz == 0.0) {"
    result = guards(snippet, rendered)
    assert result.count("retry()") == 1
    assert "table.check(i, j)" in result and "g.grid" in result
    other = snippet.replace("retry()", "stop()", 1)
    assert guards(other, rendered) == other


def test_record_no_escape():
    snippet = """    var tmp: { var x: Int; var y: Int; } = cast {};
    tmp.y = first();
    tmp.x = second();
    this.p = tmp;"""
    assert locals_and_literals(snippet, "").strip() == "this.p = { y: first(), x: second() };"
    for other in (
        snippet + "\n    use(tmp);",
        snippet.replace("tmp.x", "tmp.y"),
        snippet.replace("second()", "tmp.y"),
    ):
        assert locals_and_literals(other, "") == other


def test_type_disagreement(tmp_path):
    api = tmp_path / "Factory.hx"
    api.write_text("""class Factory {
    var get: (Void -> Array<Dynamic>);
    public function new(id:Int, get: (Void -> Array<Dynamic>)) {}
}""")

    def provider(name):
        (tmp_path / (name + ".hx")).write_text(f"""function list(): Array<{name}> {{return [];}}
        new Factory(1, this.list);""")

    provider("Red")
    assert infer_provider(tmp_path, "Factory")[1].count("Array<Red>") == 2
    provider("Blue")
    assert infer_provider(tmp_path, "Factory") is None


def test_callback():
    src = "    this.item.done = () -> __anon_81(__ClosureCtx_90.Ctx(arg, this));"
    module = """    public static function __anon_81(ctx: __ClosureCtx_90): Void {
        (switch (ctx) { case __ClosureCtx_90.Ctx(_, __param): __param; }).notify();
    }"""
    assert "this.notify();" in captured_callbacks(src, "this.item.done = () -> {", module)
    assert captured_callbacks(src, "", module) == src


def test_nullable_args():
    src = "    if (reader.probe(x, false, null)) {"
    p = "    if (reader.probe(x, (null : Null<Int>))) {"
    assert locals_and_literals(src, p) == p
    assert locals_and_literals(src, p.replace("probe", "test")) == src


def test_calculation_requires_hoisted_value():
    line = "    d = 0.125000001 * x - 0.125000001 * y;"
    assert repeated_scale(line, "") == line
    assert repeated_scale(line, "f = 0.125000001;").count("0.125000001") == 1


def test_verification():
    expected = {"test": ("abc", 1)}
    validate(expected, {"test": ("abc", 2)})
    with pytest.raises(ValueError):
        validate(expected, {})
    with pytest.raises(ValueError):
        validate(expected, {"test": ("def", 1)})


def test_invalid_path(tmp_path):
    with pytest.raises(ValueError):
        list(generate(tmp_path, [], [("../Other.x", "", ([], []))]))
