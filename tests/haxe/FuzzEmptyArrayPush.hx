class FuzzEmptyArrayPush {
	public static function hxsInt64(v:Int):haxe.Int64 return haxe.Int64.ofInt(v);
	public static function hxsMake64(h:Int, l:Int):haxe.Int64 return haxe.Int64.make(h, l);
	static function dyn0(v:Dynamic):Dynamic {
		return v;
	}
	public static function fib0(n0:Int):Int {
		if (n0 < 2) return n0;
		return fib0(n0 - 1) + fib0(n0 - 2);
	}
	public static function fn0(a0:Bool, d0:String = "d"):Void {
		a0 = ((cast (dyn0("line\n") + '$$5') : String) != ({ var t0:Array<String> = ['', "123", d0, '']; t0[(((1000) & 0x7fffffff) % t0.length)]; }));
		var nv0:Null<Int> = (if ((2.5e-2 > Math.NEGATIVE_INFINITY)) (null : Null<Int>) else (cast (dyn0(1000) - 1) : Int));
		nv0 ??= ({ var t2:Array<Int> = ({ var t1:Array<Bool> = [true]; t1.map(function(x0:Bool):Int { return 2; }); }); t2[((((d0.length == 0 ? 0 : (d0.charCodeAt((0xff & 0xff) % d0.length) ?? 0))) & 0x7fffffff) % t2.length)]; });
		if (nv0 != null) {
			Sys.println(Std.string((nv0 + 1)));
		} else {
			Sys.println("nv0 is null");
		}
		d0 += Std.string(({ var t4:Array<Bool> = ({ var t3:Array<String> = [d0]; t3.map(x1 -> true); }); t4[((("hello".length) & 0x7fffffff) % t4.length)]; })).substr(0, 8);
		a0 = (((null : Null<String>) ?? d0) != cast(dyn0("line\n"), String));
		Sys.println(Std.string(a0));
		Sys.println(Std.string(d0));
	}
	public static function fn1(a1:String, ?d1:Int):String {
		final d1n:Int = (d1 == null) ? 3 : d1;
		a1 += Std.string(('' + (StringTools.contains('it\'s', "a")) + '-v: $a1|a=${(a1 > a1)}')).substr(0, 8);
		var d2:Dynamic = ({ var t6:Array<Int> = ({ var t5:Array<Int> = [d1n]; ({ var r0:Array<Int> = t5.copy(); r0.reverse(); r0; }); }); t6[((((a1.length == 0 ? 0 : (a1.charCodeAt((100 & 0xff) % a1.length) ?? 0))) & 0x7fffffff) % t6.length)]; });
		d2 *= Math.pow(3, Std.int(Math.pow(5, 255 & 7)) & 7);
		Sys.println(Std.string(d2));
		a1 += Std.string(haxe.Int64.toStr(((FuzzEmptyArrayPush.hxsInt64((a1.length == 0 ? 0 : (a1.charCodeAt((d1n & 0xff) % a1.length) ?? 0))) + 33) / haxe.Int64.ofInt(9)))).substr(0, 8);
		Sys.println(Std.string(a1));
		return ('v: ${(a1.indexOf("zz") == 0)} and v: ' + ((~/\d+/).match("123")) + '');
	}
	public static function fn2(a2:Int):Int {
		var d3:Dynamic = FuzzEmptyArrayPush.fib0(0);
		d3 -= a2;
		Sys.println(Std.string(d3));
		d3 = ({ var t7:Dynamic = (haxe.Int64.compare((haxe.Int64.parseString("1234567890123") / haxe.Int64.ofInt(7)), FuzzEmptyArrayPush.hxsInt64((-0x7fffffff))) == 0); t7; });
		Sys.println(Std.string(a2));
		return Math.round(Math.sqrt(Math.abs((cast dyn0((-3.14159)) : Float))));
	}
	public static function rec0(n1:Int, acc0:Int):Int {
		if (n1 <= 0) return acc0;
		Sys.println(Std.string((Std.isOfType(({ var t8:Dynamic = 0x7fffffff; t8; }), Bool) : Bool)));
		var v0:Bool = ('' <= (([1.0] : Array<Float>) : Array<Float>).join("-").substr(0, 24));
		return rec0(n1 - 1, acc0 + Std.int(Math.abs(Std.int(Math.pow(4, acc0 & 7))) % 1000));
	}
	static function main() {
		try {
			FuzzEmptyArrayPush.fn0(((haxe.Int64.compare((haxe.Int64.or(FuzzEmptyArrayPush.hxsInt64((Std.parseInt("12") ?? 0)), FuzzEmptyArrayPush.hxsMake64(0x7fffffff, 7)) | (haxe.Int64.parseString("9007199254740993") >>> 13)), haxe.Int64.add(haxe.Int64.neg(haxe.Int64.parseString("0")), (FuzzEmptyArrayPush.hxsMake64((-1), 123456) >>> 39))) > 0) : Bool), ({ var t10:Array<String> = ({ var t9:Array<Int> = [0x10, (-123456), (Std.parseInt("0") ?? 0), 0xff]; t9.map(function(x2:Int):String return 'x\ty'); }); t10[(((((["\\"] : Array<String>).indexOf("line\n"))) & 0x7fffffff) % t10.length)]; }));
			Sys.println(Std.string((function():Int { var re0 = ~/l+/i; return re0.match("hello".toUpperCase()) ? re0.matchedPos().pos : -1; })()));
			FuzzEmptyArrayPush.fib0(2);
			var v1:Float = Math.min(((untyped ((-2.5e-2) + Std.parseFloat("0.25"))) : Float), Math.PI);
			v1 = (cast (dyn0((cast (dyn0(Std.parseFloat("1.5")) - (Std.parseInt("0x1F") ?? 0)) : Float)) - (cast ({ var t11:Dynamic = 123456; t11; }) : Int)) : Float);
			var sb0 = new StringBuf();
			sb0.addChar(65 + 1); sb0.addChar(65 + 0);
			var sbs0 = sb0.toString();
			var sbn0 = sb0.length;
			var nv1:Null<Int> = (null : Null<Int>);
			if (nv1 != null) {
				Sys.println(Std.string((nv1 + 1)));
			} else {
				Sys.println("nv1 is null");
			}
			Sys.println(Std.string(haxe.Int64.isNeg(FuzzEmptyArrayPush.hxsMake64(Std.int(Math.max(100, sbn0)), sbs0.length))));
			Sys.println(Std.string(v1));
			Sys.println(Std.string(sbs0));
			Sys.println(Std.string(sbn0));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
