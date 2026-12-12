class FuzzRegroupedProduct {
	static function scaled(s:Int, r:Int, sr:Int):Int {
		return Math.ceil(s * (r / sr));
	}

	static function mixed(a:Float, b:Float, c:Float):Float {
		return a * (b / c) + a * (b * c) + (a + b) + (a + (b + c));
	}

	static function main() {
		var n = Std.parseInt("100000");
		Sys.println(scaled(n, 44100, 22050));
		Sys.println(mixed(0.1, 0.7, 1.3));
	}
}
