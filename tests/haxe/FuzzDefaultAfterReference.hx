class FuzzDefaultAfterReference {
	public static function sel0(flag0:Bool, a0:(Int) -> Int, b0:(Int) -> Int):(Int) -> Int {
		return flag0 ? a0 : b0;
	}
	public static function each0(n0:Int, f0:(Int) -> Void):Void {
		for (i0 in 0...((n0 & 3) + 1)) f0(i0);
	}
	public static function fn0(d0:String = "", d1:Float = 2.0):Int {
		function fn1(a1:Int):String {
			Sys.println(Std.string(((a2:Int) -> ++a1)(10)));
			Sys.println(Std.string(d0));
			Sys.println(Std.string(d1));
			Sys.println(Std.string(a1));
			return d0;
		}
		(function():Void {
			final v0 = ((a3:Bool, a4:Bool) -> 65535)(false, false);
			final f1:(Float, Int) -> Bool = (a5:Float, a6:Int) -> true;
			f1(d1, v0);
			Sys.println(Std.string(d0));
			Sys.println(Std.string(d1));
		})();
		Sys.println(Std.string(d0));
		Sys.println(Std.string(d1));
		return 3;
	}
	public static function fn2(a7:Float, ?d2:Bool, d3:String = "abc"):() -> String {
		final d2n:Bool = (d2 == null) ? false : d2;
		Sys.println(Std.string(42));
		var f2:(Int) -> Int = FuzzDefaultAfterReference.sel0(true, (a8:Int) -> a8--, (a9:Int) -> 123456);
		Sys.println(Std.string(a7));
		Sys.println(Std.string(d3));
		return () -> d3;
	}
	public static function fn3(a10:Int, a11:() -> String):Int {
		a10 = 0x7fffffff;
		Sys.println(Std.string(a10));
		return 0;
	}
	static function main() {
		try {
			FuzzDefaultAfterReference.fn0();
			final f3:(Float) -> Float = function(a14:Float):Float {
			a14 = 0.0;
			Sys.println(Std.string(a14));
			return 1.5;
		};
			var c0:Int = 6;
			final f4:(Int) -> Int = function(d4:Int):Int {
				c0 += d4;
				return c0;
			};
			Sys.println(Std.string(f4(c0)));
			Sys.println(Std.string(c0));
			c0 = ((a15:Float, a16:Int) -> (-2))(1.0, c0);
			Sys.println(Std.string(((a17:Float, a18:String) -> false)(2.25, "x y")));
			FuzzDefaultAfterReference.each0((() -> 3)(), (a19:Int) -> {});
			c0 = FuzzDefaultAfterReference.fn0("", 3.14159);
			f4(f4(255));
			f4(FuzzDefaultAfterReference.fn3(c0, () -> "tab\t"));
			final fs0:Array<() -> Int> = [];
			for (i1 in 0...2) {
				final j0:Int = f4(65535);
				fs0.push(() -> i1 + j0);
			}
			for (g0 in fs0) {
				Sys.println(Std.string(g0()));
			}
			var v1:Int = f4(10);
			v1 = f4(0);
			FuzzDefaultAfterReference.each0((() -> 1000)(), (a20:Int) -> {});
			--v1;
			Sys.println(Std.string(c0));
			Sys.println(Std.string(v1));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
