class FuzzNullForDefault {
	public static function hxsInt64(v:Int):haxe.Int64 return haxe.Int64.ofInt(v);
	public static function hxsMake64(h:Int, l:Int):haxe.Int64 return haxe.Int64.make(h, l);
	public static function mk0(k0:Int):(Int) -> Int {
		var c0 = 0;
		return (x0:Int) -> c0++ + x0 + k0;
	}
	public static function comp0(f0:(Int) -> Int, h0:(Int) -> Int):(Int) -> Int {
		return (x1:Int) -> f0(h0(x1));
	}
	public static function fn0(a0:Float, a1:Float, a2:String):Int {
		FuzzNullForDefault.comp0(function(a3:Int):Int {
			a3 >>= 11;
			a2 = "\\";
			Sys.println(Std.string(a0));
			Sys.println(Std.string(a1));
			Sys.println(Std.string(a2));
			Sys.println(Std.string(a3));
			return (-100);
		}, (a4:Int) -> a4);
		final fs0:Array<(Int) -> Int> = [];
		var i0 = 0;
		while (i0 < 2) {
			fs0.push((a5:Int) -> i0 + a5 + haxe.Int64.toInt(FuzzNullForDefault.hxsInt64(100)));
			i0++;
		}
		for (g0 in fs0) {
			Sys.println(Std.string(g0(([a2, "q\"uote", a2] : Array<String>).length)));
		}
		Sys.println(Std.string(a0));
		Sys.println(Std.string(a1));
		Sys.println(Std.string(a2));
		return (([2, 0, 2] : Array<Int>) : Array<Int>).length;
	}
	public static function fn1(a6:Float, a7:Int):Int return a7;
	public static function fn2(a8:String, a9:Bool):Bool {
		var v0:Int = (function():Int { var by0 = haxe.io.Bytes.alloc(16); by0.blit(3, haxe.io.Bytes.ofString("abcdefgh"), 0, 1); by0.set(7, 10); by0.set(2, 1000); by0.setDouble(8, 1.5); return by0.sub(1, 2).length; })();
		final f1:(Bool) -> Int = (a10:Bool) -> v0;
		Sys.println(Std.string(((a11:Int, a12:Int) -> true)(v0, 1)));
		final v1 = (new EReg("[a-c]+", "i")).split("\\").join("|");
		Sys.println(Std.string(a8));
		Sys.println(Std.string(a9));
		Sys.println(Std.string(v0));
		return Math.isNaN(Math.sqrt(3.14159));
	}
	public static function fn3(d0:Int = 25, ?d1:String):Float {
		final d1n:String = (d1 == null) ? "d" : d1;
		(function():Void {
			Sys.println(Std.string(42));
			final v2:(Int) -> Int = (a13:Int) -> 0xff;
			Sys.println(Std.string(d0));
		})();
		var f2:() -> Bool = () -> false;
		function fn4(a14:Int):String {
			final v3:Float = Math.log(Math.abs(1e3) + 1);
			Sys.println(Std.string(d0));
			Sys.println(Std.string(a14));
			return haxe.Int64.toStr(haxe.Int64.xor(FuzzNullForDefault.hxsInt64(d0), (FuzzNullForDefault.hxsMake64(d0, 0x7fffffff) % haxe.Int64.ofInt(6))));
		}
		f2();
		Sys.println(Std.string(d0));
		return ({ var t0:Array<Float> = ([0.0, 3.14159, 3.14159, 0.001] : Array<Float>); t0[(((--d0) & 0x7fffffff) % t0.length)]; });
	}
	public static function fib0(n0:Int):Int {
		if (n0 < 2) return n0;
		return fib0(n0 - 1) + fib0(n0 - 2);
	}
	static function main() {
		try {
			final f3:() -> String = () -> "hello";
			Sys.println(Std.string(Math.round(Math.sqrt(Math.abs(2.5e-2)))));
			var f4:() -> Int = function():Int {
			var v4:Array<Bool> = [false];
			v4[(((0x10) & 0x7fffffff) % v4.length)] = v4[(((255) & 0x7fffffff) % v4.length)];
			return 0xff;
		};
			f4();
			var v5:Int = f4();
			var f5:(String, Bool) -> Bool = (a15:String, a16:Bool) -> a16;
			++v5;
			v5 = Std.int(Math.min(10, 42));
			Sys.println(Std.string(haxe.Int64.isNeg(((haxe.Int64.parseString("1234567890123") << 36) | (FuzzNullForDefault.hxsInt64(v5--) - 69)))));
			v5 = f4();
			FuzzNullForDefault.fn3();
			f3();
			v5 |= f4();
			var f7:(Bool, Float) -> Bool = function(a19:Bool, a20:Float):Bool {
			var f6:(Int, Bool) -> Int = (a21:Int, a22:Bool) -> 2;
			Sys.println(Std.string(3.14159));
			var v6:Array<Float> = ([1.0, a20, a20] : Array<Float>);
			Sys.println(Std.string(v5));
			Sys.println(Std.string(a19));
			Sys.println(Std.string(a20));
			return a19;
		};
			Sys.println(Std.string(v5));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
