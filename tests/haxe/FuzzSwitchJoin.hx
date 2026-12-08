enum Shape0 {
	Num;
	Leaf(p0:String);
}

enum Tree0 {
	Pair(p0:String, p1:Int);
	Add;
	Box(p0:Int, p1:Bool);
	Wrap(p0:Tree0, p1:Int, p2:Tree0);
}

enum abstract Color0(String) {
	var Green = "green";
	var Red = "red";
	var Cyan = "cyan";
	public inline function value():String { return this; }
}

class Box<T> {
	public var value:T;
	public var count(get, never):Int;
	var sets:Int = 0;

	public function new(value:T) {
		this.value = value;
	}

	function get_count():Int {
		return sets;
	}

	public function get():T {
		return value;
	}

	public function set(v:T):T {
		sets++;
		value = v;
		return v;
	}

	public function map<U>(f:T->U):Box<U> {
		return new Box<U>(f(value));
	}
}

class Pair<A, B> {
	public var first:A;
	public var second:B;

	public function new(first:A, second:B) {
		this.first = first;
		this.second = second;
	}

	public function swap():Pair<B, A> {
		return new Pair<B, A>(second, first);
	}

	public function describe(fa:A->String, fb:B->String):String {
		return "(" + fa(first) + ", " + fb(second) + ")";
	}
}

@:generic
class GBox<T> {
	public var v:T;

	public function new(v:T) {
		this.v = v;
	}

	public function put(x:T):GBox<T> {
		v = x;
		return this;
	}
}

class FuzzSwitchJoin {
	public static function describe0(e:Shape0):String {
		return switch (e) { case Num: "Num"; case Leaf(d0): "Leaf(" + Std.string(d0) + ")"; };
	}
	public static function matchOn0(e:Shape0):Int {
		switch (e) {
			case Num:
				Sys.println(Std.string(42));
				return 7;
			case Leaf(b0):
				var v0:Color0 = Color0.Red;
				return 7;
		}
		return (switch ((switch (e) { case Leaf(b2) if (b2 != ""): Color0.Cyan; case Num: Color0.Green; default: Color0.Cyan; })) { case Color0.Red if (false): (switch (Tree0.Add) { case Box(_) if (true): 42; case Add if (false): 7; case Add: 0; case Pair("", 1): 1; default: 65535; }); case Red: 0xff; case Green | Cyan: (switch (Shape0.Num) { case Leaf(b1) if (b1 != ""): 42; case Leaf(_): 42; case Num: 123456; }); });
	}
	public static function matchOn1(e:Shape0):Tree0 {
		return (switch (e) { case Num | Leaf(_): Tree0.Pair((switch (Tree0.Add) { case Tree0.Box(b3, b4) if (b4): "q\"uote"; case Box(_, _): "tab\t"; case Add: "a"; case Pair(b5, _): (Color0.Green).value(); case Tree0.Wrap(_): ""; }), (switch (Color0.Red) { case Green | Red | Cyan: 123456; })); });
	}
	public static function describe1(e:Tree0):String {
		return switch (e) { case Pair(d1, d2): "Pair(" + Std.string(d1) + ", " + Std.string(d2) + ")"; case Add: "Add"; case Box(d3, d4): "Box(" + Std.string(d3) + ", " + Std.string(d4) + ")"; case Wrap(d5, d6, d7): "Wrap(" + FuzzSwitchJoin.describe1(d5) + ", " + Std.string(d6) + ", " + FuzzSwitchJoin.describe1(d7) + ")"; };
	}
	public static function matchOn2(e:Tree0):Tree0 {
		switch (e) {
			case Box(b6, b7) if (b6 < 3):
				return Tree0.Add;
			case Pair(b8, b9):
				return e;
			case Box(_, _) | Add | Wrap(_, _, _):
				Sys.println(Std.string(1.0));
				return Tree0.Add;
		}
		return (switch (Shape0.Leaf((Color0.Red).value())) { case Leaf(b10): Tree0.Pair(b10, 0x10); case Num: e; });
	}
	public static function matchOn3(e:Tree0):Float {
		return (switch (e) { case Box(_) | Pair(_, _) | Wrap(_, _, _): (switch ((switch (Color0.Green) { case Cyan: e; case Red | Green: Tree0.Pair((Color0.Red).value(), 65535); })) { case Tree0.Wrap(b11, b12, b13): 100.0; case Pair(b14, b15): 1e3; case Add: (switch (e) { case Wrap(b17, b18, b19) if (b18 == 7): 1.0; case Wrap(_, _, _) | Box(_, _): 0.0; case Pair(b20, b21) if (b20 != ""): 1.0; case Pair(_, _): (-3.14159); case Add: 1e3; }); case Box(b16, _): 0.001; }); case Add: (switch ((switch (Color0.Cyan) { case Red if (false): Color0.Red; case Green: Color0.Red; default: Color0.Cyan; })) { case Red: 1.5; case Green: (-2.5e-2); default: 100.0; }); });
	}
	public static function fold0(e:Tree0):Int {
		return switch (e) { case Pair(f0, f1): ((1 - f0.length) + f1); case Add: 1; case Box(f2, f3): ((1 - f2) - (f3 ? 1 : 0)); case Wrap(f4, f5, f6): (((1 - fold0(f4)) + f5) + fold0(f6)); };
	}
	public static function describe2(e:Color0):String {
		return switch (e) { case Green: "Green"; case Red: "Red"; case Cyan: "Cyan"; };
	}
	public static function matchOn4(e:Color0):Shape0 {
		return (switch (e) { case Cyan if (false): Shape0.Num; case Cyan: Shape0.Leaf("q\"uote"); case Color0.Red if ((switch (e) { case Color0.Green: ((Shape0.Num).match(Leaf("hello"))); case _: (Color0.Red != Color0.Red); })): Shape0.Leaf("\\"); case Color0.Red: Shape0.Num; case Green: Shape0.Num; });
	}
	static function pick<T>(a:T, b:T, first:Bool):T {
		return first ? a : b;
	}

	static function maxOf<T:Float>(a:T, b:T):T {
		return a > b ? a : b;
	}

	static function sumAll<T:Float>(a:T, b:T):Float {
		return a + b;
	}

	@:generic static function twice<T>(x:T, f:T->T):T {
		return f(f(x));
	}

	@:generic static function fill<T>(x:T, n:Int):Array<T> {
		var out:Array<T> = [];
		for (i in 0...(n & 3)) out.push(x);
		return out;
	}
	public static function fn0(a0:Bool, a1:Int, a2:GBox<Int>):String {
		switch (Tree0.Box((switch (Shape0.Leaf("a")) { case Leaf(_) | Num: 1000; }), a0)) {
			case Box(_, b22):
				Sys.println(Std.string(b22));
			default:
				Sys.println("arm" + a1--);
				a1 += a1--;
				a2.v = a1;
		}
		Sys.println(Std.string(a0));
		Sys.println(Std.string(a1));
		return (pick(("hello" : String), (Color0.Cyan).value(), (Color0.Cyan != Color0.Cyan)) : String);
	}
	public static function fn1(...r:Int):Box<Float> {
		var tot0:Int = 0;
		for (x0 in r) tot0 += x0;
		final cnt0 = r.length;
		tot0++;
		switch (Shape0.Num) {
			case Shape0.Num:
				Sys.println("arm" + (new Box<Float>((-3.14159)).map((x1 -> (tot0 : Int)))).set((maxOf(tot0--, cnt0) : Int)));
			default:
				Sys.println("arm" + FuzzSwitchJoin.fold0(Tree0.Pair("Zed", (-2))));
		}
		Sys.println(Std.string(tot0));
		return (pick(((pick((new Box<Float>(0.0) : Box<Float>), new Box<Float>((-0.001)), false) : Box<Float>) : Box<Float>), new Box<Float>(3.14159), (switch (Color0.Cyan) { case Green: false; case Red if (true): true; case Cyan if (true): true; case _: false; })) : Box<Float>);
	}
	static function main() {
		try {
			var v1:Int = (switch (Color0.Red) { case Red: (new Box<Int>(1)).set((-100)); case Color0.Cyan: 3; case _: 7; });
			v1++;
			var v2:Bool = (switch (FuzzSwitchJoin.matchOn2(Tree0.Box(v1, false))) { case Tree0.Wrap(b23, b24, _) if (b24 > 0): ((b23).match(Add)); case Wrap(b25, b26, b27): false; case Pair(_, _) | Add: (Color0.Cyan != Color0.Cyan); case Box(_, b28) if (!b28): b28; default: (twice((false : Bool), (x2 -> (x2 : Bool))) : Bool); });
			v1 >>= 2;
			Sys.println(FuzzSwitchJoin.describe1((pick((Tree0.Pair("", v1) : Tree0), Tree0.Pair("q\"uote", v1), (switch (Color0.Cyan) { case Color0.Red: v2; case Cyan if (false): v2; case Cyan: v2; default: v2; })) : Tree0)));
			FuzzSwitchJoin.matchOn3((switch (FuzzSwitchJoin.matchOn4(Color0.Green)) { case Num if ((Color0.Green == Color0.Red)): Tree0.Box(v1, false); case Num: Tree0.Box(2, true); case Leaf(b29): (pick((Tree0.Add : Tree0), Tree0.Pair((Color0.Red).value(), v1), v2) : Tree0); }));
			Sys.println(FuzzSwitchJoin.describe1((pick(((pick((Tree0.Pair("caf\u00e9", v1) : Tree0), Tree0.Add, v2) : Tree0) : Tree0), Tree0.Add, (twice((false : Bool), (x3 -> (true : Bool))) : Bool)) : Tree0)));
			var v3:GBox<String> = (switch ((pick((Tree0.Add : Tree0), Tree0.Box(v1, false), v2) : Tree0)) { case Add: (pick((new GBox<String>("Zed") : GBox<String>), new GBox<String>((Color0.Red).value()), true) : GBox<String>); case Box(_) if (((Tree0.Pair((Color0.Red).value(), v1--)).match(Pair(_, _)))): new GBox<String>((Color0.Red).value()).put("caf\u00e9"); default: new GBox<String>((Color0.Green).value()); });
			var v4:Pair<Bool, Float> = (switch ((pick((Shape0.Num : Shape0), Shape0.Leaf(v3.v), v2) : Shape0)) { case Num: (pick((new Pair<Bool, Float>(true, 2.25) : Pair<Bool, Float>), new Pair<Bool, Float>(true, 0.5), false) : Pair<Bool, Float>); case Leaf(b30) if (b30 != ""): new Pair<Bool, Float>(v2, 0.0); case _: new Pair<Float, Bool>(0.0, v2).swap(); });
			v2 = (Color0.Green == Color0.Cyan);
			Sys.println(FuzzSwitchJoin.describe1((pick((Tree0.Add : Tree0), FuzzSwitchJoin.matchOn1(Shape0.Num), (pick((v2 : Bool), v2, v2) : Bool)) : Tree0)));
			var v5:Tree0 = Tree0.Pair((pick((v3.v : String), "\\", v2) : String), ++v1);
			v4.second = (pick(((new Box<Float>(0.5)).set(v4.second) : Float), v4.second, v4.first) : Float);
			var v6:Box<String> = new Box<String>((pick(("tab\t" : String), "a", v2) : String));
			Sys.println(Std.string(v1));
			Sys.println(Std.string(v2));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
