class Counter {
	public var n:Int = 0;

	public function new() {}

	public function next():Int {
		n = n + 1;
		return n + 2;
	}
}

class FuzzLoopBoundCall {
	static function main() {
		var c = new Counter();
		var out:Array<Int> = [];
		for (i in 0...c.next()) {
			out.push(i);
		}
		Sys.println(out.join(",") + " " + c.n);
	}
}
