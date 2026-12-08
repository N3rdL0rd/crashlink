interface I0 {
	function describe():String;
	function m0():Int;
	function m1():String;
}

class C0 implements I0 {
	public var f0:Int = (Std.parseInt("12") ?? 0);
	public var f1:Int = (Std.parseInt("12") ?? 0);
	public var f2:Int = (-3);
	@:isVar public var f3(null, set):Int = 123456;
	function set_f3(v:Int):Int {
		f3 = (v > 100) ? 100 : v;
		return f3;
	}
	public function new(p6:String, p7:Bool) {
		var acc0 = 17;
		for (i0 in 0...p6.length) {
			acc0 = ((acc0 * 31) + (p6.charCodeAt(i0) ?? 0)) & 0xffff;
		}
	}
	public function m0():Int {
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(this.f0));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(this.f3));
		return (("".substr(0) + "!").charCodeAt(0) ?? 0);
	}
	public function m1():String {
		Sys.println(Std.string("caf\u00e9".split(" ").join("").substring((this.f3 & 7), (({ var t0:Array<Int> = [100, ++this.f2, (Std.parseInt("0") ?? 0)]; t0[(((this.f2) & 0x7fffffff) % t0.length)]; }) & 7))));
		this.f3 += ((function():String { var sb0 = new StringBuf(); sb0.addSub("123", 0, 1); return sb0.toString(); })().split("tab\t".split("he").join("o")).length + 0);
		Sys.println(Std.string(this.f0));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(this.f3));
		return Std.string(Reflect.compare('$$5', "line\n"));
	}
	public function describe():String {
		return "C0(" + "f0=" + (Std.string(this.f0)) + "," + "f1=" + (Std.string(this.f1)) + "," + "f2=" + (Std.string(this.f2)) + "," + "f3=" + (Std.string(this.f3)) + ")";
	}
	public function m2(p0:Int):Bool {
		var v0:Int = 0x7fffffff;
		Sys.println(Std.string(p0));
		Sys.println(Std.string(this.f0));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(this.f3));
		Sys.println(Std.string(v0));
		return ('it\'s' == "".substring(5, 7));
	}
	public function m3(p1:Bool, p2:String):Bool {
		Sys.println(Std.string(p2.charAt((this.f0 & 7)).substring(2, ("\\".indexOf(p2) & 7))));
		p2 += Std.string(StringTools.startsWith(StringTools.hex(this.f0, 4), "o")).substr(0, 8);
		++this.f1;
		Sys.println(Std.string(p1));
		Sys.println(Std.string(p2));
		Sys.println(Std.string(this.f0));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(this.f3));
		return ('a=$p1)${this.f1})#${2.25}, '.indexOf(p2) < 0);
	}
}

class C1 extends C0 {
	public var f4:Int = 0;
	@:isVar var f5(null, set):Int = (Std.parseInt("12") ?? 0);
	function set_f5(v:Int):Int {
		f5 = (v > 100) ? 100 : v;
		return f5;
	}
	public function new(p8:String, p9:Bool, p10:String, p11:Int) {
		super(p8, p9);
		this.f4 = p11;
	}
	override public function m0():Int {
		var s0:Int = super.m0();
		var sb1 = new StringBuf();
		sb1.add(({ var t1:Array<Float> = ([Std.parseFloat("1.5"), 1.0] : Array<Float>); t1[((((Std.parseInt(Std.string(0x10)) ?? 0)) & 0x7fffffff) % t1.length)]; })); sb1.add(({ var t3:Array<String> = ({ var t2:Array<Bool> = ([true, true, true, true] : Array<Bool>); t2.map(x0 -> 'a b'); }); t3[((("\\".length) & 0x7fffffff) % t3.length)]; })); sb1.addChar(65 + (((([(Std.parseInt("007") ?? 0)] : Array<Int>).join(" ").substr(0, 24) + "!").charCodeAt(0) ?? 0) & 15));
		sb1.add(true); sb1.addChar(65 + (this.f5 & 15));
		sb1.add(((({ var t4:Array<Bool> = ([true, false, false] : Array<Bool>); [for (it0 in t4.iterator()) false]; }) : Array<Bool>) : Array<Bool>).join("").substr(0, 24));
		for (i1 in 0...4) sb1.add(i1 * 5);
		var sbs0 = sb1.toString();
		Sys.println(Std.string(this.f0));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(this.f4));
		Sys.println(Std.string(this.f5));
		Sys.println(Std.string(s0));
		Sys.println(Std.string(sbs0));
		return ({ var t6:Array<Int> = ({ var t5:Array<Array<Int>> = ([[this.f1, 3, this.f1, 1], [(Std.parseInt("007") ?? 0), this.f4, 0x7fffffff]] : Array<Array<Int>>); t5[(((2) & 0x7fffffff) % t5.length)]; }); t6[((((([0.5, 3.14159, 0.001, Std.parseFloat(".5")] : Array<Float>) : Array<Float>).length) & 0x7fffffff) % t6.length)]; });
	}
	override public function describe():String {
		return (super.describe()) + "/" + "C1(" + "f4=" + (Std.string(this.f4)) + "," + "f5=" + (Std.string(this.f5)) + ")";
	}
	public inline function m4(p3:Int, p4:Int):Int {
		var v1:C0 = new C1(Std.string(false), ("line\n" == 'it\'s'), 'it\'s', "123".length);
		Sys.println(Std.string(p3));
		Sys.println(Std.string(p4));
		Sys.println(Std.string(this.f0));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(this.f4));
		Sys.println(Std.string(this.f5));
		return "caf\u00e9".charAt(7).indexOf(''.toLowerCase());
	}
	public inline function m5(p5:Int):Float {
		this.f4 ^= "caf\u00e9".toLowerCase().length;
		Sys.println(Std.string(p5));
		Sys.println(Std.string(this.f0));
		Sys.println(Std.string(this.f1));
		Sys.println(Std.string(this.f2));
		Sys.println(Std.string(this.f4));
		Sys.println(Std.string(this.f5));
		return ({ var t8:Array<Float> = ({ var t7:Array<Float> = ([Std.parseFloat("1e2"), (-100.0), 1.0] : Array<Float>); ({ var r0:Array<Float> = t7.copy(); r0.sort(function(a, b) return (a < b) ? -1 : ((a > b) ? 1 : 0)); r0; }); }); t8[((((Std.parseInt(Std.string(10)) ?? 0)) & 0x7fffffff) % t8.length)]; });
	}
	public static function m6():Int {
		var sb2 = new StringBuf();
		sb2.addChar(65 + ((('a=${true} and ' + "!").charCodeAt(0) ?? 0) & 15));
		for (i2 in 0...3) sb2.add(i2 * 3);
		var sbs1 = sb2.toString();
		Sys.println(Std.string(({ var t9:Array<Float> = ([0.0, Std.parseFloat("1.5")] : Array<Float>); t9[(((((([2.25, 0.5] : Array<Float>) : Array<Float>).indexOf(2.5e-2))) & 0x7fffffff) % t9.length)]; })));
		Sys.println(Std.string(sbs1));
		return (Std.parseInt(Std.string((Std.parseInt(Std.string(0xff)) ?? 0))) ?? 0);
	}
}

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

class FuzzIterNativeArray {
	public static function fn0(a0:Float, a1:Int, ...r:Int):Int {
		var tot0:Int = 0;
		for (i3 in 0...r.length) tot0 += r[i3];
		final cnt0 = r.length;
		a1--;
		Sys.println(Std.string(a0));
		Sys.println(Std.string(a1));
		Sys.println(Std.string(tot0));
		return ({ var t11:Array<Int> = ({ var t10:Array<Int> = [cnt0]; t10.filter(function(x1:Int):Bool { return false; }).concat([tot0]).slice(0, 8); }); t11[((((-255)) & 0x7fffffff) % t11.length)]; });
	}
	public static function fn1(a2:Bool, a3:String, a4:Float):Void {
		var v2 = (Std.parseInt(Std.string((new C1(a3, a2, a3, 10)).m0())) ?? 0);
		for (it1 in (new IntCounter(0x7fffffff, (Std.parseInt("007") ?? 0), 65535) : Iterator<Int>)) {
			var sb3 = new StringBuf();
			sb3.addChar(65 + (it1 & 15));
			sb3.add(Iters.drain(([--v2, it1, 0xff].iterator() : Iterator<Int>)).charAt(1)); sb3.add(a3.indexOf(StringTools.trim('a b'), 5));
			sb3.add((((new C1("q\"uote", a2, a3, 123456)).m1() + "!").charCodeAt(0) ?? 0)); sb3.add((new C1(a3, a2, a3, 7)).m5(({ var t12:Array<Int> = [v2, it1, it1, (Std.parseInt("0") ?? 0)]; t12[(((v2) & 0x7fffffff) % t12.length)]; }))); sb3.addChar(65 + (255 & 15));
			for (i4 in 0...1) sb3.add(i4 * 9);
			var sbs2 = sb3.toString();
		}
		Sys.println(Std.string(a2));
		Sys.println(Std.string(a3));
		Sys.println(Std.string(a4));
		Sys.println(Std.string(v2));
	}
	public static function fn2(a5:Float, a6:Int):Void {
		for (it2 in ([a6, "a".indexOf("q\"uote", (a6 & 7))] : IntIterable)) {
			for (k0 => v3 in new StrTable(["tab\t".toUpperCase()])) {
				a5 = 1.5;
				a5 -= ({ var t14:Array<Float> = ({ var t13:Array<Float> = ([a5, a5, a5, a5] : Array<Float>); ({ var r1:Array<Float> = t13.copy(); r1.reverse(); r1; }); }); t14[(((C1.m6()) & 0x7fffffff) % t14.length)]; });
				Sys.println(Iters.ints(new IntSpan((Std.parseInt(Std.string(100)) ?? 0), v3.length)));
			}
		}
		a5 *= (new C1("line\n", true, "x y", a6--)).m5((Std.parseInt(Std.string(42)) ?? 0));
		Sys.println(Std.string(a5));
		Sys.println(Std.string(a6));
	}
	public static function fn3(a7:Int, a8:Float):Int return ((([false] : Array<Bool>).join(" ").substr(0, 24) + "!").charCodeAt(0) ?? 0);
	public static function rec0(n0:Int, acc1:Int):Int {
		if (n0 <= 0) return acc1;
		Sys.println(("[" + ([([0xff, n0, acc1--, 42] : Array<Int>).length, (("caf\u00e9" + "!").charCodeAt(0) ?? 0), (["a", '$$5', "line\n"] : Array<String>).length, "x y".length] : Array<Int>).map(e0 -> Std.string(e0)).join(",") + "]"));
		return rec0(n0 - 1, acc1 * 2 - ({ var t16:Array<Int> = ({ var t15:Array<Int> = [n0, n0, 0x7fffffff]; ({ var r2:Array<Int> = t15.copy(); r2.reverse(); r2; }); }); t16[((("line\n".lastIndexOf("q\"uote")) & 0x7fffffff) % t16.length)]; }));
	}
	static function main() {
		try {
			for (it3 in new IntCounter((new C1("Zed", false, "caf\u00e9", 10)).m4((Std.parseInt("0x1F") ?? 0), 0x7fffffff), (Std.parseInt(Std.string(7)) ?? 0), (([Std.parseFloat(".5"), Std.parseFloat("42")] : Array<Float>) : Array<Float>).length)) {
				var v4:Bool = ("line\n".indexOf(Std.string(100.0)) == -1);
			}
			var sb4 = new StringBuf();
			sb4.add((new C1("hello", true, 'a b', 0x7fffffff)).m2(Reflect.compare("caf\u00e9", "\\"))); sb4.addChar(65 + (([(-0x7fffffff), (Std.parseInt("007") ?? 0), 7] : Array<Int>).join(" ").substr(0, 24).length & 15)); sb4.addChar(65 + ("x y".toLowerCase().indexOf("a") & 15));
			sb4.addChar(65 + 15); sb4.addChar(65 + 1);
			var sbs3 = sb4.toString();
			sbs3 += StringTools.ltrim(Iters.ints(([2] : IntIterable)));
			var sb5 = new StringBuf();
			sb5.add("hello"); sb5.addSub((new C1('x\ty', false, "hello", 123456)).describe(), 1, 0);
			var sbs4 = sb5.toString();
			var sbn0 = sb5.length;
			var iter0 = ([(("line\n" + "!").charCodeAt(0) ?? 0), (['q"d'] : Array<String>).length, Reflect.compare(sbs4, sbs3)] : IntIterable).iterator();
			while (iter0.hasNext()) {
				var e1 = iter0.next();
				sbn0--;
			}
			Sys.println(Iters.drain(iter0));
			var v5:C0 = new C0('${"hello"}|a=$sbs3; ', (sbs3.length == 4));
			Sys.println(Std.string(sbs3));
			Sys.println(Std.string(sbs4));
			Sys.println(Std.string(sbn0));
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
