class FuzzReusedArrayRegister {
	public static function sel0(flag0:Bool, a0:(Int) -> Int, b0:(Int) -> Int):(Int) -> Int {
		return flag0 ? a0 : b0;
	}
	public static function fold0(f0:(Int, Int) -> Int, n0:Int, acc0:Int):Int {
		for (i0 in 0...3) {
			if (i0 == n0) continue;
			acc0 = f0(acc0, i0);
		}
		return acc0;
	}
	public static function fn0(a1:Float):(Int, Int) -> Int {
		FuzzReusedArrayRegister.sel0(({ var t0:Array<Bool> = [true, false, false, true]; t0[(((1) & 0x7fffffff) % t0.length)]; }), (a2:Int) -> (-0x10), FuzzReusedArrayRegister.sel0(false, (a3:Int) -> 0, (a4:Int) -> 3));
		FuzzReusedArrayRegister.fold0(FuzzReusedArrayRegister.fold0.bind((a5:Int, a6:Int) -> 1000), (255 | 123456), FuzzReusedArrayRegister.fold0((a7:Int, a8:Int) -> a8, 42, 1));
		Sys.println(Std.string(a1));
		return (true ? (a9:Int, a10:Int) -> 1 : (a11:Int, a12:Int) -> a11--);
	}
	public static function fn1(a13:Float, d0:String = "d"):Void {
		Sys.println(("[" + ([255, 7] : Array<Int>).map(e0 -> Std.string(e0)).join(",") + "]"));
		Sys.println(Std.string(a13));
		Sys.println(Std.string(d0));
	}
	public static function fn2(?d1:Int, ?d2:String):Void {
		final d1n:Int = (d1 == null) ? 31 : d1;
		final d2n:String = (d2 == null) ? "d" : d2;
		var v0 = ((-0x7fffffff) + 1000);
		var v1:Bool = ({ var t1:Array<Bool> = [false, true, false]; t1[(((d1n) & 0x7fffffff) % t1.length)]; });
		var v2:(Int, Int) -> Int = FuzzReusedArrayRegister.fn0(0.5);
		++v0;
		Sys.println(Std.string(v0));
		Sys.println(Std.string(v1));
	}
	public static function fib0(n1:Int):Int {
		if (n1 < 2) return n1;
		return fib0(n1 - 1) + fib0(n1 - 2);
	}
	public static function fn3(a14:Bool, a15:Int, ...r:Int):Array<Bool> {
		var tot0:Int = 0;
		for (x0 in r) tot0 += x0;
		final cnt0 = r.length;
		var v3:Array<Float> = ((a16:Float) -> ([0.0] : Array<Float>))((-1.5));
		tot0 |= Std.int(tot0 / (1 + (tot0 & 15)));
		v3.reverse();
		var f1:() -> Float = (a14 ? () -> v3[(((65535) & 0x7fffffff) % v3.length)] : () -> v3[(((tot0) & 0x7fffffff) % v3.length)]);
		Sys.println(Std.string(a14));
		Sys.println(Std.string(a15));
		Sys.println(Std.string(tot0));
		return [a14];
	}
	static function main() {
		try {
			Sys.println(("[" + ((({ var t2:Array<Array<String>> = [(["tab\t", "x y", "caf\u00e9"] : Array<String>), ["a", "q\"uote", "x y", ""]]; [for (it0 in t2.iterator()) (["a", it0[((((-42)) & 0x7fffffff) % it0.length)], it0[(((0) & 0x7fffffff) % it0.length)], "123"] : Array<String>)]; }) : Array<Array<String>>) : Array<Array<String>>).map(e1 -> ("[" + (e1 : Array<String>).map(e2 -> Std.string(e2)).join(",") + "]")).join(",") + "]"));
			Sys.println(Std.string(((["hello", "q\"uote", "hello"] : Array<String>).lastIndexOf("tab\t"))));
			FuzzReusedArrayRegister.fn1((100.0 + 1.0));
			Sys.println(Std.string((255 + "x y")));
			function fn4(a17:Bool, a18:Bool):String {
				final b1:() -> Int = FuzzReusedArrayRegister.fold0.bind(FuzzReusedArrayRegister.fn0(1.5), (3 | 0), (0 >> 10));
				Sys.println(("[" + (({ var t4:Array<Int> = [(-1), 3, 255, 3]; t4.map(x1 -> false); }) : Array<Bool>).map(e3 -> Std.string(e3)).join(",") + "]"));
				a17 = true;
				Sys.println(Std.string(a17));
				Sys.println(Std.string(a18));
				return ({ var t5:Array<String> = ["123"]; t5[(((255) & 0x7fffffff) % t5.length)]; });
			}
			var v4:Array<Array<Int>> = ({ var t6:Array<Array<Int>> = ([[255], [(-1000), 3, 10, 2]] : Array<Array<Int>>); ({ var r0:Array<Array<Int>> = t6.copy(); r0.sort((a, b) -> a.length - b.length); r0; }); });
			if (v4.length < 6) v4.push([42]);
			Sys.println(Std.string(("tab\t" + "line\n")));
			v4 = ({ var t8:Array<Array<Int>> = [v4[(((123456) & 0x7fffffff) % v4.length)], [3, 10, 7, (-65535)], [0x7fffffff], [1, 10]]; t8.filter(function(x2:Array<Int>):Bool return true).concat([v4[(((0x7fffffff) & 0x7fffffff) % v4.length)]]).slice(0, 8); });
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
