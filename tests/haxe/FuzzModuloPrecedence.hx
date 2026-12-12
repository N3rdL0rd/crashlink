class Rand {
	public var seed:Float = 1234.0;

	public function new() {}

	public function next():Float {
		seed = (seed * 16807.0) % 2147483647.0;
		return ((Std.int(seed) & 1073741823) % 10007) / 10007.0;
	}
}

class FuzzModuloPrecedence {
	static function main() {
		var a = Std.parseInt("7");
		var b = Std.parseInt("5");
		var c = Std.parseInt("3");
		var r = new Rand();
		Sys.println((a * b) % c);
		Sys.println(a * (b % c));
		Sys.println((a / b) % c);
		Sys.println(a % b * c);
		Sys.println(a - (b % c) + (a % (b % c)));
		Sys.println(r.next() + " " + r.next());
	}
}
