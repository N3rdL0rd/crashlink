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

class FuzzTryValue {
	static function thr0(a:Int):Int {
		if (a > 5) throw a * 2;
		return a * 3;
	}
	static function thr1(a:Int):Int {
		if (a % 3 == 0) throw new Boom0(a);
		return a * 3;
	}
	static function thr2(a:Int):Int {
		try { return thr1(a + 1); } catch (e:Dynamic) { throw e; }
	}
	static function thr3(a:Int):Int {
		return thr1(a - 1) + 1;
	}
	static function safe0(a:Int):Int {
		try { return thr0(a); }
		catch (e:Int) { return e; }
	}
	static function safe1(a:Int):Int {
		try { return thr1(a); }
		catch (e:Boom0) { return e.code; }
		catch (e:haxe.Exception) { return e.message.length; }
	}
	static function safe2(a:Int):Int {
		try { return thr2(a); }
		catch (e:Boom0) { return e.code; }
	}
	static function safe3(a:Int):Int {
		try { return thr3(a); }
		catch (e:Boom0) { return e.code; }
		catch (e:haxe.Exception) { return e.message.length; }
	}
	static function main() {
		try {
			try {
				var r0 = thr0((Std.parseInt(Std.string((Std.parseInt(Std.string((Std.parseInt("007") ?? 0))) ?? 0))) ?? 0));
				Sys.println(Std.string(r0));
				if (StringTools.startsWith((try (if (false) throw new Crate0(r0) else "") catch (e0:Dynamic) Std.string(e0)), (try "123" catch (e1:haxe.Exception) e1.message))) {
					var v0:Bool = ('a b'.charAt((r0 & 7)).length == 3);
					v0 = (try ('{}' <= "a") catch (e2:haxe.Exception) true catch (e3:Dynamic) (if (v0) v0 else v0));
				} else {
					r0 >>>= 3;
					var sb0 = new StringBuf();
					sb0.addChar(65 + (r0 & 15)); sb0.add(Std.string('x\ty'.lastIndexOf("x y"))); sb0.addChar(65 + (Reflect.compare((if (false) "tab\t" else 'q"d'), (if (false) 'q"d' else 'it\'s')) & 15));
					for (i0 in 0...1) sb0.add(i0 * 8);
					var sbs0 = sb0.toString();
					var sbn0 = sb0.length;
					if (StringTools.startsWith(Std.string((-0x7fffffff)), 'a=${7} and a=${100.0} ')) throw (-1000);
				}
				try {
					r0 = '#${true}; a=${false}; ${"Zed"} '.length;
					var r1 = thr2(r0++);
					Sys.println(Std.string(r1));
					var v1:Float = (try (if (StringTools.contains("", "Zed")) throw new Boom0("caf\u00e9".indexOf("a")) else 1e3) catch (e4:Dynamic) 2.5e-2);
					Sys.println(Std.string(v1));
					if ((if (("hello".indexOf("l") >= -1)) (if (false) true else false) else true)) throw new Crate0((switch ("caf\u00e9".lastIndexOf("zz")) { case 0: '{}'.indexOf("a"); default: "hello".indexOf('x\ty'); }));
				} catch (e5:Int) {
					Sys.println("caught " + Std.string(e5));
					final v2:Int = r0;
					final v3 = (Std.parseInt("0") ?? 0);
					if (true) throw '#$v2, x${true}, x${0.001}'.length;
				} catch (e6:Boom0) {
					Sys.println("caught " + e6.message + ":" + e6.code);
					Sys.println(Std.string((Std.parseInt(Std.string(("caf\u00e9".split("l").length + 0))) ?? 0)));
				} catch (e7:String) {
					Sys.println("caught " + e7);
					throw (function():String { var sb1 = new StringBuf(); sb1.add("caf\u00e9"); return sb1.toString(); })().indexOf("l");
				}
				var v4:Int = ((try (if (false) throw new Crate0((-0xff)) else "hello") catch (e8:Dynamic) "123").split("").length + 0);
				var r2 = thr0(0x10);
				Sys.println(Std.string(r2));
				if ((try (if (false) throw "\\".indexOf("\\") else (if (false) false else false)) catch (e9:Dynamic) StringTools.contains('a b', ""))) throw 65535;
			} catch (e10:Int) {
				Sys.println("handler " + Std.string(e10));
			} catch (e11:Crate0) {
				Sys.println("caught " + "c" + e11.code);
			}
			Sys.println(Std.string((try (try Std.parseFloat("42") catch (e12:Dynamic) 1e3) catch (e13:Dynamic) (try Std.parseFloat("1.5") catch (e14:Dynamic) 1.0))));
			try {
				if (true) throw new Boom0(100);
				var sb2 = new StringBuf();
				sb2.addChar(65 + (0 & 15)); sb2.add((switch ('(${''} and ') { case "hello", "": 'a=${(-0x10)}; x${Std.parseFloat("1e2")} and x${255}'; case "b", "x y": "Zed"; default: (if (true) "\\" else "a"); })); sb2.add('#${('{}'.length > 2)})');
				var sbs1 = sb2.toString();
				var n0 = 0;
				do {
					n0++;
					sbs1 = String.fromCharCode(65 + 15).substr(0);
				} while (n0 < 5);
				var r3 = thr1("hello".substring(2, 2).lastIndexOf("zz"));
				Sys.println(Std.string(r3));
				if (("caf\u00e9".toUpperCase().indexOf('#$sbs1)') >= 0)) throw '($r3)${('q"d'.indexOf(sbs1) == -1)}; a=${1000} ';
			} catch (e15:Crate0) {
				Sys.println("caught " + "c" + e15.code);
				var n1 = 0;
				do {
					n1++;
					if (((try 'a b' catch (e16:Dynamic) "Zed").indexOf("".substr(1)) >= -1)) continue;
					if (false) continue;
					var v5:Int = (function():String { var sb3 = new StringBuf(); sb3.add(false); sb3.add("tab\t"); return sb3.toString(); })().length;
				} while (n1 < 3);
				try {
					if (StringTools.contains("caf\u00e9".toUpperCase(), "caf\u00e9".substr(1, (n1 & 7)))) throw (switch ("123") { case "": "tab\t"; case "x y": '$$5'; default: "x y"; }).length;
					var sb4 = new StringBuf();
					sb4.addSub('x${(try (if (false) throw new Boom0(2) else 0.5) catch (e17:Dynamic) 1e3)} and #${Std.parseFloat("0.25")}: #${1e3}', 1, 0);
					sb4.add(StringTools.htmlEscape('a b')); sb4.add("x y");
					sb4.addSub(('' + ("\\".substr((n1 & 7), (n1 & 7))) + ''), 0, 1);
					var sbs2 = sb4.toString();
					var sbn1 = sb4.length;
					sbs2 += Std.string(0x7fffffff).substr(0, 8);
					var r4 = thr2((Std.parseInt(Std.string(sbn1--)) ?? 0));
					Sys.println(Std.string(r4));
					Sys.println(Std.string((try (switch (sbs2) { case "b", "a": 1e3; default: 0.0; }) catch (e18:Dynamic) (try 0.001 catch (e19:Dynamic) 3.14159))));
					var r5 = thr2('a=${true}; x${3.14159}; '.lastIndexOf("he"));
					Sys.println(Std.string(r5));
				} catch (e20:String) {
					Sys.println("caught " + e20);
					Sys.println(Std.string((switch ("q\"uote".substr(-2)) { case "a": n1; case "hello": n1; case "", "x y": n1; default: (e20.length == 0 ? 0 : (e20.charCodeAt((1000 & 0xff) % e20.length) ?? 0)); })));
					var sb5 = new StringBuf();
					sb5.addSub('#${Std.parseFloat("1e2")}', 0, 2); sb5.add("line\n");
					sb5.addChar(65 + (e20.charAt(3).indexOf("a", (3 & 7)) & 15));
					sb5.add((switch ('${false})$n1: ') { case "hello", "x y": 'a=${'{}'})(${n1}'; case "b", "a": e20.substr(1); case "": 'v: ${0.001})#$n1: '; default: e20.charAt(2); })); sb5.add(2.5e-2); sb5.add((try "\\".substr(-1) catch (e21:haxe.Exception) e20));
					var sbs3 = sb5.toString();
				} catch (e22:Crate0) {
					Sys.println("caught " + "c" + e22.code);
					Sys.println(Std.string((if (("hello".indexOf('x\ty') >= 0)) (switch (n1) { case 3, 13: Std.parseFloat("1e2"); default: 2.5e-2; }) else (if (false) 100.0 else 100.0))));
					Sys.println(Std.string((switch (65535) { case 5: (switch ("Zed") { case "": Std.parseFloat("42"); default: Std.parseFloat("42"); }); default: 2.25; })));
				} catch (e23:Dynamic) {
					Sys.println("handler " + Std.string(e23));
					var v6 = (if ((if (false) true else true)) "tab\t" else '#${(Std.parseInt("0") ?? 0)}; ${n1}|');
				}
			} catch (e24:Int) {
				Sys.println("got " + Std.string(e24));
			} catch (e25:haxe.Exception) {
				Sys.println("handler " + e25.message);
			} catch (e26:Dynamic) {
				Sys.println("handler " + Std.string(e26));
				{
					final v7 = '${'{}'.substr(0)})${(if (true) Std.parseFloat("0.25") else Std.parseFloat("0.25"))}; x${(if (false) 10 else (Std.parseInt("007") ?? 0))}; ';
					var v8:Float = (try (if ((v7 <= v7)) throw new Boom0(v7.length) else (if (false) Std.parseFloat(".5") else Std.parseFloat("-3.75"))) catch (e27:haxe.Exception) (if (false) Std.parseFloat(".5") else Std.parseFloat("-3.75")));
				}
				if ((switch ("x y") { case "hello", "x y": StringTools.endsWith("x y", " "); case "b": ("line\n".indexOf("o") >= 0); case "a", "": (if (false) false else true); default: ('{}'.length == 0); })) {
					Sys.println(Std.string((switch ('it\'s') { case "": "123"; case "b", "hello": "a"; case "x y": 'q"d'; default: ""; }).charAt(7)));
					var v9:Float = (try (if ((try false catch (e28:haxe.Exception) true catch (e29:Dynamic) true)) throw "123".split(" ").join("he") else 0.0) catch (e30:Dynamic) 0.0);
					Sys.println(Std.string((('x${"hello"}|x${v9})' + "!").charCodeAt(0) ?? 0)));
					var v10:Float = Std.parseFloat("1e2");
				} else {
					var v11:Float = Std.parseFloat("-3.75");
					var v12:Int = (Std.parseInt("12") ?? 0);
				}
			}
			switch ('v: ${Std.parseFloat("-3.75")} and x${Std.string(1)} a=${(switch ('a b') { case "b", "x y": 42; case "a": (Std.parseInt("12") ?? 0); default: 3; })}; ') {
				case "x y", "a":
					var n2 = 0;
					while (n2 < 4) {
						n2++;
						if ((if ((switch ((Std.parseInt("12") ?? 0)) { case 13, 1: false; default: false; })) ('{}' == 'a b') else ('$$5'.indexOf("tab\t") == -1))) continue;
						Sys.println(Std.string((if ((switch (n2) { case 2, 8: false; case 1: false; default: false; })) 'it\'s'.length else n2)));
						var v13:Bool = ('it\'s'.indexOf(StringTools.ltrim("")) < -1);
					}
					var sc0 = (function():String { var sb6 = new StringBuf(); sb6.addChar(65 + ("123".length & 15)); return sb6.toString(); })();
					var acc0 = 1;
					for (i1 in 0...sc0.length) {
						acc0 = ((acc0 * 31) + (sc0.charCodeAt(i1) ?? 0)) & 0xffff;
					}
				case "hello":
					if (StringTools.endsWith("", "x y".substr(-2))) {
						Sys.println(Std.string(("x y".substring(6, 0) >= Std.string(2.5e-2))));
						final v14 = 1;
						var v15:Float = (try Std.parseFloat("1e2") catch (e31:Dynamic) (switch ('x\ty') { case "": 0.001; default: 0.5; }));
						var v16:Int = 0;
					} else {
						Sys.println(Std.string('x${1.5}'.substring((0xff & 7), 2)));
					}
				default:
					var v17 = (switch ((if (false) 10 else 100)) { case 13: '{}'.indexOf("he"); case 2: "hello".indexOf("caf\u00e9", (65535 & 7)); default: (("hello" + "!").charCodeAt(0) ?? 0); });
					if ((if ((try (if (true) throw new Boom0(v17) else true) catch (e32:Dynamic) false)) ("x y" == '') else false)) {
						var sb7 = new StringBuf();
						sb7.addSub((try (if (false) throw "" else "q\"uote") catch (e33:haxe.Exception) e33.message).substr(1), 1, 2);
						for (i2 in 0...1) sb7.add(i2 * 9);
						var sbs4 = sb7.toString();
						Sys.println(Std.string((switch (sbs4) { case "x y", "b": StringTools.startsWith('{}', 'it\'s'); case "hello": (sbs4.indexOf(sbs4) == -1); default: ('a b'.indexOf(sbs4) == 0); })));
						sbs4 = '{}';
						Sys.println(Std.string(2.5e-2));
					} else if (StringTools.startsWith('(${true} #$v17 $v17; ', "x y".split("zz").join("he"))) {
						v17 = (try (if ((try true catch (e34:Dynamic) true)) throw StringTools.hex(1, 8) else ("Zed".split("\\").length + 0)) catch (e35:haxe.Exception) "caf\u00e9".indexOf("", (v17 & 7)));
					} else {
						var v18 = ('v: ' + (('$$5'.length <= 6)) + '; x${true}-');
						v18 += (Std.parseInt("2147483647") ?? 0);
						v18 += Std.string(Std.string((if (true) false else false))).substr(0, 8);
					}
			}
			if ((try ('it\'s'.indexOf(" ") >= -1) catch (e36:Dynamic) (if (false) true else false))) {
				var sb8 = new StringBuf();
				sb8.addChar(65 + 12);
				sb8.add((try (if (StringTools.endsWith("\\", " ")) throw new Crate0("q\"uote".length) else 0.0) catch (e37:haxe.Exception) (try (if (true) throw new Boom0((Std.parseInt("007") ?? 0)) else 0.0) catch (e38:Dynamic) 1.5))); sb8.addSub('(${(if (false) Std.parseFloat("1.5") else 1.0)}|#${"hello".indexOf("o", 1)}, ${"hello".length} ', 2, 0);
				sb8.add((-1000)); sb8.addChar(65 + ((Std.parseInt(Std.string((switch ("hello") { case "x y", "hello": 10; default: 0x10; }))) ?? 0) & 15)); sb8.add((if ((if (false) true else false)) Std.parseFloat("1.5") else (if (false) Std.parseFloat(".5") else 3.14159)));
				for (i3 in 0...3) sb8.add(i3 * 5);
				var sbs5 = sb8.toString();
			} else if ((switch ('a b'.split("zz").join("l")) { case "hello": ("x y" >= "Zed"); default: (try false catch (e39:Dynamic) false); })) {
				for (i4 in 0...4) {
					Sys.println(Std.string((try (if (("hello" <= 'a b')) throw new Crate0((if (false) (-42) else i4)) else "\\") catch (e40:haxe.Exception) e40.message)));
					Sys.println(Std.string('${"Zed".split("a").join("a")} v: ${Std.parseFloat("1e2")}; '));
					if (("".charAt((i4 & 7)).indexOf(" ") < -1)) continue;
					Sys.println(Std.string(1.0));
				}
				var v19:Float = (if (("\\" > "x y")) 0.001 else (switch ("Zed") { case "": 0.001; case "hello", "x y": Std.parseFloat("-3.75"); case "b": 1e3; default: Std.parseFloat("0.25"); }));
				var sc1 = (function():String { var sb9 = new StringBuf(); sb9.addSub((try "Zed" catch (e41:Dynamic) Std.string(e41)), 2, 1); return sb9.toString(); })();
				var acc1 = 1;
				for (i5 in 0...sc1.length) {
					acc1 = ((acc1 * 31) + (sc1.charCodeAt(i5) ?? 0)) & 0xffff;
				}
			} else if ((try StringTools.endsWith("line\n", 'a b') catch (e42:haxe.Exception) ("hello".length == 1) catch (e43:Dynamic) true)) {
				try {
					if ((try ('$$5' <= '$$5') catch (e44:Dynamic) ("".indexOf('$$5') < 0))) throw StringTools.rpad('{}'.split("").join("o"), "0", ("line\n".length & 15));
					var v20:String = Std.string(1.0);
					var v21 = (try (v20.length == 0 ? 0 : (v20.charCodeAt(((-100) & 0xff) % v20.length) ?? 0)) catch (e45:Dynamic) v20.indexOf("o", 2));
					if ((if (StringTools.startsWith("a", "o")) ("" > "line\n") else (v20.length > 0))) throw new Boom0((function():String { var sb10 = new StringBuf(); sb10.addSub("\\", 0, 2); sb10.addSub(v20, 0, 1); return sb10.toString(); })().length);
				} catch (e46:Dynamic) {
					Sys.println("caught " + Std.string(e46));
					var sb11 = new StringBuf();
					sb11.addChar(65 + (100 & 15)); sb11.addSub(StringTools.rpad("\\".toUpperCase(), "*", (("Zed".split(" ").length + 0) & 15)), 0, 3); sb11.add((try (if (false) true else false) catch (e47:Dynamic) true));
					var sbs6 = sb11.toString();
				}
				Sys.println(Std.string((if (StringTools.startsWith("q\"uote", "a")) StringTools.endsWith("x y", "l") else (try false catch (e48:haxe.Exception) false catch (e49:Dynamic) false))));
				if ((StringTools.rpad("tab\t", "ab", (123456 & 15)).length <= 6)) {
					var v22 = (try (if (StringTools.endsWith("", "l")) throw "123".split(" ").join("") else (switch (0xff) { case 5, 8: 3; case 3: 7; case 2, 13: (-10); default: 100; })) catch (e50:Dynamic) (try (if (false) throw "hello" else 0xff) catch (e51:Dynamic) 2));
				} else if (('x\ty'.substring(((Std.parseInt("0x1F") ?? 0) & 7), (123456 & 7)) != 'it\'s'.charAt(0))) {
					var v23:Int = (''.split("hello".split("he").join("he")).length + 0);
					var sb12 = new StringBuf();
					sb12.addChar(65 + 10); sb12.add('#${'${v23} (${(Std.parseInt("12") ?? 0)}: a=${''}'} ');
					sb12.add(StringTools.lpad("q\"uote", "ab", 9).toUpperCase()); sb12.add(('#${'a=${3.14159} a=${0.5}, '} v: ${(try (if (false) throw new Crate0((Std.parseInt("2147483647") ?? 0)) else 1e3) catch (e52:haxe.Exception) Std.parseFloat("1.5"))}: a=' + (("\\".indexOf("hello") == 0)) + ' ')); sb12.addSub(Std.string((-2.5e-2)), 0, 1);
					sb12.addChar(65 + 2);
					var sbs7 = sb12.toString();
					var sbn2 = sb12.length;
					v23 = 'a=${2.5e-2} '.length;
				} else if (StringTools.endsWith((try 'a b' catch (e54:Dynamic) Std.string(e54)), '${true} and x${false}|')) {
					final v24 = (function():String { var sb13 = new StringBuf(); sb13.addChar(65 + ('a b'.lastIndexOf("he") & 15)); sb13.addChar(65 + 4); sb13.addSub('v: ${123456}; #${2.25}', 1, 0); return sb13.toString(); })();
				} else {
					Sys.println(Std.string(('#${''}-x${(-1.0)}-(${''} '.length == 3)));
				}
				Sys.println(Std.string(("x y".split(" ").join("").split(" ").length + 0)));
			} else {
				Sys.println(Std.string((switch ((Std.parseInt("007") ?? 0)) { case 13, 0: "caf\u00e9"; case 3, 5: ''; case 2: "x y"; default: '$$5'; }).substr(((Std.parseInt("0") ?? 0) & 7), 4)));
			}
			Sys.println(Std.string(false));
			if ((try (if (("x y" > 'a b')) throw Reflect.compare("hello", "line\n") else StringTools.endsWith("tab\t", "he")) catch (e55:haxe.Exception) ("q\"uote".indexOf("a") == -1) catch (e56:Dynamic) StringTools.endsWith('a b', 'a b'))) {
				for (i6 in 1...4) {
					Sys.println(Std.string('a=${"tab\t"}, ${(switch (42) { case 0, 3: 2.5e-2; case 1: 0.001; default: Std.parseFloat("1e2"); })}'));
					var sb14 = new StringBuf();
					sb14.add(0.0); sb14.addSub(String.fromCharCode(65 + (0xff & 15)), 2, 3);
					sb14.add((try (switch ("q\"uote") { case "a": 2.25; case "b", "": 3.14159; default: Std.parseFloat("1e2"); }) catch (e57:Dynamic) (try 2.25 catch (e58:Dynamic) 0.0)));
					for (i7 in 0...1) sb14.add(i7 * 2);
					var sbs8 = sb14.toString();
				}
				var n3 = 0;
				do {
					n3++;
					Sys.println(Std.string("line\n".length));
				} while (n3 < 5);
				var n4 = 0;
				do {
					n4++;
					Sys.println(Std.string(StringTools.rtrim("a")));
				} while (n4 < 5);
			} else if (("tab\t".split("he").join("zz").indexOf("Zed".substr(-1)) >= -1)) {
				for (i8 in 0...(1 + ((switch ("a".lastIndexOf("")) { case 2: 100; case 5, 13: ('{}'.split("he").length + 0); default: "line\n".length; }) & 3))) {
					var v25:Int = "a".substr((1 & 7), (i8 & 7)).indexOf("he", ((Std.parseInt("-7") ?? 0) & 7));
					v25 = (try thr3("".indexOf("hello", ((Std.parseInt("-7") ?? 0) & 7))) catch (e59:haxe.Exception) v25 catch (e60:Dynamic) (Std.parseInt(Std.string(7)) ?? 0));
				}
				var v26:Int = (if ((if (false) false else false)) "tab\t".indexOf("x y", 2) else (('a b' + "!").charCodeAt(0) ?? 0));
				switch ('(${0.5}-a=${--v26}|a=${true}'.substr(1)) {
					case "x y":
						final v27:Int = v26;
					case "", "a":
						v26++;
						v26 = "line\n".indexOf("o");
					case "hello", "b":
						var sb15 = new StringBuf();
						sb15.add('it\'s'.substr(-1)); sb15.add(("a".substr(-2) > Std.string(0.0))); sb15.addSub(Std.string(Std.parseFloat(".5")), 2, 0);
						sb15.addChar(65 + (Reflect.compare((switch ("line\n") { case "x y": "caf\u00e9"; default: "a"; }), (if (false) 'a b' else "x y")) & 15));
						sb15.addSub('($v26: x$v26|', 1, 2); sb15.add('${'a b'.substr(0)}'); sb15.add('#$v26 x${(if (false) 100.0 else 3.14159)}, v: $v26-');
						var sbs9 = sb15.toString();
					default:
						var v28:Int = v26;
				}
			} else if (StringTools.endsWith('q"d'.toUpperCase(), "x y".substr(4, ((Std.parseInt("2147483647") ?? 0) & 7)))) {
				if (('${false}'.indexOf(" ") < -1)) {
					var v29:Bool = (switch ('${"Zed"}') { case "a", "hello": (''.indexOf('x\ty') < -1); case "": (switch ((-0)) { case 13: false; case 0, 3: false; case 5: false; default: false; }); case "b", "x y": (try (if (false) throw "\\" else false) catch (e62:haxe.Exception) false catch (e63:Dynamic) true); default: (switch ("x y") { case "a": false; case "": true; case "x y": true; default: true; }); });
					Sys.println(Std.string(('$$5'.split("a").join("").split('(${(Std.parseInt("0x1F") ?? 0)})').length + 0)));
				}
				var n5 = 0;
				while (n5 < 2) {
					n5++;
					var sb16 = new StringBuf();
					sb16.add(n5); sb16.addChar(65 + 13);
					for (i9 in 0...1) sb16.add(i9 * 6);
					var sbs10 = sb16.toString();
					var sbn3 = sb16.length;
					Sys.println(Std.string((if ((sbs10.indexOf('$$5') == -1)) 2.5e-2 else 0.001)));
					Sys.println(Std.string(1.0));
				}
			} else {
				if ((Std.string(1.5).indexOf("o") >= 0)) {
					var v30:Int = Std.string(false).length;
					v30 = (if (StringTools.contains("tab\t", "Zed")) ('it\'s'.split("a").length + 0) else (switch ("Zed") { case "": v30; case "a", "b": v30; default: 0xff; }));
				} else if (true) {
					Sys.println(Std.string((try (("caf\u00e9" + "!").charCodeAt(0) ?? 0) catch (e67:haxe.Exception) (("line\n" + "!").charCodeAt(0) ?? 0))));
					var v31:Bool = ("hello".charAt((0xff & 7)) != "".substr(-1));
				} else {
					Sys.println(Std.string(('it\'s'.substr(1).indexOf('x${Std.parseFloat("1.5")}|(${(-2.5e-2)}') >= -1)));
					var v32:String = 'x\ty'.toUpperCase().substr(1);
					var sb17 = new StringBuf();
					sb17.add((switch ((switch ("x y") { case "a", "": (Std.parseInt("2147483647") ?? 0); case "hello", "b": 1; default: 123456; })) { case 1: StringTools.hex(0x7fffffff, 3); case 0: v32.split("a").join("o"); case 5, 3: "caf\u00e9"; default: (function():String { var sb18 = new StringBuf(); sb18.addSub(v32, 1, 3); return sb18.toString(); })(); }));
					sb17.addChar(65 + 4); sb17.add("tab\t".toLowerCase()); sb17.addChar(65 + 0);
					sb17.addChar(65 + ("a".length & 15));
					var sbs11 = sb17.toString();
					var v33:Bool = ('(${7}-'.length == 2);
				}
				var v34:Int = (if (("x y".indexOf("l") >= -1)) '{}'.length else (Std.parseInt("007") ?? 0));
				for (i10 in 1...4) {
					v34 <<= 3;
					v34 = StringTools.rtrim("line\n").lastIndexOf("line\n");
				}
				final v35 = 0xff;
			}
			if ((Std.string(false).indexOf("zz") < -1)) {
				try {
					Sys.println(Std.string((Std.parseInt(Std.string((Std.parseInt(Std.string((-42))) ?? 0))) ?? 0)));
					var r6 = thr1('x\ty'.lastIndexOf(" "));
					Sys.println(Std.string(r6));
					if (StringTools.startsWith((switch ("123") { case "": 'it\'s'; default: "a"; }), "")) throw new Boom0(r6);
				} catch (e69:Boom0) {
					Sys.println("caught " + e69.message + ":" + e69.code);
					var v36 = (switch ('a=${0xff} and ') { case "b": (switch ("x y") { case "", "b": (Std.parseInt("0") ?? 0); case "x y", "a": 1000; case "hello": 100; default: 1000; }); default: "caf\u00e9".length; });
				}
				Sys.println(Std.string(StringTools.startsWith(StringTools.htmlEscape('x\ty'), "he")));
				var sb19 = new StringBuf();
				sb19.add((''.substr(0) < (function():String { var sb20 = new StringBuf(); sb20.addSub("Zed", 0, 3); sb20.addChar(65 + ((Std.parseInt("0x1F") ?? 0) & 15)); sb20.addSub('{}', 1, 0); return sb20.toString(); })())); sb19.addChar(65 + 15);
				var sbs12 = sb19.toString();
				var sbn4 = sb19.length;
			}
		} catch (e:Dynamic) {
			Sys.println("uncaught: " + Std.string(e));
		}
	}
}
