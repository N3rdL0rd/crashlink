typedef Pt0 = {count:String, ?name:Bool};

typedef Pt1 = Pt0 & {h:String};

interface I0 {
	function describe():String;
	function m0(p0:Int):Void;
}

class C0 implements I0 {
	public final f0:Bool;
	private var f1:Int = 1;
	public var f2:String = "q\"uote";
	public static final s0:Int = 100;
	public static final s1:Int = 7;
	public function new(p11:String) {
		this.f0 = (true != true);
		this.f2 = p11;
		for (i0 in 1...4) {
			var v0:Pt1 = ({count: p11, h: this.f2, name: this.f0});
			C1.s3 = (++this.f1 - 0xff);
			v0.name = (this.f1 <= 1);
		}
	}
	public function m0(p1:Int):Void {
		var v1:Float = (1.0 / (1.0 + Math.abs(1e3)));
		Sys.println(Std.string(p1));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(v1));
	}
	public function describe():String {
		return "C0(" + "f0=" + (Std.string(this.f0)) + "," + "f1=" + (Std.string(this.f1)) + "," + "f2=" + (Std.string(this.f2)) + ")";
	}
	public static function m1(p2:String, p3:Bool):Float {
		p2 = Std.string((p2 + "a")).substr(0, 40);
		Sys.println(Std.string(p2));
		Sys.println(Std.string(p3));
		return ((-2.25) * 2.5e-2);
	}
	public static function m2(p4:Bool):Float {
		for (i1 in 2...(1 + (1 & 3))) {
			var v2:C1 = new C1("123", 65535);
			var wide0:Pt1 = (p4 ? ({h: "tab\t", name: v2.f0, count: v2.f2}) : ({name: p4, h: "x y", count: "line\n"}));
			var narrow0:Pt0 = wide0;
			Sys.println(FuzzInterfaceCacheLoop.showAnon0(narrow0));
			narrow0.count = wide0.count;
			v2.f2 += "";
		}
		var v3:I0 = new C1("", 123456);
		Sys.println(Std.string(p4));
		return Math.sqrt(Math.abs(0.5));
	}
}

class C1 extends C0 {
	public var f3:Int = 0xff;
	private var f4:Bool = false;
	public var f5:String = "\\";
	public var f6(get, set):Int;
	var _f6:Int = 0;
	function get_f6():Int return -_f6;
	function set_f6(v:Int):Int {
		_f6 = v & 255;
		return _f6;
	}
	public static final s2:Int = 7;
	public static var s3:Int = 0x7fffffff;
	public function new(p12:String, p13:Int) {
		super(p12);
		this.f3 = p13;
		C1.s3++;
		this.f1 = Std.int(p13 / 3);
	}
	override public function m0(p5:Int):Void {
		super.m0(p5);
		this.f6 |= this.f3;
		Sys.println(({ var m8:Map<Int, String> = ([0 => this.f2, 1 => this.f2, 6 => "q\"uote", 9 => "q\"uote"] : Map<Int, String>); var ks0:Array<Int> = [for (k in m8.keys()) k]; ks0.sort((a, b) -> Reflect.compare(a, b)); "{" + ks0.map(k0 -> Std.string(k0) + "=" + Std.string(m8[k0])).join(",") + "}"; }));
		Sys.println(Std.string(p5));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f3));
		Sys.println(Std.string(this.f4));
		Sys.println(Std.string(this.f6));
		Sys.println(Std.string(C1.s3));
	}
	override public function describe():String {
		return (super.describe()) + "/" + "C1(" + "f3=" + (Std.string(this.f3)) + "," + "f4=" + (Std.string(this.f4)) + "," + "f5=" + (Std.string(this.f5)) + "," + "f6=" + (Std.string(this.f6)) + ")";
	}
	public function m3(p6:String, p7:Bool):String {
		Sys.println(Std.string((this.f6 % 3)));
		final v4:Bool = (p7 ? this.f0 : p7);
		this.f3++;
		Sys.println(Std.string(p6));
		Sys.println(Std.string(p7));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f3));
		Sys.println(Std.string(this.f4));
		Sys.println(Std.string(this.f6));
		Sys.println(Std.string(C1.s3));
		return ("x y" + this.f2);
	}
	public function m4():Bool {
		C1.s3 = (new C1(this.f2, 100)).f3;
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f3));
		Sys.println(Std.string(this.f4));
		Sys.println(Std.string(this.f6));
		Sys.println(Std.string(C1.s3));
		return (true != this.f4);
	}
	public static function m5(p8:Int, p9:String):Void {
		var v5:Pt0 = ({name: false, count: "q\"uote"});
		Sys.println(Std.string(p8));
		Sys.println(Std.string(p9));
		Sys.println(Std.string(C1.s3));
	}
	public static function m6(p10:Int):Bool {
		var v6 = (C1.s2 - 1);
		Sys.println(Std.string(p10));
		Sys.println(Std.string(C1.s3));
		Sys.println(Std.string(v6));
		return (true || true);
	}
}

@:keep
class Acc {
	public final base:Int;
	public var total:Int = 0;

	public function new(base:Int) {
		this.base = base;
	}

	public inline function bump(by:Int):Int {
		total += by * by;
		return total + base;
	}

	public inline function twice(by:Int):Int {
		return bump(by) + bump(by);
	}

	@:analyzer(no_optimize) public function peek():Int {
		return total - base;
	}

	public inline function describe():String {
		return base + ":" + total;
	}
}

class FuzzInterfaceCacheLoop {
	public static function showAnon0(p:Pt0):String {
		return "{count=" + Std.string(p.count) + ", name=" + (p.name == null ? "null" : Std.string(p.name)) + "}";
	}
	public static function showAnon1(p:Pt1):String {
		return "{count=" + Std.string(p.count) + ", name=" + (p.name == null ? "null" : Std.string(p.name)) + ", h=" + Std.string(p.h) + "}";
	}
	static inline final KI = 15;
	static final KS = "meta";
	static inline var KF = 10.0;
	static inline final KB = false;
	extern inline static function h0(p14:String, p15:Int):Bool {
		return ({ var m9:Map<String, Int> = (["a" => p15++, "dd" => C0.s1, "e" => 0x10] : Map<String, Int>); m9.exists("k3"); });
	}
	@:keep static function h1(p16:String, p17:String, p18:Float):Bool {
		p16 = p16.substr(0, 8);
		p17 = p17.substr(0, 8);
		p17 += new Acc(0x10).bump(7);
		p18 = (C1.s2 + 2.25);
		return h0(p16, (-7));
	}
	@:analyzer(no_local_dce) static inline function h2(p19:Float, p20:Int):Bool {
		@:analyzer(no_copy_propagation) Sys.println(Std.string((new C1("Zed", KI)).f5));
		return h0("\\", C1.s2);
	}
	@:noInline static inline function h3(p21:Int, p22:Int, p23:Bool):String {
		--p21;
		--C1.s3;
		return (p23 ? KS : "x y");
	}
	public static function fn0(a0:Int, ?d0:Float):Float {
		final d0n:Float = (d0 == null) ? -3.5 : d0;
		var n0 = 0;
		do {
			n0++;
			var c0 = (KB ? n0 : n0);
			Sys.println(Std.string(h0(KS, c0++)));
			Sys.println(c0);
		} while (n0 < 3);
		var n1 = 0;
		do {
			n1++;
			Sys.println(FuzzInterfaceCacheLoop.showAnon0((KB ? ({count: KS, name: KB}) : ({name: KB, count: "Zed"}))));
			Sys.println(({ var m10:Map<String, Float> = (false ? new Map<String, Float>() : (["c" => KF, "dd" => 2.25] : Map<String, Float>)); var ks1:Array<String> = [for (k in m10.keys()) k]; ks1.sort((a, b) -> Reflect.compare(a, b)); "{" + ks1.map(k1 -> Std.string(k1) + "=" + Std.string(m10[k1])).join(",") + "}"; }));
			Sys.println(FuzzInterfaceCacheLoop.showAnon1(({count: KS, name: KB, h: "hello"})));
		} while (n1 < 5);
		--C1.s3;
		(new C1(KS, C1.s3)).m0(({ var m11:Map<String, String> = (["a" => "x y", "b" => "q\"uote", "c" => KS, "dd" => KS] : Map<String, String>); [for (k in m11.keys()) k].length; }));
		Sys.println(Std.string(a0));
		return (d0n + d0n);
	}
	public static function fn1(a1:Int, a2:String):Bool {
		final v7:C0 = new C0("");
		C1.s3++;
		a2 = ({ var m12:Map<Int, String> = new Map<Int, String>(); (m12.get((C1.s3 & 7)) ?? KS); });
		for (i2 in 0...4) {
			var c1 = (@:analyzer(no_fusion) (0x7fffffff));
			Sys.println(Std.string(h2((- KF), --c1)));
			Sys.println(c1);
			a2 = KS;
			@:analyzer(no_optimize) var m13:Int = 3;
			(new C1(v7.f2, KI)).m0((new Acc(C0.s1)).peek());
		}
		Sys.println(Std.string(a1));
		Sys.println(Std.string(a2));
		return h0("tab\t", KI);
	}
	public static function fn2(a3:Map<String, Int>):Void {
		var c2 = Std.int((-0x10) / 7);
		Sys.println(Std.string(h0(FuzzInterfaceCacheLoop.showAnon0(({name: true, count: KS})), (c2 += 2))));
		Sys.println(c2);
		C1.s3++;
		for (i3 in 2...(1 + (Math.floor(100.0) & 3))) {
			var v8:I0 = new C1(KS, 0xff);
		}
	}
	public static inline function fn3(a4:Bool, a5:Bool):Int {
		@:analyzer(no_local_dce) {
			--C1.s3;
			@:analyzer(no_optimize) Sys.println(Std.string(({ var m14:Map<Int, Int> = new Map<Int, Int>(); (m14.get(2) ?? KI); })));
			(new Acc((-100))).bump(Math.ceil((-1e3)));
		}
		Sys.println(Std.string(a4));
		Sys.println(Std.string(a5));
		return ({ var m15:Map<Int, Int> = ([2 => C1.s3] : Map<Int, Int>); (m15.exists((KI % 4)) ? m15[(KI % 4)] : 2); });
	}
	public static function fn4(a6:Bool, a7:Int):Void {
		@:analyzer(no_fusion) {
			@:analyzer(no_copy_propagation) var m16:Int = 0xff;
			Sys.println(({ var m17:Map<String, String> = (["c" => KS, "dd" => "123", "e" => "x y"] : Map<String, String>); var ks2:Array<String> = [for (k in m17.keys()) k]; ks2.sort((a, b) -> Reflect.compare(a, b)); "{" + ks2.map(k2 -> Std.string(k2) + "=" + Std.string(m17[k2])).join(",") + "}"; }));
			C1.s3++;
			--C1.s3;
		}
		var v9:Map<Int, Bool> = (new haxe.ds.IntMap<Bool>() : Map<Int, Bool>);
		var wide1:Pt1 = (KB ? ({name: a6, count: KS, h: "\\"}) : ({count: "hello", name: a6, h: "a"}));
		var narrow1:Pt0 = wide1;
		Sys.println(FuzzInterfaceCacheLoop.showAnon0(narrow1));
		a7++;
		Sys.println(Std.string(a6));
		Sys.println(Std.string(a7));
	}
	static function main() {
		try {
			C1.s3 = (KI % 7);
			var v10:C0 = new C1(KS, 1000);
			var v11 = ({ var m19:Map<Int, String> = ([0 => KS, 1 => "123", 8 => KS, 9 => v10.f2] : Map<Int, String>); [for (k in m19.keys()) k].length; });
			Sys.println((new C1(KS, 65535)).describe());
			(new Acc(KI)).bump(KI);
			Sys.println(Std.string(KS));
			C1.m5(new Acc(C0.s1).twice(v11), h3(v11, KI, false));
			FuzzInterfaceCacheLoop.fn4(v10.f0, (KI | C1.s2));
			v10.f2 = "-";
			for (i4 in 1...(1 + ((0 % 3) & 3))) {
				if ((KB ? v10.f0 : v10.f0)) break;
				((v10.f0 ? new C1("line\n", 42) : new C0(v10.f2))).m0((KI + i4));
				var c3 = Std.int(v11++ / 7);
				Sys.println(Std.string(h2(C0.m1("x y", KB), (c3 * c3))));
				Sys.println(c3);
			}
			v10 = new C0(v10.f2);
			v11 |= (KI - C0.s0);
			Sys.println(Std.string(v11));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
