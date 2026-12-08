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

class FuzzArrayLiteralExprs {
	public static function hxsInt64(v:Int):haxe.Int64 return haxe.Int64.ofInt(v);
	public static function hxsMake64(h:Int, l:Int):haxe.Int64 return haxe.Int64.make(h, l);
	public static function mk0(k0:Int):(Int) -> Int {
		var c0 = 0;
		return (x0:Int) -> c0++ + x0 + k0;
	}
	public static function sel0(flag0:Bool, a0:(Int) -> Int, b0:(Int) -> Int):(Int) -> Int {
		return flag0 ? a0 : b0;
	}
	static function dyn0(v:Dynamic):Dynamic {
		return v;
	}
	public static function rec0(n0:Int, acc0:Int):Int {
		if (n0 <= 0) return acc0;
		var n1 = 0;
		while (n1 < 2) {
			n1++;
			Sys.println(("[" + ([Math.isNaN(Math.sqrt((-2.5e-2))), (0.5 > Math.POSITIVE_INFINITY), ((a1:Int, a2:Int) -> true)(++acc0, 100)] : Array<Bool>).map(e0 -> Std.string(e0)).join(",") + "]"));
			var d0:Dynamic = ((a3:String, a4:Int) -> dyn0(a3))(haxe.io.Bytes.ofString("x y").toString(), 42);
			if (Std.isOfType(d0, Float)) {
				var c1 = (d0 : Float);
				Sys.println(Std.string((c1 * 2)));
			} else if (Std.isOfType(d0, Int)) {
				var c2 = (d0 : Int);
				Sys.println(Std.string((c2 + 1)));
			} else if (d0 is Bool) {
				var c3 = cast(d0, Bool);
				Sys.println(Std.string((!c3)));
			} else if (Std.isOfType(d0, String)) {
				var c4 = cast(d0, String);
				Sys.println(Std.string((c4 + "!")));
			} else {
				Sys.println(Std.string(d0));
			}
			var nv0:Null<String> = ((a5:Int) -> (null : Null<String>))(cast(({ var t0:Dynamic = acc0; t0; }), Int));
			if (nv0 != null) {
				Sys.println(Std.string((nv0 + "!")));
			} else {
				Sys.println("nv0 is null");
			}
		}
		for (i0 in 2...3) {
			var v0:Int = (cast (dyn0(n1) - ((null : Null<Int>) ?? n1)) : Int);
			var v1:Array<Float> = ({ var t1:Array<Array<Float>> = ([([0.001] : Array<Float>), ([0.5, 2.5e-2] : Array<Float>), ([3.14159] : Array<Float>)] : Array<Array<Float>>); t1[((((Id.lift(++v0)).toInt()) & 0x7fffffff) % t1.length)]; });
		}
		return rec0(n0 - 1, acc0 * 2 - (function():Int { var re0 = ~/(\w)(\w)/; return re0.match((cast dyn0("123") : String)) ? re0.matchedPos().pos : -1; })());
	}
	public static function fn0(...r:String):String {
		var tot0:String = "";
		for (i1 in 0...r.length) tot0 += r[i1];
		final cnt0 = r.length;
		tot0 += haxe.Int64.toStr(FuzzArrayLiteralExprs.hxsMake64(({ var m0:Map<Int, Int> = ([5 => (-255), 8 => cnt0] : Map<Int, Int>); (m0.get(2) != null ? m0.get(2) : 1000); }), ({ var m1:Map<String, Int> = (["a" => 65535, "dd" => cnt0] : Map<String, Int>); (m1.exists("k3") ? m1["k3"] : cnt0); })));
		var d1:Dynamic = ({ var t2:Array<Float> = ((a6:Float, a7:Int) -> ([0.001] : Array<Float>))(0.001, (-2)); t2[(((haxe.Int64.compare(((FuzzArrayLiteralExprs.hxsMake64(cnt0, cnt0) << 36) >> 11), FuzzArrayLiteralExprs.hxsInt64(cnt0))) & 0x7fffffff) % t2.length)]; });
		d1 -= (cast dyn0(Math.fround(0.001)) : Float);
		Sys.println(Std.string(d1));
		d1 = (cast dyn0((cast (({ var t3:Dynamic = 2.5e-2; t3; }) * 100.0) : Float)) : Dynamic);
		Sys.println(Std.string(tot0));
		return "a";
	}
	static function main() {
		try {
			function fn1():Int {
				final fs0:Array<(Int) -> Int> = [];
				for (i2 in 0...3) {
					final j0:Int = ({ var m2:Map<Int, Int> = ([5 => i2, 7 => 10] : Map<Int, Int>); (m2.get(((function():Int { var by0 = haxe.io.Bytes.alloc(8); by0.set(6, 1); by0.setDouble(0, 1.0); by0.blit(0, haxe.io.Bytes.ofString("abcdefgh"), 0, 6); return by0.getUInt16(2); })() % 4)) ?? (cast dyn0(65535) : Int)); });
					fs0.push((a8:Int) -> i2 + a8 + j0);
				}
				for (g0 in fs0) {
					Sys.println(Std.string(g0(haxe.Int64.toInt(FuzzArrayLiteralExprs.hxsInt64(((([3.14159] : Array<Float>) : Array<Float>).indexOf(1.5)))))));
				}
				var n2 = 0;
				do {
					n2++;
					var f0:(Int) -> String = (a9:Int) -> FuzzArrayLiteralExprs.fn0("tab\t", "");
					var v2:Counts = new Counts((cast dyn0(n2) : Int), Math.round(Math.sqrt(Math.abs(0.0))));
					var d2:Dynamic = "Zed";
					d2 += (cast dyn0(Std.int(Math.pow(5, v2["z"] & 7))) : Int);
					Sys.println(Std.string(d2));
				} while (n2 < 4);
				var v3:Array<Float> = ([for (i3 in 0...2) if ((([1.0, (-0.5), (-0.001)] : Array<Float>) : Array<Float>).contains(1.5)) (cast (({ var t4:Dynamic = n2; t4; }) + (-3.14159)) : Float)] : Array<Float>).concat([(() -> 2.5e-2)()]);
				return cast(dyn0((v3 : Array<Float>).length), Int);
			}
			var n3 = 0;
			while (n3 < 3) {
				n3++;
				for (i4 in 0...5) {
					var f1:(Bool, String) -> Int = (a10:Bool, a11:String) -> ((([(-0.0), (-0.0)] : Array<Float>) : Array<Float>).lastIndexOf(100.0));
					var v4:Map<Int, String> = ({ var m3:Map<Int, String> = new Map<Int, String>(); m3.copy(); });
				}
				fn1();
				var v5:Map<Int, String> = new Map<Int, String>();
				final v6:Meters = Meters.lift(({ var m4:Map<Int, Int> = (new haxe.ds.IntMap<Int>() : Map<Int, Int>); (m4.get((0x10 % 4)) ?? (-123456)); }));
			}
			for (i5 in 0...4) {
				var c5:Int = 9;
				final f2:(Int) -> Int = function(d3:Int):Int {
					c5 ^= d3;
					return c5;
				};
				Sys.println(Std.string(f2(fn1())));
				Sys.println(Std.string(f2(((() -> (null : Null<Int>))() ?? cast(({ var t5:Dynamic = n3; t5; }), Int)))));
				Sys.println(Std.string(c5));
			}
			var n4 = 0;
			while (n4 < 4) {
				n4++;
				Sys.println(Std.string(Std.int(Math.pow(3, ((untyped (1 * (-65535))) : Int) & 7))));
				var v9:Bool = ((a12:String, a13:Float) -> true)((cast dyn0("tab\t") : String), (new Meters(1.0)).toFloat());
			}
			var nv2:Null<Int> = (100 ?? 10);
			nv2 ??= ((() -> new Bag([0x7fffffff, 10, 1000]))()).push((nv2 ?? 255));
			if (nv2 != null) {
				Sys.println(Std.string((nv2 + 1)));
			} else {
				Sys.println("nv2 is null");
			}
			for (i6 in 0...5) {
				fn1();
				if (({ var m6:Map<String, Bool> = ({ var m5:Map<String, Bool> = (["c" => false] : Map<String, Bool>); m5.copy(); }); (m6.exists(("k" + (n3 & 3))) ? m6[("k" + (n3 & 3))] : true); })) continue;
				nv2 = (null : Null<Int>);
				fn1();
			}
			nv2 = ((if (false) (null : Null<Int>) else n4) ?? nv2);
			for (i7 in 1...3) {
				if (({ var m8:Map<Int, Bool> = ({ var m7:Map<Int, Bool> = ([4 => false, 5 => true, 8 => false, 9 => false] : Map<Int, Bool>); m7.copy(); }); (m8.get(((Id.lift(65535)).toInt() % 4)) != null ? m8.get(((Id.lift(65535)).toInt() % 4)) : (false : Bool)); })) break;
				nv2 = (null : Null<Int>);
			}
			fn1();
			var v10:Bool = (haxe.Int64.compare(FuzzArrayLiteralExprs.hxsInt64(((null : Null<Int>) ?? 0x7fffffff)), haxe.Int64.parseString("0")) > 0);
			Sys.println(Std.string(v10));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
