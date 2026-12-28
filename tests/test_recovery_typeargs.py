"""Bytecode-level type recovery: erased array elements, generic parameters and optional parameters.

The Haxe source below is written with single angle brackets (U+2039/U+203A) standing in for
the real ones, swapped in before compiling; the expectations build theirs from LT/GT.
"""

import shutil
import subprocess

import pytest

from crashlink import Bytecode
from crashlink.recovery import typeargs

pytestmark = pytest.mark.skipif(shutil.which("haxe") is None, reason="Haxe compiler not available")

LT = chr(60)
GT = chr(62)

SOURCE = """
enum E { A(x:Int); B; }
typedef Pt = { var x:Int; var y:Int; }
class Base { public function new() {} }
class Sub extends Base { public function new() { super(); } }
class Main {
    public static function readE(a:Array‹E›) { Sys.println(a[0]); }
    public static function readPt(a:Array‹Pt›) { Sys.println(a[0].x); }
    public static function readFun(a:Array‹Int->Int›) { Sys.println(a[0](1)); }
    public static function readNull(a:Array‹Null‹Int››) { Sys.println(a[0]); }
    public static function readDyn(a:Array‹Dynamic›) { Sys.println(a[0]); }
    public static function readInts(a:Array‹Int›) { Sys.println(a[0]); }
    public static function pushOnlyE(a:Array‹E›) { a.push(E.B); }
    public static function popE(a:Array‹E›) { Sys.println(a.pop()); }
    public static function storeOnlyE(a:Array‹E›) { a[0] = E.A(1); }
    public static function pushNull(a:Array‹Null‹Int››) { a.push(3); }
    public static function pushSubOnly(a:Array‹Base›) { a.push(new Sub()); }
    public static function pushDyn(a:Array‹Dynamic›) { a.push(1); }
    public static function eq‹T›(a:T, b:T) { Sys.println(a == b); }
    public static function dynEq(a:Dynamic, b:Dynamic) { Sys.println(a == b); }
    public static function runEq(d:Dynamic) {
        eq(0, d.length);
        dynEq(0, d.length);
    }
    public static function refOpt(x:Int = 7) { Sys.println(x + 1); }
    public static function refOptNoDef(?x:Int) { Sys.println(x + 1); }
    public static function boxedOptDef(x:Null‹Int› = 7) { Sys.println(x); }
    public static function plainNullInt(x:Null‹Int›) { Sys.println(x); }
    public static function strOptDef(?s:String = "hi") { Sys.println(s); }
    public static function plainStr(s:String) { Sys.println(s); }
    public static function laterGuard(s:String) {
        Sys.println(s);
        if (s == null) s = "d";
        Sys.println(s);
    }
    static function main() {
        readE([E.A(1)]);
        readPt([{x: 1, y: 2}]);
        readFun([function(x) return x + 1]);
        readNull([1, null]);
        readDyn([1]);
        readInts([1]);
        pushOnlyE([E.B]);
        popE([E.B]);
        storeOnlyE([E.B]);
        pushNull([1]);
        pushSubOnly([new Base()]);
        pushDyn([1]);
        runEq([1]);
        refOpt();
        refOptNoDef();
        refOptNoDef(2);
        boxedOptDef();
        plainNullInt(null);
        strOptDef();
        plainStr("a");
        laterGuard("a");
    }
}
"""


@pytest.fixture(scope="module")
def code(tmp_path_factory) -> Bytecode:
    folder = tmp_path_factory.mktemp("hx")
    (folder / "src").mkdir()
    source = SOURCE.replace("‹", LT).replace("›", GT)
    (folder / "src" / "Main.hx").write_text(source)
    target = folder / "out.hl"
    result = subprocess.run(
        ["haxe", "-cp", str(folder / "src"), "-main", "Main", "-hl", str(target)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return Bytecode.from_path(str(target))


def func(code: Bytecode, name: str):
    return next(f for f in code.functions if code.full_func_name(f).endswith("Main." + name))


def test_array_elements_recovered_from_reads(code: Bytecode) -> None:
    # An enum, function, structure or nullable-basic element reads out of the backing array by
    # an unchecked conversion (or a ToVirtual for a structure), exactly as a class element does.
    assert typeargs.element_type(code, func(code, "readE"), 0) == "E"
    pt = typeargs.element_type(code, func(code, "readPt"), 0)
    assert pt is not None and pt.startswith("{") and "x: Int" in pt and "y: Int" in pt
    assert typeargs.element_type(code, func(code, "readFun"), 0) == "((Int) -> Int)"
    assert typeargs.element_type(code, func(code, "readNull"), 0) == f"Null{LT}Int{GT}"
    # An Array of Dynamic is an ArrayDyn: its reads are ordinary Dynamic calls and prove nothing.
    assert typeargs.element_type(code, func(code, "readDyn"), 0) is None


def test_array_evidence_follows_body_edits(code: Bytecode, monkeypatch) -> None:
    reader = func(code, "readE")
    assert typeargs.element_type(code, reader, 0) == "E"
    with monkeypatch.context() as patch:
        # With the read removed the erased parameter no longer proves an element type.
        patch.setattr(reader, "ops", reader.ops[-1:])
        code.invalidate_code_caches()
        assert typeargs.element_type(code, reader, 0) is None
    code.invalidate_code_caches()
    assert typeargs.element_type(code, reader, 0) == "E"


def test_array_elements_recovered_from_stores_and_pop(code: Bytecode) -> None:
    assert typeargs.element_type(code, func(code, "pushOnlyE"), 0) == "E"
    assert typeargs.element_type(code, func(code, "popE"), 0) == "E"
    assert typeargs.element_type(code, func(code, "storeOnlyE"), 0) == "E"
    # A basic value pushed into an ArrayObj is boxed to its nullable form.
    assert typeargs.element_type(code, func(code, "pushNull"), 0) == f"Null{LT}Int{GT}"


def test_ambiguous_array_evidence_stays_erased(code: Bytecode) -> None:
    # A subclass instance pushed into a base array is indistinguishable from an exact one:
    # the stored value's type is only a lower bound on the element type.
    assert typeargs.element_type(code, func(code, "pushSubOnly"), 0) is None
    assert typeargs.element_type(code, func(code, "pushDyn"), 0) is None
    # A packed Int array is not an ArrayObj at all.
    assert typeargs.element_type(code, func(code, "readInts"), 0) is None


def test_array_flavor_distinguishes_erased_arrays(code: Bytecode) -> None:
    assert typeargs.array_flavor(code, func(code, "readE"), 0) == "obj"
    assert typeargs.array_flavor(code, func(code, "readNull"), 0) == "obj"
    assert typeargs.array_flavor(code, func(code, "readDyn"), 0) == "dyn"
    assert typeargs.array_flavor(code, func(code, "pushDyn"), 0) == "dyn"
    assert typeargs.array_flavor(code, func(code, "readInts"), 0) == "bytes"
    assert typeargs.array_flavor(code, func(code, "readE"), 99) is None


def test_generic_parameters_from_call_evidence(code: Bytecode) -> None:
    # With the type fixed to Int at the call, the Dynamic argument is cast to it: that is
    # the evidence both parameters are one type variable. The Dynamic twin compiles the
    # same calls without the cast and must stay erased.
    assert typeargs.type_variables(code, func(code, "eq")) == {0: 0, 1: 0}
    assert typeargs.type_variables(code, func(code, "dynEq")) == {}


def test_optional_parameter_evidence(code: Bytecode) -> None:
    ref = typeargs.optional_parameters(code, func(code, "refOpt"))
    assert ref[0].shape == "ref"
    assert ref[0].value_annotation == "Int"
    assert ref[0].nullable_annotation == f"Null{LT}Int{GT}"
    assert ref[0].has_default and ref[0].default_op_index is not None

    # A written optional basic parameter without a default is a plain boxed
    # parameter in the bytecode, indistinguishable from a required one.
    assert typeargs.optional_parameters(code, func(code, "refOptNoDef")) == {}

    boxed = typeargs.optional_parameters(code, func(code, "boxedOptDef"))
    assert boxed[0].shape == "boxed" and boxed[0].has_default

    text = typeargs.optional_parameters(code, func(code, "strOptDef"))
    assert text[0].shape == "reference" and text[0].has_default
    assert text[0].nullable_annotation == "String"


def test_non_proved_optionals_are_not_reported(code: Bytecode) -> None:
    # A required Null-of-basic parameter and a required reference parameter have the same
    # signatures as optional ones without defaults, and a null guard after the parameter
    # has been read is ordinary code, not a default: none of it is proof.
    assert typeargs.optional_parameters(code, func(code, "plainNullInt")) == {}
    assert typeargs.optional_parameters(code, func(code, "plainStr")) == {}
    assert typeargs.optional_parameters(code, func(code, "laterGuard")) == {}


def test_optional_recovery_does_not_mutate_the_function(code: Bytecode) -> None:
    target = func(code, "refOpt")
    before = [op.op for op in target.ops]
    typeargs.optional_parameters(code, target)
    assert [op.op for op in target.ops] == before
