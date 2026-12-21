"""Expression-shape regressions: increments, bool-phi chains, float negation, compound assign."""

import shutil
import subprocess
from pathlib import Path
from typing import Tuple

import pytest

from crashlink import Bytecode, project
from crashlink.equivalence import signature
from crashtest.behavior import resolve_hl_runtime


@pytest.fixture(autouse=True)
def _tools() -> None:
    if not shutil.which("haxe") or resolve_hl_runtime() is None:
        pytest.skip("project round trips require Haxe and HashLink")


def _roundtrip(tmp_path: Path, source: str) -> Tuple[str, Bytecode, Bytecode]:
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
    return files["src/Main.hx"], Bytecode.from_path(str(target)), Bytecode.from_path(str(folder / "out.hl"))


def _function(code: Bytecode, name: str):  # type: ignore[no-untyped-def]
    return next(f for f in code.functions if code.full_func_name(f) == name)


def _equivalent(original: Bytecode, recompiled: Bytecode, name: str) -> None:
    assert signature(original, _function(original, name)).matches(
        signature(recompiled, _function(recompiled, name))
    )


def test_field_pre_and_post_increment_used_as_values(tmp_path: Path) -> None:
    source = """
class Counter {
    public var n:Int = 0;
    public function new() { n = 0; }
    public function pre():Int { return ++this.n; }
    public function post():Int { return this.n++; }
    public function postExpr():Int { return this.n++ + 5; }
    public function both():Int { var y = this.n++; return y * 10 + this.n; }
}
class Main {
    static function main() {
        var c = new Counter();
        Sys.println(c.pre() * 1000 + c.post() * 100 + c.postExpr() * 10 + c.both());
    }
}
"""
    text, original, recompiled = _roundtrip(tmp_path, source)
    # The Incr/Decr lowering must render as increments, not `n = n + 1` temps.
    assert "++this.n" in text
    assert "this.n++" in text
    assert "this.n = this.n + 1" not in text
    _equivalent(original, recompiled, "Counter.pre")
    _equivalent(original, recompiled, "Counter.post")
    _equivalent(original, recompiled, "Counter.postExpr")
    _equivalent(original, recompiled, "Counter.both")


def test_static_field_pre_increment_inside_expression(tmp_path: Path) -> None:
    source = """
class Serial {
    public static var uid:Int = 0;
    public static function tag(seq:Int):Int { return (seq << 24) | (++Serial.uid); }
    public static function bump():Int { var t = ++Serial.uid; return t + Serial.uid; }
}
class Main {
    static function main() {
        Sys.println(Serial.tag(3));
        Sys.println(Serial.bump());
    }
}
"""
    text, original, recompiled = _roundtrip(tmp_path, source)
    assert "++Serial.uid" in text
    assert "Serial.uid = Serial.uid + 1" not in text
    _equivalent(original, recompiled, "$Serial.tag")
    _equivalent(original, recompiled, "$Serial.bump")


def test_bool_or_chain_with_array_tail_returns_expression(tmp_path: Path) -> None:
    # `return x < 0 || ... || c[i] & 1 != 0` lowers the last operand's array read
    # into a temp on the in-bounds arm; the decompiler must rebuild the `||` chain
    # rather than leaving `var t = c[i]` plus a separate `t & 1 != 0` return.
    source = """
class Main {
    public static function chain(x:Int, y:Int, w:Int, h:Int, c:Array<Int>):Bool {
        return x < 0 || x >= w || y < 0 || y >= h || c[x + y * w] & 1 != 0;
    }
    public static function guard(x:Int, y:Int, w:Int, h:Int, c:Array<Int>):Bool {
        if (x < 0 || x >= w || y < 0 || y >= h || c[x + y * w] & 1 != 0) return true;
        return false;
    }
    static function main() {
        var c = [1, 2, 3, 4];
        Sys.println(chain(1, 1, 2, 2, c));
        Sys.println(guard(1, 1, 2, 2, c));
        Sys.println(chain(-1, 0, 2, 2, c));
    }
}
"""
    text, original, recompiled = _roundtrip(tmp_path, source)
    assert "x < 0 || x >= w || y < 0 || y >= h || c[x + y * w] & 1 != 0" in text
    _equivalent(original, recompiled, "$Main.chain")
    _equivalent(original, recompiled, "$Main.guard")


def test_float_negated_comparison_keeps_negation(tmp_path: Path) -> None:
    # `!(a < b)` on floats is not `a >= b` (NaN); the decompiler must keep the
    # negated form so the recompile emits JNotLt-family jumps, not JGte.
    source = """
class Main {
    public static function ready(now:Float, frames:Float):Bool { return !(now < frames); }
    public static function cool(now:Float, frames:Float):Bool {
        if (now < frames || !false) return true;
        return false;
    }
    static function main() {
        Sys.println(ready(0.5, 1.5));
        Sys.println(ready(Math.NaN, 1.0));
        Sys.println(cool(0.5, 1.5));
    }
}
"""
    text, original, recompiled = _roundtrip(tmp_path, source)
    assert "!(now < frames)" in text
    _equivalent(original, recompiled, "$Main.ready")
    _equivalent(original, recompiled, "$Main.cool")


def test_compound_assign_on_field(tmp_path: Path) -> None:
    source = """
class Acc {
    public var total:Int = 0;
    public var mask:Int = 0;
    public function new() { total = 0; mask = 0; }
    public function add(e:Int):Int { this.total += e; return this.total; }
    public function orInto(e:Int):Int { this.mask = this.mask | e; return this.mask; }
    public function bumpTwice():Int { this.total++; return this.total; }
}
class Main {
    static function main() {
        var a = new Acc();
        Sys.println(a.add(3) * 100 + a.orInto(6) * 10 + a.bumpTwice());
    }
}
"""
    text, original, recompiled = _roundtrip(tmp_path, source)
    assert "this.total += e" in text
    _equivalent(original, recompiled, "Acc.add")
    _equivalent(original, recompiled, "Acc.orInto")
    _equivalent(original, recompiled, "Acc.bumpTwice")


def test_abs_diff_idiom_keeps_int_temp(tmp_path: Path) -> None:
    # `v = a - b; if (v < 0) v = -v` stays an Int temp widened once at the use.
    source = """
class Main {
    public static function dist(a:Int, b:Int):Float {
        var v:Int = a - b;
        if (v < 0) v = -v;
        return v;
    }
    public static function distFloor(a:Int, b:Int):Float {
        var v:Int = a - b;
        if (v < 0) v = -v;
        return Math.floor(v * 1.5);
    }
    static function main() {
        Sys.println(dist(3, 7));
        Sys.println(distFloor(3, 7));
    }
}
"""
    text, original, recompiled = _roundtrip(tmp_path, source)
    _equivalent(original, recompiled, "$Main.dist")
    _equivalent(original, recompiled, "$Main.distFloor")


def test_array_read_modify_write_stays_equivalent(tmp_path: Path) -> None:
    source = """
class Main {
    public static function bump(a:Array<Int>, i:Int, e:Int):Int {
        a[i] = a[i] | e;
        return a[i];
    }
    static function main() {
        var a = [1, 2, 3];
        Sys.println(Main.bump(a, 1, 6));
        Sys.println(a[1]);
    }
}
"""
    text, original, recompiled = _roundtrip(tmp_path, source)
    _equivalent(original, recompiled, "$Main.bump")
