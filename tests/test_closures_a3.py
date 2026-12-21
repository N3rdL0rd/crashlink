"""A3 closure-emission cases: captures settled before the context build, and the
Tweenie Dynamic-adapter locals folded back into inline lambdas."""

import shutil
import subprocess
from pathlib import Path
from typing import Dict, Tuple

import pytest

from crashlink import Bytecode, project
from crashtest.behavior import resolve_hl_runtime
from .test_closures_corpus import roundtrip


@pytest.fixture(autouse=True)
def _tools() -> None:
    if not shutil.which("haxe") or resolve_hl_runtime() is None:
        pytest.skip("project round trips require Haxe and HashLink")


def _run(program: Path) -> str:
    runtime = resolve_hl_runtime()
    assert runtime is not None
    result = subprocess.run([runtime, str(program)], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    # Some HashLink builds print `[hlmod]` banners/timings to stdout.
    return "\n".join(l for l in result.stdout.splitlines() if not l.startswith("[hlmod]"))


def _roundtrip(tmp_path: Path, source: str) -> Tuple[Dict[str, str], str, str]:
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
    return files, _run(target), _run(folder / "out.hl")


def test_captures_written_inside_earlier_switch_arms_stay_flat(tmp_path: Path) -> None:
    # `sb` is written by every arm of a switch that sits before the closure's
    # capture context is built; those writes complete before the context, so the
    # lambda reads the same value the context would have held.
    source = """
class Fx {
    public var a:Int = 1;
    public var b:Int = 2;
    public var c:Int = 3;
    public var d:Int = 4;
    public function new() {}
    public function log(x:Int):Void { }
}
class Main {
    static var out:Array<Int> = [];
    public var fx:Fx;
    function new() { fx = new Fx(); }
    function initGfx(n:Int) {
        var sb:Int = 0;
        var i:Int = 0;
        while (i < n) {
            switch (i % 4) {
                case 0: this.fx.log(0); sb = this.fx.a;
                case 1: this.fx.log(1); sb = this.fx.b;
                case 2: this.fx.log(2); sb = this.fx.c;
                default: this.fx.log(3); sb = this.fx.d;
            }
            var f = () -> sb + i;
            out.push(f());
            i++;
        }
    }
    static function main() {
        var m = new Main();
        m.initGfx(4);
        for (s in out) Sys.println(s);
    }
}
"""
    files, expected, actual = _roundtrip(tmp_path, source)
    text = files["src/Main.hx"]
    assert "__ClosureCtx" not in text
    assert ".bind(" not in text
    assert actual == expected


def test_captures_written_inside_earlier_branches_stay_flat(tmp_path: Path) -> None:
    # The same settling rule for writes inside the arms of a conditional that
    # completes before the capture context is built.
    source = """
class Fx {
    public var a:Int = 1;
    public var b:Int = 2;
    public function new() {}
    public function log(x:Int):Void { }
}
class Main {
    static var out:Array<Int> = [];
    public var fx:Fx;
    function new() { fx = new Fx(); }
    function pick(flag:Bool, i:Int):Int {
        var sb:Int = 0;
        if (flag) {
            this.fx.log(1);
            sb = this.fx.a + i;
        } else {
            this.fx.log(2);
            sb = this.fx.b + i;
        }
        var f = () -> sb * 2;
        out.push(f());
        return sb;
    }
    static function main() {
        var m = new Main();
        var n:Int = Std.int(Std.parseFloat(Sys.args()[0]));
        var i:Int = 0;
        while (i < n) {
            m.pick(i % 2 == 0, i);
            i++;
        }
        for (s in out) Sys.println(s);
    }
}
"""
    files, expected, actual = _roundtrip(tmp_path, source)
    text = files["src/Main.hx"]
    assert "__ClosureCtx" not in text
    assert ".bind(" not in text
    assert actual == expected


def test_capture_written_after_the_context_keeps_working(tmp_path: Path) -> None:
    # A capture written by a statement that can still run after the closure is
    # made must not be flattened into a lambda that reads the variable live: the
    # context the compiler built holds the value at creation time. Whatever form
    # the decompiler picks, the recompiled program must behave identically.
    source = """
class Main {
    static function pick(i:Int):Int {
        switch (i % 4) {
            case 0: return 10;
            case 1: return 20;
            case 2: return 30;
            default: return 40;
        }
        return 0;
    }
    static function main() {
        var sb:Int = 0;
        var n:Int = Std.int(Std.parseFloat(Sys.args()[0]));
        var i:Int = 0;
        var f:(Void->Int) = null;
        while (i < n) {
            sb = pick(i);
            f = () -> sb;
            sb = sb + 1;
            Sys.println(f());
            i++;
        }
    }
}
"""
    files, expected, actual = _roundtrip(tmp_path, source)
    assert actual == expected


def test_dynamic_closure_adapters_fold_into_inline_functions(tmp_path: Path) -> None:
    # `function(): Dynamic` / `function(Dynamic): Void` passed where a basic-typed
    # function is expected arrive as a Dynamic closure plus a null-guarded adapter
    # local each; the decompiler must fold them back so recompilation emits the
    # same adapter pair, not a bare basic-typed closure.
    source = """
class Tweenie {
    public function new() {}
    public static function create_(tw:Tweenie, g:(Void->Float), s:((Float)->Void), ease:Int, from:Float, to:Float):Void {}
    public static function terminate_(tw:Tweenie, g:(Void->Float), s:((Float)->Void)):Void {}
}
class Main {
    public var alpha:Float = 0;
    public var tw:Tweenie;
    function new() { tw = new Tweenie(); }
    function test():Void {
        Tweenie.create_(this.tw, function(): Dynamic { return this.alpha; }, function(_setV: Dynamic): Void { this.alpha = cast(_setV, Float); }, 0, 0.0, 1.0);
    }
    static function main() { var m = new Main(); m.test(); }
}
"""
    files, expected, actual = _roundtrip(tmp_path, source)
    text = files["src/Main.hx"]
    assert "Void -> Dynamic" not in text
    assert "function(): Dynamic" in text
    assert "function(_setV: Dynamic)" in text
    assert actual == expected


def test_capture_of_the_loop_element_itself_stays_a_lambda(tmp_path: Path) -> None:
    # The for-each element is bound before every iteration's body, so a closure
    # made in the body captures that iteration's value exactly as the context
    # the compiler built would; the lambda form recompiles to the same context.
    source = """
class Main {
    static function main() {
        var n:Int = Std.int(Std.parseFloat(Sys.args()[0]));
        var arr = [for (i in 0...n) i * 10];
        var fs:Array<Void->Int> = [];
        for (e in arr) {
            fs.push(() -> e * 2);
        }
        for (f in fs) Sys.println(f());
    }
}
"""
    files, expected, actual = _roundtrip(tmp_path, source)
    text = files["src/Main.hx"]
    assert "__ClosureCtx" not in text
    assert ".bind(" not in text
    assert "() -> e * 2" in text
    assert actual == expected
