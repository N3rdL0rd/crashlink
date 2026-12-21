"""Optional-argument call spelling: omitted defaults, explicit literals and
`(null : Null<T>)` typed nulls must each recompile to the ops they came from."""

import subprocess
from pathlib import Path
from typing import List, Optional

import pytest

from crashlink import Bytecode

HAXE_405 = Path("/home/nerd/code/dcDecomp/toolchain/haxe-4.0.5")


def _haxe() -> Optional[List[str]]:
    """The opcode-faithful Haxe 4.0.5 toolchain when present."""
    haxe = HAXE_405 / "haxe"
    if not haxe.exists():
        return None
    env = {
        "HAXE_STD_PATH": str(HAXE_405 / "std"),
        "PATH": f"{HAXE_405}:{__import__('os').environ.get('PATH', '')}",
    }
    return ["env"] + [f"{k}={v}" for k, v in env.items()] + [str(haxe)]


def _compile(tmp_path: Path, name: str, source: str) -> Path:
    """Compile `name.hx` to `name.hl` with Haxe 4.0.5."""
    prefix = _haxe()
    if prefix is None:
        pytest.skip("Haxe 4.0.5 toolchain not available")
    (tmp_path / f"{name}.hx").write_text(source)
    out_hl = tmp_path / f"{name}.hl"
    result = subprocess.run(
        [*prefix, "-hl", str(out_hl), "-main", name, "-cp", str(tmp_path), "-dce", "no"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return out_hl


def _func_ops(code: Bytecode, suffix: str) -> Optional[List[str]]:
    for f in code.functions:
        if code.full_func_name(f).endswith(suffix):
            return [op.op for op in f.ops]
    return None


def _decompile_main(path: Path, cls: str) -> str:
    code = Bytecode.from_path(str(path))
    from crashlink.decomp import IRClass

    return IRClass(code, code.get_test_obj(cls)).pseudo()


def _recompile(tmp_path: Path, cls: str, source: str) -> Bytecode:
    """Recompile decompiled pseudo-Haxe and return its bytecode."""
    prefix = _haxe()
    assert prefix is not None
    src = tmp_path / "out"
    src.mkdir(exist_ok=True)
    (src / f"{cls}.hx").write_text(source)
    result = subprocess.run(
        [*prefix, "-hl", str(src / "out.hl"), "-main", cls, "-cp", str(src), "-dce", "no"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return Bytecode.from_path(str(src / "out.hl"))


_MAIN = """
class {cls} {{
    static function play(volume:Null<Float>, holdCond:(Int)->Bool, loop:Bool = false, fadeOut:Float = 0.0):String {{
        return Std.string(volume) + Std.string(holdCond) + Std.string(loop) + Std.string(fadeOut);
    }}
    static function mid(a:Int, b:Int = 5, c:Int):Int {{
        return b + a + c;
    }}
    {body}
}}
"""


def test_trailing_omitted_defaults_drop(tmp_path):
    src = _MAIN.format(cls="OptTail", body="static function main():Void { Sys.println(play(null, null)); Sys.println(play(null, null, true)); }")
    hl = _compile(tmp_path, "OptTail", src)
    out = _decompile_main(hl, "OptTail")
    assert "OptTail.play(null, null)" in out
    assert "OptTail.play(null, null, true)" in out


def test_explicit_literal_equal_to_default_stays(tmp_path):
    src = _MAIN.format(cls="OptLit", body="static function main():Void { Sys.println(play(null, null, false, 0.0)); Sys.println(mid(1, 5, 7)); }")
    hl = _compile(tmp_path, "OptLit", src)
    out = _decompile_main(hl, "OptLit")
    # `false`/`0.0`/`5` written explicitly are Ref-wrapped literals, not Null ops:
    # they must not be folded to the defaults or dropped.
    assert "OptLit.play(null, null, false, 0.0)" in out
    assert "OptLit.mid(1, 5, 7)" in out


def test_typed_null_middle_arg(tmp_path):
    src = _MAIN.format(
        cls="OptTyped",
        body="static function main():Void { Sys.println(mid(1, (null : Null<Int>), 7)); Sys.println(mid(1, 9, 7)); }",
    )
    hl = _compile(tmp_path, "OptTyped", src)
    out = _decompile_main(hl, "OptTyped")
    assert "OptTyped.mid(1, (null : Null<Int>), 7)" in out
    assert "OptTyped.mid(1, 9, 7)" in out
    # The typed null must not collapse to the `b = 5` default.
    assert "OptTyped.mid(1, 5, 7)" not in out


def test_typed_null_middle_among_trailing_omissions(tmp_path):
    src = _MAIN.format(
        cls="OptMix",
        body="static function main():Void { Sys.println(play(null, null, (null : Null<Bool>))); }",
    )
    # holdCond is Null<Bool>-typed? No — keep play's signature; use a dedicated callee.
    src = src.replace(
        "holdCond:(Int)->Bool",
        "holdCond:Null<Bool>",
    )
    hl = _compile(tmp_path, "OptMix", src)
    out = _decompile_main(hl, "OptMix")
    assert "(null : Null<Bool>)" in out
    # The typed null is explicit; the two trailing defaults were omitted.
    assert "OptMix.play(null, null, (null : Null<Bool>))" in out


def test_constructor_typed_null(tmp_path):
    # `(null : Null<Bool>)` binds the basic `lighted` parameter, skipping its
    # `false` default; a `Null<String>` parameter would erase to the same bare
    # `Null` op as an omission, so the typed spelling only shows for basics.
    source = """
class OptCtor {
    static function main():Void {
        var a = new Chain(null, "seg", (null : Null<Bool>));
        var b = new Chain(null, "seg");
        Sys.println(a.name + b.name);
    }
}
class Chain {
    public var name:String;
    public var lighted:Bool = false;
    public var tag:Int = 3;
    public function new(lib:Null<String>, name:String, lighted:Bool = false, tag:Int = 3) {
        this.name = name; this.lighted = lighted; this.tag = tag;
    }
}
"""
    hl = _compile(tmp_path, "OptCtor", source)
    out = _decompile_main(hl, "OptCtor")
    assert "new Chain(null, \"seg\", (null : Null<Bool>))" in out
    assert "new Chain(null, \"seg\")" in out


def test_generic_class_param_signature(tmp_path):
    """`f<T:Base>(c:Class<T>):T` erased to `(Class):Base` is recovered from call
    sites: a `Class<Sub>` argument plus an `UnsafeCast` of the result to `Sub`."""
    source = """
class GBase {}
class GSub extends GBase {}
class GLoader {
    public function new() {}
    public function load<T:GBase>(path:String, c:Class<T>):T { return null; }
}
class GMain {
    static function main():Void {
        var l = new GLoader();
        var r:GSub = cast l.load("x", GSub);
        Sys.println(r);
    }
}
"""
    hl = _compile(tmp_path, "GMain", source)
    code = Bytecode.from_path(str(hl))
    out_loader = _decompile_main(hl, "GLoader")
    assert "load<T:GBase>(path: String, c: Class<T>): T" in out_loader
    # The caller's decompiled call recompiles to the same UnsafeCast.
    prefix = _haxe()
    assert prefix is not None
    src = tmp_path / "gout"
    src.mkdir(exist_ok=True)
    (src / "GMain.hx").write_text(_decompile_main(hl, "GMain"))
    (src / "GLoader.hx").write_text(out_loader)
    for extra in ("GBase", "GSub"):
        (src / f"{extra}.hx").write_text(_decompile_main(hl, extra))
    result = subprocess.run(
        [*prefix, "-hl", str(src / "out.hl"), "-main", "GMain", "-cp", str(src), "-dce", "no"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    recompiled = Bytecode.from_path(str(src / "out.hl"))
    before = _func_ops(code, "GMain.main")
    after = _func_ops(recompiled, "GMain.main")
    assert before == after
    assert "UnsafeCast" in before


def test_call_ops_roundtrip(tmp_path):
    """The emitted calls recompile to the same opcodes for the covered cases."""
    src = _MAIN.format(
        cls="OptRT",
        body=(
            "static function main():Void { "
            "Sys.println(play(null, null)); "
            "Sys.println(play(null, null, true)); "
            "Sys.println(play(null, null, true, 1.5)); "
            "Sys.println(mid(1, (null : Null<Int>), 7)); "
            "Sys.println(mid(1, 9, 7)); }"
        ),
    )
    hl = _compile(tmp_path, "OptRT", src)
    orig = Bytecode.from_path(str(hl))
    out = _decompile_main(hl, "OptRT")
    recompiled = _recompile(tmp_path, "OptRT", out)
    for suffix in ("OptRT.main", "OptRT.play", "OptRT.mid"):
        before = _func_ops(orig, suffix)
        after = _func_ops(recompiled, suffix)
        assert before is not None and after is not None, suffix
        assert before == after, f"{suffix}:\norig {before}\nreco {after}"


_ENUM_MAIN = """
enum EDir {{
    Up;
    Down;
    Left;
}}
class {cls} {{
    public function new() {{}}
    public function pick(pos:EDir = EDir.Down, s:String = "hi", n:Int = 3):String {{
        return Std.string(pos) + s + Std.string(n);
    }}
    {body}
}}
"""


def test_enum_default_signature_and_calls(tmp_path):
    """`pos:EDir = EDir.Down` lowers to a GetGlobal+Mov prologue; the signature
    must render the enum constant default and calls may omit or pass null."""
    src = _ENUM_MAIN.format(
        cls="OptEnum",
        body="public static function main():Void { var o = new OptEnum(); Sys.println(o.pick()); Sys.println(o.pick(EDir.Up)); Sys.println(o.pick(null)); }",
    )
    hl = _compile(tmp_path, "OptEnum", src)
    out = _decompile_main(hl, "OptEnum")
    assert "pos: EDir = EDir.Down" in out
    assert "s: String = \"hi\"" in out
    assert "n: Int = 3" in out
    # The prologue guard must be gone from the body.
    assert "if (pos == null)" not in out
    # Calls: omitted trailing defaults drop; explicit `null` for the enum drops too.
    assert "pick()" in out
    assert "pick(EDir.Up)" in out


def test_enum_default_call_ops_roundtrip(tmp_path):
    """Recompiled callee keeps the GetGlobal prologue ops; call sites keep the
    omitted-arg `Null` ops."""
    src = _ENUM_MAIN.format(
        cls="OptEnumRT",
        body="public static function main():Void { var o = new OptEnumRT(); Sys.println(o.pick()); Sys.println(o.pick(EDir.Up, \"x\", 9)); }",
    )
    hl = _compile(tmp_path, "OptEnumRT", src)
    orig = Bytecode.from_path(str(hl))
    out = _decompile_main(hl, "OptEnumRT")
    recompiled = _recompile(tmp_path, "OptEnumRT", out)
    for suffix in ("OptEnumRT.pick", "OptEnumRT.main"):
        before = _func_ops(orig, suffix)
        after = _func_ops(recompiled, suffix)
        assert before is not None and after is not None, suffix
        assert before == after, f"{suffix}:\norig {before}\nreco {after}"
