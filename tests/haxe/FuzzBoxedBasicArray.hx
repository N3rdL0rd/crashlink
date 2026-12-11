class Tags {
	public var tags:Array<Null<Bool>> = [];
	public var nums:Array<Null<Int>> = [];

	public function new() {}

	public function init() {
		tags.push(false);
		tags.push(false);
		nums.push(3);
	}

	public function add(tag:Int) {
		tags[tag] = true;
	}

	public function has(tag:Int):Bool {
		return tags[tag] == true;
	}
}

class FuzzBoxedBasicArray {
	static function main() {
		var t = new Tags();
		t.init();
		t.add(1);
		t.add(6);
		Sys.println(t.has(0) + " " + t.has(1) + " " + t.has(6) + " " + t.tags.length + " " + t.nums[0]);
	}
}
