interface I0 {
	function describe():String;
	function m0(p0:Float, p1:Int):Void;
}

class C0 implements I0 {
	public var f0:String = "\\";
	private var f1:Int = 255;
	public var f2:Bool = true;
	public static var s0:Int = 3;
	public static final s1:Int = 10;
	public function new(p8:Int, p9:Float) {
		this.f1 = p8;
		Sys.println(Std.string(3.14159));
	}
	public function m0(p2:Float, p3:Int):Void {
		Sys.println(Std.string(C0.s0));
		C0.s0 = 2;
		Sys.println(Std.string(p2));
		Sys.println(Std.string(p3));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(C0.s0));
	}
	public function describe():String {
		return "C0(" + "f0=" + (Std.string(this.f0)) + "," + "f1=" + (Std.string(this.f1)) + "," + "f2=" + (Std.string(this.f2)) + ")";
	}
}

class C1 extends C0 {
	public var f3:Float = 3.14159;
	private var f4:Float = 0.001;
	public function new(p10:Int, p11:Float, p12:Int) {
		super(p10, p11);
	}
	override public function m0(p4:Float, p5:Int):Void {
		super.m0(p4, p5);
		this.f1 = C0.s1;
		--C0.s0;
		Sys.println(Std.string(this.f0));
		Sys.println(Std.string(p4));
		Sys.println(Std.string(p5));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(this.f3));
		Sys.println(Std.string(this.f4));
	}
	override public function describe():String {
		return (super.describe()) + "/" + "C1(" + "f3=" + (Std.string(this.f3)) + "," + "f4=" + (Std.string(this.f4)) + ")";
	}
	public inline function m1(p6:Int):Float {
		var v0:Int = this.f1++;
		C0.s0++;
		++this.f1;
		Sys.println(Std.string(p6));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(this.f3));
		Sys.println(Std.string(this.f4));
		Sys.println(Std.string(v0));
		return this.f3;
	}
	public function m2():Float {
		var v1:C0 = new C0(this.f1, this.f3);
		++this.f1;
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(this.f3));
		Sys.println(Std.string(this.f4));
		return 3.14159;
	}
	public static function m3(p7:Int):Float {
		p7 = C0.s0;
		Sys.println(Std.string(p7));
		return (new C1((-255), 0.001, 1000)).f3;
	}
	public static function m4():String {
		var v2 = "caf\u00e9";
		v2 += C0.s1;
		Sys.println(Std.string(v2));
		return v2;
	}
}

class FuzzInterfaceCacheCopies {
	public static function fn0(a0:String, a1:Float, a2:Int):Float {
		var v3:I0 = new C1(0x7fffffff, a1, a2);
		final v4:C1 = new C1(a2, 100.0, 1000);
		var v5:I0 = v3;
		var v6 = "";
		Sys.println(Std.string(a0));
		Sys.println(Std.string(a1));
		Sys.println(Std.string(a2));
		Sys.println(Std.string(v6));
		return 1.0;
	}
	public static function even0(n0:Int):Bool return (n0 <= 0) ? true : odd0(n0 - 1);
	public static function odd0(n0:Int):Bool return (n0 <= 0) ? false : even0(n0 - 1);
	public static function fn1(a3:Float, a4:String, a5:Bool):String {
		--C0.s0;
		C0.s0 = 7;
		Sys.println(Std.string(a3));
		Sys.println(Std.string(a4));
		Sys.println(Std.string(a5));
		return a4;
	}
	static function main() {
		try {
			var v7:C1 = new C1(C0.s1, 0.5, 0x7fffffff);
			C0.s0 = 0xff;
			FuzzInterfaceCacheCopies.odd0(1);
			var v8:I0 = new C1(C0.s0, 1.0, 1);
			FuzzInterfaceCacheCopies.odd0(2);
			Sys.println((new C0((-1000), v7.f3)).describe());
			var v9:C0 = new C0((-3), (-3.14159));
			Sys.println(Std.string(C0.s0));
			var v10 = 0x7fffffff;
			final v11:String = (new C0(2, v7.f3)).describe();
			v9.f0 = "a";
			Sys.println(Std.string(v11));
			(new C1(++v10, v7.f3, 255)).describe();
			Sys.println(Std.string(v10));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
