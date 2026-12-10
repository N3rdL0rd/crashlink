class Node {
	public var type:String; public var group:Int; public var id:String;
	public function new(type:String, group:Int, owner:Dynamic, id:String) { this.type = type; this.group = group; this.id = id; }
	public function force(t:String) { type = t; }
}

class FuzzNewAcrossConditional {
	var defaultGroup = 7;
	public function new() {}
	function lookup(s:String):String return s + "!";

	function create(type:String, templateId:String, group:Null<Int>, id:String):Node {
		if (type == null && templateId == null) throw "need one";
		var made:Node;
		if (type != null) {
			made = new Node(type, group == null ? defaultGroup : group, this, id);
		} else {
			var t = lookup(templateId);
			var n1 = new Node(t, 1, this, id);
			n1.force(templateId);
			return n1;
		}
		return made;
	}

	static function main() {
		var p = new FuzzNewAcrossConditional();
		var a = p.create("x", null, null, "i1");
		var b = p.create(null, "tmpl", 3, "i2");
		Sys.println(a.type + a.group + a.id + b.type + b.group + b.id);
	}
}
