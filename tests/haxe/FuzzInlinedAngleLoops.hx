class FuzzInlinedAngleLoops {
	static inline function norm(a:Float):Float {
		var r = a;
		while (r < -3.141592653589793) r += 6.283185307179586;
		while (r > 3.141592653589793) r -= 6.283185307179586;
		return r;
	}
	static inline function diff(a:Float, b:Float):Float {
		var d = norm(a) - norm(b);
		while (d < -3.141592653589793) d += 6.283185307179586;
		while (d > 3.141592653589793) d -= 6.283185307179586;
		return d;
	}
	static function f(a:Float, b:Float):Float {
		var x = diff(a, b);
		return x > 1 ? x : -x;
	}
	static function main() {
		var s = Std.parseFloat("20.5");
		Sys.println(f(s, 1.0) + " " + f(1.0, s));
	}
}
