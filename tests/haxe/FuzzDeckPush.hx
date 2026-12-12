class Deck {
	public var items:Array<Dynamic> = [];

	public function new() {}

	public function push<T>(v:T, n:Int = 1):Void {
		for (i in 0...n)
			items.push(v);
	}
}

class FuzzDeckPush {
	static function main() {
		var a = new Deck();
		var b = new Deck();
		var types = new Map<String, Array<Deck>>();
		types.set("one", [a]);
		types.set("two", [a, b]);
		for (name in ["one", "two"]) {
			var tag = name.length;
			var add = function(decks:Array<Deck>, label:String, once:Bool):Bool {
				if (label == "nope")
					return false;
				for (deck in decks) {
					deck.push({id: tag, name: label, once: once});
				}
				return true;
			};
			for (key => decks in types) {
				add(decks, key, key.length > 2);
			}
		}
		Sys.println(a.items.length + " " + b.items.length);
	}
}
