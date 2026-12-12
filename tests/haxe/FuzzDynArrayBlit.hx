class Deck {
	var a:Array<Dynamic>;
	var size:Int = 0;
	var max:Int = 0;

	public function new() {}

	public function grow(min:Int):Void {
		var old = a;
		max = min * 2;
		a = [];
		if (max > 0)
			a[max - 1] = null;
		if (old != null && size > 0)
			@:privateAccess (cast a : hl.types.ArrayDyn).blit(0, cast old, 0, size);
	}

	public function push(v:Dynamic):Void {
		if (max < size + 1)
			grow(size + 1);
		a[size++] = v;
	}

	public function get(i:Int):Dynamic
		return a[i];
}

class FuzzDynArrayBlit {
	static function main() {
		var d = new Deck();
		for (i in 0...6)
			d.push(i * 3);
		Sys.println([for (i in 0...6) d.get(i)].join(","));
	}
}
