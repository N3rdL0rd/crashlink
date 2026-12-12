enum Kind { A; B(n:Int); C(s:String); D; }

class FuzzLoopControl {
	static function sw1(xs:Array<Int>):String {
		var out = [];
		var i = 0;
		while (i < xs.length) {
			var x = xs[i++];
			switch (x) {
				case 1:
					out.push("a");
				case 2:
					break;
				case 3:
					continue;
				default:
					out.push("d" + x);
			}
			out.push("|");
		}
		return out.join("");
	}

	static function sw2(ks:Array<Kind>):String {
		var out = [];
		for (k in ks) {
			var tag = "";
			switch (k) {
				case A:
					tag = "A";
				case B(n):
					if (n > 5)
						continue;
					tag = "B" + n;
				case C(s):
					if (s == "stop")
						break;
					tag = s;
				case D:
					return out.join(",") + "!";
			}
			out.push(tag);
		}
		return out.join(",");
	}

	static function nested(n:Int):String {
		var out = [];
		for (i in 0...n) {
			for (j in 0...n) {
				if (j == i)
					continue;
				if ((i + j) % 3 == 0) {
					if (j > 2)
						break;
					continue;
				}
				out.push(i * 10 + j);
			}
			if (i == 3)
				continue;
			out.push(-i);
		}
		return out.join(",");
	}

	static function tryLoop(xs:Array<Int>):String {
		var out:Array<Dynamic> = [];
		for (x in xs) {
			try {
				if (x == 0)
					throw "zero";
				if (x < 0)
					continue;
				out.push(100 / x);
			} catch (e:String) {
				out.push(e);
				continue;
			}
			out.push("ok");
		}
		return out.join(",");
	}

	static function doWhile(n:Int):String {
		var out = [];
		var i = 0;
		do {
			i++;
			if (i % 2 == 0)
				continue;
			if (i > n)
				break;
			out.push(i);
		} while (i < 20);
		return out.join(",");
	}

	static function inner(xs:Array<Int>):Int {
		var total = 0;
		for (x in xs) {
			switch (x % 4) {
				case 0:
					total += 1;
				case 1:
					if (x > 10)
						continue;
					total += 10;
				case 2:
					for (y in 0...x) {
						if (y == 3)
							break;
						total += y;
					}
				default:
					total -= 1;
			}
			total *= 2;
		}
		return total;
	}

	static function main() {
		var n = Std.parseInt("6");
		Sys.println(sw1([1, 4, 3, 1, 2, 9]));
		Sys.println(sw2([A, B(2), B(9), C("x"), C("stop"), A]));
		Sys.println(sw2([A, D, A]));
		Sys.println(nested(n));
		Sys.println(tryLoop([5, 0, -1, 4]));
		Sys.println(doWhile(n));
		Sys.println(inner([4, 5, 11, 6, 7, 8, 9]));
	}
}
