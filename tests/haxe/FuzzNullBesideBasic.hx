using StringTools;

typedef Pt0 = {?flag:String, depth:Bool, ratio:Int};

typedef Pt1 = Pt0 & {y:String, name:Float};

typedef Pt2 = {?flag:String, depth:Bool, ratio:Int, h:Int};

typedef Pt3 = {name:Pt2, ?depth:Bool, flag:Int};

abstract Meters(Float) {
	public inline function new(v:Float) {
		this = v;
	}

	public inline function toFloat():Float {
		return this;
	}

	@:from public static inline function ofInt(i:Int):Meters {
		return new Meters(i);
	}

	@:to public inline function toStr():String {
		return "m" + this;
	}

	@:op(A + B) public static inline function add(a:Meters, b:Meters):Meters {
		return new Meters(a.toFloat() + b.toFloat());
	}

	@:op(A * B) public inline function mul(o:Meters):Meters {
		return new Meters(this * o.toFloat());
	}

	@:op(-A) public inline function neg():Meters {
		return new Meters(-this);
	}

	@:op(A == B) public static inline function eq(a:Meters, b:Meters):Bool {
		return a.toFloat() == b.toFloat();
	}

	@:op(A < B) public static inline function lt(a:Meters, b:Meters):Bool {
		return a.toFloat() < b.toFloat();
	}

	@:op(A++) public inline function postInc():Meters {
		this += 1;
		return new Meters(this);
	}

	@:op(++A) public inline function preInc():Meters {
		this += 1;
		return cast this;
	}

	public static inline function lift(m:Meters):Meters {
		return m;
	}
}

abstract Id(Int) to Int {
	public inline function new(i:Int) {
		this = i;
	}

	public inline function toInt():Int {
		return this;
	}

	@:from public static inline function ofInt(i:Int):Id {
		return new Id(i);
	}

	@:op(A + B) public static inline function plus(a:Id, b:Int):Id {
		return new Id(a.toInt() + b);
	}

	public static inline function lift(i:Id):Id {
		return i;
	}
}

abstract Bag(Array<Int>) {
	public var length(get, never):Int;

	public inline function new(a:Array<Int>) {
		this = a;
	}

	inline function get_length():Int {
		return this.length;
	}

	@:arrayAccess public inline function at(i:Int):Int {
		return this[i];
	}

	@:arrayAccess public inline function put(i:Int, v:Int):Int {
		this[i] = v;
		return v;
	}

	public inline function push(v:Int):Int {
		return this.push(v);
	}

	public function str():String {
		return this.join(",");
	}
}

abstract Counts(Map<String, Int>) {
	public function new(a:Int, b:Int) {
		this = new Map<String, Int>();
		this.set("a", a);
		this.set("b", b);
	}

	@:arrayAccess public inline function at(k:String):Int {
		var v = this.get(k);
		return v == null ? 0 : v;
	}

	@:arrayAccess public inline function put(k:String, v:Int):Int {
		this.set(k, v);
		return v;
	}

	public function str():String {
		var ks = [for (k in this.keys()) k];
		ks.sort((a, b) -> Reflect.compare(a, b));
		return ks.map(k -> k + "=" + this.get(k)).join(",");
	}
}

@:forward(length, toUpperCase, indexOf)
abstract Tag(String) from String to String {
	public inline function new(s:String) {
		this = s;
	}

	public inline function str():String {
		return this;
	}

	@:op(A + B) public static inline function cat(a:Tag, b:Tag):Tag {
		return new Tag((a.str() + b.str()).substr(0, 12));
	}
}

class Box<T> {
	public var value:T;
	public var count(get, never):Int;
	var sets:Int = 0;

	public function new(value:T) {
		this.value = value;
	}

	function get_count():Int {
		return sets;
	}

	public function get():T {
		return value;
	}

	public function set(v:T):T {
		sets++;
		value = v;
		return v;
	}

	public function map<U>(f:T->U):Box<U> {
		return new Box<U>(f(value));
	}
}

class Pair<A, B> {
	public var first:A;
	public var second:B;

	public function new(first:A, second:B) {
		this.first = first;
		this.second = second;
	}

	public function swap():Pair<B, A> {
		return new Pair<B, A>(second, first);
	}

	public function describe(fa:A->String, fb:B->String):String {
		return "(" + fa(first) + ", " + fb(second) + ")";
	}
}

@:generic
class GBox<T> {
	public var v:T;

	public function new(v:T) {
		this.v = v;
	}

	public function put(x:T):GBox<T> {
		v = x;
		return this;
	}
}

class FuzzNullBesideBasic {
	public static function showAnon0(p:Pt0):String {
		return "{flag=" + (p.flag == null ? "null" : Std.string(p.flag)) + ", depth=" + Std.string(p.depth) + ", ratio=" + Std.string(p.ratio) + "}";
	}
	public static function showAnon1(p:Pt1):String {
		return "{flag=" + (p.flag == null ? "null" : Std.string(p.flag)) + ", depth=" + Std.string(p.depth) + ", ratio=" + Std.string(p.ratio) + ", y=" + Std.string(p.y) + ", name=" + Std.string(p.name) + "}";
	}
	public static function showAnon2(p:Pt2):String {
		return "{flag=" + (p.flag == null ? "null" : Std.string(p.flag)) + ", depth=" + Std.string(p.depth) + ", ratio=" + Std.string(p.ratio) + ", h=" + Std.string(p.h) + "}";
	}
	public static function showAnon3(p:Pt3):String {
		return "{name=" + FuzzNullBesideBasic.showAnon2(p.name) + ", depth=" + (p.depth == null ? "null" : Std.string(p.depth)) + ", flag=" + Std.string(p.flag) + "}";
	}
	static function pick<T>(a:T, b:T, first:Bool):T {
		return first ? a : b;
	}

	static function maxOf<T:Float>(a:T, b:T):T {
		return a > b ? a : b;
	}

	static function sumAll<T:Float>(a:T, b:T):Float {
		return a + b;
	}

	@:generic static function twice<T>(x:T, f:T->T):T {
		return f(f(x));
	}

	@:generic static function fill<T>(x:T, n:Int):Array<T> {
		var out:Array<T> = [];
		for (i in 0...(n & 3)) out.push(x);
		return out;
	}
	public static function fold0(f0:(Int, Int) -> Int, n0:Int, acc0:Int):Int {
		var i0 = 0;
		while (i0 < (n0 & 3)) {
			acc0 = f0(acc0, i0++);
		}
		return acc0;
	}
	public static function each0(n1:Int, f1:(Int) -> Void):Void {
		for (i1 in 0...((n1 & 3) + 1)) f1(i1);
	}
	static function dyn0(v:Dynamic):Dynamic {
		return v;
	}
	public static function fn0(a0:Pt2):Void {
		Sys.println(Std.string(((pick(((pick((new Box<Float>(100.0) : Box<Float>), new Box<Float>(100.0), a0.depth) : Box<Float>) : Box<Float>), new Box<Float>(Std.parseFloat(".5")), (dyn0(false) is Int)) : Box<Float>)).value));
		final f2:() -> Float = (switch ('v: ${a0.ratio}-${a0.depth} v: ${Std.parseFloat("42")}; ') { case "": () -> Std.parseFloat("-3.75"); default: (a0.depth ? () -> 3.14159 : () -> 2.25); });
		Sys.println(FuzzNullBesideBasic.showAnon2((switch ((twice((((a0.flag ?? ((a0.flag ?? ((a0.flag != null ? a0.flag : "tab\t") : String)) : String)) : String) : String), (x0 -> ("tab\t" : String))) : String)) { case "b": (switch (((a0.flag ?? "hello") : String)) { case "a", "x y": a0; default: ({depth: a0.depth, h: a0.h, flag: "Zed", ratio: (Std.parseInt("0") ?? 0)}); }); case "", "a": (pick((a0 : Pt2), a0, true) : Pt2); default: (switch (a0.h) { case 3: a0; case 1: ({flag: ((a0.flag ?? "123") : String), ratio: a0.h, depth: a0.depth, h: a0.h}); default: ({ratio: 0x10, depth: a0.depth, flag: 'it\'s', h: a0.ratio}); }); })));
	}
	public static function fn1(a1:Int, a2:Int, a3:Int):Int {
		var d0:Dynamic = (cast ({ var t0:Dynamic = ("caf\u00e9".indexOf("o") >= 0); t0; }) : Dynamic);
		if (Std.isOfType(d0, Int)) {
			var c0:Int = d0;
			Sys.println(Std.string((c0 + 1)));
		} else if (Std.isOfType(d0, Float)) {
			var c1:Float = d0;
			Sys.println(Std.string((c1 * 2)));
		} else {
			Sys.println(Std.string(d0));
		}
		function fn2():Void {
			var sb0 = new StringBuf();
			sb0.addSub(((cast dyn0('a b') : String) : String), 2, 0); sb0.addChar(65 + 13); sb0.add(("caf\u00e9".charAt((--a2 & 7)) + String.fromCharCode(65 + 2)));
			sb0.addChar(65 + 15); sb0.addChar(65 + ((pick(((cast ({ var t1:Dynamic = (Std.parseInt("0x1F") ?? 0); t1; }) : Int) : Int), (maxOf(10, (Std.parseInt("12") ?? 0)) : Int), ((a4:Int, a5:String) -> false)(1000, 'q"d')) : Int) & 15)); sb0.addChar(65 + 10);
			sb0.addChar(65 + (((0 : Int) >> 31) & 15)); sb0.addChar(65 + 10);
			var sbs0 = sb0.toString();
			var sbn0 = sb0.length;
			var sc0 = (((a6:Int, a7:Int) -> new Box<String>(sbs0))((Std.parseInt("2147483647") ?? 0), (-42))).get();
			var acc1 = 17;
			for (i2 in 0...sc0.length) {
				acc1 = ((acc1 * 31) + (sc0.charCodeAt(i2) ?? 0)) & 0xffff;
			}
			Sys.println(Std.string(a1));
			Sys.println(Std.string(a2));
			Sys.println(Std.string(a3));
			Sys.println(Std.string(sbs0));
			Sys.println(Std.string(sbn0));
			Sys.println(Std.string(acc1));
		}
		Sys.println(Std.string((pick((65535 : Null<Int>), (null : Null<Int>), (2.25 < 0.0)) : Null<Int>)));
		((((untyped (true && false)) : Bool) ? new Box<String>("tab\t") : new Box<String>("\\"))).get();
		Sys.println(Std.string(a1));
		Sys.println(Std.string(a2));
		Sys.println(Std.string(a3));
		return cast(dyn0((a2 : Int)), Int);
	}
	public static function fn3(d1:Float = 1.25):Int {
		var v0:Pt3 = ((switch ((Std.parseInt("0") ?? 0)) { case 8: false; case 0: true; case 1, 3: true; default: false; }) ? (if (true) ({depth: true, flag: 123456, name: ({flag: "123", depth: false, h: 100, ratio: (-42)})}) else ({depth: false, name: ({flag: "\\", h: (Std.parseInt("12") ?? 0), depth: true, ratio: (Std.parseInt("12") ?? 0)}), flag: 100})) : ({depth: false, flag: 2, name: ({h: 10, flag: "hello", depth: true, ratio: (Std.parseInt("12") ?? 0)})}));
		var dyn1:Dynamic = v0;
		dyn1.flag = (- (v0.name.ratio >>> 2));
		Sys.println(Std.string(v0.flag));
		if ((v0.depth == null)) {
			{
				var dyn2:Dynamic = v0;
				dyn2.flag = ((a8:Bool) -> "line\n")(((v0.depth ?? v0.name.depth) : Bool)).indexOf(" ", 4);
				Sys.println(Std.string(v0.flag));
				Sys.println(Std.string((((-100.0) : Float) / (1.0 + Math.abs((Std.parseFloat("1.5") : Float))))));
			}
			var d2:Dynamic = (pick(((cast ({ var t2:Dynamic = d1; t2; }) : Dynamic) : Dynamic), (dyn0(Std.parseFloat("1e2")) - d1), (() -> ((v0.depth != null ? v0.depth : (v0.name.flag == null)) : Bool))()) : Dynamic);
			if (Std.isOfType(d2, Float)) {
				var c2 = (d2 : Float);
				Sys.println(Std.string((c2 * 2)));
			} else if (d2 is Bool) {
				var c3 = (d2 : Bool);
				Sys.println(Std.string((!c3)));
			} else if (Std.isOfType(d2, Int)) {
				var c4 = (d2 : Int);
				Sys.println(Std.string((c4 + 1)));
			} else if (d2 is String) {
				var c5 = cast(d2, String);
				Sys.println(Std.string((c5 + "!")));
			} else {
				Sys.println(Std.string(d2));
			}
		}
		Sys.println(Std.string(d1));
		return (Std.parseInt(Std.string((0xff ^ v0.flag))) ?? 0);
	}
	public static function fn4():Int {
		final v1:Pair<String, Int> = new Pair<String, Int>(((({ratio: 1000, y: "tab\t", depth: true, name: Std.parseFloat("0.25"), flag: "\\"}) : Pt1).y), 'q"d'.length);
		return cast(dyn0((cast ({ var t3:Dynamic = 1000; t3; }) : Int)), Int);
	}
	static function main() {
		try {
			Sys.println(Std.string(((cast ({ var t4:Dynamic = "x y"; t4; }) : String).split("hello").length + 0)));
			if (cast(({ var t5:Dynamic = (false : Bool); t5; }), Bool)) {
				var v2:Pair<Int, String> = (pick((new Pair<Int, String>(0xff, "Zed") : Pair<Int, String>), new Pair<Int, String>(0xff, "123"), (twice((false : Bool), (x1 -> (true : Bool))) : Bool)) : Pair<Int, String>);
				var sc1 = String.fromCharCode(65 + ((() -> 0x7fffffff)() & 15));
				var acc2 = 17;
				for (i3 in 0...sc1.length) {
					if (sc1.charAt(i3) == "o") acc2++;
				}
				(function():Void {
				FuzzNullBesideBasic.fn0((pick(((true ? ({ratio: 3, flag: 'it\'s', depth: false, h: 10}) : ({flag: '', ratio: ++acc2, depth: true, h: v2.first})) : Pt2), ({flag: sc1, h: 7, ratio: v2.first, depth: false}), (if (false) false else false)) : Pt2));
				Sys.println(Std.string(acc2));
			})();
			} else if (cast(({ var t6:Dynamic = (true ? true : true); t6; }), Bool)) {
				FuzzNullBesideBasic.each0('{}'.toLowerCase().length, (a9:Int) -> Sys.println(Std.string((switch (a9) { case 0: 'q"d'; case 1: "x y"; case 8: "a"; default: "a"; }))));
			} else if ((('q"d' >= "") == (''.length <= 0))) {
				FuzzNullBesideBasic.each0(((((untyped ('q"d' + "a")) : String) + "!").charCodeAt(0) ?? 0), function(a10:Int):Void {
				Sys.println(Std.string((null : Null<String>)));
				var sb1 = new StringBuf();
				sb1.add(0x7fffffff);
				var sbs1 = sb1.toString();
				sbs1 += (("123" + "!").charCodeAt(0) ?? 0);
				Sys.println(Std.string(a10));
				Sys.println(Std.string(sbs1));
			});
				var sc2 = ((pick(("a" : String), '', true) : String) + (new Counts((-0x7fffffff), 2)).str());
				var acc3 = 17;
				for (i4 in 0...sc2.length) {
					if (sc2.charAt(i4) == "o") acc3++;
				}
				Sys.println(FuzzNullBesideBasic.showAnon0((function(a11:Int):Pt0 {
				--acc3;
				a11 >>= 5;
				Sys.println(Std.string(acc3));
				Sys.println(Std.string(a11));
				return ({flag: "\\", depth: true, ratio: (Std.parseInt("-7") ?? 0)});
			})(acc3--)));
			} else {
				var wide0:Pt1 = ({depth: (!true), ratio: 1, name: (- 2.5e-2), y: "tab\t".substr(-1)});
				var narrow0:Pt0 = wide0;
				Sys.println(FuzzNullBesideBasic.showAnon0(narrow0));
				var wide1:Pt1 = (if (((((wide0 : Dynamic).y) : String) <= ((wide0.flag != null ? wide0.flag : "tab\t") : String))) (if (wide0.depth) ({depth: (((narrow0 : Dynamic).depth) : Bool), name: wide0.name, y: ((narrow0.flag != null ? narrow0.flag : wide0.y) : String), ratio: (((narrow0 : Dynamic).ratio) : Int), flag: "tab\t"}) else wide0) else ({name: wide0.name, y: (((wide0 : Dynamic).y) : String), flag: "tab\t", depth: narrow0.depth, ratio: (-1)}));
				var narrow1:Pt0 = wide1;
				Sys.println(FuzzNullBesideBasic.showAnon0(narrow1));
				{
					Sys.println(((pick((((wide0.flag != null) ? new Pair<Bool, Float>(wide0.depth, wide0.name) : new Pair<Bool, Float>((((narrow0 : Dynamic).depth) : Bool), wide0.name)) : Pair<Bool, Float>), new Pair<Float, Bool>(wide0.name, narrow1.depth).swap(), (((narrow0 : Dynamic).depth) : Bool)) : Pair<Bool, Float>)).describe(a -> Std.string(a), b -> Std.string(b)));
				}
				var wide2:Pt1 = (if ('it\'s'.contains('')) ((a12:String) -> wide1)(wide0.y) else (() -> wide0)());
				var narrow2:Pt0 = wide2;
				Sys.println(FuzzNullBesideBasic.showAnon0(narrow2));
			}
			Sys.println(Std.string((cast (dyn0((true ? Std.parseFloat("42") : 1e3)) + cast(dyn0(3), Int)) : Float)));
			var sc3 = "line\n".toLowerCase();
			var acc4 = 1;
			for (i5 in 0...sc3.length) {
				acc4 = ((acc4 * 31) + (sc3.charCodeAt(i5) ?? 0)) & 0xffff;
			}
			{
				Sys.println(((pick(((pick((new Counts(acc4, acc4--) : Counts), new Counts(0x7fffffff, acc4), true) : Counts) : Counts), (false ? new Counts(1000, (Std.parseInt("0") ?? 0)) : new Counts(7, (Std.parseInt("2147483647") ?? 0))), (false && false)) : Counts)).str());
			}
			final v3:Meters = Meters.lift(Meters.ofInt(acc4++));
			var d3:Dynamic = ((v3.toFloat() - v3.toFloat()) / (1.0 + Math.abs((Std.parseFloat(".5") + v3.toFloat()))));
			d3 -= (cast dyn0((true ? v3.toFloat() : v3.toFloat())) : Float);
			Sys.println(Std.string(d3));
			var wide3:Pt1 = ({y: Std.string(v3.toFloat()), depth: cast(dyn0(true), Bool), name: (switch (sc3) { case "", "x y": v3.toFloat(); case "a": (-0.5); default: 0.0; }), ratio: (cast ({ var t7:Dynamic = acc4; t7; }) : Int)});
			var narrow3:Pt0 = wide3;
			Sys.println(FuzzNullBesideBasic.showAnon0(narrow3));
			Sys.println(Std.string(acc4));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
