typedef IntIterable = Iterable<Int>;

class IntCounter {
	var cur:Int;
	final end:Int;
	final step:Int;

	public function new(start:Int, len:Int, step:Int = 1) {
		cur = start & 0xffff;
		end = cur + (len & 7);
		this.step = 1 + (step & 3);
	}

	public function hasNext():Bool {
		return cur < end;
	}

	public function next():Int {
		var v = cur;
		cur += step;
		return v;
	}

	public function iterator():Iterator<Int> {
		return this;
	}
}

class IntSpan {
	final start:Int;
	final len:Int;

	public function new(start:Int, len:Int) {
		this.start = start;
		this.len = len;
	}

	public function iterator():Iterator<Int> {
		return new IntCounter(start, len);
	}
}

class TableIter {
	final items:Array<String>;
	var i:Int = 0;

	public function new(items:Array<String>) {
		this.items = items;
	}

	public function hasNext():Bool {
		return i < items.length;
	}

	public function next():{key:Int, value:String} {
		var k = i++;
		return {key: k, value: items[k]};
	}
}

class StrTable {
	final items:Array<String>;

	public function new(items:Array<String>) {
		this.items = items;
	}

	public function keyValueIterator():KeyValueIterator<Int, String> {
		return new TableIter(items);
	}

	public function describe():String {
		var sb = new StringBuf();
		for (k => v in this) sb.add(k + ":" + v + ";");
		return sb.toString();
	}
}

class Iters {
	public static function drain(it:Iterator<Int>):String {
		var parts = [];
		while (it.hasNext()) parts.push(it.next());
		return parts.join(",");
	}

	public static function ints(it:Iterable<Int>):String {
		var parts = [];
		for (x in it) parts.push(x);
		return parts.join(",");
	}

	public static function sum(it:Iterable<Int>):Int {
		var total = 0;
		for (x in it) total += x;
		return total;
	}

	public static function gen(from:Int, count:Int):Iterator<Int> {
		var n = 0;
		return {
			hasNext: () -> n < (count & 7),
			next: () -> from + n++
		};
	}
}

@:keep
class Acc {
	public final base:Int;
	public var total:Int = 0;

	public function new(base:Int) {
		this.base = base;
	}

	public inline function bump(by:Int):Int {
		total += by * by;
		return total + base;
	}

	public inline function twice(by:Int):Int {
		return bump(by) + bump(by);
	}

	@:analyzer(no_optimize) public function peek():Int {
		return total - base;
	}

	public inline function describe():String {
		return base + ":" + total;
	}
}

class FuzzRecomputeAfterUpdate {
	public static function hxsInt64(v:Int):haxe.Int64 return haxe.Int64.ofInt(v);
	public static function hxsMake64(h:Int, l:Int):haxe.Int64 return haxe.Int64.make(h, l);
	static inline final KI = 36;
	static final KS = "meta";
	static inline var KF = 10.0;
	static inline final KB = true;
	@:analyzer(no_const_propagation) static function h0(p0:Int):Bool {
		var v0:Float = (@:analyzer(no_fusion) (100.0));
		return Std.isOfType(p0, Bool);
	}
	static inline function h1(p1:Float, p2:Int):Float {
		return (p1 + p1 * Math.min(1.5, p1));
	}
	static inline function h2(p3:Float, p4:String, p5:String):Int {
		p4 = p4.substr(0, 8);
		p5 = p5.substr(0, 8);
		p5 += Iters.ints(new IntSpan(KI, 10));
		p3 = Math.ffloor(KF);
		return 1000;
	}
	@:analyzer(no_optimize) static function h3(p6:Int, p7:Float):String {
		for (k0 => v1 in new StrTable(["a", KS, "Zed"])) {
			Sys.println(Std.string("a"));
			Sys.println(Iters.drain(new IntCounter(KI, p6, p6--)));
		}
		return haxe.io.Bytes.ofString("\\").toString();
	}
	@:analyzer(no_optimize) static function h4(p8:String, p9:String):Float {
		p8 = p8.substr(0, 8);
		p9 = p9.substr(0, 8);
		return 0.001;
	}
	static function main() {
		try {
			for (k1 => v2 in new StrTable([])) {
				Sys.println((new Acc(k1)).describe());
			}
			@:analyzer(no_copy_propagation) Sys.println(Std.string(new Acc(42).twice(0)));
			Sys.println(Iters.drain(new IntCounter(1, 1000)));
			for (it0 in new IntCounter(KI, KI, 0x10)) {
				Sys.println(Std.string((~/[aeiou]/g).match("tab\t")));
				Sys.println(Std.string(123456));
			}
			var v3 = h2(KF, "hello", KS);
			v3 |= h2((-3.14159), KS, "hello");
			var iter0 = ([v3++, v3] : IntIterable).iterator();
			while (iter0.hasNext()) {
				var e0 = iter0.next();
				final v4:StrTable = new StrTable([KS, "q\"uote", "hello", "x y"]);
				var v5:IntCounter = new IntCounter(KI, (-255), 1000);
				var v6:Float = h1(0.001, e0);
				v6 *= h1(0.001, e0);
			}
			for (it1 in (new IntCounter(v3, 255) : IntIterable)) {
				Sys.println((new Acc(KI)).describe());
				@:analyzer(no_local_dce) Sys.println(Std.string(v3));
			}
			v3 = (function():Int { var re0 = ~/^[a-z]/; return re0.match("\\") ? re0.matchedPos().pos : -1; })();
			Sys.println(Std.string((function():String { var by0 = haxe.io.Bytes.alloc(8); by0.setUInt16(6, v3); by0.blit(0, haxe.io.Bytes.ofString("abcdefgh"), 0, 4); for (i0 in 0...8) by0.set(i0, 65 + ((++v3 + i0) & 15)); return by0.toString(); })()));
			for (it2 in (new IntCounter((-0x10), ++v3) : IntIterable)) {
				v3 &= FuzzRecomputeAfterUpdate.hxsInt64(--v3).high;
				v3 = new Acc(255).bump(KI);
				Sys.println(Iters.ints((new IntCounter(3, KI) : IntIterable)));
				v3 = (function():Int { var by1 = haxe.io.Bytes.alloc(16); by1.set(3, KI); return by1.sub(1, 2).length; })();
			}
			for (it3 in ([] : IntIterable)) {
				var c0 = (function():Int { var re1 = new EReg("[aeiou]", "i"); return re1.match(KS) ? re1.matchedPos().pos : -1; })();
				Sys.println(Std.string(h1(h4("", "123"), (c0 * c0))));
				Sys.println(c0);
				v3 = it3;
				var c1 = Std.int(Math.abs((-0xff)) % 1000);
				Sys.println(Std.string(h1(h4("line\n", "line\n"), --c1)));
				Sys.println(c1);
			}
			for (it4 in ([0x10, 42] : IntIterable)) {
				var c2 = Std.int(Math.abs(42) % 1000);
				Sys.println(Std.string(h1(h1(0.5, 100), c2++)));
				Sys.println(c2);
				Sys.println(Iters.drain(new IntCounter(v3, 0x10, KI)));
				Sys.println(Std.string((-2.5e-2)));
			}
			Sys.println(Std.string((function():String { var by2 = haxe.io.Bytes.alloc(16); by2.blit(4, haxe.io.Bytes.ofString("abcdefgh"), 0, 1); by2.setUInt16(4, (-1000)); by2.set(7, 2); by2.setDouble(5, KF); for (i1 in 0...16) by2.set(i1, 65 + ((v3++ + i1) & 15)); return by2.getString(0, 16); })()));
			Sys.println(Std.string(v3));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
