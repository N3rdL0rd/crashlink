"""Small independent tests for the source-assisted mode."""

import shutil
import subprocess
import sys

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


def test_direct_project_types(tmp_path):
    game = tmp_path / "src/game"
    vendor = tmp_path / "src/vendor"
    (vendor / "lib").mkdir(parents=True)
    (game / "foo").mkdir(parents=True)
    (game / "foo/API.hx").write_text("package foo;\nclass API {}\nclass Result {}\n")
    (vendor / "lib/Db.hx").write_text("package lib;\nclass Table<K, V> {}\n")
    (game / "Sample.hx").write_text("""class Sample {
    public function read(arg: Int = 0): foo.API.Result {
        return null;
    }
}""")
    rendered = """public function read(arg: Int): foo.Result {
    var db: lib.Table = new lib.Table();
    var typed: lib.Table<Int, String> = db;
    trace("foo.Result"); // lib.Table
    return new foo.Result();
}"""

    def patch(text):
        items = [("Sample.read", text, ([], []))]
        return "".join(generate(game, ["Sample.read"], items, direct_paths=[vendor]))

    diff = patch(rendered)
    assert "arg: Int = 0" in diff
    assert "var db: lib.Db.Table<Dynamic, Dynamic> = new lib.Db.Table<Dynamic, Dynamic>();" in diff
    assert "var typed: lib.Db.Table<Int, String> = db;" in diff
    assert 'trace("foo.Result"); // lib.Table' in diff
    assert "return new foo.API.Result();" in diff
    (vendor / "lib/Other.hx").write_text("package lib;\nclass Table<T> {}\n")
    assert "var db: lib.Table = new lib.Table();" in patch(rendered)
    with pytest.raises(ValueError, match="parameter names"):
        patch(rendered.replace("arg:", "other:"))


def test_invalid_path(tmp_path):
    with pytest.raises(ValueError):
        list(generate(tmp_path, [], [("../Other.x", "", ([], []))]))


@pytest.mark.skipif(not shutil.which("git") or not shutil.which("haxe"), reason="Requires Git and Haxe")
def test_build_verifies_the_requested_owner_and_withholds_mismatches(tmp_path):
    project = tmp_path / "project"
    game = project / "src/game"
    game.mkdir(parents=True)
    (project / "bin").mkdir()
    # Both classes have the same method. Only the second owns the requested symbol.
    method = """    public var dir:Int;
    public var onDirChange:Int->Void;
    @:keep
    public function turn():Void {
        if (this.onDirChange != null && this.dir != 2) {
            this.onDirChange(2);
        }
        this.dir = 2;
    }"""
    other = "private class Other {\n" + method + "\n}\n"
    sample = "class Sample {\n    static function main() {}\n" + method + "\n}"
    source = game / "Sample.hx"
    original = (other + sample).replace("\n", "\r\n").encode()
    source.write_bytes(original)
    (project / "build.hxml").write_text("-cp src/game\n-main Sample\n-hl bin/hlboot.dat\n")
    subprocess.run(["haxe", "build.hxml"], cwd=project, check=True)
    manifest = tmp_path / "names.txt"
    manifest.write_text("Sample.turn\n")
    cmd = [
        sys.executable,
        "-m",
        "crashlink.pseudo.roundtrip",
        str(project),
        str(project / "bin/hlboot.dat"),
        str(manifest),
        "--build",
        "build.hxml",
    ]
    diff = subprocess.run(cmd, stdout=subprocess.PIPE, check=True).stdout
    assert source.read_bytes() == original
    subprocess.run(["git", "apply", "--no-index", "-"], input=diff, cwd=project, check=True)
    patched = source.read_bytes()
    assert patched.startswith(other.replace("\n", "\r\n").encode())
    assert b"var rtDirection = 2;\r\n" in patched
    assert patched.endswith(b"}")
    source.write_bytes(original.replace(b" = 2;", b" = 3;"))
    rejected = subprocess.run(cmd, capture_output=True)
    assert rejected.returncode and b"Strict mismatch: Sample.turn" in rejected.stderr
    assert not rejected.stdout
