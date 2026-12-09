class FuzzNullFloatThenBool {
	static function f(a:String, spd:Null<Float> = 1.0, ?cond:Void->Bool, loop:Bool = true):String {
		return a + spd + loop + (cond == null);
	}

	static function main() {
		Sys.println(f("x"));
		Sys.println(f("y", 2.5, null, false));
	}
}
