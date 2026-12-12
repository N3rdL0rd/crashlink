class Link {
	public var id:Int;

	public function new(id:Int) {
		this.id = id;
	}
}

class FuzzNestedContinue {
	static function main() {
		var links = [new Link(1), new Link(2), new Link(3), new Link(4)];
		var parent = links[0];
		var children = [links[2]];
		var out = [];
		for (lnk in links) {
			var t:Null<String> = null;
			if (lnk == parent) {
				t = "enter";
			} else {
				var idx = children.indexOf(lnk);
				if (idx >= 0) {
					t = "exit" + idx;
				} else {
					continue;
				}
			}
			out.push(lnk.id + ":" + t.length);
		}
		Sys.println(out.join(","));
	}
}
