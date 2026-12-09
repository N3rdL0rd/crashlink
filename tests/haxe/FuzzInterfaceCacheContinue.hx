interface I0 {
	function describe():String;
	function m0(p0:String):Int;
}

class C0 implements I0 {
	public var f0:Bool = false;
	public var f1(default, null):Int = 1;
	public static var s0:Int = (-2);
	public static final s1:Int = 0x7fffffff;
	public function new(p8:Int, p9:Int) {
		for (i0 in 2...4) {
			p9--;
			p8++;
			if (false) break;
			Sys.println(Std.string(p9));
		}
	}
	public function m0(p1:String):Int {
		for (i1 in 0...(1 + (this.f1++ & 3))) {
			C0.s0++;
		}
		for (i2 in 1...(1 + (2 & 3))) {
			C0.s0 ^= this.f1;
		}
		Sys.println(Std.string(p1));
		Sys.println(Std.string(this.f0));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(C0.s0));
		return (new C1(C0.s1, C0.s0, 0.5)).f1;
	}
	public function describe():String {
		return "C0(" + "f0=" + (Std.string(this.f0)) + "," + "f1=" + (Std.string(this.f1)) + ")";
	}
	public function m1(p2:String, p3:String):String {
		this.f1 |= C0.s0;
		Sys.println(Std.string(p2));
		Sys.println(Std.string(p3));
		Sys.println(Std.string(this.f0));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(C0.s0));
		return p2;
	}
	public static function m2(p4:Int):Float {
		C0.s0--;
		Sys.println(Std.string(p4));
		Sys.println(Std.string(C0.s0));
		return 3.14159;
	}
}

class C1 extends C0 {
	private var f2:Float = 1e3;
	public function new(p10:Int, p11:Int, p12:Float) {
		super(p10, p11);
		this.f2 = p12;
		p11 = p10;
	}
	override public function m0(p5:String):Int {
		var s2:Int = super.m0(p5);
		s2++;
		var n0 = 0;
		do {
			n0++;
			C0.s0 = (new C1(0x10, n0, 1.0)).f1;
			Sys.println(Std.string(false));
			if (false) continue;
			this.f0 = false;
		} while (n0 < 4);
		Sys.println(Std.string(p5));
		Sys.println(Std.string(this.f0));
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(s2));
		return n0;
	}
	override public function describe():String {
		return (super.describe()) + "/" + "C1(" + "f2=" + (Std.string(this.f2)) + ")";
	}
	public function m3(p6:Bool, p7:String):Int {
		Sys.println(Std.string("\\"));
		Sys.println(Std.string(p6));
		Sys.println(Std.string(p7));
		Sys.println(Std.string(this.f0));
		Sys.println(Std.string(this.f2));
		return C0.s0;
	}
	public static function m4():String {
		for (i3 in 0...4) {
			Sys.println(Std.string(2.25));
			var v0:Float = 3.14159;
			v0 = 2.25;
		}
		--C0.s0;
		Sys.println(Std.string(""));
		return "tab\t";
	}
	public static inline function m5():Float {
		var v1:Bool = (new C1(1000, 10, 0.5)).f0;
		var v2:C0 = new C1(0x10, 1000, 2.25);
		for (i4 in 0...3) {
			v1 = v2.f0;
			if (v1) continue;
		}
		Sys.println(Std.string(v1));
		return 3.14159;
	}
}

class FuzzInterfaceCacheContinue {
	public static function fn0(a0:Bool, a1:Float, ?d0:Int):Float {
		final d0n:Int = (d0 == null) ? 29 : d0;
		for (i5 in 0...4) {
			Sys.println(Std.string(a0));
			var v3 = i5;
		}
		for (i6 in 2...3) {
			C0.s0++;
			var v4:C1 = new C1(C0.s0, i6, (-0.5));
		}
		Sys.println(Std.string(a0));
		Sys.println(Std.string(a1));
		return 0.001;
	}
	public static function fn1(a2:Int, ?d1:String, ?d2:Float):Int {
		final d1n:String = (d1 == null) ? "d" : d1;
		final d2n:Float = (d2 == null) ? -3.5 : d2;
		var n1 = 0;
		do {
			n1++;
			a2 *= (new C1(n1, ++a2, d2n)).m0(d1n);
			Sys.println((new C1(a2--, a2, 1e3)).describe());
		} while (n1 < 4);
		++a2;
		Sys.println(Std.string(a2));
		return a2--;
	}
	static function main() {
		try {
			--C0.s0;
			for (i7 in 0...(1 + ((new C1(C0.s1, (-7), 1.5)).m0("") & 3))) {
				(new C1(C0.s0, i7, 0.001)).m1(C1.m4(), (new C0(i7, i7)).m1("123", "Zed"));
				C0.s0 += (new C1(C0.s1, i7, 1.0)).f1;
				C0.s0 = (new C0(42, C0.s1)).m0("tab\t");
				C0.s0 = C0.s0;
			}
			for (i8 in 2...(1 + ((new C1(65535, 42, 0.001)).m0("caf\u00e9") & 3))) {
				--C0.s0;
			}
			Sys.println(Std.string("tab\t"));
			for (i9 in 0...3) {
				C0.s0++;
				Sys.println((new C1(C0.s0, i9, 1e3)).describe());
			}
			--C0.s0;
			for (i10 in 0...(1 + (C0.s1 & 3))) {
				(new C1(C0.s0, i10, 1.0)).describe();
				var v5:I0 = new C1(1, C0.s1, 100.0);
				v5 = new C1(i10, i10, 0.001);
			}
			var v6 = 123456;
			Sys.println(Std.string(v6));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
