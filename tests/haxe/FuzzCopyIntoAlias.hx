enum Shape0 {
	Neg(p0:Float, p1:Int, p2:Int);
	Leaf;
	Pt(p0:Int);
}

enum Tree0 {
	Rect(p0:Int, p1:Float, p2:Bool);
	Box;
	Empty(p0:Tree0);
	Wrap(p0:Tree0, p1:Int, p2:Tree0);
	Bit(p0:Shape0, p1:Float, p2:Int);
}

enum Shape1 {
	Node(p0:Float, p1:Int, p2:String);
	Circle(p0:Int);
	Num;
}

enum abstract Color0(String) {
	var Pink = "pink";
	var Red = "red";
	var Gray = "gray";
	public inline function value():String { return this; }
}

class FuzzCopyIntoAlias {
	public static function describe0(e:Shape0):String {
		return switch (e) { case Neg(d0, d1, d2): "Neg(" + Std.string(d0) + ", " + Std.string(d1) + ", " + Std.string(d2) + ")"; case Leaf: "Leaf"; case Pt(d3): "Pt(" + Std.string(d3) + ")"; };
	}
	public static function matchOn0(e:Shape0):Bool {
		return (switch (e) { case Leaf: (["line\n"] : Array<String>).contains((Color0.Red).value()); default: (Color0.Pink != Color0.Red); });
	}
	public static function matchOn1(e:Shape0):Int {
		return (switch (e) { case Neg(b0, b1, _): (switch (e) { case Pt(_): 2; case _: b1; }); case _: (switch (Color0.Gray) { case Color0.Pink: 0; case Gray if (true): 0; case Red if (true): 0x10; case Red: 0xff; default: 255; }); });
	}
	public static function describe1(e:Tree0):String {
		return switch (e) { case Rect(d4, d5, d6): "Rect(" + Std.string(d4) + ", " + Std.string(d5) + ", " + Std.string(d6) + ")"; case Box: "Box"; case Empty(d7): "Empty(" + FuzzCopyIntoAlias.describe1(d7) + ")"; case Wrap(d8, d9, d10): "Wrap(" + FuzzCopyIntoAlias.describe1(d8) + ", " + Std.string(d9) + ", " + FuzzCopyIntoAlias.describe1(d10) + ")"; case Bit(d11, d12, d13): "Bit(" + FuzzCopyIntoAlias.describe0(d11) + ", " + Std.string(d12) + ", " + Std.string(d13) + ")"; };
	}
	public static function matchOn2(e:Tree0):Float {
		switch (e) {
			case Empty(_) | Tree0.Bit(_) | Tree0.Rect(_, _, _):
				e = Tree0.Rect((-0x7fffffff), 0.5, false);
				return 2.5e-2;
			default:
				return ({ var t0:Array<Float> = ([0.0, 1e3, 1e3, 2.5e-2] : Array<Float>); t0[(((42) & 0x7fffffff) % t0.length)]; });
		}
		return (-0.001);
	}
	public static function matchOn3(e:Tree0):Shape1 {
		return (switch (e) { case Bit(b2, _, b3): (switch (Shape1.Node(0.5, 3, (Color0.Red).value())) { case Num: Shape1.Num; default: Shape1.Node(1.0, 0, "tab\t"); }); default: Shape1.Num; });
	}
	public static function fold0(e:Tree0):Float {
		return switch (e) { case Rect(f0, f1, f2): (((0.5 - f0) - f1) + (f2 ? 1 : 0)); case Box: 0.5; case Empty(f3): (0.5 + fold0(f3)); case Wrap(f4, f5, f6): (((0.5 - fold0(f4)) - f5) - fold0(f6)); case Bit(f7, f8, f9): ((0.5 + f8) + f9); };
	}
	public static function describe2(e:Shape1):String {
		return switch (e) { case Node(d14, d15, d16): "Node(" + Std.string(d14) + ", " + Std.string(d15) + ", " + Std.string(d16) + ")"; case Circle(d17): "Circle(" + Std.string(d17) + ")"; case Num: "Num"; };
	}
	public static function matchOn4(e:Shape1):String {
		switch (e) {
			case Node(b4, b5, b6):
				e = Shape1.Num;
				return b6;
			case Circle(_):
				Sys.println(Std.string(({ var t1:Array<String> = ["hello", (Color0.Gray).value()]; t1[(((255) & 0x7fffffff) % t1.length)]; })));
				return (switch (Shape0.Neg((-0.001), 0, 65535)) { case Neg(_, _, _) | Leaf | Pt(_): (Color0.Gray).value(); });
			case _:
				Sys.println(FuzzCopyIntoAlias.describe3(Color0.Gray));
				return ({ var t2:Array<String> = ["tab\t", (Color0.Gray).value(), (Color0.Pink).value(), "caf\u00e9"]; t2[(((0x10) & 0x7fffffff) % t2.length)]; });
		}
		return (switch (Color0.Pink) { case Pink | Red | Gray: (Color0.Gray).value(); });
	}
	public static function describe3(e:Color0):String {
		return switch (e) { case Pink: "Pink"; case Red: "Red"; case Gray: "Gray"; };
	}
	public static function matchOn5(e:Color0):Shape1 {
		return (switch (e) { case Pink | Red | Gray: Shape1.Node(3.14159, 123456, (e).value()); });
	}
	public static function comp0(f10:(Int) -> Int, h0:(Int) -> Int):(Int) -> Int {
		return (x0:Int) -> f10(h0(x0));
	}
	public static function each0(n0:Int, f11:(Int) -> Void):Void {
		for (i0 in 0...((n0 & 3) + 1)) f11(i0);
	}
	public static function sel0(flag0:Bool, a0:(Int) -> Int, b7:(Int) -> Int):(Int) -> Int {
		return flag0 ? a0 : b7;
	}
	public static function rec0(n1:Int, acc0:Int):Int {
		if (n1 <= 0) return acc0;
		switch (Color0.Red) {
			case Color0.Pink if (((Shape1.Num).match(Node(_, _, _)))):
				Sys.println("arm" + (() -> acc0++)());
				Sys.println(FuzzCopyIntoAlias.describe3(Color0.Gray));
				Sys.println(FuzzCopyIntoAlias.describe1(Tree0.Bit(Shape0.Pt(0x7fffffff), 2.25, 1)));
			case Pink:
				Sys.println("arm" + ({ var t3:Array<Int> = [acc0++, acc0, n1, acc0]; t3[(((n1) & 0x7fffffff) % t3.length)]; }));
			case Gray if (FuzzCopyIntoAlias.matchOn0(Shape0.Pt(n1))):
				Sys.println("arm" + ({ var t4:Array<Int> = ([7, 3] : Array<Int>); t4[((((-1000)) & 0x7fffffff) % t4.length)]; }));
			case Gray:
				Sys.println("arm" + ((a1:Float) -> acc0)(0.0));
			default:
				Sys.println("arm" + 123456);
				Sys.println(FuzzCopyIntoAlias.describe1((switch (Shape1.Node(0.0, n1, (Color0.Pink).value())) { case Node(_, b8, _): Tree0.Rect(100, 2.5e-2, false); case _: Tree0.Box; })));
		}
		acc0++;
		return rec0(n1 - 1, acc0 + FuzzCopyIntoAlias.matchOn1(Shape0.Neg(0.0, acc0, 7)));
	}
	public static function fn0(a2:Color0, ?d18:Int, d19:Int = 11):Float {
		final d18n:Int = (d18 == null) ? 37 : d18;
		switch (Color0.Red) {
			case Pink if (FuzzCopyIntoAlias.matchOn0(Shape0.Neg(1.0, d18n, 7))):
				Sys.println("arm" + FuzzCopyIntoAlias.matchOn1(Shape0.Pt(0)));
			case Pink:
				Sys.println("arm" + d18n);
				Sys.println(FuzzCopyIntoAlias.describe3(a2));
				FuzzCopyIntoAlias.each0(1, (a3:Int) -> Sys.println(Std.string((Color0.Gray).value())));
			case Gray | Red:
				Sys.println("arm" + d19);
				a2 = Color0.Gray;
		}
		Sys.println(Std.string(d19));
		return (switch (Shape0.Neg(1.0, d18n, d19)) { case Shape0.Neg(b9, b10, b11): 1e3; case Shape0.Pt(b12) if (b12 > 7): 100.0; case Leaf: 0.001; default: 100.0; });
	}
	public static function fib0(n2:Int):Int {
		if (n2 < 2) return n2;
		return fib0(n2 - 1) + fib0(n2 - 2);
	}
	public static function fn1(a4:Int, a5:Bool, a6:Int):Void {
		FuzzCopyIntoAlias.each0(([a6--, 65535, 123456, a6] : Array<Int>).length, (switch (Shape0.Leaf) { case Neg(b13, _, b14): (a7:Int) -> Sys.println(Std.string((Color0.Red).value())); default: (a8:Int) -> {}; }));
		switch (Tree0.Empty(Tree0.Bit(Shape0.Pt(a6), 0.5, a4))) {
			case Bit(_, b15, b16):
				Sys.println("arm" + (switch (Shape0.Leaf) { case Leaf: ++a4; case Neg(b17, b18, b19): b16; case _: 42; }));
			case Tree0.Wrap(_, _, _) | Box:
				Sys.println("arm" + ((a9:Bool) -> a6)(a5));
			default:
				Sys.println("arm" + ((a10:Bool) -> a4)(a5));
				Sys.println(("[" + ((switch (Color0.Gray) { case Color0.Pink: (["Zed", "caf\u00e9", (Color0.Red).value(), ""] : Array<String>); case Red if (a5): [(Color0.Pink).value(), (Color0.Pink).value(), "tab\t", (Color0.Gray).value()]; case Red: ["hello"]; case Gray: ["\\"]; }) : Array<String>).map(e0 -> Std.string(e0)).join(",") + "]"));
		}
		Sys.println(Std.string(a4));
		Sys.println(Std.string(a5));
		Sys.println(Std.string(a6));
	}
	static function main() {
		try {
			final v0 = 100;
			switch (Tree0.Wrap(Tree0.Bit(Shape0.Pt(7), (-1.0), (-65535)), 65535, Tree0.Box)) {
				case Tree0.Bit(_, _, b20):
					Sys.println(Std.string(b20));
					final b30:((Int) -> Void) -> Void = FuzzCopyIntoAlias.each0.bind((switch (Tree0.Bit(Shape0.Neg((-2.5e-2), 1000, v0), 1.5, v0)) { case Rect(_, _, _) | Empty(_): 65535; case Box: 65535; case Bit(b27, b28, b29): b29; case _: b20; }));
				case Tree0.Rect(b21, b22, b23) if (b23):
					Sys.println(Std.string(b23));
				case Wrap(b24, b25, b26):
					Sys.println(Std.string(b25));
				case Tree0.Rect(_, _, _) | Box:
					Sys.println("arm" + 10);
					FuzzCopyIntoAlias.describe0(((a11:String, a12:Int) -> Shape0.Leaf)((Color0.Red).value(), v0));
				default:
					Sys.println("arm" + (() -> v0)());
			}
			final v1:Color0 = (switch (Tree0.Rect(v0, 0.001, true)) { case Bit(b31, b32, b33): Color0.Gray; case Tree0.Box: Color0.Pink; case _: Color0.Pink; });
			final f12:() -> Int = function():Int {
			Sys.println(FuzzCopyIntoAlias.describe3(v1));
			final b34:((Int) -> Void) -> Void = FuzzCopyIntoAlias.each0.bind(123456);
			return 3;
		};
			Sys.println(FuzzCopyIntoAlias.describe3(v1));
			(function():Void {
			Sys.println(("[" + (["123", "q\"uote", "123"] : Array<String>).map(e1 -> Std.string(e1)).join(",") + "]"));
		})();
			Sys.println(("[" + ((switch (Shape0.Pt(100)) { case Shape0.Pt(_): [123456]; case Shape0.Neg(_, b35, b36): [10, (-0), b36]; case Leaf: [v0, 3, v0]; }) : Array<Int>).map(e2 -> Std.string(e2)).join(",") + "]"));
			switch (Shape0.Neg(100.0, v0, 1)) {
				case Neg(_, b37, b38):
					Sys.println(Std.string(b37));
					f12();
				case Pt(_) if (((a13:Float, a14:Int) -> false)(2.25, 42)):
					Sys.println("arm" + 0x7fffffff);
					final f13:(Int, Int) -> Int = (switch (Tree0.Bit(Shape0.Neg((-0.5), v0, v0), 3.14159, 0)) { case Box: (a17:Int, a18:Int) -> 123456; case Empty(Box): (a19:Int, a20:Int) -> a19; case Empty(_) | Tree0.Wrap(_, _, _) | Tree0.Rect(_, _, _): (a21:Int, a22:Int) -> v0; case _: (a23:Int, a24:Int) -> ++a24; });
				case Pt(b39):
					Sys.println(Std.string(b39));
					f12();
				case Leaf:
					Sys.println("arm" + f12());
			}
			Sys.println(Std.string(f12()));
			final b40:((Int) -> Void) -> Void = FuzzCopyIntoAlias.each0.bind(f12());
			switch (Shape1.Node((-0.5), v0, "")) {
				case Node(b41, b42, b43):
					Sys.println(Std.string(b42));
					Sys.println(FuzzCopyIntoAlias.describe3(v1));
				case Num:
					Sys.println("arm" + FuzzCopyIntoAlias.rec0(6, 7));
					f12();
				default:
					Sys.println("arm" + f12());
					b40((a25:Int) -> {});
					FuzzCopyIntoAlias.fn1(FuzzCopyIntoAlias.matchOn1(Shape0.Leaf), ({ var t5:Array<Bool> = [true, false]; t5[(((v0) & 0x7fffffff) % t5.length)]; }), ({ var t6:Array<Int> = [(-0x10), v0, v0]; t6[(((v0) & 0x7fffffff) % t6.length)]; }));
			}
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
