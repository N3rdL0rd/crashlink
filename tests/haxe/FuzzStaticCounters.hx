class Layers {
	static var uniq = 0;
	public static var BACK = uniq++;
	public static var MAIN = uniq++;
	public static var FRONT = uniq++;
	public static var MAX = uniq;
	static var uniq2 = 5;
	public static var ROOT = uniq2--;
	public static var ROOT2 = uniq2--;
	public static var EMPTY:Array<String> = [];
	public static var LETTERS = ["x", "y", "z", "w"];
	public static var RATIO = 1.0 / MAX;
	public static var NOTHING = Math.NaN;
}

class FuzzStaticCounters {
	static function main() {
		Sys.println([Layers.BACK, Layers.MAIN, Layers.FRONT, Layers.MAX, Layers.ROOT, Layers.ROOT2].join(","));
		Sys.println(Layers.LETTERS.join("") + Layers.EMPTY.length);
		Sys.println(Layers.RATIO + " " + Math.isNaN(Layers.NOTHING));
	}
}
