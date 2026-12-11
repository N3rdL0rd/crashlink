class FD { public var p:Int; public function new(p:Int) { this.p = p; } }
class Grp { public var frames:Array<FD> = []; public function new() {} }
class FuzzFieldArrayStore {
	var groups:Map<String, Grp> = new Map();
	public function new() {}
	function slice(k:String, frame:Int, p:Int):FD {
		var g = groups.get(k);
		var fd = new FD(p);
		g.frames[frame] = fd;
		return fd;
	}
	static function main() { var m = new FuzzFieldArrayStore(); m.groups.set("a", new Grp()); m.slice("a", 3, 1); m.slice("a", 1, 2); Sys.println(m.groups.get("a").frames.length); }
}
