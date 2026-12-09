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

class Boom0 extends haxe.Exception {
	public var code:Int;
	public function new(code:Int) {
		super("err" + code);
		this.code = code;
	}
	override public function toString():String {
		return "Boom0(" + code + ")";
	}
}

class Crate0 {
	public var code:Int;
	public function new(code:Int) {
		this.code = code;
	}
	public function toString():String {
		return "Crate0(" + code + ")";
	}
}

class FuzzSourceVarInLiteral {
	static function thr0(a:Int):Int {
		if ((a & 3) != 0) throw new Crate0(a);
		return a * 3;
	}
	static function thr1(a:Int):Int {
		try { return thr0(a + 1); } catch (e:Dynamic) { throw e; }
	}
	static function thr2(a:Int):Int {
		return thr1(a - 1) + 1;
	}
	static function thr3(a:Int):Int {
		if ((a & 3) != 0) throw "odd" + a;
		return a * 3;
	}
	static function thr4(a:Int):Int {
		try { return thr3(a + 1); } catch (e:Dynamic) { throw e; }
	}
	static function thr5(a:Int):Int {
		return thr3(a - 1) + 1;
	}
	static function safe0(a:Int):Int {
		try { return thr0(a); }
		catch (e:Crate0) { return e.code; }
	}
	static function safe1(a:Int):Int {
		try { return thr1(a); }
		catch (e:Crate0) { return e.code; }
	}
	static function safe2(a:Int):Int {
		try { return thr2(a); }
		catch (e:Crate0) { return e.code; }
		catch (e:Dynamic) { return -1; }
	}
	static function safe3(a:Int):Int {
		try { return thr3(a); }
		catch (e:String) { return e.length; }
		catch (e:haxe.Exception) { return e.message.length; }
	}
	static function safe4(a:Int):Int {
		try { return thr4(a); }
		catch (e:String) { return e.length; }
	}
	static function safe5(a:Int):Int {
		try { return thr5(a); }
		catch (e:String) { return e.length; }
	}
	static function main() {
		try {
			Sys.println(Iters.ints((if (true) ([(-0x10), 2, 42] : IntIterable) else ([1000, (-1)] : IntIterable))));
			var v0 = (if (true) 7 else 65535);
			Sys.println(Iters.drain((try (new IntCounter(v0, 1, v0) : IntCounter) catch (e0:haxe.Exception) (new IntCounter(v0, v0--) : IntCounter) catch (e1:Dynamic) (new IntCounter(v0, v0) : IntCounter))));
			try {
				Sys.println(((try (if (false) throw "hello" else (new StrTable(["123", "caf\u00e9"]) : StrTable)) catch (e2:haxe.Exception) (new StrTable(["", "a", "line\n"]) : StrTable))).describe());
				var v1:IntCounter = (if (true) new IntCounter(v0, v0, 0x7fffffff) else new IntCounter(0x10, 42, v0));
				Sys.println(Iters.ints(new IntSpan(v0, 7)));
				var r0 = thr3(Iters.sum(new IntCounter(v0--, v0)));
				Sys.println(Std.string(r0));
				if (new IntCounter(100, 0xff).hasNext()) throw r0;
			} catch (e3:haxe.Exception) {
				Sys.println("got " + e3.message);
				v0 = (switch (v0++) { case 5, 2: v0; default: 1; });
			} catch (e4:Dynamic) {
				Sys.println("got " + Std.string(e4));
				final v2:IntCounter = (try (if (false) throw v0 else (new IntCounter(100, 100, v0++) : IntCounter)) catch (e5:haxe.Exception) (new IntCounter(v0, v0, 2) : IntCounter));
			}
			var v3:Bool = true;
			for (it0 in ([v0].iterator() : Iterator<Int>)) {
				--v0;
			}
			var iter0 = (new IntSpan(++v0, v0) : IntIterable).iterator();
			while (iter0.hasNext()) {
				var e6 = iter0.next();
				v0 >>= 7;
				Sys.println(Std.string(1));
			}
			if ((switch ("a") { case "a", "hello": false; case "x y": v3; default: false; })) {
				v0 = (try thr0(v0) catch (e7:haxe.Exception) (-7) catch (e8:Dynamic) 255);
				var v4:IntIterable = (switch ("tab\t") { case "hello": ([0x10] : IntIterable); default: ([v0--, 0x10, v0] : IntIterable); });
				var v5:Float = 0.5;
			} else {
				final v6 = Iters.sum(([++v0, v0, v0] : IntIterable));
				v0 = (if (v3) v0 else v6);
				Sys.println(Std.string((if (false) "Zed" else "\\")));
			}
			for (it1 in (try (([42] : IntIterable) : IntIterable) catch (e9:haxe.Exception) (([] : IntIterable) : IntIterable) catch (e10:Dynamic) (([123456, v0, (-10)] : IntIterable) : IntIterable))) {
				Sys.println(Iters.ints((if (v3) ([--v0, 0x10, (-0xff), it1] : IntIterable) else ([] : IntIterable))));
			}
			Sys.println(Std.string(v0));
			Sys.println(Std.string(v3));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
