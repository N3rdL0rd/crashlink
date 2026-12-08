enum Shape0 {
	Circle(p0:Float, p1:Bool);
	Bit;
	Leaf(p0:Int, p1:Int, p2:Float);
}

enum Tree0 {
	Pair(p0:Tree0);
	Pt;
	Tri(p0:Float);
	Add(p0:Shape0, p1:Int);
	Box(p0:Tree0, p1:Int, p2:Tree0);
}

enum Shape1 {
	Neg(p0:Shape0);
	Empty(p0:Shape0, p1:Int);
	Wrap;
}

enum abstract Color0(String) {
	var Red = "red";
	var Cyan = "cyan";
	public function value():String { return this; }
}

interface I0 {
	function describe():String;
	function m0(p0:Float, p1:Bool):Int;
}

class C0 implements I0 {
	public var f7:Int = (-42);
	public var f8:Int = 1;
	@:isVar public var f9(null, set):Int = 3;
	function set_f9(v:Int):Int {
		f9 = (v > 100) ? 100 : v;
		return f9;
	}
	public function new(p17:Int, p18:Float) {
		this.f8 = p17;
	}
	public function m0(p2:Float, p3:Bool):Int {
		if (true) {
			final v0:C2 = new C2((switch (this.f8) { case 1: C2.s2; case 8: C2.s1; default: (Color0.Red).value(); }));
			this.f8 -= this.f8;
		} else {
			this.f9 <<= 3;
			Sys.println(Std.string((switch ((switch (Shape1.Empty(Shape0.Leaf(this.f8, this.f7++, p2), this.f8)) { case Wrap: 0; case Shape1.Neg(_): 7; case _: this.f9; })) { case 13: (if (p3) (Color0.Cyan).value() else "x y"); case 0, 2: "123"; case 1, 5: C2.s2; default: (Color0.Red).value(); })));
		}
		Sys.println(Std.string(p2));
		Sys.println(Std.string(p3));
		Sys.println(Std.string(this.f7));
		Sys.println(Std.string(this.f8));
		Sys.println(Std.string(this.f9));
		return 1;
	}
	public function describe():String {
		return "C0(" + "f7=" + (Std.string(this.f7)) + "," + "f8=" + (Std.string(this.f8)) + "," + "f9=" + (Std.string(this.f9)) + ")";
	}
	public function m1(p4:Float):String {
		this.f9 = (new C1(this.f8, (switch (Tree0.Add(Shape0.Circle(0.001, true), 1000)) { case Box(_, b21, b22): 2.5e-2; case Tree0.Tri(b23) if (b23 > 1.5 && true): 1.5; case Pt: 3.14159; case Tri(_) | Tree0.Add(_, _) | Pair(_): 1.0; }), ((Shape1.Empty(Shape0.Bit, (-255))).match(Neg(_))), 42)).f12;
		if ((switch (C2.s1) { case "": (Color0.Red == Color0.Cyan); default: ((Shape1.Empty(Shape0.Bit, 255)).match(Empty(Bit, _))); })) {
			if ((Color0.Red != Color0.Red)) {
				var v1 = (new C2("q\"uote")).f14;
			} else if (false) {
				Sys.println(FuzzEnumSwitchOnShared.describe2(Shape1.Wrap));
				C2.s1 += "xy";
				var v2:Color0 = (switch (Shape1.Wrap) { case Empty(_) if ((if (false) false else false)): Color0.Cyan; case _: (switch (Tree0.Add(Shape0.Bit, ++this.f7)) { case Pt: Color0.Cyan; case Box(b24, _, b25): Color0.Red; case Pair(b26): Color0.Red; case Tri(_): Color0.Red; case Add(b27, b28) if (b28 > 7): Color0.Cyan; case Add(b29, b30): Color0.Red; }); });
			} else if ((new C1((if (true) this.f9 else (-2)), 2.5e-2, (switch ("tab\t") { case "a": false; case "hello": true; default: false; }), (new C1(1, 2.5e-2, false, this.f9)).f12)).f11) {
				Sys.println(Std.string(42));
				C2.s1 += "a";
				--this.f8;
			} else {
				C2.s1 = "";
				p4 = (switch (Shape0.Bit) { case Circle(b31, b32): (switch (0x10) { case 5: 0.001; case 1: b31; case 8, 3: p4; default: p4; }); case Leaf(b33, b34, b35): 2.5e-2; case _: (switch (Shape0.Leaf((-123456), 65535, 1.5)) { case Bit | Circle(_, _) | Shape0.Leaf(_, _, _): p4; }); });
				this.f7 = (new C3(1000, 1.0, true, 255, p4, (new C1(1, p4, true, this.f7)).f8)).f18;
			}
			if ((if ((switch (Tree0.Tri(p4)) { case Tree0.Add(b36, _) if (false): false; case Box(b37, _, _): false; case Pair(b38): false; default: false; })) (Color0.Cyan == Color0.Cyan) else ((Tree0.Pt).match(Pt)))) return "line\n";
			Sys.println(FuzzEnumSwitchOnShared.describe1((switch (Shape1.Empty(Shape0.Leaf(1, (-0x10), p4), 42)) { case Empty(Leaf(7, b39, b40), b41): Tree0.Add(Shape0.Bit, 7); default: Tree0.Pt; })));
		}
		switch ((switch (1) { case 3: Color0.Red; default: Color0.Red; })) {
			case Red if ((if ((switch (Shape0.Leaf(--this.f8, 3, 100.0)) { case Shape0.Circle(b42, b43) if (b43): true; case Bit if (true): true; case Leaf(_, _, b44): false; case _: false; })) (switch (Color0.Red) { case Cyan: true; case _: false; }) else (if (false) false else true))):
				Sys.println("arm" + (if (((Shape1.Neg(Shape0.Leaf(this.f8, this.f8, p4))).match(Empty(_, _)))) (if (false) 10 else this.f8) else this.f9));
				Sys.println(Std.string((switch (Shape0.Leaf(this.f8, this.f8, p4)) { case Leaf(_, b45, b46): (switch (Shape1.Neg(Shape0.Leaf(123456, this.f7, 0.5))) { case Neg(b49): "hello"; case Wrap: "q\"uote"; case Empty(_, b50): (Color0.Red).value(); }); case Bit if ((if (false) false else false)): C2.s1; case Bit: (Color0.Red).value(); case Shape0.Circle(b47, b48) if (b47 < 1.5): (Color0.Red).value(); case _: (switch (Shape0.Bit) { case Shape0.Leaf(b51, b52, _): (Color0.Red).value(); default: C2.s2; }); })));
				switch (Color0.Cyan) {
					case Cyan:
						Sys.println("arm" + 3);
						C2.s2 = "";
						--this.f7;
					default:
						Sys.println("arm" + (new C3((switch (Color0.Red) { case Color0.Cyan | Red: this.f9; }), (switch ("tab\t") { case "", "a": p4; default: p4; }), (switch (Shape1.Neg(Shape0.Circle(p4, true))) { case Shape1.Empty(b53, b54): false; case Wrap | Neg(_): true; }), 0x7fffffff, (-1.0), 1000)).f18);
				}
			case Red:
				Sys.println("arm" + this.f9);
				var v3:Tree0 = Tree0.Tri(p4);
			case Cyan:
				Sys.println("arm" + this.f7++);
				var v4:C3 = (if ((Color0.Red == Color0.Red)) new C3((-2), p4, true, 100, p4, this.f9) else (switch (Shape1.Wrap) { case Neg(b55) if (false): new C3(10, p4, false, 7, 0.5, this.f8); case Empty(b56, b57): new C3(100, p4, false, (-0x10), 0.5, (-7)); case Wrap if (false): new C3(++this.f9, p4, true, this.f7, p4, 7); case Wrap: new C3(0x10, p4, true, this.f9, 3.14159, this.f7); case _: new C3(this.f7, p4, true, this.f7, p4, this.f7); }));
		}
		Sys.println(Std.string(p4));
		Sys.println(Std.string(this.f7));
		Sys.println(Std.string(this.f8));
		Sys.println(Std.string(this.f9));
		return "hello";
	}
	public function m2(p5:Float):Int {
		var v5 = C2.s2;
		switch (Shape0.Circle((switch (v5) { case "a": p5; default: p5; }), (Color0.Red != Color0.Cyan))) {
			case Shape0.Circle(b58, _):
				Sys.println("arm" + (switch ((switch (Color0.Red) { case Cyan | Red: "tab\t"; })) { case "", "hello": this.f9++; case "b": this.f9; case "x y", "a": (switch (Color0.Cyan) { case Color0.Red: 65535; case Cyan: this.f9; }); default: this.f8; }));
				C2.s2 = "-";
				this.f9 = 0x10;
			default:
				Sys.println("arm" + this.f8);
				var v6:C0 = new C0(1, (-0.0));
				v6 = new C0((-123456), p5);
		}
		if ((switch (Color0.Red) { case Cyan: (Color0.Cyan != Color0.Red); default: ((Shape0.Circle(p5, true)).match(Circle(_, _))); })) {
			final v7:Color0 = Color0.Cyan;
			this.f9++;
			Sys.println(Std.string((Color0.Cyan).value()));
			this.f8 = (switch (v7) { case Cyan: (if (true) (-1000) else this.f7); case Color0.Red: (switch (Tree0.Tri(p5)) { case Pt if (false): this.f7; case Pt: this.f9; case Tri(_) if (true): this.f8--; case Tri(b59): this.f7; case Pair(_) | Box(_, _, _): 255; default: 2; }); });
		} else {
			var v8:String = ((switch (Shape1.Neg(Shape0.Circle(p5, false))) { case Shape1.Empty(b60, b61): Color0.Cyan; case Wrap if (false): Color0.Red; case _: Color0.Cyan; })).value();
			Sys.println(FuzzEnumSwitchOnShared.describe0(Shape0.Leaf(--this.f9, this.f9, (switch (Tree0.Pt) { case Add(_, b62) if (b62 == 3): p5; case Tree0.Tri(b63): p5; default: 1.5; }))));
			Sys.println((new C3((if (false) this.f7 else 0x10), (if (false) 3.14159 else 3.14159), (switch (--this.f7) { case 8, 13: true; case 2, 0: false; default: true; }), (if (true) 100 else this.f8), 1e3, this.f7)).describe());
			var v9:Shape1 = Shape1.Wrap;
		}
		Sys.println(Std.string(p5));
		Sys.println(Std.string(this.f7));
		Sys.println(Std.string(this.f8));
		Sys.println(Std.string(this.f9));
		Sys.println(Std.string(v5));
		return (-0x10);
	}
	public static function m3(p6:String):Int {
		switch ((switch (p6) { case "a", "": C2.s1; case "b", "hello": (if (true) "line\n" else (Color0.Cyan).value()); default: (switch (Shape0.Circle(0.001, false)) { case Circle(b64, b65): p6; case Leaf(b66, b67, b68): C2.s1; case Bit: "\\"; }); })) {
			case "hello", "":
				var v10 = p6;
			case "x y", "b":
				C2.s2 = "";
				Sys.println(FuzzEnumSwitchOnShared.describe0((switch ((switch (Color0.Red) { case Red | Cyan: Tree0.Add(Shape0.Leaf((-0x10), 123456, 0.001), 0x10); })) { case Tree0.Add(b69, b70) if (b70 == 3): Shape0.Bit; case Add(_, _): (switch (Color0.Cyan) { case Cyan: Shape0.Leaf((-3), (-42), 1.0); case Red: Shape0.Leaf(1000, 3, 1.0); }); case Box(Tri(b71), 7, Pt): Shape0.Leaf(65535, (-0), 2.25); case Tri(b72): Shape0.Bit; case Pair(_): Shape0.Circle(0.5, true); case Pt if ((switch (Shape0.Leaf((-0x7fffffff), 0xff, 0.5)) { case Shape0.Leaf(_, _, _) | Shape0.Bit: false; case _: false; })): Shape0.Leaf((-0x7fffffff), 0, 1e3); default: (switch (10) { case 2, 8: Shape0.Circle(1.5, true); case 3: Shape0.Circle((-3.14159), true); case 13: Shape0.Circle(1.0, true); default: Shape0.Bit; }); })));
			case "a":
				p6 = ((switch (Shape1.Empty(Shape0.Circle(100.0, true), 7)) { case Neg(_): Color0.Cyan; case Empty(_) if (true): Color0.Cyan; case Empty(_): Color0.Cyan; case Wrap: Color0.Cyan; })).value();
			default:
				if ((switch (Shape1.Wrap) { case Wrap | Empty(_, _): ((Tree0.Pt).match(Add(Bit, 3))); case Neg(b73): (switch (1000) { case 8: false; case 1: false; case 3: true; default: true; }); })) {
					C2.s2 += "xy";
					var v11:String = C2.s1;
				} else if ((switch ((switch (42) { case 0: Shape1.Neg(Shape0.Bit); case 3: Shape1.Neg(Shape0.Circle(0.0, true)); case 13: Shape1.Neg(Shape0.Circle(1.0, true)); default: Shape1.Neg(Shape0.Bit); })) { case Wrap if ((switch (p6) { case "x y", "b": false; case "a": true; default: true; })): (switch ("123") { case "a", "b": true; case "": false; case "hello": false; default: false; }); case _: true; })) {
					Sys.println(FuzzEnumSwitchOnShared.describe0(Shape0.Bit));
					Sys.println((new C2(p6)).describe());
					p6 += C2.s1;
					C2.s1 += "a";
				} else {
					p6 += (switch (Color0.Cyan) { case Red: (if (true) (-100) else 10); case Cyan: 0x10; });
					var v12:Shape0 = (switch (Color0.Cyan) { case Red: Shape0.Leaf(7, 65535, 1.0); case Color0.Cyan: (switch ("Zed") { case "a", "": Shape0.Leaf(255, 0xff, (-0.5)); default: Shape0.Circle(2.5e-2, false); }); });
				}
				Sys.println(((switch ((switch (0) { case 8: Color0.Cyan; case 3: Color0.Red; case 13: Color0.Red; default: Color0.Cyan; })) { case Red: (switch (Shape0.Circle(0.0, true)) { case Circle(_): new C2("q\"uote"); default: new C2(p6); }); case _: (switch (Shape0.Circle(0.5, false)) { case Bit if (false): new C2(C2.s1); case Bit: new C2(p6); case Circle(b74, b75): new C2(p6); case _: new C2("line\n"); }); })).describe());
		}
		Sys.println(Std.string(p6));
		return (new C3((switch (1000) { case 1: 10; case 8, 13: 100; case 0, 2: 123456; default: 7; }), (switch (Color0.Cyan) { case Cyan: 3.14159; case _: 2.5e-2; }), (if (false) true else false), (if (false) 7 else 0x7fffffff), (switch (Tree0.Add(Shape0.Leaf((-10), 255, 2.5e-2), (-3))) { case Pair(b76): 0.5; case Tri(b77): b77; case Tree0.Pt if (true): 0.5; case Tree0.Pt: (-0.5); case Box(_, b78, Pair(b79)): 0.5; case _: (-3.14159); }), (if (false) 0xff else (-42)))).f19;
	}
	public static function m4():Int {
		{
			if ((Color0.Cyan == Color0.Red)) {
				C2.s1 = "xy";
				Sys.println(Std.string(7));
				C2.s2 = "a";
				if ((if ((switch (10) { case 5, 2: false; default: true; })) (if (false) false else true) else (switch (3) { case 2: false; case 1, 8: false; default: true; }))) return (-123456);
			} else {
				C2.s2 = "";
				var v13:String = (switch ((switch (Color0.Red) { case Cyan: 3; default: 42; })) { case 8, 2: (switch (Color0.Cyan) { case Cyan if (true): C2.s2; case Cyan: "hello"; default: (Color0.Red).value(); }); default: "123"; });
				Sys.println(Std.string((switch ((-7)) { case 0, 3: (Color0.Red == Color0.Cyan); case 2: ((Shape0.Circle(1.0, false)).match(Bit)); default: ((Shape0.Leaf(1, (-10), 1.0)).match(Bit)); })));
			}
			var v14:C2 = new C2((switch ("a") { case "x y", "": (Color0.Red).value(); case "a", "hello": (Color0.Cyan).value(); case "b": (Color0.Cyan).value(); default: C2.s1; }));
			var v15:C0 = new C1(1, (switch (Shape0.Leaf(v14.f15, v14.f13, 0.001)) { case Circle(_, _) | Bit: (-0.001); default: (-0.001); }), (Color0.Cyan == Color0.Red), (new C0(v14.f14, (-2.25))).f7);
		}
		C2.s2 += "";
		C2.s2 = "";
		return (new C3((new C3(255, 2.25, true, 10, 1.0, 123456)).f12, (-2.5e-2), (Color0.Red != Color0.Cyan), (switch (42) { case 13, 2: (-7); case 5: (-1000); default: 0xff; }), (if (false) 1.0 else 1e3), 3)).f12;
	}
}

class C1 extends C0 {
	public var f10:Int = (-2);
	public var f11:Bool = false;
	public var f12(default, null):Int = 7;
	static var s0:Int = 0x7fffffff;
	public function new(p19:Int, p20:Float, p21:Bool, p22:Int) {
		super(p19, p20);
		this.f11 = p21;
		this.f10 = p22;
	}
	override public function m2(p7:Float):Int {
		var s3:Int = super.m2(p7);
		if ((Color0.Cyan == Color0.Cyan)) {
			Sys.println((new C3((switch (Color0.Red) { case Red: this.f8; case Color0.Cyan: C1.s0; }), (switch (Tree0.Add(Shape0.Leaf(this.f8, this.f8, (-0.0)), this.f12)) { case Pair(_) | Add(_, _): p7; case Tri(_) | Pt | Box(_, _, _): p7; }), ((Shape0.Bit).match(Circle(_, false))), C1.s0, (switch ((Color0.Cyan).value()) { case "hello": p7; default: 2.5e-2; }), this.f8)).describe());
			switch ((switch (Shape1.Neg(Shape0.Leaf(2, s3, (-1.5)))) { case Empty(b80, b81): (switch (Shape1.Wrap) { case Wrap if (this.f11): Shape1.Neg(b80); case Shape1.Empty(b82, b83) if (b83 == 7): Shape1.Wrap; case Shape1.Empty(b84, _): Shape1.Empty(b80, this.f8); case _: Shape1.Neg(Shape0.Leaf(65535, this.f8, 1.5)); }); case Neg(_) if (((Shape1.Empty(Shape0.Bit, this.f8--)).match(Shape1.Wrap))): Shape1.Wrap; case Shape1.Neg(_): Shape1.Wrap; case Shape1.Wrap: (switch (123456) { case 5: Shape1.Neg(Shape0.Leaf(this.f7, 65535, (-3.14159))); case 13, 2: Shape1.Neg(Shape0.Circle(2.5e-2, false)); case 8: Shape1.Empty(Shape0.Bit, 0x7fffffff); default: Shape1.Empty(Shape0.Leaf(s3, this.f10, p7), 0x7fffffff); }); })) {
				case Wrap:
					Sys.println("arm" + (switch ((switch ("") { case "", "hello": (Color0.Cyan).value(); case "a", "b": C2.s1; default: ""; })) { case "x y": (switch (Tree0.Pt) { case Add(_, _) | Tree0.Pair(_): this.f7; case Tri(b87): 123456; case _: 255; }); case "a": this.f12; case "": this.f12; default: (switch (123456) { case 0: this.f12; case 1, 5: this.f12; case 13, 2: this.f10; default: 0x10; }); }));
					Sys.println((new C3(100, p7, (Color0.Red != Color0.Red), this.f8, 3.14159, this.f8)).describe());
					Sys.println(FuzzEnumSwitchOnShared.describe2(Shape1.Wrap));
				case Shape1.Empty(_, b85):
					Sys.println(Std.string(b85));
				case Neg(b86):
					Sys.println(FuzzEnumSwitchOnShared.describe0(b86));
					this.f12 = (if ((switch (this.f8) { case 1, 3: false; case 2: this.f11; case 5, 8: this.f11; default: this.f11; })) (switch (Tree0.Tri(p7)) { case Tree0.Pair(b88): 1; case Pt: this.f10; case Tree0.Box(_, _, _) | Tri(_): 3; case Tree0.Add(b89, b90): this.f8; }) else ++C1.s0);
					this.f8 = 1;
			}
			var v16 = C2.s2;
			Sys.println(FuzzEnumSwitchOnShared.describe2(Shape1.Neg(Shape0.Leaf((-0x10), 255, 2.25))));
		} else if (false) {
			++s3;
			Sys.println(Std.string(((Tree0.Box(Tree0.Add(Shape0.Leaf(++s3, (-1), 100.0), 42), (-0x10), Tree0.Add(Shape0.Circle(p7, this.f11), 0x10))).match(Box(_, _, _)))));
		} else {
			switch ((switch (Color0.Red) { case Red: (if (this.f11) Shape0.Bit else Shape0.Bit); default: Shape0.Bit; })) {
				case Circle(b91, b92):
					Sys.println("arm" + this.f10);
					if ((((if (this.f11) Shape1.Empty(Shape0.Circle(p7, this.f11), 255) else Shape1.Empty(Shape0.Leaf(0x7fffffff, this.f12--, 0.5), (-3)))).match(Wrap))) return (switch ((switch (Color0.Red) { case Cyan: C2.s2; default: C2.s1; })) { case "a", "hello": (switch (Shape1.Wrap) { case Shape1.Wrap: 3; default: (-7); }); case "b": (switch (Shape1.Neg(Shape0.Circle((-0.001), true))) { case Neg(_) if (b92): s3; case Empty(b94, b95) if (b95 > 3): this.f10; case Wrap: C1.s0; default: 0x7fffffff; }); default: 10; });
					s3 = 1000;
				case Bit:
					Sys.println("arm" + ++s3);
					if (((Tree0.Pair(Tree0.Add(Shape0.Bit, 10))).match(Tri(_)))) return 1;
				case Leaf(_, _, b93):
					Sys.println(Std.string(b93));
					C2.s1 += "a";
					C2.s1 = "a";
			}
			switch (Shape1.Wrap) {
				case Neg(Circle(b96, b97)):
					Sys.println(Std.string(b97));
					final v17:Bool = ((Tree0.Box(Tree0.Add(Shape0.Circle(b96, b97), this.f10), 7, Tree0.Pt)).match(Add(Shape0.Circle(_, _), 3)));
				case Wrap:
					Sys.println("arm" + ++this.f7);
					Sys.println(Std.string(p7));
				case Empty(_, b98):
					Sys.println("arm" + 7);
					var v18:C2 = new C2("q\"uote");
				default:
					Sys.println("arm" + (switch (Shape1.Empty(Shape0.Bit, this.f8)) { case Empty(_, _): C1.s0; case Neg(b99): (switch (b99) { case Circle(_, _) | Bit: 255; case Leaf(_, 7, _): s3; case _: 10; }); default: this.f7; }));
					var v19 = this.f7;
					s3 >>= 16;
			}
			switch ((switch (Color0.Red) { case Red if ((switch (Color0.Cyan) { case Cyan: this.f11; case Red: true; })): (switch ("123") { case "b": "x y"; case "x y", "hello": ""; case "", "a": (Color0.Red).value(); default: C2.s1; }); case Color0.Red: (Color0.Red).value(); case Color0.Cyan: (Color0.Cyan).value(); })) {
				case "b", "hello":
					Sys.println(FuzzEnumSwitchOnShared.describe1(Tree0.Add(Shape0.Leaf(this.f10++, (-10), (-2.5e-2)), (if (this.f11) this.f7 else 7))));
					var v20:Color0 = (switch (Shape0.Leaf(C1.s0, 1, p7)) { case Shape0.Circle(b100, b101): Color0.Cyan; case Bit: (if (false) Color0.Red else Color0.Cyan); case Leaf(b102, b103, b104): Color0.Red; });
				case "a", "":
					if (((Tree0.Add(Shape0.Leaf(++this.f8, this.f12, 0.0), (-65535))).match(Box(_, _, _)))) return (switch (Tree0.Add(Shape0.Leaf(this.f12, 1, 100.0), 7)) { case Add(b105, b106) if (b106 == 7 || this.f11): (if (this.f11) 7 else this.f7); case Box(b107, 0, b108): (-100); case Tri(b109): (if (false) s3 else 255); case Add(_, _) | Box(_, _, _): (if (this.f11) this.f12 else this.f8); case Pair(b110): s3; case _: (switch (Tree0.Add(Shape0.Bit, this.f7)) { case Tree0.Box(b111, b112, _) if (b112 == 3): this.f8; case Box(_, _, _) | Tri(_) | Pt: this.f8; case Pair(b113) if (false): C1.s0; case Pair(b114): (-42); default: this.f12; }); });
				case "x y":
					Sys.println(Std.string((Color0.Cyan).value()));
					Sys.println((new C2((switch ((Color0.Cyan).value()) { case "": (Color0.Red).value(); case "hello", "a": (Color0.Cyan).value(); default: C2.s1; }))).describe());
				default:
					s3 <<= 29;
					C2.s2 = "a";
			}
			switch (Tree0.Tri((-2.25))) {
				case Tri(b115):
					Sys.println(Std.string(b115));
					var v21:Int = (switch (C2.s2) { case "", "x y": (switch (Tree0.Pt) { case Pt if (this.f11): this.f8; case Tree0.Pt: this.f10; case Tri(b119): 3; case Tree0.Add(_, _) | Pair(_) | Box(_, _, _): this.f10--; }); case "a": C1.s0; default: 123456; });
				case Tree0.Pair(Box(Add(b116, _), b117, b118)):
					Sys.println("arm" + 3);
				default:
					Sys.println("arm" + 7);
					C2.s1 += "-";
					p7 = 3.14159;
			}
		}
		if (((Shape1.Wrap).match(Empty(_, _)))) return (switch (--C1.s0) { case 8, 3: C1.s0; default: (if (this.f11) s3 else 65535); });
		Sys.println(Std.string(p7));
		Sys.println(Std.string(this.f7));
		Sys.println(Std.string(this.f8));
		Sys.println(Std.string(this.f10));
		Sys.println(Std.string(this.f11));
		Sys.println(Std.string(this.f12));
		Sys.println(Std.string(C1.s0));
		Sys.println(Std.string(s3));
		return (if ((new C3(0x10, 2.5e-2, true, 3, (-3.14159), 0x7fffffff)).f11) this.f10 else 65535);
	}
	override public function m0(p8:Float, p9:Bool):Int {
		var s4:Int = super.m0(p8, p9);
		Sys.println(Std.string((switch (Tree0.Pair(Tree0.Add(Shape0.Circle((-1.0), this.f11), 100))) { case Add(Circle(b120, b121), b122): 0.0; default: 0.001; })));
		switch ((if (p9) (switch (Shape0.Circle((-1.0), this.f11)) { case Bit if (false): (Color0.Red).value(); case Leaf(b123, b124, b125): "hello"; case Circle(_, true): "\\"; default: "x y"; }) else "\\")) {
			case "x y":
				this.f8 *= (if ((switch (Shape1.Neg(Shape0.Leaf(this.f8, 10, 1.5))) { case Neg(b126): this.f11; case Empty(_, _) | Wrap: false; })) (-42) else --this.f10);
			default:
				switch ((switch ((switch (Shape1.Neg(Shape0.Bit)) { case Wrap: Shape0.Circle(2.25, false); case Empty(b127, _) if (true): Shape0.Leaf(1000, ++this.f12, p8); default: Shape0.Leaf(this.f7, 7, p8); })) { case Bit: Tree0.Pt; case Shape0.Circle(_, _) | Leaf(_, _, _): (switch (2) { case 8, 0: Tree0.Add(Shape0.Circle(2.5e-2, this.f11), 0x7fffffff); case 1, 5: Tree0.Pt; default: Tree0.Add(Shape0.Circle(1e3, this.f11), this.f10); }); })) {
					case Pair(b128):
						Sys.println(FuzzEnumSwitchOnShared.describe1(b128));
						s4--;
						this.f8 = C1.s0;
					case Tri(_):
						Sys.println("arm" + (switch (Shape1.Neg(Shape0.Bit)) { case Neg(b129): (switch (Tree0.Tri(p8)) { case Tri(b132): this.f10; case Tree0.Pt: this.f8; case Add(b133, b134) if (b134 < 3): 0; case Add(b135, _): ++C1.s0; case Tree0.Pair(Box(b136, _, Tree0.Pair(_))): 65535; case Tree0.Box(b137, _, b138) if (p9): this.f10; case Box(b139, b140, b141): b140; default: 2; }); case Wrap if (((Shape0.Bit).match(Circle(_, true)))): this.f7; case Wrap: (switch (Shape1.Wrap) { case Neg(_) | Empty(_, _): s4; case Wrap: this.f8; }); case Empty(b130, b131): this.f7; }));
					case _:
						Sys.println("arm" + this.f7);
				}
				{
					C2.s1 += "xy";
				}
		}
		Sys.println(Std.string(p8));
		Sys.println(Std.string(p9));
		Sys.println(Std.string(this.f7));
		Sys.println(Std.string(this.f8));
		Sys.println(Std.string(this.f10));
		Sys.println(Std.string(this.f11));
		Sys.println(Std.string(this.f12));
		Sys.println(Std.string(C1.s0));
		Sys.println(Std.string(s4));
		return (if ((switch (Shape1.Empty(Shape0.Circle(p8, this.f11), 100)) { case Neg(b142): this.f11; case Wrap: this.f11; default: this.f11; })) this.f7 else (-255));
	}
	override public function describe():String {
		return (super.describe()) + "/" + "C1(" + "f10=" + (Std.string(this.f10)) + "," + "f11=" + (Std.string(this.f11)) + "," + "f12=" + (Std.string(this.f12)) + ")";
	}
	public static function m5(p10:Int):Int {
		var v22:C3 = (switch (C1.s0) { case 5: new C3(C1.s0, 1.5, false, C1.s0, 1.0, 7); default: new C3(C1.s0, 1e3, false, C1.s0, 0.0, C1.s0); });
		if (false) return (if (v22.f11) C1.s0 else C1.s0);
		Sys.println(Std.string(p10));
		Sys.println(Std.string(C1.s0));
		return (switch (p10) { case 1, 13: (switch (Shape1.Empty(Shape0.Bit, v22.f7)) { case Empty(_, _) | Neg(_): p10; case Wrap: C1.s0; }); case 8: C1.s0; case 0, 3: 100; default: (-65535); });
	}
}

class C2 implements I0 {
	public var f13:Int = 65535;
	public final f14:Int;
	public final f15:Int;
	public var f16(default, null):Int = 1000;
	public static var s1:String = (Color0.Cyan).value();
	public static var s2:String = "q\"uote";
	public function new(p23:String) {
		this.f14 = 0xff;
		this.f15 = (if ((if (false) true else true)) 123456 else (-0));
		switch (Color0.Red) {
			case Red:
				Sys.println("arm" + 3);
			case Cyan if (((Shape1.Empty(Shape0.Bit, 7)).match(Wrap))):
				Sys.println("arm" + 0);
				var v23:Shape0 = Shape0.Bit;
			case Cyan:
				Sys.println("arm" + --this.f13);
		}
	}
	public function m0(p11:Float, p12:Bool):Int {
		p11 *= (switch ((if (p12) 0x7fffffff else 2)) { case 13: (switch ((Color0.Cyan).value()) { case "a", "hello": 1e3; case "x y", "b": p11; case "": p11; default: 0.001; }); case 8, 1: p11; case 2: (switch (Tree0.Add(Shape0.Leaf(2, ++this.f13, 3.14159), this.f15)) { case Tri(b143): p11; case Pair(b144): 0.5; case Tree0.Box(Box(b145, b146, b147), _, _): p11; case Pt: 3.14159; case Tree0.Add(_, b148) if (b148 == 3): 2.5e-2; case _: p11; }); default: p11; });
		C2.s1 = "";
		this.f13 = (switch ((if (false) Color0.Red else Color0.Cyan)) { case Red: 7; case Cyan if (((Shape0.Bit).match(Leaf(1, 0, _)))): --this.f16; case Color0.Cyan: 2; });
		Sys.println(Std.string(p11));
		Sys.println(Std.string(p12));
		Sys.println(Std.string(this.f13));
		Sys.println(Std.string(this.f16));
		return (-65535);
	}
	public function describe():String {
		return "C2(" + "f13=" + (Std.string(this.f13)) + "," + "f14=" + (Std.string(this.f14)) + "," + "f15=" + (Std.string(this.f15)) + "," + "f16=" + (Std.string(this.f16)) + ")";
	}
	public static function m6():Bool {
		var v24:C1 = new C3((switch (123456) { case 1, 13: 7; case 3: 123456; case 8, 5: 7; default: 10; }), (switch (C2.s2) { case "x y", "": 0.0; case "a": 1.0; case "b", "hello": (-100.0); default: 0.5; }), false, 7, 1.0, (switch (Shape1.Empty(Shape0.Circle(2.5e-2, false), (-3))) { case Shape1.Wrap: 10; case Empty(b149, _): 1000; default: 65535; }));
		var v25:Float = (switch (Color0.Red) { case Color0.Cyan: 0.0; case _: 1.5; });
		switch (Color0.Red) {
			case Red:
				Sys.println("arm" + (switch ((if (v24.f11) Color0.Cyan else Color0.Red)) { case Cyan | Red: (switch (3) { case 13: v24.f8; case 2, 1: v24.f7; case 0, 5: v24.f8; default: v24.f8; }); }));
			case Color0.Cyan:
				Sys.println("arm" + (switch ((switch (C2.s1) { case "b", "x y": Tree0.Tri(2.25); case "a", "hello": Tree0.Pt; case "": Tree0.Pt; default: Tree0.Tri(v25); })) { case Tri(_): 1000; case Box(b150, _, _) if (v24.f11): v24.f12; default: (switch (C2.s1) { case "x y": v24.f7; case "a", "": v24.f7; case "b", "hello": 3; default: v24.f8; }); }));
				var v26:C0 = new C0((switch (C2.s1) { case "a", "hello": 0x7fffffff; case "b": 2; case "": v24.f8; default: v24.f8; }), 0.001);
				{
					final v27 = (switch ((if (v24.f11) Shape1.Neg(Shape0.Leaf(v24.f7, v24.f8, v25)) else Shape1.Empty(Shape0.Bit, v26.f7))) { case Empty(b151, _) if ((switch (Tree0.Pt) { case Pt | Box(_, _, _) | Tree0.Pair(_): v24.f11; case _: true; })): C2.s1; case Empty(b152, b153): C2.s2; case Shape1.Neg(b154): C2.s1; case Wrap: C2.s2; });
				}
		}
		Sys.println(Std.string(v25));
		return ((switch (Tree0.Tri(v25)) { case Add(_, b155): Color0.Red; case _: Color0.Cyan; }) == Color0.Cyan);
	}
}

class C3 extends C1 {
	var f17:Int = 10;
	public var f18:Int = 7;
	public var f19:Int = 10;
	@:isVar public var f20(null, set):Int = 0xff;
	function set_f20(v:Int):Int {
		f20 = v ^ 7;
		return f20;
	}
	public function new(p24:Int, p25:Float, p26:Bool, p27:Int, p28:Float, p29:Int) {
		super(p24, p25, p26, p27);
		this.f18 = p29;
		switch ((switch (Tree0.Add(Shape0.Leaf(1, 1000, 1.0), this.f17)) { case Add(_, _) | Tree0.Box(_, _, _) | Pair(_): (switch (Shape0.Bit) { case Leaf(3, 3, b156): Color0.Cyan; case Bit: Color0.Cyan; case Circle(_, b157): Color0.Cyan; default: Color0.Cyan; }); default: Color0.Red; })) {
			case Cyan | Color0.Red:
				Sys.println("arm" + (switch (Shape1.Wrap) { case Neg(_): p29; case Shape1.Empty(b158, b159): this.f8; default: this.f17; }));
				switch ("") {
					case "hello", "":
						p28 = (if ((switch (Tree0.Add(Shape0.Bit, 1000)) { case Tri(b160) if (b160 > 0.0): this.f11; case Tri(_) | Tree0.Pair(_): this.f11; case Tree0.Box(b161, b162, _) if (b162 == 7): true; case Box(_, b163, _): this.f11; case _: false; })) p28 else (switch (Shape1.Wrap) { case Wrap: p25; case Shape1.Empty(b164, b165): p25; case _: p28; }));
					case "a", "b":
						var v28:String = (switch (p29) { case 0: (switch (this.f20) { case 5, 1: (Color0.Red).value(); default: "line\n"; }); case 1: (switch (Shape0.Circle(1.5, this.f11)) { case Shape0.Leaf(b166, _, b167): (Color0.Cyan).value(); case Bit: "\\"; case _: (Color0.Red).value(); }); case 5, 13: ""; default: "a"; });
						p25 = (switch (v28) { case "a": (switch (Shape1.Empty(Shape0.Circle(0.0, true), 3)) { case Wrap | Shape1.Empty(_, _) | Neg(_): p28; }); case "x y": 1e3; default: p28; });
					case "x y":
						++this.f10;
					default:
						--this.f17;
				}
				p27 >>= 17;
		}
		{
			this.f7 &= (switch (1000) { case 5: (switch (this.f19) { case 1: ++this.f10; default: 1; }); case 1: 0x10; default: (switch (Shape0.Leaf(p27, p27, (-1e3))) { case Shape0.Circle(_, b168): (-1000); case _: this.f20; }); });
			p27 = this.f7;
			if (this.f11) {
				Sys.println(Std.string(this.f19));
				this.f11 = (if ((Color0.Cyan == Color0.Cyan)) (Color0.Cyan != Color0.Red) else ((Shape1.Wrap).match(Shape1.Wrap)));
			} else {
				C2.s1 = "";
			}
		}
	}
	override public function m2(p13:Float):Int {
		var s5:Int = super.m2(p13);
		++this.f18;
		C2.s2 += "a";
		Sys.println(Std.string(p13));
		Sys.println(Std.string(this.f7));
		Sys.println(Std.string(this.f8));
		Sys.println(Std.string(this.f10));
		Sys.println(Std.string(this.f11));
		Sys.println(Std.string(this.f17));
		Sys.println(Std.string(this.f18));
		Sys.println(Std.string(this.f19));
		Sys.println(Std.string(this.f20));
		Sys.println(Std.string(s5));
		return (switch ((switch (Color0.Red) { case Color0.Red: Tree0.Tri(p13); case Color0.Cyan: Tree0.Pt; })) { case Tree0.Pt | Pair(_) | Box(_, _, _): (switch (Shape0.Leaf(0x7fffffff, 1000, 0.001)) { case Circle(b169, b170): this.f7; default: s5; }); case _: (switch (Tree0.Tri(p13)) { case Box(Tree0.Box(Tri(b171), 3, Pt), _, b172): 2; case Tri(_) if (this.f11): (-7); default: 0xff; }); });
	}
	override public function describe():String {
		return (super.describe()) + "/" + "C3(" + "f17=" + (Std.string(this.f17)) + "," + "f18=" + (Std.string(this.f18)) + "," + "f19=" + (Std.string(this.f19)) + "," + "f20=" + (Std.string(this.f20)) + ")";
	}
	public static function m7(p14:Int, p15:Int):Void {
		p14 &= (switch (Color0.Red) { case Cyan: 0xff; case Red: (if (true) 0 else p15); });
		if (((Tree0.Pt).match(Add(_, _)))) {
			final v29 = (if ((switch (0xff) { case 3: false; default: true; })) p14 else (switch (p14) { case 8, 3: ++p15; case 13: 7; case 0, 2: p15; default: 0x7fffffff; }));
			C2.s1 = "a";
			C2.s1 += "xy";
		} else {
			++p14;
			Sys.println(FuzzEnumSwitchOnShared.describe0((switch (0x10) { case 3, 1: Shape0.Circle(0.001, false); case 0, 2: Shape0.Bit; case 8, 13: (switch (Tree0.Add(Shape0.Circle(3.14159, true), 42)) { case Tree0.Pt if (false): Shape0.Circle(1e3, false); case Box(_, b173, b174) if (b173 > 7): Shape0.Leaf(42, p15, 1e3); case Box(b175, b176, b177): Shape0.Circle(1.5, true); case Pair(b178) if (true): Shape0.Circle(0.001, false); case Tree0.Pair(_): Shape0.Bit; default: Shape0.Leaf(p14, p14, 3.14159); }); default: Shape0.Circle(2.25, false); })));
		}
		C2.s2 = "xy";
		Sys.println(Std.string(p14));
		Sys.println(Std.string(p15));
	}
	public static function m8(p16:Int):Int {
		C2.s2 += "";
		Sys.println(Std.string(p16));
		return (switch (Shape0.Bit) { case Bit: (if (false) 42 else 0); case Leaf(_) if ((switch (Color0.Cyan) { case Red if (true): true; case Color0.Red: true; case Cyan: true; })): (switch (Shape0.Circle(1.0, false)) { case Circle(b179, b180): ++p16; case Leaf(_, _, _) | Bit: p16; }); default: 0xff; });
	}
}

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

class FuzzEnumSwitchOnShared {
	public static function describe0(e:Shape0):String {
		return switch (e) { case Circle(d0, d1): "Circle(" + Std.string(d0) + ", " + Std.string(d1) + ")"; case Bit: "Bit"; case Leaf(d2, d3, d4): "Leaf(" + Std.string(d2) + ", " + Std.string(d3) + ", " + Std.string(d4) + ")"; };
	}
	public static function matchOn0(e:Shape0):Tree0 {
		return (switch (e) { case Circle(b0, b1) if (b0 < 2.0): (switch (Shape1.Empty(Shape0.Leaf(1, 2, (-3.14159)), 1000)) { case Empty(Leaf(7, 0, _), _): Tree0.Tri((-0.001)); default: Tree0.Add(e, 7); }); case Shape0.Circle(_, b2): Tree0.Add(Shape0.Bit, (switch (Tree0.Add(e, 65535)) { case Box(_, _, _) | Tree0.Add(_, _) | Tri(_): 100; default: 65535; })); default: (switch (Shape0.Circle(3.14159, true)) { case Circle(b3, b4): Tree0.Box(Tree0.Tri(0.001), 0xff, Tree0.Tri(b3)); case Shape0.Bit: Tree0.Pt; case _: Tree0.Pt; }); });
	}
	public static function matchOn1(e:Shape0):Color0 {
		return (switch (e) { case Leaf(b5, 0, b6): Color0.Cyan; case Bit: Color0.Red; case _: Color0.Red; });
	}
	public static function describe1(e:Tree0):String {
		return switch (e) { case Pair(d5): "Pair(" + FuzzEnumSwitchOnShared.describe1(d5) + ")"; case Pt: "Pt"; case Tri(d6): "Tri(" + Std.string(d6) + ")"; case Add(d7, d8): "Add(" + FuzzEnumSwitchOnShared.describe0(d7) + ", " + Std.string(d8) + ")"; case Box(d9, d10, d11): "Box(" + FuzzEnumSwitchOnShared.describe1(d9) + ", " + Std.string(d10) + ", " + FuzzEnumSwitchOnShared.describe1(d11) + ")"; };
	}
	public static function matchOn2(e:Tree0):Bool {
		return (switch (e) { case Pt if (((e).match(Box(_, _, _)))): (switch (Shape0.Bit) { case Circle(b7, b8): b8; case Shape0.Bit | Leaf(_, _, _): (Color0.Cyan != Color0.Cyan); }); case Pt: ((switch (Shape1.Empty(Shape0.Bit, 3)) { case Wrap: Color0.Cyan; default: Color0.Red; }) != Color0.Red); default: (Color0.Cyan == Color0.Cyan); });
	}
	public static function matchOn3(e:Tree0):Float {
		return (switch (e) { case Tree0.Add(_) if ((Color0.Cyan != Color0.Cyan)): (switch (Shape1.Empty(Shape0.Bit, 3)) { case Wrap: 1e3; case Neg(_): 0.0; case _: (-0.0); }); case Tree0.Add(_, _) | Box(_, _, _): 1e3; case Tri(_) | Pair(_): 2.25; case Pt: 0.001; });
	}
	public static function fold0(e:Tree0):Float {
		return switch (e) { case Pair(f0): (0.5 - fold0(f0)); case Pt: 0.5; case Tri(f1): (0.5 - f1); case Add(f2, f3): (0.5 - f3); case Box(f4, f5, f6): (((0.5 - fold0(f4)) + f5) + fold0(f6)); };
	}
	public static function describe2(e:Shape1):String {
		return switch (e) { case Neg(d12): "Neg(" + FuzzEnumSwitchOnShared.describe0(d12) + ")"; case Empty(d13, d14): "Empty(" + FuzzEnumSwitchOnShared.describe0(d13) + ", " + Std.string(d14) + ")"; case Wrap: "Wrap"; };
	}
	public static function matchOn4(e:Shape1):Shape1 {
		return (switch (e) { case Neg(b9): e; default: (switch (Tree0.Pt) { case Add(b10, _) if ((switch (Shape1.Neg(Shape0.Leaf(0xff, (-0), 0.5))) { case Wrap if (false): false; case Wrap: true; case Neg(_) | Shape1.Empty(_, _): true; })): (switch (Tree0.Tri(2.5e-2)) { case Tree0.Box(b19, _, _): Shape1.Wrap; case Tree0.Add(Circle(b20, true), 0): e; case _: Shape1.Wrap; }); case Add(b11, b12): Shape1.Wrap; case Tri(b13): e; case Box(b14, b15, b16) if (b15 != 7 && ((e).match(Shape1.Wrap))): Shape1.Wrap; case Tree0.Box(b17, _, b18): Shape1.Wrap; case _: (switch (Color0.Red) { case Color0.Cyan | Red: Shape1.Neg(Shape0.Leaf(1000, (-0x10), 2.25)); }); }); });
	}
	public static function describe3(e:Color0):String {
		return switch (e) { case Red: "Red"; case Cyan: "Cyan"; };
	}
	public static function matchOn5(e:Color0):String {
		return (switch (e) { case Cyan: (e).value(); default: "Zed"; });
	}
	static function thr0(a:Int):Int {
		if (a < 2) throw a * 2;
		return a * 3;
	}
	static function thr1(a:Int):Int {
		try { return thr0(a + 1); } catch (e:Dynamic) { throw e; }
	}
	static function thr2(a:Int):Int {
		if (a % 3 == 0) throw new Crate0(a);
		return a * 3;
	}
	static function thr3(a:Int):Int {
		try { return thr2(a + 1); } catch (e:Dynamic) { throw e; }
	}
	static function thr4(a:Int):Int {
		return thr2(a - 1) + 1;
	}
	static function thr5(a:Int):Int {
		switch (a % 5) {
			case 0: throw "m" + a;
			case 1: throw a;
			case 2: throw new Boom0(a);
			case 3: throw new Crate0(a);
			default: return a;
		}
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
		catch (e:Crate0) { return e.code; }
	}
	static function safe3(a:Int):Int {
		try { return thr3(a); }
		catch (e:Crate0) { return e.code; }
	}
	static function safe4(a:Int):Int {
		try { return thr4(a); }
		catch (e:Crate0) { return e.code; }
		catch (e:Dynamic) { return -1; }
	}
	static function safe5(a:Int):Int {
		try { return thr5(a); }
		catch (e:Crate0) { return e.code; }
		catch (e:Boom0) { return e.code; }
		catch (e:Int) { return e; }
		catch (e:String) { return e.length; }
		catch (e:haxe.Exception) { return e.message.length; }
	}
	static function dyn0(v:Dynamic):Dynamic {
		return v;
	}
	public static function fn0():Float {
		var d15:Dynamic = dyn0((switch (Color0.Cyan) { case Cyan: 1.5; case Red: 3.14159; }));
		if (d15 is Bool) {
			var c0 = (d15 : Bool);
			Sys.println(Std.string((!c0)));
		} else if (Std.isOfType(d15, Int)) {
			var c1:Int = d15;
			Sys.println(Std.string((c1 + 1)));
		} else if (d15 is String) {
			var c2:String = d15;
			Sys.println(Std.string((c2 + "!")));
		} else if (d15 is Float) {
			var c3 = (d15 : Float);
			Sys.println(Std.string((c3 * 2)));
		} else {
			Sys.println(Std.string(d15));
		}
		var d16:Dynamic = (cast dyn0(C2.s1) : String);
		d16 += (try thr0(255) catch (e0:haxe.Exception) cast(dyn0(10), Int));
		Sys.println(Std.string(d16));
		var v30:C3 = (switch ((2 ?? 7)) { case 3: (if (true) new C3(2, (-1e3), false, 42, (-1.5), 0xff) else new C3(123456, 1.5, true, 0x7fffffff, (-1.5), 0x10)); case 0, 1: new C3((-65535), (-1e3), true, 10, 1.0, 10); default: new C3(65535, 100.0, false, (-65535), 1.0, 255); });
		return FuzzEnumSwitchOnShared.matchOn3(FuzzEnumSwitchOnShared.matchOn0(Shape0.Leaf(100, 0, 0.001)));
	}
	public static function rec0(n0:Int, acc0:Int):Int {
		if (n0 <= 0) return acc0;
		if (((try false catch (e1:haxe.Exception) false catch (e2:Dynamic) true) : Bool)) {
			switch ((try (if (FuzzEnumSwitchOnShared.matchOn2(Tree0.Tri(3.14159))) throw new Crate0((123456 ?? (-65535))) else ((switch (Shape0.Circle(2.25, true)) { case Circle(b181, b182): Shape1.Wrap; case Bit | Leaf(_, _, _): Shape1.Wrap; }) : Shape1)) catch (e3:haxe.Exception) (FuzzEnumSwitchOnShared.matchOn4(Shape1.Empty(Shape0.Circle(1e3, true), 0)) : Shape1) catch (e4:Dynamic) ((switch (n0) { case 2, 0: Shape1.Wrap; case 8, 3: Shape1.Empty(Shape0.Leaf(42, n0, 1e3), acc0++); default: Shape1.Neg(Shape0.Bit); }) : Shape1))) {
				case Empty(b183, b184):
					Sys.println(Std.string(b184));
					var v31:C2 = (if (((Shape1.Empty(Shape0.Leaf(acc0, b184, 1e3), 1)).match(Shape1.Wrap))) new C2(C2.s1) else (switch (Shape1.Neg(b183)) { case Neg(b185): new C2(""); case _: new C2((Color0.Red).value()); }));
				case Wrap | Neg(_):
					Sys.println("arm" + (cast (dyn0(acc0) + ((null : Null<Int>) ?? 42)) : Int));
					acc0 = cast(dyn0(acc0--), Int);
			}
			Sys.println((new C0(cast(({ var t0:Dynamic = acc0; t0; }), Int), (-0.0))).describe());
			acc0 = (switch (((Color0.Cyan).value() ?? (Color0.Red).value())) { case "hello", "x y": acc0++; case "b", "a": (if (true) 10 else 2); case "": (switch (Shape1.Empty(Shape0.Bit, 123456)) { case Neg(b186): acc0; case Wrap if (false): 0x7fffffff; case Wrap: acc0; case Empty(Circle(_, b187), b188): n0; default: (-2); }); default: cast(dyn0(100), Int); });
			switch (FuzzEnumSwitchOnShared.matchOn0((switch (Shape1.Empty(Shape0.Bit, 65535)) { case Shape1.Empty(b189, b190): b189; default: Shape0.Leaf(acc0, n0, 2.5e-2); }))) {
				case Tri(b191):
					Sys.println("arm" + 65535);
				case Pair(b192):
					Sys.println(FuzzEnumSwitchOnShared.describe1(b192));
					var v32:Int = ((switch (b192) { case Tri(_): (null : Null<Int>); default: acc0; }) ?? (1 : Int));
					C3.m7((switch ((cast dyn0(1000) : Int)) { case 13: n0; case 0, 5: (cast dyn0(v32) : Int); default: (if (true) (-0xff) else acc0); }), (switch (Color0.Red) { case Color0.Red: (new C2((Color0.Cyan).value())).f14; case _: (try (if (true) throw new Crate0(acc0) else v32) catch (e5:haxe.Exception) acc0); }));
				case Pt:
					Sys.println("arm" + ((if (true) (null : Null<Int>) else acc0) ?? 0x7fffffff));
					var v33:Float = (cast (dyn0((-0xff)) + (2.5e-2 : Float)) : Float);
					v33 = cast(dyn0(FuzzEnumSwitchOnShared.matchOn3(Tree0.Pt)), Float);
				case _:
					Sys.println("arm" + n0);
					C2.s2 += "xy";
			}
		}
		if ((({ var t1:Dynamic = (true : Bool); t1; }) != (switch (n0) { case 13, 3: true; case 2, 5: false; default: true; }))) {
			try {
				Sys.println(Std.string((switch (Color0.Cyan) { case Red | Cyan: (1000 ?? (null : Null<Int>)); })));
				var v34:Dynamic = (if ((({ var t2:Dynamic = (Color0.Red).value(); t2; }) is Float)) (try (if (true) throw acc0 else (dyn0(1.0) : Dynamic)) catch (e6:haxe.Exception) (dyn0(true) : Dynamic) catch (e7:Dynamic) (dyn0((Color0.Red).value()) : Dynamic)) else (if (false) dyn0(1.0) else dyn0("a")));
				var d17:Dynamic = (switch ((switch (C2.s1) { case "b": Tree0.Tri(1.5); default: Tree0.Pt; })) { case Box(_, b193, _): b193; case Pt: (cast dyn0(n0) : Int); default: (cast dyn0(acc0) : Int); });
				d17++;
				Sys.println(Std.string(d17));
				var r0 = thr3(cast(({ var t3:Dynamic = (switch (acc0) { case 1, 3: n0; case 8, 0: 10; case 13: n0; default: acc0++; }); t3; }), Int));
				Sys.println(Std.string(r0));
				if (Std.isOfType(v34, Float)) return (((null : Null<Int>) ?? (null : Null<Int>)) ?? (try thr4(123456) catch (e8:haxe.Exception) n0));
			} catch (e9:Boom0) {
				Sys.println("got " + e9.message + ":" + e9.code);
				var v35:Bool = true;
				if ((try (dyn0(7) == acc0) catch (e10:Dynamic) C2.m6())) return (cast (dyn0(cast(dyn0(acc0), Int)) * 42) : Int);
			} catch (e11:Crate0) {
				Sys.println("got " + "c" + e11.code);
			}
			if (cast(dyn0(((untyped (false && true)) : Bool)), Bool)) {
				if (((switch (Shape1.Wrap) { case Shape1.Neg(b194) if (false): dyn0(2.5e-2); case Neg(_): dyn0(true); case Empty(Shape0.Leaf(b195, b196, b197), 7): dyn0(C2.s1); case _: dyn0(false); }) is Int)) return (cast dyn0((if (true) 1 else acc0)) : Int);
			} else if ((switch ((if (false) (Color0.Cyan).value() else "123")) { case "x y": (Color0.Red != Color0.Cyan); case "hello", "": false; default: (switch (Color0.Cyan) { case Cyan | Red: true; }); })) {
				C3.m7((try (if (cast(dyn0(true), Bool)) throw (if (false) 0x7fffffff else 10) else cast(dyn0(n0), Int)) catch (e12:haxe.Exception) (switch (Tree0.Tri(0.0)) { case Add(b198, _): n0; case Box(Box(b199, b200, Tree0.Add(_, b201)), b202, b203): acc0--; case Tri(b204): n0; case _: acc0; }) catch (e13:Dynamic) 123456), (cast (({ var t4:Dynamic = (try thr0(n0) catch (e14:haxe.Exception) acc0); t4; }) * C0.m3("123")) : Int));
				if (((Tree0.Pt).match(Tri(_)))) return (new C1((acc0 : Int), FuzzEnumSwitchOnShared.matchOn3(Tree0.Tri((-2.5e-2))), C2.m6(), (try thr5(0x7fffffff) catch (e15:haxe.Exception) 42))).f7;
			} else if ((cast dyn0(cast(dyn0(false), Bool)) : Bool)) {
				C2.s2 = "xy";
				acc0 = (switch ((new C3(n0, 2.25, true, acc0++, (-1.0), 0x7fffffff)).m2(1.5)) { case 2, 5: ((null : Null<Int>) ?? n0); case 3, 8: (0x10 ?? acc0); case 13, 1: cast(dyn0(n0), Int); default: ((untyped (65535 * n0)) : Int); });
				acc0 = C0.m3((Color0.Red).value());
				Sys.println(((switch (Color0.Red) { case Cyan if (FuzzEnumSwitchOnShared.matchOn2(Tree0.Pt)): new C3(0xff, 3.14159, false, n0, 2.5e-2, 0xff); case Color0.Red if ((dyn0("q\"uote") == C2.s1)): (switch (Tree0.Add(Shape0.Leaf(100, n0, 1.5), (-42))) { case Pt: new C0(acc0, (-1.5)); case _: new C0((-2), 0.001); }); case Red: new C0(acc0++, 0.5); default: new C3(acc0, 1.0, false, 0x10, 0.0, 0xff); })).describe());
			} else {
				C3.m7(--acc0, FuzzEnumSwitchOnShared.safe3((switch ((Color0.Red).value()) { case "a", "": acc0; case "b", "hello": n0; default: 1000; })));
				C3.m7(123456, n0);
				C2.s1 += "xy";
				var v36:C1 = (if ((switch (Tree0.Add(Shape0.Bit, acc0--)) { case Tree0.Box(_, _, b205): true; case Pair(_): false; case Tri(_): false; case _: false; })) new C3(acc0, 2.5e-2, true, 255, 1.0, 2) else new C1(65535, 2.25, true, 10));
			}
		} else {
			try {
				if ((({ var t5:Dynamic = acc0; t5; }) != (cast (dyn0(n0) * 1000) : Int))) throw acc0;
				C2.s2 = "xy";
				acc0 = (if (((Shape1.Neg(Shape0.Circle(1.0, false))).match(Shape1.Wrap))) (switch (Color0.Cyan) { case Cyan: acc0; case _: acc0--; }) else 42);
			} catch (e16:Crate0) {
				Sys.println("handler " + "c" + e16.code);
				Sys.println(((try (if ((new C1(3, 2.5e-2, true, n0)).f11) throw new Crate0((if (false) --acc0 else (-42))) else ((switch (Tree0.Add(Shape0.Bit, n0)) { case Tri(_): new C3(10, 0.001, false, 10, 3.14159, 100); case Pair(_): new C1(acc0, 3.14159, true, 0); case Add(b206, b207): new C0(acc0, 1.5); case Pt if (true): new C0(n0, 2.5e-2); case _: new C1(n0, 1e3, false, n0); }) : C0)) catch (e17:Dynamic) (new C1(n0, 0.5, true, n0) : C0))).describe());
				if (((Shape0.Circle(0.5, false)).match(Leaf(0, 7, _)))) return (try (if ((Color0.Cyan != Color0.Red)) throw (cast ({ var t6:Dynamic = (-0xff); t6; }) : Int) else cast(dyn0(acc0), Int)) catch (e18:Dynamic) 2);
			} catch (e19:Boom0) {
				Sys.println("got " + e19.message + ":" + e19.code);
				C3.m7(7, (cast(dyn0(acc0), Int) : Int));
				if (((untyped (C2.m6() && false)) : Bool)) return 0x10;
			} catch (e20:String) {
				Sys.println("caught " + e20);
				var v37:Bool = ((Color0.Red != Color0.Cyan) : Bool);
				acc0 >>>= 4;
				if (((Shape1.Wrap).match(Empty(_, _)))) return n0;
			} catch (e21:haxe.Exception) {
				Sys.println("handler " + e21.message);
				acc0 = ((if (false) (null : Null<Int>) else n0) ?? (acc0++ ?? acc0));
				if ((switch ((try (if (true) throw 1 else (Tree0.Pt : Tree0)) catch (e22:Dynamic) (Tree0.Pt : Tree0))) { case Tree0.Box(_, b208, b209): (if (false) false else true); case _: (dyn0(true) is Float); })) return ((if (true) (null : Null<Int>) else (-7)) ?? n0);
			} catch (e23:Dynamic) {
				Sys.println("caught " + Std.string(e23));
				if ((((Shape1.Neg(Shape0.Leaf(n0, 1, 2.5e-2))).match(Empty(Bit, 0))) : Bool)) return (if ((false : Bool)) (cast dyn0(acc0) : Int) else (try (if (true) throw new Boom0(3) else n0) catch (e24:Dynamic) n0));
			}
			C3.m7(((switch ("123") { case "x y": acc0; default: (-2); }) ?? (cast (dyn0(--acc0) + n0) : Int)), (cast dyn0((cast dyn0((-65535)) : Int)) : Int));
		}
		return rec0(n0 - 1, acc0 ^ cast(({ var t7:Dynamic = 65535; t7; }), Int));
	}
	public static function fn1(a0:Tree0, ?d18:Float, d19:Int = 44):String {
		final d18n:Float = (d18 == null) ? -3.5 : d18;
		{
			C2.s1 += "-";
		}
		if ((({ var t8:Dynamic = (dyn0(false) != true); t8; }) != (switch (Color0.Red) { case Cyan: true; case Red: false; }))) {
			if ((switch ((switch (Shape0.Leaf(d19, d19, d18n)) { case Bit if (true): Shape0.Circle(d18n, false); case Circle(_, b211) if (b211 && true): Shape0.Leaf(d19, ++d19, 2.5e-2); case Circle(_, b212): Shape0.Bit; case Bit | Leaf(_, _, _): Shape0.Bit; })) { case Bit: (true : Bool); default: (switch (Shape1.Neg(Shape0.Circle(d18n, false))) { case Empty(b210, 1): true; default: false; }); })) return "a";
			switch (((if (true) 1 else (null : Null<Int>)) ?? (-65535))) {
				case 13, 0:
					--d19;
				case 8:
					Sys.println(FuzzEnumSwitchOnShared.describe1(a0));
					Sys.println(FuzzEnumSwitchOnShared.describe3(FuzzEnumSwitchOnShared.matchOn1(Shape0.Circle(1.5, true))));
				default:
					d19 = ((new C3(d19, d18n, true, 65535, d18n, 1)).f12 : Int);
					var v38:Null<Int> = (if ((dyn0("line\n") is Int)) (null : Null<Int>) else (++d19 ?? (-255)));
			}
			a0 = Tree0.Tri(cast(dyn0(d18n), Float));
		} else {
			var v39:Bool = ((cast ({ var t9:Dynamic = true; t9; }) : Bool) : Bool);
			var v40:Null<String> = (null : Null<String>);
		}
		var d20:Dynamic = dyn0((try (if (false) throw new Boom0(3) else (-0.001)) catch (e25:Dynamic) d18n));
		if (Std.isOfType(d20, Float)) {
			var c4 = (d20 : Float);
			Sys.println(Std.string((c4 * 2)));
		} else if (d20 is String) {
			var c5:String = d20;
			Sys.println(Std.string((c5 + "!")));
		} else if (d20 is Bool) {
			var c6 = (d20 : Bool);
			Sys.println(Std.string((!c6)));
		} else if (d20 is Int) {
			var c7 = (d20 : Int);
			Sys.println(Std.string((c7 + 1)));
		} else {
			Sys.println(Std.string(d20));
		}
		C3.m7((switch ((cast (dyn0((Color0.Cyan).value()) + 0.0) : String)) { case "": (try thr4(0xff) catch (e26:haxe.Exception) d19); case "a": cast(dyn0(d19), Int); case "x y": ((null : Null<Int>) ?? d19); default: cast(({ var t10:Dynamic = 1000; t10; }), Int); }), cast(dyn0(d19), Int));
		Sys.println(Std.string(d19));
		return cast(({ var t11:Dynamic = cast(dyn0((Color0.Cyan).value()), String); t11; }), String);
	}
	public static function fib0(n1:Int):Int {
		if (n1 < 2) return n1;
		return fib0(n1 - 1) + fib0(n1 - 2);
	}
	static function main() {
		try {
			var d21:Dynamic = (if (((Tree0.Pt).match(Add(_, _)))) (cast dyn0(true) : Dynamic) else (if (false) ({ var t12:Dynamic = false; t12; }) else ({ var t13:Dynamic = 3.14159; t13; })));
			if (Std.isOfType(d21, Bool)) {
				var c8 = cast(d21, Bool);
				Sys.println(Std.string((!c8)));
			} else if (Std.isOfType(d21, Float)) {
				var c9 = cast(d21, Float);
				Sys.println(Std.string((c9 * 2)));
			} else if (d21 is Int) {
				var c10:Int = d21;
				Sys.println(Std.string((c10 + 1)));
			} else if (d21 is String) {
				var c11 = (d21 : String);
				Sys.println(Std.string((c11 + "!")));
			} else {
				Sys.println(Std.string(d21));
			}
			Sys.println((new C3((cast (dyn0(0x10) * 3) : Int), (switch (Tree0.Pt) { case Tree0.Box(b213, 3, b214): 2.5e-2; case Add(b215, _): 1e3; case Pair(b216): 0.001; case Pt: 1.0; case Tri(_): 3.14159; default: 0.001; }), (if (false) false else false), (cast dyn0(3) : Int), (cast (dyn0(255) * 1.0) : Float), (100 : Int))).describe());
			var v41:Shape1 = FuzzEnumSwitchOnShared.matchOn4((try (if (false) throw 2 else (Shape1.Wrap : Shape1)) catch (e27:Dynamic) (Shape1.Empty(Shape0.Circle(1.5, true), (-1000)) : Shape1)));
			C2.s2 = "a";
			d21 = (dyn0(255) * 123456);
			Sys.println(FuzzEnumSwitchOnShared.describe0((try (if ((try (if (false) throw 7 else false) catch (e28:Dynamic) true)) throw new Crate0((if (true) 255 else 2)) else (Shape0.Circle((-100.0), false) : Shape0)) catch (e29:haxe.Exception) (Shape0.Leaf((-1), 3, 0.5) : Shape0))));
			switch ("tab\t") {
				case "b":
					var v42:Int = (2 ?? ((-255) ?? 255));
					switch ((try (if ((try (if (false) throw v42 else true) catch (e30:Dynamic) true)) throw new Crate0(++v42) else (cast (dyn0((Color0.Red).value()) + 1e3) : String)) catch (e31:Dynamic) "Zed")) {
						case "hello", "":
							Sys.println(FuzzEnumSwitchOnShared.describe2(v41));
						case "b":
							C2.s1 = "";
							v42 ^= (v42 : Int);
						case "a", "x y":
							var d22:Dynamic = (if ((cast ({ var t14:Dynamic = true; t14; }) : Bool)) (cast (dyn0(1e3) - 3.14159) : Float) else (try (if (false) throw new Boom0(v42) else 2.5e-2) catch (e32:haxe.Exception) 1e3 catch (e33:Dynamic) 1.5));
							d22 += ((cast ({ var t15:Dynamic = 1.0; t15; }) : Float) : Float);
							Sys.println(Std.string(d22));
							C2.s2 = "";
						default:
							C3.m7(cast(dyn0((try thr2(10) catch (e34:haxe.Exception) v42++ catch (e35:Dynamic) v42)), Int), ((untyped (100 * (cast ({ var t16:Dynamic = 10; t16; }) : Int))) : Int));
							++v42;
					}
				case "x y":
					C3.m7((switch ((cast (dyn0(100) + (-0x10)) : Int)) { case 2, 8: (try 42 catch (e36:haxe.Exception) (-0x7fffffff) catch (e37:Dynamic) 0x7fffffff); case 13: (cast (({ var t17:Dynamic = (-0); t17; }) * 123456) : Int); case 5: 2; default: (7 : Int); }), C0.m3(("x y" : String)));
					v41 = (if ((try true catch (e38:haxe.Exception) true catch (e39:Dynamic) false)) Shape1.Empty(Shape0.Circle(2.25, true), 2) else Shape1.Neg(Shape0.Leaf(1, 0x10, 1e3)));
				case "a":
					try {
						if (cast(dyn0((if (false) false else false)), Bool)) throw (try (if ((if (false) true else true)) throw new Boom0(cast(dyn0(0xff), Int)) else (if (false) (Color0.Red).value() else C2.s1)) catch (e40:Dynamic) Std.string(e40));
						if (cast(dyn0((try true catch (e41:haxe.Exception) true catch (e42:Dynamic) false)), Bool)) throw cast(dyn0(((null : Null<String>) ?? C2.s2)), String);
						var r1 = thr1((try (if (true) throw (cast dyn0((-65535)) : Int) else (try (if (false) throw "line\n" else 10) catch (e43:haxe.Exception) 1000 catch (e44:Dynamic) (-65535))) catch (e45:Dynamic) FuzzEnumSwitchOnShared.safe1(7)));
						Sys.println(Std.string(r1));
					} catch (e46:Crate0) {
						Sys.println("caught " + "c" + e46.code);
					} catch (e47:haxe.Exception) {
						Sys.println("got " + e47.message);
					} catch (e48:Dynamic) {
						Sys.println("caught " + Std.string(e48));
						v41 = (try (v41 : Shape1) catch (e49:Dynamic) (FuzzEnumSwitchOnShared.matchOn4(Shape1.Empty(Shape0.Bit, 1000)) : Shape1));
					}
				default:
					switch (FuzzEnumSwitchOnShared.matchOn1(Shape0.Circle((-0.5), false))) {
						case Cyan:
							Sys.println("arm" + (cast dyn0(((untyped (1000 + 42)) : Int)) : Int));
							C2.s1 = "a";
							Sys.println(FuzzEnumSwitchOnShared.describe2(FuzzEnumSwitchOnShared.matchOn4((if (false) Shape1.Neg(Shape0.Bit) else v41))));
						case Red if (true):
							Sys.println("arm" + C0.m4());
							var v43:I0 = new C0(((null : Null<Int>) ?? 2), (0.0 : Float));
							Sys.println(Std.string(((switch (0xff) { case 2: 1000; case 5: 65535; case 13, 1: (-0x7fffffff); default: 7; }) : Int)));
						case Red:
							Sys.println("arm" + (cast (({ var t18:Dynamic = (if (false) 65535 else 42); t18; }) + cast(dyn0(0x7fffffff), Int)) : Int));
							v41 = FuzzEnumSwitchOnShared.matchOn4((try (Shape1.Neg(Shape0.Circle(0.0, true)) : Shape1) catch (e50:haxe.Exception) (Shape1.Wrap : Shape1) catch (e51:Dynamic) (Shape1.Empty(Shape0.Leaf(123456, 1, 1.5), 0) : Shape1)));
							C3.m7(((if (true) (null : Null<Int>) else 0x7fffffff) ?? 42), (try thr4(((-1) ?? 255)) catch (e52:Dynamic) (if (false) 1000 else 1000)));
					}
			}
			C2.s1 += "xy";
			v41 = (try (Shape1.Neg(Shape0.Circle(0.0, true)) : Shape1) catch (e53:haxe.Exception) (Shape1.Neg(Shape0.Circle(2.5e-2, false)) : Shape1) catch (e54:Dynamic) (Shape1.Empty(Shape0.Bit, (-7)) : Shape1));
			{
				var nv0:Null<Int> = (null : Null<Int>);
				if (nv0 != null) {
					Sys.println(Std.string((nv0 + 1)));
				} else {
					Sys.println("nv0 is null");
				}
				if (((Shape0.Leaf(3, 0x7fffffff, 2.25)).match(Shape0.Leaf(_, _, _)))) {
					C2.s1 = "";
					Sys.println(FuzzEnumSwitchOnShared.describe2(v41));
					var v44 = ((-3) ?? cast(({ var t19:Dynamic = 7; t19; }), Int));
					Sys.println(FuzzEnumSwitchOnShared.describe0(Shape0.Circle(cast(dyn0(100.0), Float), true)));
				}
			}
			var v45:C2 = (try (new C2("line\n") : C2) catch (e55:Dynamic) ((if (false) new C2((Color0.Red).value()) else new C2(C2.s1)) : C2));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
