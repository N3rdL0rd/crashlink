class Base {
	public function new() {}
	public function name():String return "base";
}

class Sub extends Base {
	public function new() super();
	override public function name():String return "sub";
}

class FuzzArrayLastCast {
	static function make():Base return new Sub();

	static function main() {
		var list:Array<Sub> = [cast make(), cast make(), cast make()];
		for (s in list)
			Sys.println(s.name());
	}
}
