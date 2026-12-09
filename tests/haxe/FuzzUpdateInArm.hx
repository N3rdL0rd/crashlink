enum Shape0 {
	Circle;
	Rect(p0:Int);
}

enum Tree0 {
	Empty;
	Box(p0:Tree0, p1:Int, p2:Tree0);
	Pair(p0:Shape0, p1:Float, p2:Int);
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

class FuzzUpdateInArm {
	public static function describe0(e:Shape0):String {
		return switch (e) { case Circle: "Circle"; case Rect(d0): "Rect(" + Std.string(d0) + ")"; };
	}
	public static function matchOn0(e:Shape0):Int {
		switch (e) {
			case Shape0.Rect(_) | Circle:
				return ((([1.5] : Array<Float>) : Array<Float>).lastIndexOf(0.001));
		}
		return (switch (Shape0.Circle) { case Shape0.Circle if (true): 1; case Rect(_) if (true): 42; default: 7; });
	}
	public static function describe1(e:Tree0):String {
		return switch (e) { case Empty: "Empty"; case Box(d1, d2, d3): "Box(" + FuzzUpdateInArm.describe1(d1) + ", " + Std.string(d2) + ", " + FuzzUpdateInArm.describe1(d3) + ")"; case Pair(d4, d5, d6): "Pair(" + FuzzUpdateInArm.describe0(d4) + ", " + Std.string(d5) + ", " + Std.string(d6) + ")"; };
	}
	public static function matchOn1(e:Tree0):Int {
		return (switch (e) { case Pair(_, b0, b1) if (b1 > 0): ({ var t0:Array<Int> = ([b1, 3] : Array<Int>); t0[(((b1) & 0x7fffffff) % t0.length)]; }); case Pair(_, b2, b3): ((["hello", "123"] : Array<String>).indexOf("hello")); case Box(b4, b5, b6): ({ var t1:Array<Int> = [b5, b5]; t1[(((7) & 0x7fffffff) % t1.length)]; }); default: ({ var t2:Array<Int> = [65535]; t2[(((10) & 0x7fffffff) % t2.length)]; }); });
	}
	public static function fold0(e:Tree0):String {
		return switch (e) { case Empty: "Empty"; case Box(f0, f1, f2): ((("Box" + fold0(f0)) + Std.string(f1)) + fold0(f2)); case Pair(f3, f4, f5): ((("Pair" + FuzzUpdateInArm.describe0(f3)) + Std.string(f4)) + Std.string(f5)); };
	}
	static function main() {
		try {
			var v0:Int = (switch (Shape0.Circle) { case Rect(_) if (false): 100; case Rect(b7): 0xff; case Circle: 10; });
			var n0 = 0;
			while (n0 < 3) {
				n0++;
				if ((([false, false, true] : Array<Bool>) : Array<Bool>).contains(false)) break;
				v0 >>= 6;
				Sys.println(FuzzUpdateInArm.describe1((switch (Tree0.Pair(Shape0.Rect(v0), 3.14159, 3)) { case Pair(_, b8, b9) if (b8 < 0.0): Tree0.Pair(Shape0.Circle, 100.0, v0++); case Empty: Tree0.Pair(Shape0.Circle, 1e3, n0); case _: Tree0.Empty; })));
				var v1:Shape0 = Shape0.Circle;
			}
			var n1 = 0;
			do {
				n1++;
				var v2:Meters = Meters.lift(v0);
				v2 = Meters.ofInt(n1);
				v2 = new Meters(3.14159);
			} while (n1 < 5);
			switch (Tree0.Pair(Shape0.Circle, (-0.5), v0)) {
				case Pair(b10, b11, b12):
					Sys.println(Std.string(b12));
					var v3:Counts = new Counts(--v0, v0);
				case Empty if (({ var t3:Array<Bool> = [false, false, true]; t3[(((100) & 0x7fffffff) % t3.length)]; })):
					Sys.println("arm" + v0);
					Sys.println(("[" + ((switch (Shape0.Rect(1)) { case Rect(b13): ([0.001] : Array<Float>); case Circle: ([0.001, 0.0, (-2.5e-2)] : Array<Float>); }) : Array<Float>).map(e0 -> Std.string(e0)).join(",") + "]"));
				default:
					Sys.println("arm" + n1);
			}
			switch (Shape0.Circle) {
				case Rect(b14):
					Sys.println(Std.string(b14));
				case Circle if (({ var t4:Array<Bool> = ([true, false, true, false] : Array<Bool>); t4[((((-1)) & 0x7fffffff) % t4.length)]; })):
					Sys.println("arm" + 1);
					v0 <<= 12;
					var v4 = (switch (Tree0.Pair(Shape0.Rect(v0), 2.5e-2, v0)) { case Box(Empty, b15, b16): 7; case _: --v0; });
				default:
					Sys.println("arm" + 10);
					v0 |= --v0;
					var v5:Bag = (switch (Shape0.Rect((-65535))) { case Shape0.Circle if (false): new Bag([65535, v0++]); case _: new Bag([n1, (-10)]); });
			}
			var n2 = 0;
			do {
				n2++;
				Sys.println((new Bag([n0, n1])).str());
				Sys.println(Std.string(((Id.lift(v0--) + v0)).toInt()));
			} while (n2 < 5);
			v0 = 1000;
			Sys.println(Std.string(v0));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
