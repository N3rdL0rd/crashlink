"""Closures the compiler adapts or captures must decompile into source that compiles and behaves the same."""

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
    return result.stdout


def roundtrip(tmp_path: Path, source: str) -> Tuple[Dict[str, str], str, str]:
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


def test_function_assigned_to_an_optional_function_type(tmp_path: Path) -> None:
    # HL passes an optional basic argument through a function type as an hl.Ref, so the
    # compiler wraps the function in a helper that unboxes it; source never wrote the helper.
    source = """
class Main {
    static var f:?Int->Int;
    static var g:?Int->String->Int;
    static function main() {
        f = function(?a:Int) return a == null ? -1 : a;
        Sys.println(f());
        Sys.println(f(5));
        g = (?a:Int = 1, b:String) -> a + b.length;
        Sys.println(g("--"));
        Sys.println(g(4, "--"));
    }
}
"""
    files, expected, actual = roundtrip(tmp_path, source)
    assert ".bind(" not in files["src/Main.hx"]
    assert actual == expected


def test_closure_capturing_a_closure_context_built_after_other_work(tmp_path: Path) -> None:
    # The capture context is allocated and then filled; the value of one field comes from a
    # switch over the outer context, which sits between the allocation and the stores.
    source = """
class Main {
    static function nested(a:Int):Int->(Int->String) {
        return (b:Int) -> {
            return (c:Int) -> "" + a + b + c;
        }
    }
    static function main() {
        var n = nested(1);
        Sys.println(n(2)(3));
    }
}
"""
    files, expected, actual = roundtrip(tmp_path, source)
    assert actual == expected


def test_nullable_passed_to_an_optional_basic_parameter(tmp_path: Path) -> None:
    # `get(inull)` compiles to `r = inull == null ? null : new hl.Ref(inull)` then `get(r)`.
    source = """
class Main {
    var inull:Null<Int> = null;
    var five:Null<Int> = 5;
    function new() {}
    function get(a = 2, b = 4.25) return a + "/" + b;
    function run() {
        Sys.println(get(inull));
        Sys.println(get(five));
        Sys.println(get(five, five));
    }
    static function main() new Main().run();
}
"""
    files, expected, actual = roundtrip(tmp_path, source)
    assert actual == expected


def test_dynamic_catch_variable_keeps_its_type(tmp_path: Path) -> None:
    # `catch (e)` is `catch (e:haxe.Exception)`, so a Dynamic catch must be written out.
    source = """
class Main {
    static function main() {
        try {
            throw 123;
        } catch (e:Dynamic) {
            var n:Int = e;
            Sys.println(n + 1);
        }
        try {
            throw "x";
        } catch (e:Dynamic) {
            Sys.println(Std.string(e) + "!");
        }
    }
}
"""
    files, expected, actual = roundtrip(tmp_path, source)
    assert "catch (" in files["src/Main.hx"] and ":Dynamic)" in files["src/Main.hx"]
    assert actual == expected


def test_exception_stack_and_thrown_wrapper(tmp_path: Path) -> None:
    # `stack` is a CallStack (an abstract over an array) and `Exception.thrown` returns Any.
    source = """
import haxe.CallStack;
class Main {
    static function stacks():Array<CallStack> {
        var result:Array<CallStack> = [];
        result.push(new haxe.Exception("a").stack);
        result.push(@:privateAccess (haxe.Exception.thrown("b"):haxe.Exception).stack);
        return result;
    }
    static function main() Sys.println(stacks().length);
}
"""
    files, expected, actual = roundtrip(tmp_path, source)
    assert actual == expected


def test_catch_of_an_interface_keeps_its_type(tmp_path: Path) -> None:
    # The interface is caught by its class object; losing it makes a later `catch (e:Dynamic)` unreachable.
    source = """
interface Marker {}
class Main {
    static function main() {
        var i = try {
            throw (null : Marker);
        } catch (s:Marker) {
            1;
        } catch (e:Dynamic) {
            2;
        }
        Sys.println(i);
    }
}
"""
    files, expected, actual = roundtrip(tmp_path, source)
    assert "catch (e:Marker)" in files["src/Main.hx"]
    assert "catch (e:Dynamic)" in files["src/Main.hx"]
    assert actual == expected


def test_multi_statement_lambda_over_this_stays_a_lambda(tmp_path: Path) -> None:
    # A lambda that closes over `this` reaches a lifted helper as its first argument; written back
    # as a lambda it keeps the same environment instead of becoming a `.bind` of a static helper.
    source = """
class Main {
    var my:Int;
    var cb:Int->Void;
    function new() {}
    function run() {
        cb = n -> switch n {
            case 1: my = 2;
            case _: my = 3;
        };
        cb(12);
        Sys.println(my);
    }
    static function main() new Main().run();
}
"""
    files, expected, actual = roundtrip(tmp_path, source)
    assert ".bind(" not in files["src/Main.hx"]
    assert "__anon" not in files["src/Main.hx"]
    assert actual == expected


def test_nested_lambdas_sharing_the_outer_context_render_as_lambdas(tmp_path: Path) -> None:
    # Two lambdas inside a capturing lambda share the outer capture context object
    # itself as their environment; that aliasing is the outer lambda's captures, so
    # neither the outer nor the inner lambdas need a synthetic context enum or `.bind`.
    source = """
class Main {
    static function main() {
        var x = 1;
        var outer = function() {
            var f = function() { return x + 1; };
            var g = function() { return x + 2; };
            return f() + g();
        };
        Sys.println(outer());
    }
}
"""
    files, expected, actual = roundtrip(tmp_path, source)
    assert "__ClosureCtx" not in files["src/Main.hx"]
    assert ".bind(" not in files["src/Main.hx"]
    assert "() -> x + 1" in files["src/Main.hx"]
    assert "() -> x + 2" in files["src/Main.hx"]
    assert actual == expected


def test_capture_written_after_the_closure_keeps_its_binding(tmp_path: Path) -> None:
    # The captured variable is rewritten after the closure is made but before it runs:
    # a lambda over the variable would be correct here only because Haxe boxes it, while
    # the context the compiler built holds the old value -- so the binding must not be
    # flattened into a plain capture of the value at creation time.
    source = """
class Main {
    static function main() {
        var x = 1;
        var f = function() { return x; };
        x = 2;
        Sys.println(f());
    }
}
"""
    files, expected, actual = roundtrip(tmp_path, source)
    assert actual == expected


def test_void_callbacks_render_as_block_lambdas(tmp_path: Path) -> None:
    # A Void callback whose body is one call returning a value (`log.push`): written as an
    # arrow it would be typed by that value and re-wrapped when converted to the Void
    # callback type, so the discarded value belongs in a block body. A callback that
    # does return its body's value keeps the arrow form.
    source = """
class Main {
    static var log:Array<Int> = [];
    static function main() {
        var d:Dynamic = {};
        d.onTick = function(v:Int) { log.push(v + 100); };
        var h = new H();
        h.onDone = function(v:Int) { log.push(v + 200); };
        var add = (v:Int) -> v + 1;
        d.onTick(3);
        h.onDone(4);
        Sys.println(log[0]); Sys.println(log[1]);
        Sys.println(add(4));
    }
}
class H { public var onDone:Int->Void; public function new() {} }
"""
    files, expected, actual = roundtrip(tmp_path, source)
    text = files["src/Main.hx"]
    assert 'd.onTick = (v) -> { Main.log.push(v + 100); };' in text
    assert 'h.onDone = (v) -> { Main.log.push(v + 200); };' in text
    assert "(v) -> v + 1" in text
    assert actual == expected


def test_closure_that_only_throws_keeps_its_void_type(tmp_path: Path) -> None:
    # `() -> throw x` would be typed as returning Dynamic, which a Void function value can't be cast from.
    source = """
class Main {
    static function wrap(f:Void->Void):Void->Void {
        return function() {
            f();
            f = () -> throw "twice";
        };
    }
    static function main() {
        var g = wrap(() -> Sys.println("once"));
        g();
        try g() catch (e:Dynamic) Sys.println(e);
    }
}
"""
    files, expected, actual = roundtrip(tmp_path, source)
    assert actual == expected
