"""Tests for `crashlink diff`, `crashlink explain` and `crashlink toylab`."""

import shutil
from pathlib import Path

import pytest

from crashlink import Bytecode, SearchIndex
from crashlink.diffing import canon, census, diff_function, find_function, func_asm_lines
from crashlink.toylab import compile_hx, print_ops, selected_names

ARITH = Path(__file__).parent / "haxe" / "Arithmetic.hl"
CLAZZ = Path(__file__).parent / "haxe" / "Clazz.hl"

pytestmark_haxe = pytest.mark.skipif(not shutil.which("haxe"), reason="Haxe is required")


@pytest.fixture(scope="module")
def arithmetic() -> Bytecode:
    if not ARITH.exists():
        pytest.skip("fixture image not built")
    return Bytecode.from_path(str(ARITH))


def _func(code: Bytecode, name: str):
    idx = SearchIndex.build(code)
    func = find_function(idx, code, name)
    assert func is not None, name
    return func


def test_canon_renames_registers_by_first_use():
    a = ["Add. r0. r1. r2", "Ret. r0"]
    b = ["Add. r7. r3. r9", "Ret. r7"]
    assert canon(a) == canon(b)
    # Different op order still differs.
    assert canon(["Ret. r0", "Add. r0. r1. r2"]) != canon(a)


def test_func_asm_lines_resolves_operands(arithmetic: Bytecode):
    func = _func(arithmetic, "$Arithmetic.main")
    lines = func_asm_lines(arithmetic, func)
    assert lines
    assert all(". " in line or line.split(".")[0] for line in lines)


def test_diff_identical_functions(arithmetic: Bytecode):
    func = _func(arithmetic, "$Arithmetic.main")
    status, text = diff_function(arithmetic, func, arithmetic, func)
    assert status == "exact" and text == ""


def test_diff_reports_difference():
    # Two different functions in the same image must diff as 'different'.
    if not CLAZZ.exists():
        pytest.skip("fixture image not built")
    code = Bytecode.from_path(str(CLAZZ))
    fa = _func(code, "$Clazz.main")
    fb = _func(code, "Clazz.method")
    status, text = diff_function(code, fa, code, fb)
    assert status == "different" and text


def test_census_buckets_partial_functions():
    if not CLAZZ.exists():
        pytest.skip("fixture image not built")
    code = Bytecode.from_path(str(CLAZZ))
    idx = SearchIndex.build(code)
    names = sorted(n for n in idx._full if "Clazz" in n or "Parent" in n)
    result = census(code, code, names)
    # Identical image: everything exact, no buckets.
    assert result["buckets"] == {}
    assert all(s == "exact" for s in result["statuses"].values())


def test_find_function_by_findex(arithmetic: Bytecode):
    func = _func(arithmetic, "f@22")
    assert func.findex.value == 22


@pytest.mark.skipif(not ARITH.exists(), reason="fixture image not built")
def test_diff_cli_same_image(arithmetic: Bytecode, capsys):
    from crashlink.__main__ import diff_main

    diff_main([str(ARITH), str(ARITH), "$Arithmetic.main"])
    out = capsys.readouterr().out
    assert "1/1 functions identical" in out


@pytest.mark.skipif(not ARITH.exists(), reason="fixture image not built")
def test_explain_cli(arithmetic: Bytecode, capsys):
    from crashlink.__main__ import explain_main

    explain_main([str(ARITH), "$Arithmetic.main"])
    out = capsys.readouterr().out
    assert "b0:" in out or "->" in out


@pytest.mark.skipif(not ARITH.exists(), reason="fixture image not built")
def test_diff_cli_semantic(arithmetic: Bytecode, capsys):
    from crashlink.__main__ import diff_main

    diff_main([str(ARITH), str(ARITH), "$Arithmetic.main", "--semantic"])
    out = capsys.readouterr().out
    assert "identical" in out


@pytestmark_haxe
def test_toylab_compiles_and_prints(tmp_path: Path, capsys):
    src = tmp_path / "Lab.hx"
    src.write_text(
        "class Lab {\n"
        "    static function main() {}\n"
        "    static function f(x:Int, y:Int):Int {\n"
        "        var a = x + y;\n"
        "        if (a > 10) return a * 2;\n"
        "        return a - 1;\n"
        "    }\n"
        "}\n"
    )
    hl = compile_hx(src)
    assert hl.exists()
    code = Bytecode.from_path(str(hl))
    idx = SearchIndex.build(code)
    names = selected_names(idx, "Lab", ["Lab.f", "Lab.g"], all_=False)
    assert "Lab.f" in names or "$Lab.f" in names
    missing = print_ops(code, idx, ["Lab.f"])
    assert missing == []
    out = capsys.readouterr().out
    assert "=====" in out and ("Add." in out or "Sub." in out or "Mul." in out)


@pytestmark_haxe
def test_toylab_cli(tmp_path: Path, capsys):
    from crashlink.__main__ import toylab_main

    src = tmp_path / "Lab2.hx"
    src.write_text(
        "class Lab2 {\n    static function main() {}\n    static function f():Int return 40 + 2;\n}\n"
    )
    toylab_main([str(src), "Lab2.f"])
    out = capsys.readouterr().out
    assert "=====" in out
    # The .hl is cleaned up unless --keep.
    assert not src.with_suffix(".hl").exists()


@pytestmark_haxe
def test_toylab_haxe_405_env(tmp_path: Path):
    """CRASHLINK_HAXE / CRASHLINK_HAXE_STD select another toolchain."""
    haxe405 = Path("/home/nerd/code/dcDecomp/toolchain/haxe-4.0.5")
    if not (haxe405 / "haxe").exists() or not (haxe405 / "std").exists():
        pytest.skip("haxe-4.0.5 toolchain not present")
    src = tmp_path / "Lab3.hx"
    src.write_text("class Lab3 {\n    static function main() {}\n    static function f():Int return 1;\n}\n")
    import os

    old_bin, old_std = os.environ.get("CRASHLINK_HAXE"), os.environ.get("CRASHLINK_HAXE_STD")
    os.environ["CRASHLINK_HAXE"] = str(haxe405 / "haxe")
    os.environ["CRASHLINK_HAXE_STD"] = str(haxe405 / "std")
    try:
        hl = compile_hx(src)
    finally:
        if old_bin is None:
            os.environ.pop("CRASHLINK_HAXE", None)
        else:
            os.environ["CRASHLINK_HAXE"] = old_bin
        if old_std is None:
            os.environ.pop("CRASHLINK_HAXE_STD", None)
        else:
            os.environ["CRASHLINK_HAXE_STD"] = old_std
    assert hl.exists()
    code = Bytecode.from_path(str(hl))
    idx = SearchIndex.build(code)
    assert find_function(idx, code, "Lab3.f") is not None
