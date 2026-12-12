"""Decompiled programs that fuzzing showed did not recompile."""

import shutil
import subprocess
from pathlib import Path
from typing import Dict

import pytest

from crashlink import Bytecode, project

SOURCE = """
typedef Narrow = {var a:Int; var b:String;};
typedef Wide = Narrow & {var c:Float;};

class Base {
    public function new() {}
    public function name():String return "base";
}

class Sub extends Base {
    public function new() { super(); }
    override public function name():String return "sub";
}

class Probe {
    static function pick<T>(a:T, b:T, first:Bool):T return first ? a : b;

    static function show(p:Narrow):String return p.a + p.b;

    static var S:String = "\\\\";
    static var T:String = "a\\\\b\\"c";

    static function slices(a:Array<Int>, n:Int):Array<Int> {
        var t = a.concat([n]);
        var u = t.slice(0, 2);
        var v:Array<Int> = u;
        return v;
    }

    static function nested(t:Array<Array<String>>, i:Int):Int {
        var v0:Array<String> = i > 5 ? null : t[i];
        var n = v0 == null ? 0 : v0.length;
        var v1:Array<String> = ["x", "y"];
        return n + v1.length;
    }

    static function copies():Int {
        var m:Map<String, String> = new Map<String, String>();
        m.set("a", "bb");
        var c = m.copy();
        var d:Map<String, String> = c.copy();
        return d.get("a").length;
    }

    static function wide(a:haxe.Int64):haxe.Int64 {
        return -1 - (a + haxe.Int64.parseString("5"));
    }

    static function thr(n:Int):Int {
        if (n > 5) throw "big";
        return n;
    }

    static function tryValue(n:Int):Int {
        var m:Map<String, Int> = try {
            var q = new Map<String, Int>();
            q.set("a", thr(n));
            q;
        } catch (e:Dynamic) {
            var q = new Map<String, Int>();
            q.set("b", 1);
            q;
        };
        var total = 0;
        for (k in m.keys()) total += m.get(k);
        return total;
    }

    public static function optionalArgs(?d0:Float, d1:Int = 27):Int {
        final d0n:Float = (d0 == null) ? 0.5 : d0;
        final fs2:Array<() -> Int> = [];
        for (i3 in 0...3) {
            final j1:Int = d1;
            fs2.push(() -> j1 + i3);
        }
        return fs2[1]() + Std.int(d0n);
    }

    static function concatSlices(t5:Array<String>, v1:Array<String>):Int {
        var x = t5.concat(v1.slice(0, 1)).slice(0, 8);
        return x.length;
    }

    static final KB = Std.string(Std.parseInt("1") == 1);

    static function bracketsInStrings():Int {
        var c6 = '(${KB}'.length;
        var c7 = ('(' + KB + ', ').indexOf("zz");
        return c6 + c7;
    }

    static function pickMap(n:Int):Bool {
		// Two maps with different value types, one register: the Bool evidence of the first must not type the second.
		return (try { var m24:Map<String, Bool> = new Map<String, Bool>(); (m24.get("dd") ?? false); } catch (e:Dynamic) { var m26:Map<String, String> = (["a" => "x", "e" => "y"] : Map<String, String>); m26.exists("b"); });
	}

    static function slicesAndBools(s:Array<String>):Int {
        var a:Array<String> = s.concat(["x"]).slice(0, 8);
        var b:Array<String> = a.slice(0, 1);
        var c:Array<String> = s.concat(b);
        var n = 0;
        for (v in [Std.parseInt("1") > 0, false, true]) if (v) n++;
        return a.length + c.length + n;
    }

    static function main() {
        Sys.println(slicesAndBools(["q"]));
        Sys.println(bracketsInStrings());
        Sys.println(concatSlices(["a"], ["b"]));
        Sys.println(optionalArgs());
		Sys.println(pickMap(1));
        Sys.println(pick((new Sub() : Base), new Base(), Std.random(2) == 0).name());
        Sys.println(show(({a: 2, b: "y", c: 1.0} : Wide)));
        var esc = "a\\\\b";
        Sys.println("n=" + esc.length + " m=" + "q\\"d".split("a").join(" ") + " k=" + "x".indexOf("\\\\", 1));
        Sys.println(tryValue(3) + tryValue(9));
        Sys.println(copies());
        Sys.println(haxe.Int64.toStr(wide(haxe.Int64.make(1, 2))));
        var s = "$" + "5";
        Sys.println(("a=" + s).length);
        Sys.println(S + T + slices([1, 2], 3).length + nested([["q"]], 0));
    }
}
"""


@pytest.fixture(scope="module")
def exported(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not shutil.which("haxe"):
        pytest.skip("requires Haxe")
    root = tmp_path_factory.mktemp("fuzz")
    (root / "src").mkdir()
    (root / "src" / "Probe.hx").write_text(SOURCE)
    target = root / "original.hl"
    result = subprocess.run(
        ["haxe", "-cp", str(root / "src"), "-main", "Probe", "-hl", str(target)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    folder = root / "project"
    project.write(str(folder), project.export(Bytecode.from_path(str(target))))
    return folder


def test_static_string_initialisers_keep_their_escapes(exported: Path) -> None:
    text = (exported / "src" / "Probe.hx").read_text()
    assert 'public static var S: String = "\\\\";' in text
    assert 'public static var T: String = "a\\\\b\\"c";' in text


def test_member_access_on_a_concatenation_is_parenthesised(exported: Path) -> None:
    assert '("a=" + s).length' in (exported / "src" / "Probe.hx").read_text()


def test_the_project_recompiles(exported: Path) -> None:
    result = subprocess.run(["haxe", "build.hxml"], cwd=exported, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def _behaves_like_the_original(tmp_path: Path, name: str) -> Dict[str, str]:
    from crashtest.behavior import compare_programs, compile_haxe, resolve_hl_runtime

    if not shutil.which("haxe") or resolve_hl_runtime() is None:
        pytest.skip("requires Haxe and HashLink")
    source = (Path(__file__).parent / "haxe" / f"{name}.hx").read_text()
    original, error = compile_haxe(source, name, tmp_path / "original")
    assert error is None, error
    files = project.export(Bytecode.from_path(str(original)))
    folder = tmp_path / "project"
    project.write(str(folder), files)
    result = subprocess.run(["haxe", "build.hxml"], cwd=folder, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    compared = compare_programs(original, folder / "out.hl", name)
    assert compared.passed, compared.to_json()
    return files


def test_value_of_a_try_expression_survives_the_join(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 214) whose nested `try` expressions print the value they
    # produce: the code after the try read the register's old value instead of the joined one.
    _behaves_like_the_original(tmp_path, "FuzzTryValue")


def test_value_chosen_by_a_switch_survives_the_join(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 253) whose switch assigns a variable in each arm and in
    # its default: the code after it read only the default's copy.
    _behaves_like_the_original(tmp_path, "FuzzSwitchJoin")


def test_value_left_by_a_nested_try_body_is_kept(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 988) printing the value of nested `try` expressions: the
    # value the inner body ends with was folded into the exception register and lost.
    _behaves_like_the_original(tmp_path, "FuzzNestedTryValue")


def test_array_filled_by_pushes_after_an_empty_allocation_keeps_its_element_type(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 983) whose `Array<Bool>` starts as `[]`: the allocation's
    # `Dyn` storage type was taken for the element type.
    _behaves_like_the_original(tmp_path, "FuzzEmptyArrayPush")


def test_array_literal_of_computed_elements_is_folded_after_temporaries_are_inlined(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 915) iterating an array literal whose elements are calls and
    # comparisons: the stores only followed the allocation directly once their temporaries were gone.
    _behaves_like_the_original(tmp_path, "FuzzArrayLiteralExprs")


def test_loop_over_a_native_array_backed_array_is_typed(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 1002) looping over an array literal whose elements are
    # chosen by a conditional: it stays a native array handed to `ArrayBase.alloc`, which Haxe
    # will not iterate untyped.
    _behaves_like_the_original(tmp_path, "FuzzIterNativeArray")


def test_null_passed_beside_a_basic_value_for_one_type_parameter(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 1032) calling a generic function with an Int and a null:
    # the type parameter is the nullable Int, not the Int the first argument alone would bind.
    _behaves_like_the_original(tmp_path, "FuzzNullBesideBasic")


def test_enum_switch_on_a_variable_declared_dynamic_and_null_coalescing_on_null(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 1015): a switch over an enum held in a variable whose
    # register also holds other types (declared Dynamic, so the constructors in the cases are
    # unresolvable), and an `x ?? n` whose left side folded to null.
    _behaves_like_the_original(tmp_path, "FuzzEnumSwitchOnShared")


def test_reassigned_variable_read_while_its_new_value_is_built(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 3098): `v = {..., inner: v.inner}` builds the new object in a
    # fresh register the debug info also names `v`, while the old `v` is still read.
    _behaves_like_the_original(tmp_path, "FuzzReassignedObject")


def test_constant_a_try_body_ends_with_survives(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 3004): `try (if (false) throw x else "caf\u00e9") catch ...`
    # evaluates to a constant the code after the try reads; the body's temporary was inlined away.
    _behaves_like_the_original(tmp_path, "FuzzTryValueConst")


def test_decrement_inside_a_typed_array_literal_keeps_the_variable_write(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 3128) with `[--v, 16, ...]` in a loop, `v` read after it:
    # the write to `v` was folded into the literal as if it were a temporary.
    _behaves_like_the_original(tmp_path, "FuzzSourceVarInLiteral")


def test_loop_counter_increment_named_for_a_later_alias(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 3002): `var w = Id.lift(n)` after a do-while compiles onto the
    # counter's register, and the debug info names the loop's `n++` for it; the counter never advanced.
    _behaves_like_the_original(tmp_path, "FuzzLoopCounterAlias")


def test_array_copied_into_a_register_later_reused_for_another_array(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 3343): a `Array<Bool>` is copied into a register that then holds an
    # `Array<String>`, which gave the first one the second's element type.
    _behaves_like_the_original(tmp_path, "FuzzReusedArrayRegister")


def test_basic_default_after_a_reference_type_default(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 3430): `f(d0:String = "", d1:Float = 2.0)`. The prologue of the
    # String default comes first, which ended the search for the Float default behind it.
    _behaves_like_the_original(tmp_path, "FuzzDefaultAfterReference")


def test_join_name_does_not_collide_with_a_later_anonymous_name(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 3230): the local joining two branches of one register was
    # named `var9` + `1`, which a later web of another register was also named.
    _behaves_like_the_original(tmp_path, "FuzzNameCollision")


def test_value_assigned_in_a_handler_to_the_exceptions_register(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 3390): `try thr0(7) catch (e:Dynamic) 65535` leaves its value in the
    # register the exception arrives in; the handler's write went to the catch variable of the same name.
    _behaves_like_the_original(tmp_path, "FuzzCatchVarShadow")


def test_in_place_update_ending_a_switch_arm_is_kept(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 3209): `new Counts(--v, v)` ends a switch arm and `v` is read after
    # the switch; folding the decrement into the call dropped the update.
    _behaves_like_the_original(tmp_path, "FuzzUpdateInArm")


def test_temporary_copied_to_a_variable_but_read_after_the_block(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 3339): each arm of a switch ends `tmp = "pink"; v = tmp` and the code
    # after the switch reads `tmp` (the compiler's alias of `v`); the temporary was folded into the copy.
    _behaves_like_the_original(tmp_path, "FuzzCopyIntoAlias")


def test_expression_over_a_variable_just_updated_is_not_a_recompute(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 3212): `++v + i` unrolled gives `v = v + 1; t = v + 1`, which is not
    # the same value computed twice.
    _behaves_like_the_original(tmp_path, "FuzzRecomputeAfterUpdate")


@pytest.mark.parametrize(
    "name", ["FuzzInterfaceCacheCopies", "FuzzInterfaceCacheLoop", "FuzzInterfaceCacheContinue"]
)
def test_conversion_to_an_interface_in_its_other_shapes(tmp_path: Path, name: str) -> None:
    # Generated programs (hxsmith seeds 3203, 3380, 3419): the conversion of an object to an interface,
    # copied on to other variables, ending a loop body, or leaving the loop with `continue`; the
    # compiler's cache field was left in the output.
    _behaves_like_the_original(tmp_path, name)


def test_null_passed_for_a_parameter_with_a_default(tmp_path: Path) -> None:
    # A generated program (hxsmith seed 3432): `f(d0:Int = 25, ?d1:String)` called as `f()`; the skipped Int stayed
    # a null, which Haxe rejects for a basic type.
    _behaves_like_the_original(tmp_path, "FuzzNullForDefault")


def test_default_behind_a_boxed_default(tmp_path: Path) -> None:
    # From Dead Cells' AnimManager: `spd:Null<Float> = 1.0` opens a function whose later `loop:Bool = true`
    # went unrecognised, leaving the callers' optional argument a reference.
    _behaves_like_the_original(tmp_path, "FuzzNullFloatThenBool")


def test_array_literal_keeps_the_cast_on_its_last_element(tmp_path: Path) -> None:
    # From Dead Cells' Hero.initSpeechDeck: `[(cast load(a) : Sound), (cast load(b) : Sound)]` lost the cast on
    # the last element, which `load` returns as its base type.
    _behaves_like_the_original(tmp_path, "FuzzArrayLastCast")


def test_native_array_element_of_another_structure_type_is_cast(tmp_path: Path) -> None:
    # From Dead Cells' AmazonBase: a `hl.NativeArray<Big>` only takes a structure with other fields through a cast.
    _behaves_like_the_original(tmp_path, "FuzzNativeArrayStruct")


def test_map_fields_read_through_one_register_keep_their_own_value_types(tmp_path: Path) -> None:
    # A class holding an Int-valued and an Array-valued map: the compiler reads both fields through
    # one register, which must not make them the same map.
    _behaves_like_the_original(tmp_path, "FuzzMapFieldsShareTemp")


def test_constructor_call_after_a_conditional_that_leaves_one_arm(tmp_path: Path) -> None:
    # From Dead Cells' DecisionHelper.createNode: the allocation is in the arm that goes on, its constructor call
    # follows the join, because the argument is a conditional.
    _behaves_like_the_original(tmp_path, "FuzzNewAcrossConditional")


def test_arrays_passed_to_an_overridden_method_keep_their_own_types(tmp_path: Path) -> None:
    # From Dead Cells' MapBuilder: a call through the vtable passes its arguments without the receiver, which
    # lined an Array<Bool> up with the Array<Room> parameter before it.
    _behaves_like_the_original(tmp_path, "FuzzVirtualCallArrays")


def test_loop_bound_call_runs_once(tmp_path: Path) -> None:
    # From Dead Cells' hxd.fmt.pak.Reader.readFile: `for (i in 0...input.readInt32())` evaluates its bound once,
    # the temp holding it was folded into the loop condition, which read the stream again on every iteration.
    _behaves_like_the_original(tmp_path, "FuzzLoopBoundCall")


def test_static_initializers_that_step_counters_and_reuse_registers(tmp_path: Path) -> None:
    # From Dead Cells' Const (`static var DP_BACK = _uniq++`, all of them 0 after recompiling) and hxsl.Printer
    # (`SWIZ = ["x", "y", "z", "w"]` recompiled as `[]`, which printed every swizzle as null).
    _behaves_like_the_original(tmp_path, "FuzzStaticCounters")


def test_store_into_an_array_field_of_another_object_grows_the_array(tmp_path: Path) -> None:
    # From Dead Cells' SpriteLib.sliceCustom: `g.frames[frame] = fd` was written through the backing native
    # array, past its end, once the grow guard in front of it was dropped.
    _behaves_like_the_original(tmp_path, "FuzzFieldArrayStore")


def test_array_of_boxed_basic_values_is_not_declared_as_a_packed_array(tmp_path: Path) -> None:
    # From Dead Cells' AttackData: `tags` holds boxed Bools (an ArrayObj), declared `Array<Bool>` it became
    # a packed array and the stores through the object array corrupted it.
    _behaves_like_the_original(tmp_path, "FuzzBoxedBasicArray")


def test_countdown_loop_condition_keeps_its_decrement(tmp_path: Path) -> None:
    # From Dead Cells' hxbit unserializers (compiled without debug names): `while (--n > 0)` over a counter
    # nothing else reads lost its `n--`, so the loop read entries past the end of the map.
    if not shutil.which("haxe"):
        pytest.skip("requires Haxe")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "Main.hx").write_text(
        """
class Main {
	static function count():Int return 5;
	static function main() {
		var len = count();
		var n = len;
		var out = [];
		if (len == 0) {
			out.push(-1);
		} else {
			while (--n > 0) {
				out.push(7);
			}
		}
		Sys.println(out.join(","));
	}
}
"""
    )
    target = tmp_path / "original.hl"
    result = subprocess.run(
        ["haxe", "-cp", str(tmp_path / "src"), "-main", "Main", "-hl", str(target)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    code = Bytecode.from_path(str(target))
    for func in code.functions:
        func.has_debug = False
        func.debuginfo = None
        func.assigns = None
        func.nassigns = None
    text = project.export(code)["src/Main.hx"]
    assert "- 1 <= 0" not in text and "--;" in text


def test_modulo_binds_tighter_than_multiplication(tmp_path: Path) -> None:
    # From Dead Cells' libs.Rand: `(seed * 16807.0) % 2147483647.0`. Haxe parses `a * b % c` as
    # `a * (b % c)`, so the product must stay parenthesised or every seeded random number changes.
    _behaves_like_the_original(tmp_path, "FuzzModuloPrecedence")


def test_continue_inside_a_branch_that_more_statements_follow(tmp_path: Path) -> None:
    # From Dead Cells' MapBuilder.fillRoomData: `else { idx = ...; if (idx >= 0) {...} else { continue; } }`
    # inside a loop body that goes on to read the value both branches set. Dropping that `continue`
    # (it is not at the end of the loop body) sent a null enum into a `switch`.
    _behaves_like_the_original(tmp_path, "FuzzNestedContinue")


def test_typed_calls_on_the_elements_of_an_array_passed_to_a_closure(tmp_path: Path) -> None:
    # From Dead Cells' BiomeDisp.fillJunkDecks: decks stored in a map as `Array<Deck>` and handed to a
    # closure that calls `deck.push(v)` (one optional argument left out). Typed `Array<Dynamic>`,
    # the elements dispatched dynamically and failed with "Missing arguments : 3 expected but 2 passed".
    _behaves_like_the_original(tmp_path, "FuzzDeckPush")


def test_blit_on_an_array_of_dynamic_keeps_its_class(tmp_path: Path) -> None:
    # From Dead Cells' libs.RandDeck.grow: `a.blit(...)` on an `Array<Dynamic>` field. The value is an
    # ArrayDyn, which is not an ArrayBase: casting it to one failed at run time.
    _behaves_like_the_original(tmp_path, "FuzzDynArrayBlit")


def test_switch_default_that_continues_the_loop(tmp_path: Path) -> None:
    # From Dead Cells' Entity.refreshIcons: `default: continue;` in a switch followed by code that
    # reads what the cases assigned. Dropping the default let the stale value of the previous
    # iteration through (and an empty icon name threw "Unknown frame").
    _behaves_like_the_original(tmp_path, "FuzzSwitchDefaultContinue")


def test_loop_control_flow_through_switches_nested_loops_and_try(tmp_path: Path) -> None:
    # break/continue/return from the arms of switches, nested loops and try blocks, each followed by
    # code that only the arms that fall through may reach.
    _behaves_like_the_original(tmp_path, "FuzzLoopControl")


def test_variable_named_on_a_call_that_reads_its_register(tmp_path: Path) -> None:
    # From Dead Cells' Visibility.drawPolygon: `edges = project(edges, ..)` leaves `var pe = edges`
    # on the very register the call reads. The name was taken for an in-place update, so the
    # `while (pe.next != null) pe = pe.next` walk read a different local and never advanced.
    _behaves_like_the_original(tmp_path, "FuzzAliasedCallResult")


def test_alias_that_the_loop_goes_on_updating(tmp_path: Path) -> None:
    # From Dead Cells' Visibility.drawPolygon: `var e = edges` shares edges' register and the loop
    # runs on `e = e.next`. The loop condition read the register as `edges`, so `e` advanced and
    # the loop never ended.
    _behaves_like_the_original(tmp_path, "FuzzAliasedLoopVariable")


def test_variable_updated_through_a_temp_in_inlined_loops(tmp_path: Path) -> None:
    # From Dead Cells' angle helpers: `while (d < -PI) d += 2 * PI` inlined without debug names for
    # its own variable compiles to `t = d + k; d = t`. The store back was read as a fresh temp, so
    # the loop never changed what it tested.
    _behaves_like_the_original(tmp_path, "FuzzInlinedAngleLoops")


def test_variable_started_by_a_field_read_of_its_own_register(tmp_path: Path) -> None:
    # From Dead Cells' CliffMapBuilder.removeCollisionOutOfRooms: `var cur = rooms[0].parent` writes
    # the register that held `rooms[0]`. The name was dropped as an in-place update, so the walk
    # `cur = cur.parent` wrote a different variable than the loop tested.
    _behaves_like_the_original(tmp_path, "FuzzFieldWalkVariable")


def test_array_literal_nested_in_a_call_argument(tmp_path: Path) -> None:
    # From Dead Cells' Swamp.finalize: `run(.., [rng.pick(rooms)])` allocated its array natively and
    # the literal folder dropped the allocation and the store without replacing the use, which
    # passed a null native array (a segfault in the original game's level generation).
    _behaves_like_the_original(tmp_path, "FuzzArrayLiteralInCallArg")


def test_captured_array_keeps_its_element_type_inside_a_lambda(tmp_path: Path) -> None:
    # From Dead Cells' Arbiter.initSkills: a lambda stored into an `Array<Null<Float>>` it captured through
    # a local typed `Array<Dynamic>`, which routes the store through `ArrayDyn.setDyn` and its checked cast
    # of the boxed Float ("Can't cast f64 to null<f64>").
    files = _behaves_like_the_original(tmp_path, "FuzzCapturedNullableArray")
    assert "Array<Dynamic>" not in "".join(files.values())


def test_product_with_a_quotient_operand_keeps_its_grouping(tmp_path: Path) -> None:
    # From Dead Cells' hxd.snd.Data.resample: `samples * (rate / samplingRate)` was written `samples * rate /
    # samplingRate`, which multiplies the integers first (overflowing) and sized a sound's buffer wrongly.
    _behaves_like_the_original(tmp_path, "FuzzRegroupedProduct")
