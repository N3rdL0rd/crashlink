"""`hl.NativeArray<{..}>` schema tables decompile to array literals and recompile cleanly."""

import shutil
import subprocess
from pathlib import Path

import pytest

from crashlink import Bytecode, SearchIndex
from crashlink.decomp import IRFunction
from crashlink.equivalence import equivalent
from crashlink.pseudo import pseudo


@pytest.fixture(autouse=True)
def _tools() -> None:
    if not shutil.which("haxe"):
        pytest.skip("schema-literal round trips require Haxe")


def _compile(source: str, directory: Path, name: str) -> Path:
    (directory / f"{name}.hx").write_text(source)
    target = directory / f"{name}.hl"
    result = subprocess.run(
        ["haxe", "-hl", str(target), "-main", name, "-cp", str(directory), "-dce", "no"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return target


def _recompile(decompiled: str, directory: Path, name: str) -> Path:
    (directory / f"{name}.hx").write_text(decompiled)
    target = directory / f"{name}-re.hl"
    result = subprocess.run(
        ["haxe", "-hl", str(target), "-main", name, "-cp", str(directory), "-dce", "no"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return target


def _schema_function(hl: Path, name: str):
    code = Bytecode.from_path(str(hl))
    idx = SearchIndex.build(code)
    key = f"${name}.schema"
    assert key in idx._full, sorted(idx._full)
    return code, idx._full[key][0]


def test_native_array_schema_table_folds_to_literal(tmp_path: Path) -> None:
    source = """
class Schema {
    static function main() {}
    static function schema():Array<{ var name:String; var opt:Bool; var type:Int; }> {
        return [{ name: "a", opt: false, type: 1 }, { name: "b", opt: true, type: 2 }];
    }
}
"""
    original = _compile(source, tmp_path, "Schema")
    code, func = _schema_function(original, "Schema")
    decompiled = pseudo(IRFunction(code, func))
    # The table must be a literal, not the NativeArray + stores + ArrayObj.alloc form.
    assert "NativeArray" not in decompiled
    assert "ArrayObj.alloc" not in decompiled
    assert '[{ name: "a", opt: false, type: 1 }, { name: "b", opt: true, type: 2 }]' in decompiled

    # `pseudo` drops the empty main; restore it so the class compiles standalone.
    decompiled = decompiled.replace("class Schema {", "class Schema {\n    static function main() {}", 1)
    recompiled = _recompile(decompiled, tmp_path, "Schema")
    code2, func2 = _schema_function(recompiled, "Schema")
    assert equivalent(code, func, code2, func2)


def test_native_array_table_with_local_element_does_not_fold(tmp_path: Path) -> None:
    # An element that is a pre-existing local (a struct temp filled field by
    # field) is not a literal row: folding would change element-type inference
    # and recompile to different opcodes, so the imperative form must remain.
    source = """
class SchemaL {
    static function main() {}
    static function schema():Array<{ var name:String; var opt:Bool; var type:Int; }> {
        var row:{ var name:String; var opt:Bool; var type:Int; } = { name: "t", opt: false, type: 0 };
        row.type = 9;
        var t: hl.NativeArray<{ var name:String; var opt:Bool; var type:Int; }> = new hl.NativeArray<{ var name:String; var opt:Bool; var type:Int; }>(2);
        t[0] = { name: "a", opt: false, type: 1 };
        t[1] = row;
        return cast hl.types.ArrayObj.alloc(t);
    }
}
"""
    original = _compile(source, tmp_path, "SchemaL")
    code, func = _schema_function(original, "SchemaL")
    decompiled = pseudo(IRFunction(code, func))
    assert "NativeArray" in decompiled
    assert "ArrayObj.alloc" in decompiled


def test_wrapped_schema_preserves_access_to_native_storage(tmp_path: Path) -> None:
    source = """
class SharedSchema {
    static function main() {}
    static function schema():Array<{ var n:Int; }> {
        var t = new hl.NativeArray<{ var n:Int; }>(1);
        t[0] = { n: 7 };
        var wrapped:Array<{ var n:Int; }> = cast hl.types.ArrayObj.alloc(t);
        t[0] = { n: 8 };
        return wrapped;
    }
}
"""
    original = _compile(source, tmp_path, "SharedSchema")
    code, func = _schema_function(original, "SharedSchema")
    decompiled = pseudo(IRFunction(code, func))
    # The write after wrapping must still update the returned array.
    assert "NativeArray" in decompiled
    assert "ArrayObj.alloc" in decompiled


def test_native_array_schema_table_with_enum_fields(tmp_path: Path) -> None:
    source = """
enum PT { PInt; PFloat; PObj(a:Array<Dynamic>); }
class SchemaE {
    static function main() {}
    static function schema():Array<{ var name:String; var opt:Bool; var type:PT; }> {
        return [
            { name: "x", opt: false, type: PT.PFloat },
            { name: "y", opt: true, type: PT.PInt }
        ];
    }
}
"""
    original = _compile(source, tmp_path, "SchemaE")
    code = Bytecode.from_path(str(original))
    idx = SearchIndex.build(code)
    key = "$SchemaE.schema"
    assert key in idx._full, sorted(idx._full)
    func = idx._full[key][0]
    decompiled = pseudo(IRFunction(code, func))
    assert "NativeArray" not in decompiled
    assert "ArrayObj.alloc" not in decompiled
    assert "PT.PFloat" in decompiled and "PT.PInt" in decompiled

    decompiled = decompiled.replace("class SchemaE {", "class SchemaE {\n    static function main() {}", 1)
    # The enum lives in the same file; pseudo only emits the class, so keep the enum.
    decompiled = "enum PT { PInt; PFloat; PObj(a:Array<Dynamic>); }\n" + decompiled
    recompiled = _recompile(decompiled, tmp_path, "SchemaE")
    code2 = Bytecode.from_path(str(recompiled))
    idx2 = SearchIndex.build(code2)
    func2 = idx2._full[key][0]
    assert equivalent(code, func, code2, func2)
