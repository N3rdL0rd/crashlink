class FuzzAliasedLoopEdge {
	public var next:FuzzAliasedLoopEdge;
	public var v:Int;
	public function new(v:Int, n:FuzzAliasedLoopEdge) { this.v = v; this.next = n; }
}

class FuzzAliasedLoopVariable {
	static function sort(e:FuzzAliasedLoopEdge):FuzzAliasedLoopEdge { return e; }
	static function project(e:FuzzAliasedLoopEdge, k:Int):FuzzAliasedLoopEdge { return k > 0 ? e : null; }

	static function walk(first:FuzzAliasedLoopEdge, k:Int):String {
		var edges:FuzzAliasedLoopEdge = null;
		var e0 = first;
		while (e0 != null) {
			var nx = e0.next;
			e0.next = edges;
			edges = e0;
			e0 = nx;
		}
		edges = sort(edges);
		edges = project(edges, k);
		if (edges == null) return "none";
		var e = edges;
		var pe = e;
		while (pe.next != null) pe = pe.next;
		var out = [];
		while (e != null) {
			if (!(pe.v < e.v)) out.push(pe.v + ">" + e.v);
			pe = e;
			e = e.next;
		}
		return out.join(",");
	}

	static function main() {
		var n = Std.parseInt("4");
		var f:FuzzAliasedLoopEdge = null;
		for (i in 0...n) f = new FuzzAliasedLoopEdge(i * 3 % 5, f);
		Sys.println(walk(f, 1));
		Sys.println(walk(f, 0));
	}
}
