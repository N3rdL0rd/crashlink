class Boom0 extends haxe.Exception {
	public var code:Int;
	public function new(code:Int) {
		super("err" + code);
		this.code = code;
	}
	override public function toString():String {
		return "Boom0(" + code + ")";
	}
}

class Crate0 {
	public var code:Int;
	public function new(code:Int) {
		this.code = code;
	}
	public function toString():String {
		return "Crate0(" + code + ")";
	}
}

class FuzzCatchVarShadow {
	static function thr0(a:Int):Int {
		if ((a & 1) == 1) throw a * 2;
		return a * 3;
	}
	static function thr1(a:Int):Int {
		try { return thr0(a + 1); } catch (e:Dynamic) { throw e; }
	}
	static function thr2(a:Int):Int {
		return thr0(a - 1) + 1;
	}
	static function thr3(a:Int):Int {
		if (a < 2) throw new Boom0(a);
		return a * 3;
	}
	static function safe0(a:Int):Int {
		try { return thr0(a); }
		catch (e:Int) { return e; }
	}
	static function safe1(a:Int):Int {
		try { return thr1(a); }
		catch (e:Int) { return e; }
		catch (e:haxe.Exception) { return e.message.length; }
	}
	static function safe2(a:Int):Int {
		try { return thr2(a); }
		catch (e:Int) { return e; }
	}
	static function safe3(a:Int):Int {
		try { return thr3(a); }
		catch (e:Boom0) { return e.code; }
		catch (e:Dynamic) { return -1; }
	}
	public static function fn0(a0:Bool, a1:Float, a2:Float):Void {
		FuzzCatchVarShadow.safe1(FuzzCatchVarShadow.safe2(7));
		try {
			if (false) throw new Boom0(FuzzCatchVarShadow.safe2(7));
			Sys.println(Std.string(FuzzCatchVarShadow.safe3(7)));
			a2 = 100.0;
			a2 = a1;
			if ((try (if (true) throw 65535 else false) catch (e0:Dynamic) a0)) throw (try "a" catch (e1:Dynamic) "x y");
			if (true) throw new Boom0(3);
		} catch (e2:String) {
			Sys.println("handler " + e2);
		} catch (e3:Crate0) {
			Sys.println("caught " + "c" + e3.code);
		} catch (e4:Int) {
			Sys.println("caught " + Std.string(e4));
		} catch (e5:Dynamic) {
			Sys.println("caught " + Std.string(e5));
		}
		Sys.println(Std.string(a0));
		Sys.println(Std.string(a1));
		Sys.println(Std.string(a2));
	}
	public static function fn1(a3:Int, a4:Float):String return "a";
	static function main() {
		try {
			var v0:Bool = false;
			v0 = true;
			final v1:Float = (try (if (false) throw new Boom0(123456) else 100.0) catch (e6:Dynamic) 1.0);
			v0 = (try false catch (e7:haxe.Exception) false);
			Sys.println(Std.string(FuzzCatchVarShadow.fn1(0x7fffffff, 1e3)));
			var v2:Float = v1;
			var v3:Float = 1.5;
			v2 = (try (if (v0) throw new Crate0(100) else 2.5e-2) catch (e8:haxe.Exception) (-1.5));
			Sys.println(Std.string(FuzzCatchVarShadow.safe0(0)));
			v2 -= 0.001;
			try {
				Sys.println(Std.string((try thr0(7) catch (e9:Dynamic) 65535)));
			} catch (e10:String) {
				Sys.println("caught " + e10);
			}
			v2 = (try (if (true) throw "q\"uote" else 100.0) catch (e11:Dynamic) v3);
			v2 -= 0.0;
			Sys.println(Std.string(42));
			Sys.println(Std.string(v0));
			Sys.println(Std.string(v2));
			Sys.println(Std.string(v3));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
