"""Regression tests for decompiler miscompiles found by the idiom corpus.

Each toy is compiled with Haxe for HashLink, decompiled through the project
exporter, recompiled and run under the real HashLink runtime; the stdout of
the original and the recompiled program must match. Everything skips cleanly
when haxe or the runtime is unavailable.
"""

import os
from pathlib import Path

import pytest

from crashlink import project
from crashlink.core import Bytecode
from crashtest.behavior import compare_programs, resolve_hl_runtime
from crashtest.idioms import Idiom, _compile_source, _rebuild_project, resolve_haxe


def _tool():
    if not resolve_hl_runtime():
        pytest.skip("no HashLink runtime found")
    tool = resolve_haxe(os.environ.get("CRASHTEST_HAXE"))
    if tool is None:
        pytest.skip("no haxe compiler found")
    return tool


def _roundtrip(source: str, class_name: str, tmp_path: Path):
    """compile -> export -> rebuild -> compare runtime behaviour."""
    tool = _tool()
    work = tmp_path / class_name
    work.mkdir(parents=True, exist_ok=True)
    src_dir = work / "src"
    src_dir.mkdir(exist_ok=True)
    src = src_dir / f"{class_name}.hx"
    src.write_text(source, encoding="utf-8")
    idiom = Idiom(src.name, src, "", class_name, class_name)
    orig_hl = work / "orig.hl"
    ok, err = _compile_source(tool, idiom, orig_hl, src_dir)
    assert ok, f"haxe compile failed: {err}"

    code = Bytecode.from_path(str(orig_hl))
    haxe_version = (4, 0) if tool.haxe_version < (4, 2) else (4, 3) if tool.haxe_version >= (4, 3) else (4, 2)
    files = project.export(code, haxe_version=haxe_version)
    proj = work / "project"
    project.write(str(proj), files)
    ok, err = _rebuild_project(tool, proj)
    if not ok:
        pytest.fail(f"recompiled project failed to build: {err}")
    recomp_hl = proj / "out.hl"
    comp = compare_programs(orig_hl, recomp_hl, class_name, timeout=10.0)
    assert comp.passed, (
        f"behavior differs: {comp.error}\norig: {comp.original.stdout!r}\nrecomp: {comp.recompiled.stdout!r}"
    )


# --- bug 1: temp register feeding two reads (println arg + Incr source) ---

RMW_SRC = """
class RmwStructField {
    static function main() {
        var p = { v: 5 };
        p.v = p.v + 10;
        Sys.println(p.v);
        p.v += 1;
        Sys.println(p.v);
    }
}
"""


def test_rmw_struct_field(tmp_path):
    _roundtrip(RMW_SRC, "RmwStructField", tmp_path)


def test_rmw_temp_two_reads_then_increment(tmp_path):
    _roundtrip(
        """
class RmwTwoReads {
    static function main() {
        var a = 3;
        var t = a * 7;
        Sys.println(t);
        Sys.println(t + 1);
        t += 4;
        Sys.println(t);
    }
}
""",
        "RmwTwoReads",
        tmp_path,
    )


def test_rmw_temp_mutated_after(tmp_path):
    _roundtrip(
        """
class RmwMutated {
    static function main() {
        var a = 2;
        var t = a + 8;
        Sys.println(t);
        t = t * 3;
        Sys.println(t);
    }
}
""",
        "RmwMutated",
        tmp_path,
    )


def test_rmw_temp_in_loop(tmp_path):
    _roundtrip(
        """
class RmwLoop {
    static function main() {
        for (i in 0...4) {
            var t = i * 5;
            Sys.println(t);
            Sys.println(t + i);
            t += 1;
            Sys.println(t);
        }
    }
}
""",
        "RmwLoop",
        tmp_path,
    )


def test_adapted_closure_identity_survives_two_argument_uses(tmp_path):
    _roundtrip(
        """
class SharedAdapter {
    var value:Float = 3.0;
    function new() {}
    static function compare(a:Void->Float, b:Void->Float) {
        Sys.println(a == b);
        Sys.println(a() + b());
    }
    function check() {
        var read:Void->Float = function():Dynamic { return this.value; };
        compare(read, read);
    }
    static function main() { new SharedAdapter().check(); }
}
""",
        "SharedAdapter",
        tmp_path,
    )


# --- bug 2: switch inside a loop whose arms leave the loop ---

SWITCH_LOOP_SRC = """
class SwitchInLoop {
    static function main() {
        for (i in 0...6) {
            switch (i % 3) {
                case 0: continue;
                case 1: Sys.println("one" + i); break;
                default: Sys.println("two" + i); break;
            }
        }
    }
}
"""


def test_switch_in_loop(tmp_path):
    _roundtrip(SWITCH_LOOP_SRC, "SwitchInLoop", tmp_path)


def test_switch_in_loop_while(tmp_path):
    _roundtrip(
        """
class SwitchWhileLoop {
    static function main() {
        var i = 0;
        while (i < 6) {
            switch (i % 3) {
                case 0: i += 1; continue;
                case 1: Sys.println("one" + i); i += 1; break;
                default: Sys.println("two" + i); i += 1; break;
            }
        }
    }
}
""",
        "SwitchWhileLoop",
        tmp_path,
    )


def test_switch_in_loop_break(tmp_path):
    _roundtrip(
        """
class SwitchLoopBreak {
    static function main() {
        for (i in 0...6) {
            switch (i % 3) {
                case 0: break;
                case 1: Sys.println("one" + i); break;
                default: Sys.println("two" + i); break;
            }
        }
        Sys.println("after");
    }
}
""",
        "SwitchLoopBreak",
        tmp_path,
    )


def test_switch_in_loop_return(tmp_path):
    _roundtrip(
        """
class SwitchLoopReturn {
    static function main() {
        for (i in 0...6) {
            switch (i % 3) {
                case 0: return;
                case 1: Sys.println("one" + i); break;
                default: Sys.println("two" + i); break;
            }
        }
        Sys.println("done");
    }
}
""",
        "SwitchLoopReturn",
        tmp_path,
    )


def test_switch_in_loop_fallthrough(tmp_path):
    _roundtrip(
        """
class SwitchLoopFallthrough {
    static function main() {
        for (i in 0...6) {
            switch (i % 3) {
                case 0: Sys.println("zero" + i);
                case 1: Sys.println("one" + i); break;
                default: Sys.println("two" + i); break;
            }
        }
    }
}
""",
        "SwitchLoopFallthrough",
        tmp_path,
    )


def test_switch_in_loop_nested(tmp_path):
    _roundtrip(
        """
class SwitchLoopNested {
    static function main() {
        for (i in 0...6) {
            switch (i % 3) {
                case 0:
                    if (i > 2) { Sys.println("big" + i); continue; }
                    Sys.println("small" + i);
                    break;
                case 1: Sys.println("one" + i); break;
                default: Sys.println("two" + i); break;
            }
        }
    }
}
""",
        "SwitchLoopNested",
        tmp_path,
    )


# --- bug 3: switch inside a while whose arms share a post-switch tail ---
# `continue` inside a switch jumps to the loop header, bypassing the latch the
# other arms merge at; the convergence search only inspected the first two
# targets and found nothing, so each fall-through arm lifted the shared tail
# (increment + println) into itself.


def test_switch_in_while_tail(tmp_path):
    _roundtrip(
        """
class SwitchWhileTail {
    static function main() {
        var i = 0;
        var r = 0;
        while (i < 6) {
            switch (i % 3) {
                case 0: r += 1;
                case 1: r += 2;
                default: r += 3;
            }
            i++;
            Sys.println(r);
        }
    }
}
""",
        "SwitchWhileTail",
        tmp_path,
    )


def test_switch_in_while_continue(tmp_path):
    _roundtrip(
        """
class SwitchWhileContinue {
    static function main() {
        var i = 0;
        var r = 0;
        while (i < 9) {
            switch (i % 3) {
                case 0: r += 1; i += 3; continue;
                case 1: r += 2;
                default: r += 3;
            }
            i++;
            Sys.println(i + ":" + r);
        }
    }
}
""",
        "SwitchWhileContinue",
        tmp_path,
    )


def test_switch_in_while_break(tmp_path):
    _roundtrip(
        """
class SwitchWhileBreak {
    static function main() {
        var i = 0;
        var r = 0;
        while (i < 6) {
            switch (i % 3) {
                case 0: if (r > 4) { break; }
                case 1: r += 2;
                default: r += 3;
            }
            i++;
            Sys.println(r);
        }
        Sys.println("end " + r);
    }
}
""",
        "SwitchWhileBreak",
        tmp_path,
    )
