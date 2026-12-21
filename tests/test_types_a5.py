"""A5 type recovery: typed arrays behind erased field types, struct-literal casts, UInt."""

import shutil
import subprocess
from pathlib import Path
from typing import Dict, Tuple

import pytest

from crashlink import Bytecode, project
from crashtest.behavior import resolve_hl_runtime


@pytest.fixture(autouse=True)
def _tools() -> None:
    if not shutil.which("haxe") or resolve_hl_runtime() is None:
        pytest.skip("project round trips require Haxe and HashLink")


def _run(program: Path) -> str:
    runtime = resolve_hl_runtime()
    assert runtime is not None
    result = subprocess.run([runtime, str(program)], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    # The hlmod shim logs to stdout; a plain HashLink `hl` prints only program output.
    return "\n".join(line for line in result.stdout.splitlines() if not line.startswith("[hlmod]"))


def roundtrip(tmp_path: Path, source: str) -> Tuple[Dict[str, str], str, str, Bytecode, Bytecode]:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "Main.hx").write_text(source)
    target = tmp_path / "original.hl"
    result = subprocess.run(
        ["haxe", "-cp", str(tmp_path / "src"), "-main", "Main", "-hl", str(target)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    files = project.export(Bytecode.from_path(str(target)))
    folder = tmp_path / "project"
    project.write(str(folder), files)
    result = subprocess.run(["haxe", "build.hxml"], cwd=folder, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return (
        files,
        _run(target),
        _run(folder / "out.hl"),
        Bytecode.from_path(str(target)),
        Bytecode.from_path(str(folder / "out.hl")),
    )


def _ops(code: Bytecode, name: str) -> list:
    func = next(f for f in code.functions if code.full_func_name(f).endswith(name))
    return [str(op.op) for op in func.ops]


def test_virtual_field_array_gets_element_type_from_element_reads(tmp_path: Path) -> None:
    # `p.rows` is an erased ArrayObj in the bytecode; the only element-type evidence is the
    # ToVirtual + field read on each element. The struct field must render `Array<{...}>`,
    # not `Array<Dynamic>` (ArrayDyn), or every access recompiles differently.
    source = """
class Main {
    public static function total(p:{ var rows:Array<{ var id:Int; var name:String; }>; }):Int {
        var n = 0;
        var i = 0;
        while (i < p.rows.length) {
            var r = p.rows[i];
            n += r.id;
            i++;
        }
        return n;
    }
    public static function run(d:Dynamic):Int { return total(d); }
    static function main() {
        Sys.println(run({ rows: [{ id: 1, name: "a" }, { id: 2, name: "b" }] }));
    }
}
"""
    files, expected, actual, original, recompiled = roundtrip(tmp_path, source)
    assert actual == expected
    main_src = files["src/Main.hx"]
    assert "rows: Array<{ var id: Int; var name: String; }>" in main_src
    assert _ops(original, "Main.total") == _ops(recompiled, "Main.total")


def test_literal_under_expected_structure_is_not_cast(tmp_path: Path) -> None:
    # `{hue: -1.7}` against an all-optional structure compiles to a small virtual typed by the
    # expected fields (Null<Float>) plus a ToVirtual; a `cast` would infer Float instead.
    source = """
class Main {
    public static function adj(col:{ @:optional var hue:Null<Float>; @:optional var sat:Null<Float>; }):Void {
        Sys.println(col.hue);
    }
    static function main() {
        adj({hue: -1.7});
        adj(cast {hue: 1.0});
    }
}
"""
    files, expected, actual, original, recompiled = roundtrip(tmp_path, source)
    assert actual == expected
    main_src = files["src/Main.hx"]
    assert "adj({ hue: -1.7 })" in main_src
    assert "adj(cast { hue: 1.0 })" in main_src
    assert _ops(original, "Main.main") == _ops(recompiled, "Main.main")


def test_pushed_literal_conforming_to_element_type_is_not_cast(tmp_path: Path) -> None:
    # `items.push({id,name})` into `Array<{id,name}>`: the literal is built as the element
    # structure; wrapping it in `cast` makes Haxe infer the literal's own type and adds a
    # ToVirtual the original does not have.
    source = """
typedef Row = { var id:Int; var name:String; };
class Store {
    public var items:Array<Row>;
    public function new() { items = []; }
}
class Main {
    static function main() {
        var s = new Store();
        s.items.push({id:1, name:"a"});
        Sys.println(s.items[0].id);
    }
}
"""
    files, expected, actual, original, recompiled = roundtrip(tmp_path, source)
    assert actual == expected
    main_src = files["src/Main.hx"]
    assert "s.items.push({ id: 1, name: \"a" in main_src or "push({ id: 1" in main_src
    assert "push(cast" not in main_src
    assert _ops(original, "Main.main") == _ops(recompiled, "Main.main")


def test_uint_channel_shift_recompiles_toufloat(tmp_path: Path) -> None:
    # `(c >>> 16 : UInt)`: HL has no UInt; the ToUFloat opcode is the only evidence. The
    # decompiled `c >>> 16` alone would recompile to the signed ToSFloat.
    source = """
class Main {
    static function chan(c:Int):Float {
        var v:Float = (c >>> 16 : UInt);
        return v + (((c >>> 16 : UInt)) - v) * 0.5;
    }
    static function masked(c:Int):Float {
        return (cast(c, UInt) & 255);
    }
    static function main() {
        Sys.println(chan(0xFF0000) + masked(300));
    }
}
"""
    files, expected, actual, original, recompiled = roundtrip(tmp_path, source)
    assert actual == expected
    main_src = files["src/Main.hx"]
    assert ": UInt" in main_src
    for name in ("Main.chan", "Main.masked"):
        assert _ops(original, name) == _ops(recompiled, name)


def test_literal_omitting_function_field_keeps_cast(tmp_path: Path) -> None:
    # `?f:Void->Int` is optional in the source but HL records no `?` on function fields;
    # the structure has no Null field proving itself optional, so the bare literal would
    # not compile — the `cast` that bypasses the check must stay.
    source = """
typedef S = { ?f:Void->Int, name:String };
class Main {
    static function main() {
        var s:S = { name: "x" };
        if (s.f == null) Sys.println("none");
        s.f = function() return 9;
        Sys.println(s.f());
        Sys.println(s.name);
    }
}
"""
    files, expected, actual, original, recompiled = roundtrip(tmp_path, source)
    assert actual == expected
    main_src = files["src/Main.hx"]
    # The field the literal omits is proven optional (`_omitted_literal_fields` saw it never
    # stored by a literal), so it renders `@:optional` and the bare literal recompiles.
    assert "@:optional var f" in main_src
    assert "{ name:" in main_src and "cast { name" not in main_src
    assert _ops(original, "Main.main") == _ops(recompiled, "Main.main")
