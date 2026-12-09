enum Shape0 {
	Num(p0:String, p1:String, p2:Float);
	Tri;
}

enum Tree0 {
	Pair(p0:Tree0);
	Bit;
	Rect(p0:String);
	Empty(p0:Tree0, p1:Int, p2:Tree0);
}

enum Shape1 {
	Str(p0:Tree0, p1:String);
	Add;
}

abstract Meters(Float) {
	public inline function new(v:Float) {
		this = v;
	}

	public inline function toFloat():Float {
		return this;
	}

	@:from public static inline function ofInt(i:Int):Meters {
		return new Meters(i);
	}

	@:to public inline function toStr():String {
		return "m" + this;
	}

	@:op(A + B) public static inline function add(a:Meters, b:Meters):Meters {
		return new Meters(a.toFloat() + b.toFloat());
	}

	@:op(A * B) public inline function mul(o:Meters):Meters {
		return new Meters(this * o.toFloat());
	}

	@:op(-A) public inline function neg():Meters {
		return new Meters(-this);
	}

	@:op(A == B) public static inline function eq(a:Meters, b:Meters):Bool {
		return a.toFloat() == b.toFloat();
	}

	@:op(A < B) public static inline function lt(a:Meters, b:Meters):Bool {
		return a.toFloat() < b.toFloat();
	}

	@:op(A++) public inline function postInc():Meters {
		this += 1;
		return new Meters(this);
	}

	@:op(++A) public inline function preInc():Meters {
		this += 1;
		return cast this;
	}

	public static inline function lift(m:Meters):Meters {
		return m;
	}
}

abstract Id(Int) to Int {
	public inline function new(i:Int) {
		this = i;
	}

	public inline function toInt():Int {
		return this;
	}

	@:from public static inline function ofInt(i:Int):Id {
		return new Id(i);
	}

	@:op(A + B) public static inline function plus(a:Id, b:Int):Id {
		return new Id(a.toInt() + b);
	}

	public static inline function lift(i:Id):Id {
		return i;
	}
}

abstract Bag(Array<Int>) {
	public var length(get, never):Int;

	public inline function new(a:Array<Int>) {
		this = a;
	}

	inline function get_length():Int {
		return this.length;
	}

	@:arrayAccess public inline function at(i:Int):Int {
		return this[i];
	}

	@:arrayAccess public inline function put(i:Int, v:Int):Int {
		this[i] = v;
		return v;
	}

	public inline function push(v:Int):Int {
		return this.push(v);
	}

	public function str():String {
		return this.join(",");
	}
}

abstract Counts(Map<String, Int>) {
	public function new(a:Int, b:Int) {
		this = new Map<String, Int>();
		this.set("a", a);
		this.set("b", b);
	}

	@:arrayAccess public inline function at(k:String):Int {
		var v = this.get(k);
		return v == null ? 0 : v;
	}

	@:arrayAccess public inline function put(k:String, v:Int):Int {
		this.set(k, v);
		return v;
	}

	public function str():String {
		var ks = [for (k in this.keys()) k];
		ks.sort((a, b) -> Reflect.compare(a, b));
		return ks.map(k -> k + "=" + this.get(k)).join(",");
	}
}

@:forward(length, toUpperCase, indexOf)
abstract Tag(String) from String to String {
	public inline function new(s:String) {
		this = s;
	}

	public inline function str():String {
		return this;
	}

	@:op(A + B) public static inline function cat(a:Tag, b:Tag):Tag {
		return new Tag((a.str() + b.str()).substr(0, 12));
	}
}

class FuzzLoopCounterAlias {
	public static function describe0(e:Shape0):String {
		return switch (e) { case Num(d0, d1, d2): "Num(" + Std.string(d0) + ", " + Std.string(d1) + ", " + Std.string(d2) + ")"; case Tri: "Tri"; };
	}
	public static function matchOn0(e:Shape0):Int {
		switch (e) {
			case Tri:
				return 2;
			case _:
				return (switch (Shape0.Num("123", "Zed", 2.25)) { case Shape0.Num(_, b0, b1): 7; default: 0x10; });
		}
		return (-0x10);
	}
	public static function describe1(e:Tree0):String {
		return switch (e) { case Pair(d3): "Pair(" + FuzzLoopCounterAlias.describe1(d3) + ")"; case Bit: "Bit"; case Rect(d4): "Rect(" + Std.string(d4) + ")"; case Empty(d5, d6, d7): "Empty(" + FuzzLoopCounterAlias.describe1(d5) + ", " + Std.string(d6) + ", " + FuzzLoopCounterAlias.describe1(d7) + ")"; };
	}
	public static function matchOn1(e:Tree0):Int {
		switch (e) {
			case Pair(b2):
				Sys.println(Std.string((switch (e) { case Pair(_) if (false): false; case Bit if (false): false; case Tree0.Bit: true; default: true; })));
				return (switch (b2) { case Tree0.Pair(b6): 100; case Tree0.Rect(_) | Empty(_) | Bit: 0xff; });
			case Rect(b3):
				Sys.println(FuzzLoopCounterAlias.describe2(Shape1.Str(Tree0.Rect("Zed"), b3)));
				return 100;
			case Empty(b4, _, b5) if (((Shape1.Str(Tree0.Bit, "q\"uote")).match(Str(_, "hello")))):
				var v0 = 2;
				return v0++;
			case Empty(_, _, _) | Bit:
				var v1:Float = 1.5;
				return 0;
		}
		return (switch (e) { case Bit: 7; case Empty(_, _, _) | Pair(_): 255; case _: 100; });
	}
	public static function fold0(e:Tree0):Float {
		return switch (e) { case Pair(f0): (0.5 - fold0(f0)); case Bit: 0.5; case Rect(f1): (0.5 + f1.length); case Empty(f2, f3, f4): (((0.5 + fold0(f2)) - f3) - fold0(f4)); };
	}
	public static function describe2(e:Shape1):String {
		return switch (e) { case Str(d8, d9): "Str(" + FuzzLoopCounterAlias.describe1(d8) + ", " + Std.string(d9) + ")"; case Add: "Add"; };
	}
	public static function matchOn2(e:Shape1):Float {
		switch (e) {
			case Add:
				return 1.5;
			case Str(b7, _) if (((Shape1.Add).match(Shape1.Add))):
				return (switch (Tree0.Rect("hello")) { case Rect(b8): 0.0; case Empty(b9, _, b10): 1e3; case Tree0.Pair(b11) if (true): 2.25; case Pair(b12): 3.14159; case Bit: 1.0; });
			default:
				Sys.println(FuzzLoopCounterAlias.describe0(Shape0.Num("\\", "caf\u00e9", 1.0)));
				return 2.25;
		}
		return (-0.001);
	}
	static function main() {
		try {
			var v2 = "caf\u00e9";
			Sys.println(Std.string(65535));
			Sys.println(Std.string(0.5));
			var n0 = 0;
			do {
				n0++;
				var v3:Shape1 = Shape1.Str(Tree0.Bit, "q\"uote");
				Sys.println(FuzzLoopCounterAlias.describe0(Shape0.Tri));
			} while (n0 < 5);
			var v4 = 1000;
			v4 *= n0;
			switch ((switch (Tree0.Bit) { case Empty(_, b13, b14) if (b13 == 0): Shape1.Str(Tree0.Bit, v2); case Empty(b15, _, b16): Shape1.Str(Tree0.Rect(v2), "Zed"); case Tree0.Bit: Shape1.Add; case _: Shape1.Add; })) {
				case Add if ((Meters.lift(v4) < Meters.ofInt(100))):
					Sys.println("arm" + ++v4);
					--v4;
					var v5:String = "tab\t";
				case Add:
					Sys.println("arm" + (switch (Tree0.Bit) { case Bit if (true): n0; case Tree0.Bit: v4; case Pair(_) if (false): n0; case Pair(b17): v4; case Rect(_) | Empty(_, _, _): n0; }));
					--v4;
					var v6:Int = (switch (Shape0.Tri) { case Num(b18, _, b19) if (b18.length > 1): 65535; case Shape0.Num(_, b20, b21): v4; default: 123456; });
				case _:
					Sys.println("arm" + 123456);
					v4 = 65535;
			}
			var n1 = 0;
			do {
				n1++;
				v4 *= 1000;
				var v7:Float = (-2.5e-2);
			} while (n1 < 5);
			v2 = "\\";
			v4 = n1;
			v4 = (switch (Shape0.Num("a", v2, 2.25)) { case Shape0.Tri if (false): 123456; case Tri: v4++; case Num(b22, b23, b24): (-0x10); });
			v4++;
			var v8:Id = Id.lift(n1);
			Sys.println(Std.string(v2));
			Sys.println(Std.string(v4));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
