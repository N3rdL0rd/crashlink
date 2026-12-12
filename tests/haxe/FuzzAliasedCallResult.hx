class FuzzAliasedEdge {
	public var next:FuzzAliasedEdge;
	public var v:Int;
	public function new(v:Int, n:FuzzAliasedEdge) { this.v = v; this.next = n; }
}

class FuzzAliasedCallResult {
	static function sort(e:FuzzAliasedEdge):FuzzAliasedEdge { return e; }
	static function project(e:FuzzAliasedEdge, k:Int):FuzzAliasedEdge { return k > 0 ? e : null; }

	static function walk(first:FuzzAliasedEdge, k:Int):String {
		var edges:FuzzAliasedEdge = null;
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
		var pe = edges;
		while (pe.next != null) pe = pe.next;
		var out = [];
		while (edges != null) {
			if (!(pe.v < edges.v)) out.push(pe.v + ">" + edges.v);
			pe = edges;
			edges = edges.next;
		}
		return out.join(",");
	}

	static function main() {
		var n = Std.parseInt("4");
		var f:FuzzAliasedEdge = null;
		for (i in 0...n) f = new FuzzAliasedEdge(i * 3 % 5, f);
		Sys.println(walk(f, 1));
		Sys.println(walk(f, 0));
	}
}
