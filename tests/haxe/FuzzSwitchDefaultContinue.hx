class FuzzSwitchDefaultContinue {
	static function names(items:Array<Array<Int>>):Array<String> {
		var out = [];
		var icon:String = "";
		for (i in 0...items.length) {
			var aff = items[i];
			if (aff.length > 0) {
				switch (aff[0]) {
					case 1:
						icon = "one";
					case 2:
						icon = "two";
					case 5:
						icon = aff.length > 1 ? "five+" : "five";
					default:
						continue;
				}
				if (icon != null) {
					out.push(icon + i);
				}
			}
		}
		return out;
	}

	static function main() {
		var n = Std.parseInt("3");
		Sys.println(names([[1], [], [9], [2, n], [5, 7], [8]]).join(","));
	}
}
