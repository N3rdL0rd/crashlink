enum Floor { First; Second; }
class Base { public function new() {} }
class FuzzMapFieldsShareTemp extends Base {
	var counts:Map<Floor, Int>;
	var wanted:Map<Floor, Array<String>>;
	var chosen:Map<Floor, Array<String>>;
	public function new() {
		counts = [First => 4, Second => 4];
		wanted = [First => ["a", "b"], Second => ["c"]];
		super();
		chosen = wanted;
	}
	function run(f:Floor):Int {
		var n = counts.get(f);
		n -= chosen.get(f).length;
		wanted.get(f).push("z");
		return n + counts.get(Second);
	}
	static function main() { Sys.println(new FuzzMapFieldsShareTemp().run(First)); }
}
