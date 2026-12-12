class FuzzLiteralNode {
	public var parent:FuzzLiteralNode;
	public var group:Int;
	public function new(g:Int, p:FuzzLiteralNode) { group = g; parent = p; }
}

class FuzzLiteralRng {
	var s = 7;
	public function new() {}
	public function pick<T>(a:Array<T>):T { s = (s * 13 + 5) % 101; return a[s % a.length]; }
}

class FuzzLiteralBase {
	public var all:Array<FuzzLiteralNode> = [];
	public var rng = new FuzzLiteralRng();
	public function new() {}
	public function mk(g:Int):FuzzLiteralNode { var n = new FuzzLiteralNode(g, null); all.push(n); return n; }
	public function run(zgroup:Null<Int>, content:FuzzLiteralNode, needed:Int, clue:Null<Int>, rooms:Null<Int>, grp:Null<Int>, before:Array<FuzzLiteralNode>):FuzzLiteralNode {
		var r = new FuzzLiteralNode(needed, content);
		for (b in before) r.group += b.group;
		return r;
	}
}

class FuzzArrayLiteralInCallArg extends FuzzLiteralBase {
	function finalize():String {
		var branch:Array<FuzzLiteralNode> = [];
		for (r in all) if (r.group == 1) branch.push(r);
		var runic = run(null, mk(5), 2, null, null, null, [rng.pick(branch)]);
		return runic.group + "," + runic.parent.group;
	}
	static function main() {
		var m = new FuzzArrayLiteralInCallArg();
		m.mk(1); m.mk(1); m.mk(2);
		Sys.println(m.finalize());
	}
}
