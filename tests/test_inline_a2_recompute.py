"""IRRecomputeUseFolder: a recomputed pure expression folds back to the temp
that already holds it (the `a - b < 0 ? -v : v` abs idiom), but never across a
reassignment of the temp or of anything the expression reads."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from crashlink import Bytecode
from crashlink.core import Function
from crashlink.decomp import IRFunction
from crashlink.pseudo import pseudo

HAXE = os.environ.get("HAXE", "haxe")


def _haxe_available() -> bool:
    return shutil.which(HAXE) is not None


ABS_SRC = """
class AbsA2 {
    public static function floorAbs(a:Int, b:Int):Float {
        var v:Int = a - b;
        var m:Int = (a - b < 0 ? -v : v);
        return Math.floor(m);
    }
    // Negative: `v` is reassigned before the recompute, so `a - b` there is a
    // different value and must stay expanded.
    public static function reassigned(a:Int, b:Int):Float {
        var v:Int = a - b;
        v = v + 1;
        var m:Int = (a - b < 0 ? -v : v);
        return Math.floor(m);
    }
    // Negative: a free variable of the expression changes between def and use.
    public static function operandChanged(a:Int, b:Int):Float {
        var v:Int = a - b;
        b = b + 1;
        var m:Int = (a - b < 0 ? -v : v);
        return Math.floor(m);
    }
    public static function main() {
        Sys.println(floorAbs(3, 5));
        Sys.println(reassigned(3, 5));
        Sys.println(operandChanged(3, 5));
    }
}
"""


@unittest.skipUnless(_haxe_available(), "haxe not available")
class TestRecomputeUseFolder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="abs_a2_")
        src = Path(cls.tmp) / "AbsA2.hx"
        src.write_text(ABS_SRC)
        hl = Path(cls.tmp) / "abs_a2.hl"
        env = dict(os.environ)
        haxe_home = os.environ.get("HAXE_HOME")
        if haxe_home:
            env["HAXE_STD_PATH"] = os.path.join(haxe_home, "std")
            env["PATH"] = os.path.join(haxe_home, env.get("PATH", ""))
        r = subprocess.run(
            [HAXE, "-hl", str(hl), "-main", "AbsA2", "-cp", cls.tmp, "-dce", "no"],
            capture_output=True,
            text=True,
            env=env,
        )
        assert r.returncode == 0 and hl.exists(), r.stderr
        cls.code = Bytecode.from_path(str(hl))
        cls.src = {
            name: pseudo(IRFunction(cls.code, f))
            for f in cls.code.functions
            if isinstance(f, Function)
            and (name := cls.code.full_func_name(f))
            in {"$AbsA2.floorAbs", "$AbsA2.reassigned", "$AbsA2.operandChanged"}
        }

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _body(self, name: str) -> str:
        text = self.src[name]
        # strip the class wrapper: everything between the first '{' and last '}'
        return text[text.index("{") + 1 : text.rindex("}")]

    def test_abs_recompute_folds(self):
        body = self._body("$AbsA2.floorAbs")
        self.assertIn("(v < 0 ? -v : v)", body)
        self.assertNotIn("a - b < 0", body)

    def test_reassigned_temp_does_not_fold(self):
        body = self._body("$AbsA2.reassigned")
        self.assertIn("a - b < 0", body)

    def test_changed_operand_does_not_fold(self):
        body = self._body("$AbsA2.operandChanged")
        self.assertIn("a - b < 0", body)


CLAMP_SRC = """
class InlineReturn {
    // Multi-statement inline body ending in `return x`: the copy's terminal
    // `return` must survive recovery as `return clamp(v)`, not a bare call.
    public static inline function clamp(v:Float):Float {
        var x:Float;
        x = v < 0 ? 0. : (v > 1 ? 1. : v);
        return x;
    }
    public static function h(v:Float):Float { return clamp(v); }
    public static function main() { Sys.println(h(0.5) + h(3)); }
}
"""


@unittest.skipUnless(_haxe_available(), "haxe not available")
class TestInlineReturnRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="inline_return_")
        src = Path(cls.tmp) / "InlineReturn.hx"
        src.write_text(CLAMP_SRC)
        hl = Path(cls.tmp) / "inline_return.hl"
        env = dict(os.environ)
        haxe_home = os.environ.get("HAXE_HOME")
        if haxe_home:
            env["HAXE_STD_PATH"] = os.path.join(haxe_home, "std")
            env["PATH"] = os.path.join(haxe_home, env.get("PATH", ""))
        r = subprocess.run(
            [HAXE, "-hl", str(hl), "-main", "InlineReturn", "-cp", cls.tmp, "-dce", "no"],
            capture_output=True,
            text=True,
            env=env,
        )
        assert r.returncode == 0 and hl.exists(), r.stderr
        cls.code = Bytecode.from_path(str(hl))
        cls.src = {
            name: pseudo(IRFunction(cls.code, f))
            for f in cls.code.functions
            if isinstance(f, Function) and (name := cls.code.full_func_name(f)) == "$InlineReturn.h"
        }

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_inlined_body_return_is_preserved(self):
        body = self.src["$InlineReturn.h"]
        self.assertIn("return InlineReturn.clamp(v)", body)
        self.assertNotIn("        InlineReturn.clamp(v);", body)


if __name__ == "__main__":
    unittest.main()
