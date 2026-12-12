class FuzzWalkRoom {
	public var parent:FuzzWalkRoom;
	public var g:Int;
	public function new(g:Int, p:FuzzWalkRoom) { this.g = g; this.parent = p; }
}

class FuzzFieldWalkVariable {
	static function walk(rooms:Array<FuzzWalkRoom>):String {
		var out = [];
		for (q in rooms) {
			var t = q;
			out.push(t.g);
		}
		if (rooms.length == 1) {
			var cur = rooms[0].parent;
			while (cur != null) {
				if (cur.g == 97) break;
				out.push(cur.g);
				cur = cur.parent;
			}
		}
		return out.join(",");
	}

	static function main() {
		var chain = new FuzzWalkRoom(1, new FuzzWalkRoom(2, new FuzzWalkRoom(97, new FuzzWalkRoom(4, null))));
		Sys.println(walk([new FuzzWalkRoom(0, chain)]));
	}
}
